"""Items and quotations (phase 6), the quotation side: cost workings on a
quotation line (processes, hours, rates, material and outside work), kept
from the customer and carried into revisions."""
from decimal import Decimal

from organizations.models import BusinessRelationship
from plans import erp
from production.models import Process

from .tests import QuotationTestCase


class CostWorkingsTests(QuotationTestCase):
    supplier_plan = erp.GROWTH

    def setUp(self):
        super().setUp()
        self.turning = Process.objects.create(company=self.supplier, name='CNC turning', rate_per_hour=Decimal('600'))
        # Vaigai also does plating for Kaveri: a supplier of Kaveri's.
        BusinessRelationship.objects.create(buyer=self.supplier, supplier=self.company, initiated_by=self.supplier, status='active')

    def workings(self):
        return [
            {'description': 'EN8 bar, 1.2 kg at ₹85', 'cost_per_unit': '102'},
            {'process_id': self.turning.pk, 'hours_per_unit': '0.25'},  # the process's rate
            {'description': 'Zinc plating', 'vendor_id': self.company.pk, 'cost_per_unit': '8.50'},
        ]

    def test_workings_add_up_and_stay_ours(self):
        body = self.quote_body()
        body['lines'][0]['operations'] = self.workings()
        q = self.ok(self.api('post', '/quotations', body))
        line = q['lines'][0]
        self.assertEqual([(o['sequence'], o['process'], Decimal(o['rate_per_hour']), Decimal(o['unit_cost'])) for o in line['operations']],
                         [(1, '', Decimal('0'), Decimal('102')), (2, 'CNC turning', Decimal('600'), Decimal('150')),
                          (3, '', Decimal('0'), Decimal('8.50'))])
        self.assertEqual(line['operations'][2]['vendor'], 'Vaigai')
        self.assertEqual(Decimal(line['unit_cost']), Decimal('260.50'))
        self.assertEqual((q['lines'][1]['operations'], q['lines'][1]['unit_cost']), ([], None))
        # The rate is still ours to set: workings don't change it.
        self.assertEqual(Decimal(line['rate']), Decimal('6.50'))
        # The customer never sees them.
        self.ok(self.api('post', f"/quotations/{q['id']}/send"))
        self.login(self.admin.user)
        seen = self.ok(self.api('get', f"/purchase/quotations-received/{q['id']}"))
        self.assertEqual((seen['lines'][0]['operations'], seen['lines'][0]['unit_cost']), ([], None))

    def test_saving_again_replaces_them_and_a_revision_keeps_them(self):
        body = self.quote_body()
        body['lines'][0]['operations'] = self.workings()
        q = self.ok(self.api('post', '/quotations', body))
        body['lines'][0]['operations'] = [{'process_id': self.turning.pk, 'hours_per_unit': '0.5', 'rate_per_hour': '500'}]
        q = self.ok(self.api('put', f"/quotations/{q['id']}", body))
        self.assertEqual(Decimal(q['lines'][0]['unit_cost']), Decimal('250.00'))
        self.ok(self.api('post', f"/quotations/{q['id']}/send"))
        r2 = self.ok(self.api('post', f"/quotations/{q['id']}/revise"))
        self.assertEqual([o['process'] for o in r2['lines'][0]['operations']], ['CNC turning'])
        old = self.ok(self.api('get', f"/quotations/{q['id']}"))
        self.assertEqual(len(old['lines'][0]['operations']), 1)  # the superseded one keeps its own

    def test_checks(self):
        def refused(step):
            body = self.quote_body()
            body['lines'][0]['operations'] = [step]
            return self.refused(self.api('post', '/quotations', body))
        self.assertIn("Line 1, step 1", refused({'description': 'Turning', 'hours_per_unit': '-1'}))
        self.assertIn("process or say what it is", refused({'cost_per_unit': '5'}))
        self.assertIn("one of your processes", refused({'process_id': 999999}))
        self.assertIn("one of your suppliers", refused({'description': 'Plating', 'vendor_id': self.supplier.pk}))
