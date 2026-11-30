"""Regression tests for the code reviews of 30 Nov 2026 (approvals on
accepted POs, the GST split, audit, job costing, the RFQ marketplace link)
and for per-part prices on marketplace quotes."""
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

from django.test import TestCase
from django.utils import timezone

from audit.models import AuditEvent
from gstreturns.services import _line_split
from inventory.models import Item
from jobs.models import Job
from jobs.tests import JobTestCase
from marketplace.models import Quote, QuotePartPrice
from organizations.models import BusinessRelationship
from organizations.tests import add_member, make_organization
from plans import erp
from quotations.models import Rfq
from quotations.test_marketplace import MarketplaceRfqTestCase, maker
from sales.tests import SalesTestCase

TODAY = timezone.localdate()


class RejectedAcceptedPoTests(SalesTestCase):
    supplier_plan = erp.PRO

    def test_rejecting_an_order_from_a_customer_po_declines_the_po(self):
        approver = add_member(self.supplier, 'sm@kaveri.example', 'sales_manager')
        po = self.issued()
        self.as_supplier()
        roles = {r.key: r.pk for r in self.supplier.roles.all()}
        self.ok(self.api('post', '/approval-rules', {'document_type': 'so', 'name': 'All', 'min_amount': '0',
                                                     'levels': [{'role_id': roles['sales_manager']}]}))
        order_id = self.ok(self.accept(po))['sales_order_id']
        self.login(approver.user)
        order = self.ok(self.api('post', f"/sales-orders/{order_id}/reject", {'reason': 'Price too low'}))
        self.assertEqual(order['status'], 'cancelled')
        self.login(self.admin.user)
        mine = self.ok(self.api('get', f"/purchase-orders/{po['id']}"))
        self.assertEqual(mine['supplier_response'], 'declined')
        self.assertIn("Price too low", mine['decline_reason'])


class GstSplitTests(TestCase):
    def test_the_remainder_never_lands_on_a_nil_rated_line(self):
        lines = [SimpleNamespace(pk=n, tax_amount=Decimal(t), invoice_id=9) for n, t in ((1, '0.05'), (2, '0.05'), (3, '0'))]
        doc = SimpleNamespace(is_interstate=False, cgst=Decimal('0.05'), sgst=Decimal('0.05'), lines=SimpleNamespace(all=lambda: lines))
        for line in lines:
            line.invoice = doc
        splits = {l.pk: _line_split(l, False) for l in lines}
        self.assertEqual(splits[3], (Decimal('0'), Decimal('0'), Decimal('0')))
        self.assertTrue(all(s[1] >= 0 and s[2] >= 0 for s in splits.values()))
        self.assertEqual(sum(s[1] for s in splits.values()), Decimal('0.05'))


class AuditOutsideRequestsTests(JobTestCase):
    def test_a_partnership_made_by_an_import_is_logged_to_the_company_that_made_it(self):
        from organizations import partners
        before = AuditEvent.objects.filter(object_type='organizations.businessrelationship').count()
        other, _ = make_organization("Narmada", "24NNNNN0000N1Z5", "admin@narmada.example")
        relationship, _sent = partners.connect(self.company, self.admin.user, partners.SUPPLIER, gstin=other.gstin)
        events = AuditEvent.objects.filter(object_type='organizations.businessrelationship', object_id=str(relationship.pk))
        self.assertGreater(AuditEvent.objects.filter(object_type='organizations.businessrelationship').count(), before)
        self.assertEqual({e.company_id for e in events}, {self.company.pk})


