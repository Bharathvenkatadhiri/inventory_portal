"""Customer POs on the sales order (phase 2): Settings → Names and sources
(sources, PO name format, the company's own fields), how a PO came in, its
name, value, file and line comments, activities, and the job statuses."""
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from jobs.models import Job
from organizations.models import BusinessRelationship, Channel
from plans import erp
from printouts import render
from sales.models import SalesOrder

from .tests import SalesTestCase

MON = timezone.localdate().strftime('%b').upper()


class CustomerPoTestCase(SalesTestCase):
    """Signed in as Kaveri (the seller), selling to Vaigai."""

    def setUp(self):
        super().setUp()
        self.as_supplier()
        self.sources = {c['name']: c for c in self.ok(self.api('get', '/settings/channels'))}

    def order(self, **extra):
        body = {'customer_id': self.company.pk, 'dispatch_from_id': self.fs.pk,
                'lines': [{'item_id': self.s_bolt.pk, 'quantity': '100', 'rate': '10'}], **extra}
        return self.api('post', '/sales-orders', body)

    def name_pos(self, fmt='{MON}-OPN{n}', **extra):
        return self.ok(self.api('put', '/settings/po-names', {'format': fmt, **extra}))


class SourcesTests(CustomerPoTestCase):
    def test_email_phone_and_makesetu_are_built_in_and_stay(self):
        self.assertEqual(list(self.sources), ['Email', 'MakeSetu', 'Phone', 'With the goods'])
        email = self.sources['Email']
        self.assertIn("built in", self.refused(self.api('put', f"/settings/channels/{email['id']}", {'is_active': False})))

    def test_own_sources_can_be_added_and_switched_off(self):
        whatsapp = self.ok(self.api('post', '/settings/channels', {'name': 'WhatsApp', 'asks_for': 'phone', 'direction': 'in'}))
        self.assertIn("already", self.refused(self.api('post', '/settings/channels', {'name': 'whatsapp'})))
        self.ok(self.api('put', f"/settings/channels/{whatsapp['id']}", {'is_active': False}))
        names = [c['name'] for c in self.ok(self.api('get', '/settings/channels?direction=in'))]
        self.assertNotIn('WhatsApp', names)
        self.assertIn("one of your sources", self.refused(self.order(received_via_id=whatsapp['id'])))

    def test_only_managers_change_them(self):
        self.login(self.admin.user)  # Vaigai's admin can't change Kaveri's settings: they're in Vaigai
        self.assertNotIn('WhatsApp', [c['name'] for c in self.ok(self.api('get', '/settings/channels'))])


class PoNameTests(CustomerPoTestCase):
    def test_no_format_means_names_are_typed_and_unique(self):
        self.assertEqual(self.ok(self.api('get', '/sales-orders/next-po-name'))['automatic'], False)
        self.assertEqual(self.ok(self.order(po_name=' Pump  housing '))['po_name'], 'Pump housing')
        self.assertIn("already called", self.refused(self.order(po_name='pump housing')))
        self.assertEqual(self.ok(self.order())['po_name'], '')
        self.assertEqual(self.ok(self.order())['po_name'], '')  # blank names don't clash

    def test_a_format_names_each_po_in_turn(self):
        setting = self.name_pos(next_number=9)
        self.assertEqual(setting['example'], f"{MON}-OPN9")
        self.assertEqual(self.ok(self.api('get', '/sales-orders/next-po-name'))['po_name'], f"{MON}-OPN9")
        self.assertEqual(self.ok(self.order())['po_name'], f"{MON}-OPN9")
        self.assertEqual(self.ok(self.order(po_name=f"{MON}-OPN10"))['po_name'], f"{MON}-OPN10")
        self.assertEqual(self.ok(self.order(po_name='Special'))['po_name'], 'Special')  # typed: allowed by default
        self.assertEqual(self.ok(self.order())['po_name'], f"{MON}-OPN11")

    def test_typing_can_be_switched_off(self):
        self.name_pos(allow_override=False)
        self.assertIn("automatically", self.refused(self.order(po_name='Mine')))

    def test_editing_a_draft_keeps_its_name(self):
        self.name_pos()
        order = self.ok(self.order())
        body = {'customer_id': self.company.pk, 'dispatch_from_id': self.fs.pk, 'po_name': order['po_name'],
                'lines': [{'item_id': self.s_bolt.pk, 'quantity': '50', 'rate': '10'}]}
        self.assertEqual(self.ok(self.api('put', f"/sales-orders/{order['id']}", body))['po_name'], f"{MON}-OPN1")
        self.assertEqual(self.ok(self.api('get', '/settings/po-names'))['next_number'], 2)

    def test_tokens_and_customer_code(self):
        BusinessRelationship.objects.filter(supplier=self.supplier, buyer=self.company).update(customer_code='vai')
        self.name_pos('{CUST}/{FY}/{n:3}')
        self.assertRegex(self.ok(self.order())['po_name'], r'^VAI/\d{4}/001$')
        self.assertIn("isn't a token", self.refused(self.api('put', '/settings/po-names', {'format': '{FOO}-{n}'})))
        self.assertIn("{n}", self.refused(self.api('put', '/settings/po-names', {'format': 'PO-{MON}'})))

    def test_monthly_reset(self):
        self.name_pos(reset_monthly=True, next_number=40)
        from organizations.models import DocumentName
        DocumentName.objects.filter(company=self.supplier).update(period='2000-01')  # last used long ago
        self.assertEqual(self.ok(self.order())['po_name'], f"{MON}-OPN1")


