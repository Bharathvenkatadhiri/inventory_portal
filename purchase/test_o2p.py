"""Order to payment (v2): optional free-text purchase orders, bills with or
without a PO and typed lines, goods receipts hidden, payments linked to
orders, and purchase allocation (bill line -> sales order part)."""
from decimal import Decimal

from django.test import override_settings
from django.utils import timezone

from inventory.models import Item, Warehouse
from organizations import hidden_options
from organizations.models import BusinessRelationship
from organizations.tests import make_organization

from .models import PurchaseAllocation
from .tests import PurchaseTestCase

FOCUSED = override_settings(HIDDEN_OPTIONS=list(hidden_options.DEFAULT_HIDDEN))
CUSTOMER_GSTIN = "33DDDDD0000D1Z5"


class O2pTestCase(PurchaseTestCase):
    def setUp(self):
        super().setUp()
        self.aluminium = Item.objects.create(company=self.company, code="RM-AL", name="Aluminium", kind="raw_material",
                                             unit="KGS", hsn_code="7601", gst_rate=18)
        self.steel = Item.objects.create(company=self.company, code="RM-SR", name="Steel rod", kind="raw_material",
                                         unit="KGS", hsn_code="7214", gst_rate=18)
        self.customer, _ = make_organization("Aruvi Pumps", CUSTOMER_GSTIN, "admin@aruvi.example")
        BusinessRelationship.objects.create(buyer=self.customer, supplier=self.company, initiated_by=self.company,
                                            status='active', payment_terms_days=45)
        self.parts = [Item.objects.create(company=self.company, code=f"PART-{x}", name=f"Part {x}", kind="finished_good",
                                          unit="NOS", hsn_code="8413", gst_rate=18, sale_price=500) for x in "ABC"]

    def sales_order(self, parts, quantity='100'):
        body = {'customer_id': self.customer.pk, 'lines': [{'item_id': p.pk, 'quantity': quantity} for p in parts]}
        order = self.ok(self.api('post', '/sales-orders', body))
        return self.ok(self.api('post', f"/sales-orders/{order['id']}/submit"))

    def bill_without_po(self, lines, invoice='KM/1442'):
        body = {'supplier_id': self.supplier.pk, 'supplier_invoice_number': invoice,
                'invoice_date': timezone.localdate().isoformat(), 'lines': lines}
        return self.api('post', '/purchase-bills', body)

    def posted_material_bill(self):
        """The example: Aluminium 200 kg @ 300 and Steel rod 50 kg @ 1,200, and freight (overhead)."""
        bill = self.ok(self.bill_without_po([
            {'line_type': 'direct', 'item_id': self.aluminium.pk, 'quantity': '200', 'rate': '300', 'gst_rate': '18'},
            {'line_type': 'direct', 'item_id': self.steel.pk, 'quantity': '50', 'rate': '1200', 'gst_rate': '18'},
            {'line_type': 'overhead', 'description': 'Freight', 'unit': 'OTH', 'quantity': '1', 'rate': '2500', 'gst_rate': '18'},
        ]))
        return self.ok(self.api('post', f"/purchase-bills/{bill['id']}/submit"))

    def allocate(self, line, order, part_index, quantity, **extra):
        body = {'bill_line_id': line['id'], 'sales_order_id': order['id'],
                'sales_order_line_id': order['lines'][part_index]['id'], 'quantity': quantity, **extra}
        return self.api('post', '/purchase-allocations', body)


