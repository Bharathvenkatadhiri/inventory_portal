"""Multi-level approvals through /api/v1: rules, the chain, who may approve."""
from decimal import Decimal

from organizations.tests import add_member
from plans import erp
from purchase.models import PurchaseOrder
from purchase.tests import PurchaseTestCase

from .models import ApprovalRequest


class ApprovalTestCase(PurchaseTestCase):
    """Vaigai on Pro. POs of ₹10,000 or more need the Purchase Manager, then the Org Admin.
    The default order (1000 bolts at 6.25 + 250 kg bar at 76.50, with GST) is about ₹30,000."""
    plan = erp.PRO

    def setUp(self):
        super().setUp()
        self.executive = add_member(self.company, 'exec@vaigai.example', 'purchase_executive')
        self.manager = add_member(self.company, 'pm@vaigai.example', 'purchase_manager')
        roles = {r.key: r.pk for r in self.company.roles.all()}
        self.rule = self.ok(self.api('post', '/approval-rules', {
            'document_type': 'po', 'name': 'POs over 10k', 'min_amount': '10000',
            'levels': [{'role_id': roles['purchase_manager']}, {'role_id': roles['org_admin']}]}))

    def submit(self, user=None, **kwargs):
        self.login(user or self.executive.user)
        order = self.draft(**kwargs)
        return self.ok(self.api('post', f"/purchase-orders/{order['id']}/submit"))

    def act(self, user, order, action='approve', **body):
        self.login(user)
        return self.api('post', f"/purchase-orders/{order['id']}/{action}", body or None)

    def status(self, order):
        return PurchaseOrder.objects.get(pk=order['id']).status


class ChainTests(ApprovalTestCase):
    def test_each_level_in_turn(self):
        order = self.submit()
        self.assertEqual(order['status'], 'pending_approval')
        self.login(self.manager.user)
        [waiting] = self.ok(self.api('get', '/approvals/inbox'))
        self.assertEqual((waiting['document_number'], waiting['rule_name'], waiting['my_turn']), (order['number'], 'POs over 10k', True))
        self.assertIn("Purchase Manager role", self.refused(self.act(self.admin.user, order)))  # not the admin's turn yet
        self.ok(self.act(self.manager.user, order))
        self.assertEqual(self.status(order), 'pending_approval')
        self.assertIn("already approved one level", self.refused(self.act(self.manager.user, order)))
        self.login(self.admin.user)
        self.assertEqual(len(self.ok(self.api('get', '/approvals/inbox'))), 1)
        self.ok(self.act(self.admin.user, order))
        self.assertEqual(self.status(order), 'issued')
        chain = self.ok(self.api('get', f"/approvals/document?document_type=po&object_id={order['id']}"))
        self.assertEqual([(s['approver_label'], s['decision']) for s in chain['steps']],
                         [('Purchase Manager', 'approved'), ('Org Admin', 'approved')])
        self.assertEqual(chain['status'], 'approved')

    def test_nobody_approves_their_own(self):
        order = self.submit(user=self.manager.user)
        self.assertIn("someone else", self.refused(self.act(self.manager.user, order)))

    def test_sent_back_then_resubmitted_starts_again(self):
        order = self.submit()
        self.ok(self.act(self.manager.user, order))
        self.ok(self.act(self.admin.user, order, 'reject', reason='Wrong supplier'))
        self.assertEqual(self.status(order), 'draft')
        self.login(self.executive.user)
        self.ok(self.api('post', f"/purchase-orders/{order['id']}/submit"))
        requests = ApprovalRequest.objects.filter(object_id=order['id']).order_by('id')
        self.assertEqual([r.status for r in requests], ['rejected', 'pending'])
        self.assertEqual(requests.last().current_step.position, 1)

    def test_below_the_amount_the_usual_flow(self):
        order = self.submit(user=self.admin.user, lines=[{'item_id': self.bolt.pk, 'quantity': '10'}])
        self.assertEqual(order['status'], 'issued')  # the admin can approve, and no rule applies

    def test_cancelled_while_waiting_drops_out_of_the_inbox(self):
        order = self.submit()
        self.login(self.executive.user)
        self.ok(self.api('post', f"/purchase-orders/{order['id']}/cancel"))
        self.login(self.manager.user)
        self.assertEqual(self.ok(self.api('get', '/approvals/inbox')), [])


class RuleTests(ApprovalTestCase):
    def test_levels_must_be_able_to_approve(self):
        roles = {r.key: r.pk for r in self.company.roles.all()}
        self.assertIn("can't approve these", self.refused(self.api('post', '/approval-rules', {
            'document_type': 'po', 'name': 'x', 'levels': [{'role_id': roles['purchase_executive']}]})))
        self.assertIn("twice", self.refused(self.api('post', '/approval-rules', {
            'document_type': 'po', 'name': 'x', 'levels': [{'role_id': roles['org_admin']}, {'role_id': roles['org_admin']}]})))
        self.assertIn("a role or a person", self.refused(self.api('post', '/approval-rules', {
            'document_type': 'po', 'name': 'x', 'levels': [{}]})))
        person = self.ok(self.api('post', '/approval-rules', {
            'document_type': 'payment', 'name': 'Big payments', 'min_amount': '50000', 'levels': [{'user_id': self.admin.user.pk}]}))
        self.assertEqual(person['levels'][0]['label'], self.admin.user.get_full_name() or self.admin.user.email)

    def test_pro_only(self):
        self.company.erp_plan = erp.GROWTH
        self.company.save(update_fields=['erp_plan'])
        self.assertIn("Pro plan", self.refused(self.api('post', '/approval-rules', {
            'document_type': 'so', 'name': 'x', 'levels': [{'user_id': self.admin.user.pk}]})))
        order = self.submit(user=self.admin.user)  # the rule is ignored off Pro
        self.assertEqual(order['status'], 'issued')
        self.login(self.executive.user)
        self.assertEqual(self.api('get', '/approval-rules').status_code, 403)


class PaymentChainTests(ApprovalTestCase):
    def test_payment_waits_for_the_named_approver(self):
        from django.utils import timezone

        self.login(self.admin.user)
        self.ok(self.api('post', '/approval-rules', {'document_type': 'payment', 'name': 'Over 5k', 'min_amount': '5000',
                                                     'levels': [{'user_id': self.admin.user.pk}]}))
        accounts = add_member(self.company, 'acc@vaigai.example', 'accounts')
        self.login(accounts.user)
        body = {'direction': 'made', 'party_id': self.supplier.pk, 'payment_date': timezone.localdate().isoformat(),
                'mode': 'bank', 'reference': 'UTR77', 'allocations': []}
        small = self.ok(self.api('post', '/payments', {**body, 'amount': '1000'}))
        self.assertEqual(small['status'], 'posted')  # under the rule's amount; Accounts may approve its own
        payment = self.ok(self.api('post', '/payments', {**body, 'amount': '6000'}))
        self.assertEqual(payment['status'], 'pending_approval')
        self.assertIn("someone else", self.refused(self.api('post', f"/payments/{payment['id']}/approve")))
        self.login(self.admin.user)
        self.assertEqual(self.ok(self.api('post', f"/payments/{payment['id']}/approve"))['status'], 'posted')