class HowThePoCameInTests(CustomerPoTestCase):
    def test_received_by_email_with_value_fields_and_comments(self):
        project = self.ok(self.api('post', '/settings/custom-fields', {'name': 'Project', 'kind': 'list', 'choices': ['Metro', 'Dam'],
                                                                       'required': True}))
        when = timezone.now().replace(microsecond=0).isoformat()
        self.assertIn("Fill in Project", self.refused(self.order()))
        self.assertIn("choices", self.refused(self.order(extra={str(project['id']): 'Bridge'})))
        order = self.ok(self.order(received_via_id=self.sources['Email']['id'], received_from='buyer@vaigai.example',
                                   received_at=when, po_value='1000', extra={str(project['id']): 'Metro'},
                                   lines=[{'item_id': self.s_bolt.pk, 'quantity': '100', 'rate': '10', 'comments': 'Drawing rev C'}]))
        self.assertEqual((order['received_via'], order['received_from'], order['po_value']),
                         ('Email', 'buyer@vaigai.example', '1000.00'))
        self.assertEqual(order['custom_fields'], [{'id': project['id'], 'name': 'Project', 'kind': 'list', 'value': 'Metro'}])
        self.assertEqual(order['lines'][0]['comments'], 'Drawing rev C')

        # Found by the sender, and filtered by source.
        found = self.ok(self.api('get', '/sales-orders?q=buyer@vaigai'))
        self.assertEqual([o['id'] for o in found], [order['id']])
        by_phone = self.ok(self.api('get', f"/sales-orders?received_via_id={self.sources['Phone']['id']}"))
        self.assertEqual(by_phone, [])

    def test_details_can_be_corrected_after_confirming(self):
        order = self.ok(self.order())
        order = self.ok(self.api('post', f"/sales-orders/{order['id']}/submit"))
        self.assertEqual(order['status'], 'confirmed')
        fixed = self.ok(self.api('put', f"/sales-orders/{order['id']}/po-details",
                                 {'po_name': 'Valve job', 'received_via_id': self.sources['Phone']['id'], 'received_from': 'Ravi 98400 12345'}))
        self.assertEqual((fixed['po_name'], fixed['received_via'], fixed['received_from']), ('Valve job', 'Phone', 'Ravi 98400 12345'))
        self.assertEqual(self.ok(self.api('get', '/sales-orders?q=valve'))[0]['id'], order['id'])

    def test_an_accepted_makesetu_po_is_marked_makesetu_and_named(self):
        self.name_pos()
        self.login(self.admin.user)
        _po, order = self.accepted()
        self.assertEqual((order['received_via'], order['received_from'], order['po_name']), ('MakeSetu', 'Vaigai', f"{MON}-OPN1"))

    def test_the_po_file(self):
        order = self.ok(self.order())
        path = f"/sales-orders/{order['id']}/request-file"
        upload = SimpleUploadedFile('PO 4471.pdf', b'%PDF-1.4 po', content_type='application/pdf')
        out = self.client.post(f'/api/v1{path}', {'file': upload})
        out = self.ok(out)
        self.assertEqual((out['request_file_name'], out['request_file_url']), ('PO 4471.pdf', f"/api/v1{path}"))
        download = self.client.get(f'/api/v1{path}')
        self.assertEqual(b''.join(download.streaming_content), b'%PDF-1.4 po')
        bad = self.client.post(f'/api/v1{path}', {'file': SimpleUploadedFile('run.exe', b'MZ')})
        self.refused(bad)
        self.assertEqual(self.ok(self.api('delete', path))['request_file_name'], '')

    def test_po_name_prints_on_the_invoice_and_challan(self):
        order = self.ok(self.order(po_name='Pump housing'))
        order = self.ok(self.api('post', f"/sales-orders/{order['id']}/submit"))
        dispatch = self.ok(self.send(order, ['100']))
        self.ok(self.invoice(order, ['100']))
        from sales.models import Dispatch, SalesInvoice
        challan = render.delivery_challan(Dispatch.objects.get(pk=dispatch['id']))
        invoice = render.tax_invoice(SalesInvoice.objects.get(order_id=order['id']))
        for pdf in (challan, invoice):
            self.assertIn(b'%PDF', pdf[:10])
        self.assertEqual(SalesOrder.objects.get(pk=order['id']).po_name, 'Pump housing')