class FreeTextOrderTests(O2pTestCase):
    def test_a_line_can_be_free_text_and_the_warehouse_is_optional(self):
        body = {'supplier_id': self.supplier.pk, 'lines': [
            {'description': 'Aluminium 6061 sheet, 3 mm', 'unit': 'KGS', 'quantity': '120', 'rate': '310', 'gst_rate': '18',
             'remarks': 'Mill test certificate needed'},
            {'item_id': self.bolt.pk, 'quantity': '100'},
        ]}
        order = self.ok(self.api('post', '/purchase-orders', body))
        free, bolt = order['lines']
        self.assertIsNone(free['item_id'])
        self.assertEqual((free['item_name'], free['unit'], free['remarks']),
                         ('Aluminium 6061 sheet, 3 mm', 'KGS', 'Mill test certificate needed'))
        self.assertEqual(bolt['item_code'], 'BOLT')
        self.assertEqual(order['ship_to'], 'Main store')  # the existing default store

    def test_a_free_text_line_needs_a_description_rate_and_gst(self):
        body = {'supplier_id': self.supplier.pk, 'lines': [{'unit': 'KGS', 'quantity': '1', 'rate': '1', 'gst_rate': '18'}]}
        self.assertIn("describe", self.refused(self.api('post', '/purchase-orders', body)))
        body['lines'][0].update(description='Shim', gst_rate=None)
        self.assertIn("GST rate", self.refused(self.api('post', '/purchase-orders', body)))

    def test_a_main_store_is_made_when_there_is_none(self):
        Warehouse.objects.filter(company=self.company).delete()
        order = self.ok(self.api('post', '/purchase-orders', {'supplier_id': self.supplier.pk, 'lines': [
            {'description': 'Coolant', 'unit': 'LTR', 'quantity': '20', 'rate': '150', 'gst_rate': '18'}]}))
        self.assertEqual(order['ship_to'], 'Main store')

    def test_the_pdf_prints_free_text_lines(self):
        order = self.ok(self.api('post', '/purchase-orders', {'supplier_id': self.supplier.pk, 'lines': [
            {'description': 'Coolant', 'unit': 'LTR', 'quantity': '20', 'rate': '150', 'gst_rate': '18'}]}))
        self.assertEqual(self.api('get', f"/purchase-orders/{order['id']}/pdf").status_code, 200)


@FOCUSED
class BillAgainstOrderTests(O2pTestCase):
    """With goods receipts hidden, bills follow what's ordered and move the PO's status."""

    def test_bill_without_a_receipt_up_to_what_was_ordered(self):
        order = self.issued()
        self.assertFalse(order['actions']['receive'])
        self.assertTrue(order['actions']['bill'])
        self.assertEqual(Decimal(order['lines'][0]['billable_quantity']), Decimal('1000'))
        self.assertIn("ordered and not billed",
                      self.refused(self.api('post', '/purchase-bills', self.bill_body(order, ['1001', '0']))))
        bill = self.ok(self.api('post', '/purchase-bills', self.bill_body(order, ['400', '0'])))
        self.assertEqual(bill['lines'][0]['line_type'], 'direct')
        self.assertEqual(bill['lines'][0]['item_code'], 'BOLT')  # from the order line
        self.ok(self.api('post', f"/purchase-bills/{bill['id']}/submit"))
        order = self.ok(self.api('get', f"/purchase-orders/{order['id']}"))
        self.assertEqual(order['status'], 'partially_billed')
        self.assertTrue(order['actions']['close'])
        rest = self.ok(self.api('post', '/purchase-bills', self.bill_body(order, ['600', '250'], invoice='INV-102')))
        posted = self.ok(self.api('post', f"/purchase-bills/{rest['id']}/submit"))
        self.assertEqual(self.ok(self.api('get', f"/purchase-orders/{order['id']}"))['status'], 'billed')
        self.ok(self.api('post', f"/purchase-bills/{posted['id']}/cancel"))
        self.assertEqual(self.ok(self.api('get', f"/purchase-orders/{order['id']}"))['status'], 'partially_billed')

    def test_goods_receipts_answer_not_available(self):
        order = self.issued()
        self.refused(self.receive(order, ['1', '1']), 404)
        self.refused(self.api('get', '/goods-receipts'), 404)

    def test_bills_filter_by_purchase_order(self):
        order = self.issued()
        self.ok(self.api('post', '/purchase-bills', self.bill_body(order, ['10', '0'])))
        self.ok(self.bill_without_po([{'line_type': 'direct', 'item_id': self.bolt.pk, 'quantity': '5', 'rate': '6',
                                       'gst_rate': '18'}]))
        self.assertEqual(len(self.ok(self.api('get', f"/purchase-bills?order_id={order['id']}"))), 1)
        without = self.ok(self.api('get', '/purchase-bills?no_order=true'))
        self.assertEqual([(b['order_id'], b['order_number']) for b in without], [(None, '')])