class JobFixTests(JobTestCase):
    def test_editing_a_job_keeps_its_lines_and_the_costs_on_them(self):
        line = self.job['lines'][0]
        cost = self.ok(self.cost(line_id=line['id']))['costs'][0]
        self.assertEqual(cost['line_id'], line['id'])
        job = self.ok(self.api('put', f"/jobs/{self.job['id']}", {
            'title': 'Gear shafts, revised', 'customer_id': self.customer.pk,
            'lines': [{**{k: line[k] for k in ('id', 'item_id', 'description', 'quantity', 'unit_price')}, 'quantity': '120'},
                      {'description': 'Spacer', 'quantity': '10', 'unit_price': '40'}]}))
        self.assertEqual(job['lines'][0]['id'], line['id'])
        self.assertEqual(job['costs'][0]['line_id'], line['id'])
        self.assertEqual(Decimal(job['value']), Decimal('102400'))
        self.assertIn("isn't on this job", self.refused(self.api('put', f"/jobs/{self.job['id']}", {
            'title': 'x', 'lines': [{'id': 999999, 'description': 'y'}]})))

    def test_a_cancelled_job_is_fixed(self):
        cost = self.ok(self.cost())['costs'][0]
        self.ok(self.api('post', f"/jobs/{self.job['id']}/cancel", {'reason': 'Withdrawn'}))
        self.assertIn("cancelled", self.refused(self.api('delete', f"/jobs/{self.job['id']}/costs/{cost['id']}")))
        self.assertIn("cancelled", self.refused(self.api('post', f"/jobs/{self.job['id']}/cancel", {'reason': 'Again'})))

    def test_only_active_partners(self):
        BusinessRelationship.objects.filter(buyer=self.customer, supplier=self.company).update(status='blocked')
        self.assertIn("one of your customers", self.refused(self.api('post', '/jobs', {'title': 'x', 'customer_id': self.customer.pk})))

    def test_list_and_report_figures_match_the_sheet(self):
        self.ok(self.cost(amount='12000'))
        [row] = self.ok(self.api('get', '/jobs'))
        self.assertEqual((Decimal(row['cost']), row['sales_order_id']), (Decimal('12000'), None))
        report = self.ok(self.api('get', '/jobs/report'))
        self.assertEqual((report['truncated'], Decimal(report['total']['cost'])), (False, Decimal('12000')))


class WorkOrderJobTests(JobTestCase):
    def setUp(self):
        super().setUp()
        self.shaft = Item.objects.create(company=self.company, code="GS-120", name="Gear shaft", kind="finished_good", unit="NOS",
                                         hsn_code="8483")
        self.ok(self.api('post', '/boms', {'item_id': self.shaft.pk, 'name': 'Standard', 'output_quantity': '1',
                                           'components': [{'item_id': self.bar.pk, 'quantity': '2.4'}]}))
        order = self.issued(job_id=self.job['id'], lines=[{'item_id': self.bar.pk, 'quantity': '240', 'rate': '80'}])
        self.ok(self.receive(order, ['240']))
        bill = self.ok(self.api('post', '/purchase-bills', self.bill_body(order, ['240'])))
        self.ok(self.api('post', f"/purchase-bills/{bill['id']}/submit"))

    def body(self, **extra):
        return {'item_id': self.shaft.pk, 'quantity': '100', 'source_warehouse_id': self.store.pk, **extra}

    def test_the_bill_gives_way_only_to_what_production_used(self):
        wo = self.ok(self.api('post', '/work-orders', self.body(job_id=self.job['id'])))
        self.ok(self.api('post', f"/work-orders/{wo['id']}/release", {'make_subassemblies': False}))
        self.ok(self.api('post', '/production/entries', {'work_order_id': wo['id'], 'quantity_produced': '50', 'quantity_rejected': '0'}))
        job = self.ok(self.api('get', f"/jobs/{self.job['id']}"))
        [bill] = job['bills']
        # 120 kg used (₹9,600 in production); the other 120 kg still counts from the bill.
        self.assertEqual((Decimal(bill['into_stock']), Decimal(bill['amount'])), (Decimal('9600'), Decimal('9600')))
        self.assertEqual(Decimal(job['cost']), Decimal('19200'))

    def test_updating_without_job_id_keeps_the_job_and_rules(self):
        wo = self.ok(self.api('post', '/work-orders', self.body(job_id=self.job['id'])))
        wo = self.ok(self.api('put', f"/work-orders/{wo['id']}", self.body(quantity='90')))
        self.assertEqual(wo['job_id'], self.job['id'])
        Job.objects.filter(pk=self.job['id']).update(status='completed')
        other = self.ok(self.api('post', '/jobs', {'title': 'Other'}))
        Job.objects.filter(pk=other['id']).update(status='completed')
        self.assertIn("open jobs", self.refused(self.api('post', '/work-orders', self.body(job_id=other['id']))))

    def test_charging_a_work_order_to_a_job_needs_job_costing_rights(self):
        operator = add_member(self.company, 'wo@vaigai.example', 'production_planner')
        operator.role.permissions.remove(operator.role.permissions.get(code='job.manage'))
        self.login(operator.user)
        self.assertIn("doesn't allow", self.refused(self.api('post', '/work-orders', self.body(job_id=self.job['id']))))


