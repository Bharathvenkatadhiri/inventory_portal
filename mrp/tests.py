"""MRP through /api/v1: netting, multi-level explosion, lead times and turning suggestions into orders."""
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from inventory.models import Item, StockEntry
from organizations.models import BusinessRelationship
from plans import erp
from production.models import WorkOrder
from production.tests import ProductionTestCase
from purchase.models import PurchaseOrder
from sales.models import SalesOrder, SalesOrderLine

TODAY = timezone.localdate()


class MrpTestCase(ProductionTestCase):
    """Pro. A gear assembly = 1 gear shaft (made: 2.5 kg bar + 0.1 L oil) + 2 bearings (bought, 10 days' lead).
    Stock: 100 kg bar, 10 L oil, 3 shafts, no bearings. A customer wants 10 assemblies in 20 days."""
    plan = erp.PRO

    def setUp(self):
        super().setUp()
        from accounts.models import Company
        self.bearing = Item.objects.create(company=self.company, code='BRG', name='Bearing', kind='component', unit='NOS',
                                           hsn_code='8482', purchase_price=150, lead_time_days=10)
        self.assembly = Item.objects.create(company=self.company, code='ASSY', name='Gear assembly', kind='finished_good',
                                            unit='NOS', hsn_code='8483', lead_time_days=2)
        Item.objects.filter(pk=self.gear.pk).update(lead_time_days=1)
        self.ok(self.api('post', '/boms', {'item_id': self.assembly.pk, 'components': [
            {'item_id': self.gear.pk, 'quantity': '1'}, {'item_id': self.bearing.pk, 'quantity': '2'}]}))
        StockEntry.objects.create(company=self.company, item=self.gear, warehouse=self.main, kind='opening', quantity=3, rate=220,
                                  entry_date=TODAY)
        self.customer = Company.objects.create(name='Tejas', legal_name='Tejas Pvt Ltd', gstin='36AAHCT9753L1Z4')
        self.supplier = Company.objects.create(name='Kaveri', legal_name='Kaveri Pvt Ltd', gstin='27AADCK5678M1Z3')
        BusinessRelationship.objects.create(buyer=self.customer, supplier=self.company, initiated_by=self.company, status='active')
        BusinessRelationship.objects.create(buyer=self.company, supplier=self.supplier, initiated_by=self.company, status='active')
        order = SalesOrder.objects.create(company=self.company, customer=self.customer, number='SO-1', order_date=TODAY,
                                          delivery_date=TODAY + timedelta(days=20), status=SalesOrder.Status.CONFIRMED,
                                          dispatch_from=self.main, taxable_value=0, cgst=0, sgst=0, igst=0, round_off=0, total=0)
        SalesOrderLine.objects.create(order=order, position=1, item=self.assembly, quantity=10, unit='NOS', rate=900, gst_rate=18)

    def plan_rows(self):
        return self.ok(self.api('get', '/mrp'))


class PlanningTests(MrpTestCase):
    def test_explodes_and_nets_through_the_levels(self):
        plan = self.plan_rows()
        got = {(s['item_code'], s['action']): s for s in plan['suggestions']}
        assy = got[('ASSY', 'make')]
        self.assertEqual((Decimal(assy['quantity']), assy['need_by'], assy['order_by']),
                         (Decimal('10'), (TODAY + timedelta(days=20)).isoformat(), (TODAY + timedelta(days=18)).isoformat()))
        gear = got[('GEAR', 'make')]
        self.assertEqual(Decimal(gear['quantity']), Decimal('7'))  # 10 needed, 3 in stock
        self.assertEqual(gear['need_by'], (TODAY + timedelta(days=18)).isoformat())  # when the assemblies start
        brg = got[('BRG', 'buy')]
        self.assertEqual((Decimal(brg['quantity']), brg['order_by'], brg['late']),
                         (Decimal('20'), (TODAY + timedelta(days=8)).isoformat(), False))
        self.assertNotIn('BAR', {s['item_code'] for s in plan['suggestions']})  # 7 shafts take 17.5 kg of the 100

    def test_open_orders_count_as_supply_and_lateness(self):
        po = PurchaseOrder.objects.create(company=self.company, supplier=self.supplier, number='PO-1', order_date=TODAY,
                                          expected_date=TODAY + timedelta(days=1), ship_to=self.main, status='issued',
                                          taxable_value=0, cgst=0, sgst=0, igst=0, round_off=0, total=0)
        po.lines.create(position=1, item=self.bearing, quantity=12, unit='NOS', rate=150, gst_rate=18)
        SalesOrder.objects.filter(number='SO-1').update(delivery_date=TODAY + timedelta(days=5))
        got = {s['item_code']: s for s in self.plan_rows()['suggestions']}
        self.assertEqual(Decimal(got['BRG']['quantity']), Decimal('8'))  # 20 needed, 12 coming
        self.assertTrue(got['BRG']['late'])  # 10 days' lead time, needed in 3
        self.assertEqual(got['BRG']['supplier']['name'], 'Kaveri')

    def test_reorder_level_is_kept(self):
        Item.objects.filter(pk=self.bar.pk).update(reorder_level=Decimal('90'))
        got = {s['item_code']: s for s in self.plan_rows()['suggestions']}
        self.assertEqual(Decimal(got['BAR']['quantity']), Decimal('7.5'))  # 100 - 17.5 = 82.5, back up to 90


class ActionTests(MrpTestCase):
    def test_suggestions_become_draft_orders(self):
        wo = self.ok(self.api('post', '/mrp/make', {'item_id': self.gear.pk, 'quantity': '7', 'due_date': (TODAY + timedelta(days=18)).isoformat()}))
        self.assertEqual(WorkOrder.objects.get(pk=wo['id']).status, 'draft')
        po = self.ok(self.api('post', '/mrp/buy', {'supplier_id': self.supplier.pk, 'lines': [{'item_id': self.bearing.pk, 'quantity': '20'}]}))
        order = PurchaseOrder.objects.get(pk=po['id'])
        self.assertEqual((order.status, order.lines.get().quantity), ('draft', Decimal('20')))

    def test_pro_only(self):
        self.company.erp_plan = erp.GROWTH
        self.company.save(update_fields=['erp_plan'])
        self.assertEqual(self.api('get', '/mrp').status_code, 403)
