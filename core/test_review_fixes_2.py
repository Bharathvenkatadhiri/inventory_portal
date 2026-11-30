"""Regression tests for the code review of 29 Nov 2026: audit log ownership
and IPs, approvals with cancelled bills and removed approvers, marketplace
partnerships, accepting POs, payment parties and the GST return split."""
from decimal import Decimal
from types import SimpleNamespace

from django.test import override_settings
from django.utils import timezone

from approvals.models import ApprovalRequest
from approvals.tests import ApprovalTestCase
from audit.models import AuditEvent
from gstreturns.services import _line_split
from organizations.models import BusinessRelationship
from purchase.models import PurchaseBill
from purchase.tests import PurchaseTestCase
from purchase.test_marketplace import MarketplaceAwardTests
from sales.tests import SalesTestCase


class AuditOwnershipTests(PurchaseTestCase):
    def test_a_relationship_change_is_logged_to_the_company_that_made_it(self):
        relationship = BusinessRelationship.objects.get(buyer=self.company, supplier=self.supplier)
        self.login(self.supplier_admin.user)
        self.ok(self.api('patch', f"/partners/{relationship.pk}", {'credit_limit': '500000', 'customer_code': 'C-VAI'}))
        theirs = AuditEvent.objects.filter(object_type='organizations.businessrelationship', action='update')
        self.assertEqual({e.company_id for e in theirs}, {self.supplier.pk})
        self.assertFalse(AuditEvent.objects.filter(company=self.company, object_type='organizations.businessrelationship',
                                                   changes__has_key='credit_limit').exists())

    @override_settings(AUDIT_TRUSTED_PROXY_HOPS=0)
    def test_the_ip_is_the_connection_not_a_header(self):
        order = self.api('post', '/purchase-orders', self.order_body())
        self.assertEqual(order.status_code, 200)
        self.client.defaults['HTTP_X_FORWARDED_FOR'] = '10.0.0.1'
        self.ok(self.api('post', f"/purchase-orders/{order.json()['id']}/submit"))
        latest = AuditEvent.objects.filter(object_type='purchase.purchaseorder').latest('id')
        self.assertEqual(latest.ip_address, '127.0.0.1')

    @override_settings(AUDIT_TRUSTED_PROXY_HOPS=1)
    def test_behind_one_proxy_the_ip_is_the_one_it_saw(self):
        order = self.api('post', '/purchase-orders', self.order_body())
        self.client.defaults['HTTP_X_FORWARDED_FOR'] = '1.2.3.4, 203.0.113.9'  # spoofed, then what the proxy saw
        self.ok(self.api('post', f"/purchase-orders/{order.json()['id']}/submit"))
        latest = AuditEvent.objects.filter(object_type='purchase.purchaseorder').latest('id')
        self.assertEqual(latest.ip_address, '203.0.113.9')


class ApprovalFixTests(ApprovalTestCase):
    def test_a_cancelled_bill_leaves_the_queue(self):
        roles = {r.key: r.pk for r in self.company.roles.all()}
        self.ok(self.api('post', '/approval-rules', {'document_type': 'bill', 'name': 'Bills', 'min_amount': '0',
                                                     'levels': [{'role_id': roles['org_admin']}]}))
        order = self.submit(user=self.admin.user, lines=[{'item_id': self.bolt.pk, 'quantity': '10'}])
        self.assertEqual(order['status'], 'issued')  # under the PO rule's amount
        self.ok(self.receive(order, ['10']))
        po = self.ok(self.api('get', f"/purchase-orders/{order['id']}"))
        bill = self.ok(self.api('post', '/purchase-bills', self.bill_body(po, ['10'])))
        bill = self.ok(self.api('post', f"/purchase-bills/{bill['id']}/submit"))
        self.assertEqual(bill['status'], 'pending_approval')
        self.ok(self.api('post', f"/purchase-bills/{bill['id']}/cancel"))
        self.assertEqual(ApprovalRequest.objects.get(document_type='bill', object_id=bill['id']).status, 'withdrawn')

    def test_a_removed_approver_doesnt_open_the_level_to_everyone(self):
        order = self.submit()
        self.ok(self.act(self.manager.user, order))
        step = ApprovalRequest.objects.get(object_id=order['id']).current_step
        step.role = None
        step.save()
        self.assertIn("has been removed", self.refused(self.act(self.admin.user, order)))
        self.ok(self.act(self.admin.user, order, 'reject', reason='Approver left; fixing the rule'))  # it can still go back