class MarketplaceFixTests(MarketplaceRfqTestCase):
    def test_a_partners_direct_quote_isnt_replaced_by_their_marketplace_one(self):
        requirement = self.publish()
        bolt, bar = self.lines()
        self.ok(self.api('post', f"/rfqs/{self.rfq['id']}/suppliers/{self.invite(self.tapti)}/quote", {
            'lines': [{'rfq_line_id': bolt, 'rate': '5.80'}, {'rfq_line_id': bar, 'rate': '74'}]}))
        self.market_quote(requirement, profile=maker(self.tapti_admin.user, self.tapti, 'admin@tapti.example'), price='99')
        rfq = self.opened()
        tapti = next(s for s in rfq['suppliers'] if s['supplier']['id'] == self.tapti.pk)
        self.assertEqual((tapti['via_marketplace'], Decimal(tapti['taxable_value'])), (False, Decimal('24300')))

    def test_a_withdrawn_quote_is_declined_and_cant_be_awarded(self):
        requirement = self.publish()
        quote = self.market_quote(requirement)
        invite = next(s['id'] for s in self.opened()['suppliers'] if s['supplier']['id'] == self.mahanadi.pk)
        Quote.objects.filter(pk=quote.pk).update(is_deleted=True)
        mine = next(s for s in self.opened()['suppliers'] if s['id'] == invite)
        self.assertEqual((mine['status'], mine['lines_quoted']), ('declined', 0))

    def test_a_marketplace_winner_can_win_some_of_the_lines(self):
        requirement = self.publish()
        self.market_quote(requirement)
        bolt, bar = self.lines()
        rfq = self.opened()
        self.ok(self.api('post', f"/rfqs/{rfq['id']}/suppliers/{self.invite(self.tapti)}/quote", {
            'lines': [{'rfq_line_id': bolt, 'rate': '5.80'}, {'rfq_line_id': bar, 'rate': '74'}]}))
        mahanadi = next(s['id'] for s in rfq['suppliers'] if s['supplier']['id'] == self.mahanadi.pk)
        result = self.ok(self.api('post', f"/rfqs/{rfq['id']}/award", {'awards': [
            {'rfq_line_id': bolt, 'invite_id': mahanadi}, {'rfq_line_id': bar, 'invite_id': self.invite(self.tapti)}]}))
        self.assertEqual(len(result['purchase_order_ids']), 2)
        # The marketplace order is for the bolts only: 1000 at 5.50.
        from marketplace.models import Order
        order = Order.objects.get(requirement=requirement)
        self.assertEqual([p.part_name for p in order.awarded_parts()], ['Hex bolt'])
        self.assertEqual((order.get_breakdown()['quantity'], order.get_breakdown()['subtotal']), (1000, Decimal('5500')))
        from marketplace.documents import _lines
        self.assertEqual([(l['quantity'], l['amount']) for l in _lines(order)], [(1000, '5500.00')])

    def test_a_past_respond_by_date_doesnt_close_it_at_once(self):
        Rfq.objects.filter(pk=self.rfq['id']).update(respond_by=TODAY - timedelta(days=3))
        requirement = self.publish()
        self.assertGreater(requirement.end_date, timezone.now())

    def test_per_part_prices_come_through_line_by_line(self):
        requirement = self.publish()
        quote = self.market_quote(requirement, price='6')
        parts = {l.item.code: l.marketplace_part for l in Rfq.objects.get(pk=self.rfq['id']).lines.select_related('item')}
        QuotePartPrice.objects.create(quote=quote, part=parts['BAR'], unit_price=Decimal('72'))
        rfq = self.opened()
        mine = next(s for s in rfq['suppliers'] if s['supplier']['id'] == self.mahanadi.pk)
        self.assertEqual(Decimal(mine['taxable_value']), Decimal('6000') + Decimal('18000'))  # 1000 bolts at 6, 250 kg bar at 72
        # The marketplace's own totals use them too.
        quote.refresh_from_db()
        self.assertEqual(quote.get_breakdown()['subtotal'], Decimal('24000'))