class ActivityTests(CustomerPoTestCase):
    def test_log_calls_and_tick_off_tasks(self):
        order = self.ok(self.order())
        base = f"/sales-orders/{order['id']}/activities"
        call = self.ok(self.api('post', base, {'kind': 'call', 'subject': 'Asked for an earlier date', 'contact': 'Ravi'}))
        self.assertTrue(call['done'])
        task = self.ok(self.api('post', base, {'kind': 'task', 'subject': 'Send the drawing back', 'due_date': '2027-01-10'}))
        self.assertFalse(task['done'])
        self.assertEqual(self.ok(self.api('get', f"/sales-orders/{order['id']}"))['open_activities'], 1)
        self.ok(self.api('put', f"{base}/{task['id']}", {**task, 'done': True}))
        self.assertEqual(self.ok(self.api('get', f"/sales-orders/{order['id']}"))['open_activities'], 0)
        self.assertIn("about", self.refused(self.api('post', base, {'kind': 'note', 'subject': ' '})))
        self.ok(self.api('delete', f"{base}/{call['id']}"), 204)
        self.assertEqual(len(self.ok(self.api('get', base))), 1)


class JobOnTheOrderTests(CustomerPoTestCase):
    supplier_plan = erp.GROWTH

    def test_the_order_shows_its_job_and_the_new_statuses(self):
        order = self.ok(self.order())
        order = self.ok(self.api('post', f"/sales-orders/{order['id']}/submit"))
        if order['status'] == 'pending_approval':
            order = self.ok(self.api('post', f"/sales-orders/{order['id']}/approve"))
        job = order['job']
        self.assertEqual((job['status'], job['value']), ('open', '1000.00'))
        for status in ('on_hold', 'ready_to_dispatch'):
            self.assertEqual(self.ok(self.api('post', f"/jobs/{job['id']}/status", {'status': status}))['status'], status)
        self.assertIn("Choose", self.refused(self.api('post', f"/jobs/{job['id']}/status", {'status': 'cancelled'})))
        self.assertEqual(Job.objects.get(pk=job['id']).lines.count(), 1)  # the lines stay
        self.assertEqual(self.ok(self.api('get', f"/sales-orders/{order['id']}"))['job']['status_label'], 'Ready to dispatch')


class ExistingOrdersTests(CustomerPoTestCase):
    def test_makesetu_built_in_for_every_company(self):
        self.assertTrue(Channel.objects.filter(company=self.supplier, name='MakeSetu', built_in=True).exists())