class BillWithoutOrderTests(O2pTestCase):
    def test_line_types_and_part_master_on_direct_lines(self):
        bill = self.posted_material_bill()
        self.assertIsNone(bill['order_id'])
        self.assertEqual(bill['supplier']['name'], 'Kaveri')
        self.assertEqual([l['line_type'] for l in bill['lines']], ['direct', 'direct', 'overhead'])
        freight = bill['lines'][2]
        self.assertEqual((freight['item_id'], freight['item_name'], freight['unit']), (None, 'Freight', 'OTH'))
        self.assertEqual(Decimal(bill['taxable_value']), Decimal('122500'))
        self.assertEqual(bill['due_date'], str(timezone.localdate() + timezone.timedelta(days=30)))  # the supplier's terms
        self.assertEqual(bill['payment_status'], 'unpaid')

    def test_a_direct_line_needs_a_part_master_item(self):
        refused = self.refused(self.bill_without_po([{'line_type': 'direct', 'description': 'Aluminium', 'unit': 'KGS',
                                                      'quantity': '10', 'rate': '300', 'gst_rate': '18'}]))
        self.assertIn("Direct line needs a Part master item", refused)

    def test_the_line_type_is_required_and_known(self):
        line = {'item_id': self.aluminium.pk, 'quantity': '1', 'rate': '1', 'gst_rate': '18', 'line_type': 'capex'}
        self.assertIn("line type", self.refused(self.bill_without_po([line])))

    def test_asset_lines_store_their_type(self):
        bill = self.ok(self.bill_without_po([{'line_type': 'asset', 'description': 'Bench grinder', 'unit': 'NOS',
                                              'quantity': '1', 'rate': '18000', 'gst_rate': '18'}]))
        self.assertEqual(bill['lines'][0]['line_type_label'], 'Asset')
        self.assertEqual(Decimal(bill['lines'][0]['unallocated_quantity']), 0)  # only Direct lines are allocated

    def test_the_supplier_is_required_and_must_be_one_of_ours(self):
        body = {'supplier_invoice_number': 'X1', 'invoice_date': timezone.localdate().isoformat(),
                'lines': [{'line_type': 'overhead', 'description': 'Power', 'unit': 'UNT', 'quantity': '1', 'rate': '1',
                           'gst_rate': '18'}]}
        self.assertIn("supplier", self.refused(self.api('post', '/purchase-bills', body)))
        stranger, _ = make_organization("Vega", "29CCCCC0000C1Z5", "admin@vega.example")
        body['supplier_id'] = stranger.pk
        self.assertIn("isn't one of your suppliers", self.refused(self.api('post', '/purchase-bills', body)))

    def test_the_same_supplier_invoice_is_entered_once(self):
        self.posted_material_bill()
        line = {'line_type': 'overhead', 'description': 'Freight', 'unit': 'OTH', 'quantity': '1', 'rate': '1', 'gst_rate': '18'}
        self.assertIn("already entered", self.refused(self.bill_without_po([line])))


