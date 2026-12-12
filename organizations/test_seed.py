import tempfile
from io import StringIO

from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings

from accounts.models import Company
from billing.models import OrganizationSubscription as Sub
from core.models import User
from organizations.management.commands import seed_erp_demo as seed
from organizations import hidden_options
from organizations.models import BusinessRelationship, Membership


# The demo is seeded as it runs: with the focused menu's options hidden.
@override_settings(DEBUG=True, MEDIA_ROOT=tempfile.mkdtemp(prefix='seed-tests-'),
                   HIDDEN_OPTIONS=list(hidden_options.DEFAULT_HIDDEN))
class SeedERPDemoTests(TestCase):
    def run_seed(self, *args):
        out = StringIO()
        call_command('seed_erp_demo', *args, stdout=out)
        return out.getvalue()

    def test_seeds_organizations_people_partners_and_subscriptions(self):
        output = self.run_seed()
        self.assertEqual(Company.objects.filter(erp_plan__gt='').count(), len(seed.ORGANIZATIONS) + 1)  # and Vega
        self.assertTrue(Company.objects.filter(gstin=seed.UNCLAIMED_GSTIN, memberships__isnull=True).exists())
        self.assertEqual(set(Sub.objects.values_list('status', flat=True)),
                         {Sub.ACTIVE, Sub.TRIALING, Sub.PAST_DUE, Sub.LAPSED})
        self.assertEqual(set(BusinessRelationship.objects.values_list('status', flat=True)),
                         set(BusinessRelationship.Status.values))
        shared = User.objects.get(email=seed.demo_email('lakshmi.accounts'))
        self.assertEqual(Membership.objects.filter(user=shared).count(), 2)
        admin = User.objects.get(email=seed.demo_email('arjun'))
        self.assertTrue(admin.check_password(seed.PASSWORD))
        from inventory.models import Item, StockEntry, Warehouse
        sri = Company.objects.get(gstin=seed.ORGANIZATIONS['sri_lakshmi'][0])
        self.assertEqual(Item.objects.filter(company=sri).count(), len(seed.ITEMS['sri_lakshmi']) + len(seed.COSTING['sri_lakshmi'][3]))
        self.assertEqual(list(Warehouse.objects.filter(company=sri, is_default=True).values_list('name', flat=True)), ['Plant store'])
        self.assertTrue(Warehouse.objects.filter(company=sri, address__label='Ambattur warehouse').exists())
        self.assertTrue(StockEntry.objects.filter(company=sri, item__code='BO-BOLT-M10').count() == 2)
        from purchase.models import PurchaseBill, PurchaseOrder
        self.assertEqual(sorted(PurchaseOrder.objects.filter(company=sri).values_list('status', flat=True)),
                         ['draft', 'issued', 'partially_received', 'pending_approval'])
        self.assertTrue(PurchaseBill.objects.filter(company=sri, status='posted').exists())
        self.assertTrue(PurchaseOrder.objects.filter(supplier=sri, status='issued').exists())  # Tejas' order
        self.assertTrue(StockEntry.objects.filter(company=sri, kind='receipt').exists())
        from sales.models import SalesInvoice, SalesOrder
        kaveri = Company.objects.get(gstin=seed.ORGANIZATIONS['kaveri'][0])
        castings = PurchaseOrder.objects.get(company=sri, supplier=kaveri, supplier_reference='KC/Q/2627/088')
        self.assertEqual(castings.supplier_response, 'accepted')
        self.assertEqual(SalesOrder.objects.get(purchase_order=castings).status, 'partially_dispatched')
        invoice = SalesInvoice.objects.get(company=kaveri, status='posted')
        self.assertTrue(PurchaseBill.objects.filter(company=sri, supplier_invoice_number=invoice.number).exists())
        self.assertTrue(StockEntry.objects.filter(company=kaveri, kind='dispatch').exists())
        from adjustments.models import CreditDebitNote
        credit = CreditDebitNote.objects.get(company=kaveri, side='sales', status='posted')
        self.assertTrue(CreditDebitNote.objects.filter(company=sri, side='purchase', party_note_number=credit.number,
                                                       status='posted').exists())
        self.assertTrue(StockEntry.objects.filter(company=sri, kind='purchase_return').exists())
        self.assertTrue(sri.__class__.objects.get(pk=sri.pk).logo)
        from quality.models import InspectionLot
        lot = InspectionLot.objects.get(company=sri)
        self.assertEqual((lot.status, lot.accepted_quantity, lot.rejected_quantity), ('done', 240, 10))
        self.assertEqual(sum(e.quantity for e in StockEntry.objects.filter(company=sri, warehouse__kind='rejected')), 0)  # returned
        from production.models import ProductionEntry
        run = ProductionEntry.objects.get(company=sri, work_order=None)
        self.assertEqual((run.created_by.email, run.quantity_produced), (seed.demo_email('murugan'), 40))
        self.assertTrue(StockEntry.objects.filter(company=sri, kind='production_receipt').exists())
        from finance.models import Payment
        from finance.services import balance
        self.assertEqual(balance(invoice)['payment_status'], 'partly_paid')
        self.assertEqual(balance(PurchaseBill.objects.get(company=sri, supplier=kaveri, order__isnull=False))['payment_status'], 'partly_paid')
        # Job costing: a job from the Tejas order made on a work order, one from mfportal, and Kaveri's.
        from jobs.models import Job
        from jobs.services import sheet
        jobs = {j.source or j.sales_order.number: j for j in Job.objects.filter(company=sri)}
        imported = jobs['mfportal purchase order 31']
        self.assertEqual((imported.status, imported.customer.gstin, imported.costs.count()), ('completed', seed.ORGANIZATIONS['tejas'][0], 3))
        self.assertEqual(sheet(imported)['margin'], 144000 - 125520)
        # The order-to-payment demo's two sales orders open jobs of their own; this is the one in production.
        running = Job.objects.exclude(sales_order__customer_po_number__startswith='TEJ/PO/').get(company=sri, sales_order__isnull=False)
        figures = sheet(running)
        self.assertEqual([wo.job_id for wo, _a, _counted in figures['work_orders']], [running.pk])
        self.assertGreater(figures['costs']['production'], 0)
        self.assertTrue(Job.objects.filter(company=kaveri, sales_order__purchase_order=castings).exists())
        # The castings RFQ on the marketplace, with Vega's quote in the comparison.
        from quotations.models import Rfq
        rfq = Rfq.objects.get(company=sri, published_at__isnull=False)
        self.assertEqual(rfq.audience, Rfq.Audience.BOTH)
        vega = rfq.suppliers.get(supplier__gstin=seed.MARKETPLACE_GSTIN)
        self.assertEqual((vega.status, vega.via_marketplace, [q.rate for q in vega.quote_lines.all()]), ('quoted', True, [935]))
        self.assertEqual(vega.supplier.erp_plan, 'free')
        self.assertTrue(vega.supplier.marketplace_profile.capabilities.exists())
        self.assertEqual(Rfq.objects.filter(company=sri).count(), 2)
        # Marketplace profiles, conversations and the bell.
        from messaging.models import Message, Notification, Thread
        from organizations.models import MarketplaceProfile
        self.assertEqual(MarketplaceProfile.objects.filter(company__gstin__in=[g for g, *_ in seed.ORGANIZATIONS.values()]).count(), 3)
        self.assertEqual(Thread.objects.filter(buyer=sri).count(), 3)
        self.assertEqual(Message.objects.filter(thread__buyer=sri).count(), 9)
        priya = User.objects.get(email=seed.demo_email('priya'))
        kinds = set(Notification.objects.filter(user=priya, read_at__isnull=True).values_list('kind', flat=True))
        self.assertTrue({'message', 'quote_received'} <= kinds, kinds)
        vega_thread = Thread.objects.get(rfq=rfq, supplier=vega.supplier)
        self.assertEqual(vega_thread.messages.order_by('id').first().company, vega.supplier)
        self.assertIn("Marketplace supplier, Free plan", output)

        # Order to payment (v2): Kaveri's bill without a PO, its Aluminium allocated to two sales orders' parts.
        from purchase.models import PurchaseAllocation
        material = PurchaseBill.objects.get(company=sri, supplier_invoice_number='KC/2627/1442')
        self.assertIsNone(material.order_id)
        self.assertEqual(sorted(material.lines.values_list('line_type', flat=True)), ['direct', 'direct', 'overhead'])
        self.assertEqual(sorted((a.sales_order_line.item.code, int(a.quantity)) for a in PurchaseAllocation.objects.filter(company=sri)),
                         [('FG-PART-A', 60), ('FG-PART-B', 40), ('FG-PART-C', 100)])
        self.assertEqual(balance(material)['payment_status'], 'partly_paid')
        self.assertTrue(Payment.objects.filter(company=sri, direction='received', sales_order__customer_po_number='TEJ/PO/2627/0411').exists())
        self.assertIn("Sample GSTINs still free", output)
        self.assertIn("27AAGCN2468V1ZG", output)
        self.assertNotIn("33AABCS1234K1Z7  ", output.split("still free")[1])

    def test_refuses_to_seed_twice_and_flush_reseeds(self):
        self.run_seed()
        with self.assertRaises(CommandError):
            self.run_seed()
        self.run_seed('--flush')
        self.assertEqual(Company.objects.filter(erp_plan__gt='').count(), len(seed.ORGANIZATIONS) + 1)  # and Vega

    @override_settings(DEBUG=False)
    def test_needs_debug_or_force(self):
        with self.assertRaises(CommandError):
            self.run_seed()
        self.assertFalse(User.objects.exists())