class MarketplacePartnershipTests(MarketplaceAwardTests):
    def test_a_pending_invitation_isnt_accepted_for_the_supplier(self):
        BusinessRelationship.objects.create(buyer=self.company, supplier=self.supplier, initiated_by=self.company, status='invited')
        message = self.refused(self.api('post', self.path(), {'ship_to_id': self.store.pk, 'lines': [
            {'part_id': self.bracket.pk, 'item_id': self.bolt.pk}, {'part_id': self.flange.pk, 'item_id': self.bar.pk}]}))
        self.assertIn("waiting to be accepted", message)
        self.assertEqual(BusinessRelationship.objects.get(buyer=self.company, supplier=self.supplier).status, 'invited')


class AcceptAndPaymentTests(SalesTestCase):
    def test_accepting_with_a_line_missing_its_id_is_refused_not_a_crash(self):
        po = self.issued()
        self.as_supplier()
        response = self.api('post', f"/sales/orders-received/{po['id']}/accept",
                            {'dispatch_from_id': self.fs.pk, 'lines': [{'item_id': self.s_bolt.pk}]})
        self.assertEqual(response.status_code, 422)  # the API schema requires the line id
        # And the service itself refuses it with a message rather than a KeyError.
        from purchase.models import PurchaseOrder
        from sales import services as sales
        with self.assertRaises(sales.SalesError):
            sales.accept(self.supplier_admin, PurchaseOrder.objects.get(pk=po['id']),
                         {'dispatch_from_id': self.fs.pk, 'lines': [{'item_id': self.s_bolt.pk}]})

    def test_no_payments_to_a_company_that_hasnt_accepted(self):
        from accounts.models import Company
        stranger = Company.objects.create(name='Pending Co', legal_name='Pending Co Pvt Ltd', gstin='29AAACP1234Q1Z5')
        BusinessRelationship.objects.create(buyer=self.company, supplier=stranger, initiated_by=self.company, status='invited')
        response = self.api('post', '/payments', {'direction': 'made', 'party_id': stranger.pk, 'amount': '100', 'mode': 'bank',
                                                  'reference': 'x', 'payment_date': timezone.localdate().isoformat(), 'allocations': []})
        self.assertEqual(response.status_code, 400)


class GstSplitTests(PurchaseTestCase):
    def test_line_split_adds_up_to_the_documents_cgst(self):
        lines = [SimpleNamespace(pk=1, tax_amount=Decimal('0.05'), invoice_id=9), SimpleNamespace(pk=2, tax_amount=Decimal('0.05'), invoice_id=9)]
        doc = SimpleNamespace(is_interstate=False, cgst=Decimal('0.05'), sgst=Decimal('0.05'),
                              lines=SimpleNamespace(all=lambda: lines))
        for line in lines:
            line.invoice = doc
        splits = [_line_split(l, False) for l in lines]
        self.assertEqual(sum(s[1] for s in splits), Decimal('0.05'))  # halving each line would give 0.06
        self.assertEqual(sum(s[1] + s[2] for s in splits), Decimal('0.10'))


class AcceptedPoApprovalTests(SalesTestCase):
    """Security review, 29 Nov 2026: a sales order from an accepted customer PO goes through the approval rules too."""
    from plans import erp as _erp
    supplier_plan = _erp.PRO

    def setUp(self):
        super().setUp()
        from organizations.tests import add_member
        self.sales_manager = add_member(self.supplier, 'sm@kaveri.example', 'sales_manager')
        self.po = self.issued()
        self.as_supplier()
        roles = {r.key: r.pk for r in self.supplier.roles.all()}
        self.ok(self.api('post', '/approval-rules', {'document_type': 'so', 'name': 'Big SOs', 'min_amount': '10000',
                                                     'levels': [{'role_id': roles['sales_manager']}]}))

    def test_accepting_a_big_po_waits_for_the_chain(self):
        result = self.ok(self.accept(self.po))
        order = self.ok(self.api('get', f"/sales-orders/{result['sales_order_id']}"))
        self.assertEqual(order['status'], 'pending_approval')
        self.assertIn("someone else", self.refused(self.api('post', f"/sales-orders/{order['id']}/approve")))  # the accepter
        self.login(self.sales_manager.user)
        [waiting] = self.ok(self.api('get', '/approvals/inbox'))
        self.assertEqual(waiting['document_number'], order['number'])
        self.assertEqual(self.ok(self.api('post', f"/sales-orders/{order['id']}/approve"))['status'], 'confirmed')
        self.login(self.admin.user)
        self.assertEqual(self.ok(self.api('get', f"/purchase-orders/{self.po['id']}"))['supplier_response'], 'accepted')

    def test_below_the_rule_it_is_confirmed_at_once(self):
        from approvals.models import ApprovalRule
        ApprovalRule.objects.filter(company=self.supplier).update(min_amount=10 ** 9)
        result = self.ok(self.accept(self.po))
        self.assertEqual(self.ok(self.api('get', f"/sales-orders/{result['sales_order_id']}"))['status'], 'confirmed')
