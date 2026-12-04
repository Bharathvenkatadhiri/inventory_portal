"""Phase 5: the marketplace reports (Growth and Pro)."""
from decimal import Decimal

from plans import erp

from .tests import RfqTestCase


class ReportTests(RfqTestCase):
    """Kaveri quotes bolts at 6 and bar at 75 on MakeSetu; Tapti's emailed bolts at 5.80 are entered;
    Vaigai awards the bolts to Tapti and the bar to Kaveri."""

    def setUp(self):
        super().setUp()
        for company in (self.company, self.supplier):
            company.erp_plan = erp.GROWTH
            company.save(update_fields=['erp_plan'])
        self.rfq = self.ok(self.api('post', f"/rfqs/{self.rfq['id']}/send"))
        bolt, bar = self.lines()
        self.as_supplier()
        kaveri = self.invite(self.supplier)
        self.ok(self.api('post', f"/sales/rfqs-received/{kaveri}/quote", {
            'lines': [{'rfq_line_id': bolt, 'rate': '6'}, {'rfq_line_id': bar, 'rate': '75'}]}))
        self.login(self.admin.user)
        tapti = self.invite(self.tapti)
        self.ok(self.api('post', f"/rfqs/{self.rfq['id']}/suppliers/{tapti}/quote", {'lines': [{'rfq_line_id': bolt, 'rate': '5.80'}]}))
        self.ok(self.api('post', f"/rfqs/{self.rfq['id']}/award", {'awards': [
            {'rfq_line_id': bolt, 'invite_id': tapti}, {'rfq_line_id': bar, 'invite_id': kaveri}]}))

    def test_the_buyers_rfq_report(self):
        page = self.ok(self.api('get', '/purchase/rfq-report'))
        report = page['report']
        self.assertEqual((page['allowed'], report['rfqs_sent'], report['rfqs_awarded'], report['quotes_received']), (True, 1, 1, 2))
        self.assertEqual(Decimal(report['awarded_value']), Decimal('1000') * Decimal('5.80') + Decimal('250') * 75)
        self.assertEqual(Decimal(report['savings_vs_average']), Decimal('100.00'))  # bolts: average 5.90, won at 5.80
        self.assertEqual([(s['supplier'], s['lines_won']) for s in report['suppliers']], [('Kaveri', 1), ('Tapti', 1)])

    def test_the_suppliers_quote_report(self):
        self.as_supplier()
        report = self.ok(self.api('get', '/sales/quote-report'))['report']
        self.assertEqual((report['quotes_sent'], report['won'], report['lost'], report['win_rate']), (1, 1, 0, 100))
        self.assertEqual(Decimal(report['value_won']), Decimal('18750.00'))
        # Lost the bolts at 6 against 5.80: 3.4% above.
        self.assertEqual((report['lines_lost_on_price'], report['average_price_gap_percent']), (1, 3.4))

    def test_reports_need_growth(self):
        self.company.erp_plan = erp.STARTER
        self.company.save(update_fields=['erp_plan'])
        page = self.ok(self.api('get', '/purchase/rfq-report'))
        self.assertEqual((page['allowed'], page['needs_plan'], page['report']), (False, 'Growth', None))
        self.assertIn("start can't be after", self.refused(self.api('get', '/purchase/rfq-report?start=2026-12-31&end=2026-01-01')))
