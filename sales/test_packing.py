"""Dispatch packing (phase 5): box / pallet details and freight on a
dispatch, the packing list on the delivery challan, and freight as an
expense on the order's job."""
from decimal import Decimal

from plans import erp
from printouts.tests import STORAGE, text_of

from .tests import SalesTestCase


class PackingTestCase(SalesTestCase):
    supplier_plan = erp.GROWTH  # the accepted order gets a job

    def setUp(self):
        super().setUp()
        _po, self.order = self.accepted()  # bolts (line 0) and bar (line 1); signed in as Kaveri
        self.bolts, self.bar = (l['id'] for l in self.order['lines'])


class PackingTests(PackingTestCase):
    def test_dispatch_with_boxes_a_pallet_and_freight(self):
        packages = [
            {'number': 1, 'kind': 'box', 'order_line_id': self.bolts, 'quantity': '50', 'net_kg': '10', 'gross_kg': '11'},
            {'number': 2, 'kind': 'box', 'order_line_id': self.bolts, 'quantity': '50', 'net_kg': '10', 'gross_kg': '11'},
            {'number': 3, 'kind': 'pallet', 'order_line_id': self.bar, 'quantity': '10', 'net_kg': '10', 'gross_kg': '30'},
        ]
        dispatch = self.ok(self.send(self.order, ['100', '10'], freight_amount='1500', packages=packages))
        self.assertEqual((dispatch['package_count'], Decimal(dispatch['net_kg']), Decimal(dispatch['gross_kg'])),
                         (3, Decimal('30'), Decimal('52')))
        self.assertEqual(Decimal(dispatch['freight_amount']), Decimal('1500'))
        self.assertEqual([(p['number'], p['kind_label'], p['item_name']) for p in dispatch['packages']],
                         [(1, 'Box', 'Bolt (ours)'), (2, 'Box', 'Bolt (ours)'), (3, 'Pallet', 'Bar (ours)')])
        order = self.ok(self.api('get', f"/sales-orders/{self.order['id']}"))
        self.assertIn('3 packages', order['dispatches'][0]['detail'])
        # Freight is an other expense on the order's job.
        self.assertEqual(Decimal(order['job']['costs_by_kind']['other']), Decimal('1500'))
        self.assertEqual(Decimal(order['job']['cost']), Decimal('1500'))

    def test_checks(self):
        too_many = [{'order_line_id': self.bolts, 'quantity': '60'}, {'order_line_id': self.bolts, 'quantity': '60'}]
        self.assertIn("more packed than", self.refused(self.send(self.order, ['100', '0'], packages=too_many)))
        self.assertIn("gross weight", self.refused(self.send(self.order, ['100', '0'], packages=[{'net_kg': '5', 'gross_kg': '4'}])))
        self.assertIn("isn't on this dispatch", self.refused(self.send(self.order, ['100', '0'], packages=[{'order_line_id': self.bar}])))
        self.assertIn("which item", self.refused(self.send(self.order, ['100', '0'], packages=[{'quantity': '5'}])))
        self.assertIn("negative", self.refused(self.send(self.order, ['100', '0'], freight_amount='-1')))

    def test_packing_added_after_the_goods_went(self):
        dispatch = self.ok(self.send(self.order, ['100', '0']))
        self.assertEqual(dispatch['packages'], [])
        out = self.ok(self.api('put', f"/dispatches/{dispatch['id']}/packing", {
            'freight_amount': '800', 'packages': [{'kind': 'crate', 'order_line_id': self.bolts, 'quantity': '100', 'gross_kg': '25'}]}))
        self.assertEqual((out['package_count'], out['packages'][0]['number'], Decimal(out['freight_amount'])), (1, 1, Decimal('800')))
        self.assertEqual(self.ok(self.api('get', f"/dispatches/{dispatch['id']}"))['packages'][0]['kind'], 'crate')

    @STORAGE
    def test_the_challan_lists_the_packages(self):
        dispatch = self.ok(self.send(self.order, ['100', '0'], packages=[
            {'kind': 'box', 'order_line_id': self.bolts, 'quantity': '100', 'net_kg': '20', 'gross_kg': '22.5'}]))
        text = text_of(self.client.get(f"/api/v1/dispatches/{dispatch['id']}/pdf").content)
        for words in ('Packing list', '1 package', '22.5 kg'):
            self.assertIn(words, text)