class AllocationTests(O2pTestCase):
    """Aluminium 200 kg split across SO-1 Part A / Part B and SO-2 Part C; Steel rod left unallocated."""

    def setUp(self):
        super().setUp()
        self.bill = self.posted_material_bill()
        self.aluminium_line, self.steel_line, self.freight_line = self.bill['lines']
        self.so1 = self.sales_order(self.parts[:2])
        self.so2 = self.sales_order(self.parts[2:])

    def test_the_example_split(self):
        a = self.ok(self.allocate(self.aluminium_line, self.so1, 0, '60'))
        self.assertEqual((Decimal(a['value']), a['part_code'], a['item_code']), (Decimal('18000'), 'PART-A', 'RM-AL'))
        self.ok(self.allocate(self.aluminium_line, self.so1, 1, '40'))
        self.ok(self.allocate(self.aluminium_line, self.so2, 0, '100'))
        bill = self.ok(self.api('get', f"/purchase-bills/{self.bill['id']}"))
        aluminium, steel, _ = bill['lines']
        self.assertEqual((Decimal(aluminium['allocated_quantity']), Decimal(aluminium['unallocated_quantity'])),
                         (Decimal('200'), Decimal('0')))
        self.assertEqual(Decimal(steel['unallocated_quantity']), Decimal('50'))
        # Only lines with something left are offered.
        self.assertEqual([l['item_code'] for l in self.ok(self.api('get', '/purchase-allocations/lines'))], ['RM-SR'])
        so1 = self.ok(self.api('get', f"/sales-orders/{self.so1['id']}"))
        self.assertEqual([(m['part_code'], Decimal(m['quantity'])) for m in so1['allocated_materials']],
                         [('PART-A', Decimal('60')), ('PART-B', Decimal('40'))])
        self.assertEqual(Decimal(so1['material_cost']), Decimal('30000'))

    def test_over_allocation_is_blocked_with_what_is_left(self):
        self.ok(self.allocate(self.aluminium_line, self.so1, 0, '150'))
        refused = self.refused(self.allocate(self.aluminium_line, self.so2, 0, '60'))
        self.assertIn("Only 50 KGS of Aluminium", refused)
        self.assertIn("quantity must be more than 0", self.refused(self.allocate(self.aluminium_line, self.so2, 0, '0')))

    def test_editing_and_deleting_recalculate_what_is_left(self):
        a = self.ok(self.allocate(self.aluminium_line, self.so1, 0, '150'))
        body = {'bill_line_id': self.aluminium_line['id'], 'sales_order_id': self.so1['id'],
                'sales_order_line_id': self.so1['lines'][0]['id'], 'quantity': '200'}
        changed = self.ok(self.api('put', f"/purchase-allocations/{a['id']}", body))  # its own 150 doesn't count
        self.assertEqual(Decimal(changed['value']), Decimal('60000'))
        self.assertIn("Only 0 KGS", self.refused(self.allocate(self.aluminium_line, self.so2, 0, '1')))
        self.ok(self.api('delete', f"/purchase-allocations/{a['id']}"), 204)
        self.ok(self.allocate(self.aluminium_line, self.so2, 0, '200'))

    def test_only_direct_lines_on_posted_bills(self):
        self.assertIn("Only Direct lines", self.refused(self.allocate(self.freight_line, self.so1, 0, '1')))
        draft = self.ok(self.bill_without_po([{'line_type': 'direct', 'item_id': self.steel.pk, 'quantity': '5',
                                               'rate': '1000', 'gst_rate': '18'}], invoice='KM/1500'))
        self.assertIn("isn't posted", self.refused(self.allocate(draft['lines'][0], self.so1, 0, '1')))

    def test_the_part_must_be_on_the_chosen_order(self):
        body = {'bill_line_id': self.aluminium_line['id'], 'sales_order_id': self.so1['id'],
                'sales_order_line_id': self.so2['lines'][0]['id'], 'quantity': '1'}
        self.assertIn("Choose a part on", self.refused(self.api('post', '/purchase-allocations', body)))

    def test_filters(self):
        self.ok(self.allocate(self.aluminium_line, self.so1, 0, '60'))
        self.ok(self.allocate(self.aluminium_line, self.so2, 0, '100'))
        self.ok(self.allocate(self.steel_line, self.so2, 0, '10'))
        rows = lambda q: [(r['sales_order_number'], r['item_code']) for r in self.ok(self.api('get', f"/purchase-allocations?{q}"))]  # noqa: E731
        self.assertEqual(len(rows('')), 3)
        self.assertEqual(rows(f"sales_order_id={self.so1['id']}"), [(self.so1['number'], 'RM-AL')])
        self.assertEqual(len(rows(f"sales_order_line_id={self.so2['lines'][0]['id']}")), 2)
        self.assertEqual(len(rows(f"supplier_id={self.supplier.pk}&bill_id={self.bill['id']}")), 3)
        today = timezone.localdate().isoformat()
        self.assertEqual(len(rows(f"date_from={today}&date_to={today}")), 3)

    def test_an_allocated_bill_cant_be_cancelled(self):
        self.ok(self.allocate(self.aluminium_line, self.so1, 0, '10'))
        self.assertIn("allocated", self.refused(self.api('post', f"/purchase-bills/{self.bill['id']}/cancel")))
        self.assertEqual(PurchaseAllocation.objects.count(), 1)