class QuoteFormPartPriceTests(MarketplaceRfqTestCase):
    def test_the_form_saves_a_price_per_part(self):
        from marketplace.forms import QuoteForm
        requirement = self.publish()
        parts = list(requirement.requirement_parts.order_by('pk'))
        form = QuoteForm(data={'quote_price': '6', 'tooling_cost': '0', 'lead_time_unit': 'days', 'payment_terms': '',
                               f'part_price_{parts[1].pk}': '72', f'part_price_{parts[0].pk}': ''}, parts=parts)
        self.assertTrue(form.is_valid(), form.errors)
        quote = form.save(commit=False)
        quote.requirement, quote.supplier = requirement, self.maker
        quote.save()
        form.save_part_prices(quote)
        self.assertEqual(quote.part_price_map(), {parts[1].pk: Decimal('72')})
        self.assertEqual(QuoteForm(parts=parts[:1]).part_rows(), [])  # one part: no per-part prices


class QuoteRevisionPartPriceTests(MarketplaceRfqTestCase):
    """Per-part prices in the revision history and in (pending, older-role) quote approvals."""

    def setUp(self):
        super().setUp()
        self.requirement = self.publish()
        self.parts = list(self.requirement.requirement_parts.order_by('pk'))
        self.quote = self.market_quote(self.requirement, price='6')
        QuotePartPrice.objects.create(quote=self.quote, part=self.parts[1], unit_price=Decimal('72'))

    def test_the_history_keeps_the_per_part_prices(self):
        from marketplace.models import QuoteRevision
        revision = QuoteRevision.snapshot(self.quote, self.mahanadi_admin.user)
        self.assertEqual(revision.part_prices, {str(self.parts[1].pk): '72.00'})
        self.assertEqual(revision.part_price_rows(), [(self.parts[1].part_name, '72.00')])

    def test_an_approved_revision_applies_its_per_part_prices(self):
        from marketplace import approvals
        from marketplace.forms import QuoteForm
        from marketplace.models import ApprovalRequest
        form = QuoteForm(data={'quote_price': '6.50', 'tooling_cost': '0', 'lead_time_unit': 'days', 'payment_terms': '',
                               f'part_price_{self.parts[0].pk}': '5.90', f'part_price_{self.parts[1].pk}': ''},
                         instance=self.quote, parts=self.parts)
        self.assertTrue(form.is_valid(), form.errors)
        payload = approvals.revision_payload(form, self.quote)
        request = ApprovalRequest.objects.create(kind=ApprovalRequest.QUOTE, quote=self.quote, payload=payload,
                                                 requested_by=self.mahanadi_admin.user)
        approvals._approve_quote(request, self.mahanadi_admin.user)
        self.quote.refresh_from_db()
        self.assertEqual((self.quote.quote_price, self.quote.part_price_map()), (Decimal('6.50'), {self.parts[0].pk: Decimal('5.90')}))