class PaymentLinkTests(O2pTestCase):
    def test_paying_a_bill_in_parts_against_its_purchase_order(self):
        with FOCUSED:
            order = self.issued()
            bill = self.ok(self.api('post', '/purchase-bills', self.bill_body(order, ['1000', '0'])))
            bill = self.ok(self.api('post', f"/purchase-bills/{bill['id']}/submit"))
        body = {'direction': 'made', 'party_id': self.supplier.pk, 'amount': '3000', 'purchase_order_id': order['id'],
                'allocations': [{'document_id': bill['id'], 'amount': '3000'}]}
        payment = self.ok(self.api('post', '/payments', body))
        self.assertEqual(payment['purchase_order_number'], order['number'])
        self.assertEqual(self.ok(self.api('get', f"/purchase-bills/{bill['id']}"))['payment_status'], 'partly_paid')
        payables = self.ok(self.api('get', f"/accounts/outstanding?direction=made&order_id={order['id']}"))
        self.assertEqual([d['order_number'] for d in payables['documents']], [order['number']])
        self.assertEqual(len(self.ok(self.api('get', f"/payments?purchase_order_id={order['id']}"))), 1)
        body.update(amount=str(Decimal(bill['net_payable']) - 3000),
                    allocations=[{'document_id': bill['id'], 'amount': str(Decimal(bill['net_payable']) - 3000)}])
        self.ok(self.api('post', '/payments', body))
        self.assertEqual(self.ok(self.api('get', f"/purchase-bills/{bill['id']}"))['payment_status'], 'paid')

    def test_a_bill_without_a_po_is_paid_without_one(self):
        bill = self.posted_material_bill()
        payables = self.ok(self.api('get', '/accounts/outstanding?direction=made&no_order=true'))
        self.assertEqual([(d['id'], d['order_id'], d['order_number']) for d in payables['documents']], [(bill['id'], None, '')])
        body = {'direction': 'made', 'party_id': self.supplier.pk, 'amount': '1000',
                'allocations': [{'document_id': bill['id'], 'amount': '1000'}]}
        self.assertEqual(self.ok(self.api('post', '/payments', body))['purchase_order_id'], None)
        other = self.issued()
        body['purchase_order_id'] = other['id']
        self.assertIn(f"Only bills on {other['number']}", self.refused(self.api('post', '/payments', body)))


@FOCUSED
class InvoiceWithoutDispatchTests(O2pTestCase):
    def test_an_invoice_is_raised_for_what_is_ordered(self):
        order = self.sales_order(self.parts[:1], quantity='10')
        self.assertFalse(order['actions']['dispatch'])
        self.assertTrue(order['actions']['invoice'])
        lines = [{'order_line_id': order['lines'][0]['id'], 'quantity': '11'}]
        self.assertIn("ordered and not invoiced", self.refused(self.api('post', '/sales-invoices', {'order_id': order['id'], 'lines': lines})))
        lines[0]['quantity'] = '10'
        invoice = self.ok(self.api('post', '/sales-invoices', {'order_id': order['id'], 'lines': lines}))
        self.assertEqual(Decimal(invoice['taxable_value']), Decimal('5000'))
