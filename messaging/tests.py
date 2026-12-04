"""Conversations about RFQs and orders, the bell, and the marketplace profile."""
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings

from organizations.tests import add_member, make_organization
from printouts.tests import png
from quotations.models import Rfq
from quotations.tests import RfqTestCase

from .models import Message, Notification, Thread

STORAGE = override_settings(MEDIA_ROOT=tempfile.mkdtemp(prefix='messaging-tests-'), STORAGES={
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
})


class MessagingTestCase(RfqTestCase):
    """Vaigai's RFQ to Kaveri and Tapti, sent."""

    def setUp(self):
        super().setUp()
        self.rfq = self.ok(self.api('post', f"/rfqs/{self.rfq['id']}/send"))

    def start(self, **body):
        return self.api('post', '/messages/threads', body)

    def say(self, thread_id, body='', file=None):
        data = {'body': body}
        if file is not None:
            data['file'] = file
        return self.client.post(f"/api/v1/messages/threads/{thread_id}/messages", data)

    def bell(self):
        return self.ok(self.api('get', '/notifications'))


@STORAGE
class ConversationTests(MessagingTestCase):
    def test_buyer_and_supplier_talk_about_an_rfq(self):
        thread = self.ok(self.start(rfq_id=self.rfq['id'], supplier_id=self.supplier.pk))
        self.assertEqual((thread['side'], thread['counterparty']['name'], thread['about']['link'], thread['messages']),
                         ('buyer', 'Kaveri', f"/purchase/rfqs/{self.rfq['id']}", []))
        self.assertEqual(self.ok(self.api('get', '/messages/threads')), [])  # nothing said yet
        self.ok(self.say(thread['id'], 'Can you hold ±0.05 on the bar?'))

        self.as_supplier()
        bell = self.bell()
        self.assertEqual(bell['unread_messages'], 1)
        message = next(n for n in bell['items'] if n['kind'] == 'message')
        self.assertEqual((message['title'], message['link']), ("Message from Vaigai", f"/messages/{thread['id']}"))
        [row] = self.ok(self.api('get', '/messages/threads'))
        self.assertEqual((row['side'], row['unread'], row['preview'], row['about']['link']),
                         ('supplier', 1, 'Can you hold ±0.05 on the bar?', '/sales/rfqs-received'))
        # The supplier starting it from their side lands in the same conversation.
        same = self.ok(self.start(rfq_id=self.rfq['id']))
        self.assertEqual(same['id'], thread['id'])
        reply = self.ok(self.say(thread['id'], 'Yes, ground bar.'))
        self.assertEqual([(m['mine'], m['body']) for m in reply['messages']],
                         [(False, 'Can you hold ±0.05 on the bar?'), (True, 'Yes, ground bar.')])
        bell = self.bell()
        self.assertEqual(bell['unread_messages'], 0)
        self.assertTrue(all(n['read'] for n in bell['items'] if n['kind'] == 'message'))

        self.login(self.admin.user)
        self.assertEqual(self.bell()['unread_messages'], 1)
        self.ok(self.api('get', f"/messages/threads/{thread['id']}"))
        self.assertEqual(self.bell()['unread_messages'], 0)

    def test_a_busy_conversation_is_one_line_in_the_bell(self):
        thread = self.ok(self.start(rfq_id=self.rfq['id'], supplier_id=self.supplier.pk))
        for text in ('One', 'Two', 'Three'):
            self.ok(self.say(thread['id'], text))
        self.assertEqual(Notification.objects.filter(user=self.supplier_admin.user, kind='message').count(), 1)
        self.assertEqual(Notification.objects.get(user=self.supplier_admin.user, kind='message').body, 'Three')

    def test_attachments_download_only_for_the_two_sides(self):
        thread = self.ok(self.start(rfq_id=self.rfq['id'], supplier_id=self.supplier.pk))
        sent = self.ok(self.say(thread['id'], file=SimpleUploadedFile('VB-50 rev C.pdf', b'%PDF-1.4 drawing', 'application/pdf')))
        [message] = sent['messages']
        self.assertEqual((message['body'], message['attachment_name']), ('', 'VB-50 rev C.pdf'))
        self.assertNotIn('VB-50', Message.objects.get().attachment.name)  # a random storage name
        self.as_supplier()
        download = self.client.get(message['attachment_url'])
        self.assertEqual((download.status_code, b''.join(download.streaming_content)), (200, b'%PDF-1.4 drawing'))
        self.assertIn('VB-50 rev C.pdf', download['Content-Disposition'])
        self.login(self.tapti_admin.user)  # asked on the same RFQ, but not their conversation
        self.assertEqual(self.client.get(message['attachment_url']).status_code, 404)
        self.assertEqual(self.api('get', f"/messages/threads/{thread['id']}").status_code, 404)
        self.assertEqual(self.say(thread['id'], 'Hello?').status_code, 404)

    def test_bad_attachments_and_empty_messages_are_refused(self):
        thread = self.ok(self.start(rfq_id=self.rfq['id'], supplier_id=self.supplier.pk))
        self.assertIn("Write a message", self.refused(self.say(thread['id'], '   ')))
        self.refused(self.say(thread['id'], file=SimpleUploadedFile('run.exe', b'MZ')))
        self.assertFalse(Message.objects.exists())

    def test_who_can_start_a_conversation(self):
        draft = self.ok(self.api('post', '/rfqs', self.rfq_body(title='Not sent yet')))
        self.assertIn("once it's sent", self.refused(self.start(rfq_id=draft['id'], supplier_id=self.supplier.pk)))
        stranger, stranger_admin = make_organization("Godavari", "36GGGGG0000G1Z5", "admin@godavari.example")
        self.assertIn("been asked", self.refused(self.start(rfq_id=self.rfq['id'], supplier_id=stranger.pk)))
        # Someone not asked can't open the RFQ's conversation...
        self.login(stranger_admin.user)
        self.assertEqual(self.start(rfq_id=self.rfq['id']).status_code, 404)
        # ...until it's on the marketplace.
        Rfq.objects.filter(pk=self.rfq['id']).update(published_at='2026-12-01T10:00:00Z')
        thread = self.ok(self.start(rfq_id=self.rfq['id']))
        self.assertEqual((thread['side'], thread['counterparty']['name']), ('supplier', 'Vaigai'))
        # The buyer can't start one with an organization it didn't ask, on the marketplace or not.
        self.login(self.admin.user)
        other, _ = make_organization("Krishna", "37KKKKK0000K1Z5", "admin@krishna.example")
        self.assertIn("been asked", self.refused(self.start(rfq_id=self.rfq['id'], supplier_id=other.pk)))
        # A machine operator sees neither purchase nor sales documents.
        operator = add_member(self.company, 'op@vaigai.example', 'machine_operator')
        self.login(operator.user)
        self.assertIn("purchase documents", self.refused(self.start(rfq_id=self.rfq['id'], supplier_id=self.supplier.pk)))
        self.assertEqual(self.api('get', f"/messages/threads/{thread['id']}").status_code, 404)

    def test_a_purchase_orders_conversation(self):
        draft = self.draft()
        self.assertIn("once it's issued", self.refused(self.start(purchase_order_id=draft['id'])))
        order = self.ok(self.api('post', f"/purchase-orders/{draft['id']}/submit"))
        thread = self.ok(self.start(purchase_order_id=order['id']))
        self.assertEqual((thread['about']['kind'], thread['about']['number']), ('order', order['number']))
        self.ok(self.say(thread['id'], 'Please confirm the dispatch date.'))
        self.as_supplier()
        same = self.ok(self.start(purchase_order_id=order['id']))
        self.assertEqual((same['id'], same['about']['link']), (thread['id'], '/sales/orders-received'))
        self.assertEqual(Thread.objects.count(), 1)


@STORAGE
class NotificationTests(MessagingTestCase):
    def test_the_bell_follows_the_rfq_and_order(self):
        self.as_supplier()
        kinds = [n['kind'] for n in self.bell()['items']]
        self.assertEqual(kinds, ['rfq_received'])
        invite = self.ok(self.api('get', '/sales/rfqs-received'))[0]
        bolt, bar = self.lines()
        self.ok(self.api('post', f"/sales/rfqs-received/{invite['invite_id']}/quote", {
            'lines': [{'rfq_line_id': bolt, 'rate': '6'}, {'rfq_line_id': bar, 'rate': '75'}]}))

        self.login(self.admin.user)
        [quote] = [n for n in self.bell()['items'] if n['kind'] == 'quote_received']
        self.assertEqual((quote['title'], quote['link']), (f"Quote from Kaveri on {self.rfq['number']}", f"/purchase/rfqs/{self.rfq['id']}"))
        result = self.ok(self.api('post', f"/rfqs/{self.rfq['id']}/award", {'invite_id': self.invite(self.supplier)}))
        self.ok(self.api('post', f"/purchase-orders/{result['purchase_order_ids'][0]}/submit"))

        self.as_supplier()
        bell = self.bell()
        self.assertEqual([n['kind'] for n in bell['items']], ['order_received', 'awarded', 'rfq_received'])
        self.assertEqual(bell['unread'], 3)
        self.api('post', '/notifications/read', {'ids': [bell['items'][0]['id']]})
        self.assertEqual(self.bell()['unread'], 2)
        self.api('post', '/notifications/read', {'all': True})
        self.assertEqual(self.bell()['unread'], 0)

    def test_notifications_are_per_person_and_organization(self):
        self.as_supplier()
        mine = self.bell()['items'][0]['id']
        self.login(self.tapti_admin.user)
        self.assertEqual(self.api('post', '/notifications/read', {'ids': [mine]}).status_code, 204)
        self.assertIsNone(Notification.objects.get(pk=mine).read_at)  # someone else's: untouched
        # A storekeeper at Kaveri isn't told about RFQs.
        keeper = add_member(self.supplier, 'store@kaveri.example', 'store_keeper')
        self.login(keeper.user)
        self.assertEqual(self.bell()['items'], [])

    def test_accounts_staff_can_read_but_arent_told_about_each_message(self):
        thread = self.ok(self.start(rfq_id=self.rfq['id'], supplier_id=self.supplier.pk))
        accounts = add_member(self.supplier, 'accounts@kaveri.example', 'accounts')
        self.ok(self.say(thread['id'], 'Hello'))
        self.login(accounts.user)
        self.assertEqual([n['kind'] for n in self.bell()['items']], [])
        self.assertEqual(self.ok(self.api('get', f"/messages/threads/{thread['id']}"))['messages'][0]['body'], 'Hello')


@STORAGE
class MarketplaceProfileTests(MessagingTestCase):
    path = '/organization/marketplace-profile'

    def test_edit_the_profile(self):
        profile = self.ok(self.api('get', self.path))
        self.assertTrue(profile['can_edit'])
        self.assertIn("Your processes, so matching RFQs reach you", profile['missing'])
        self.assertIn({'key': 'cnc_turning', 'label': 'CNC turning'}, profile['capability_options'])
        saved = self.ok(self.api('put', self.path, {
            'about': 'Precision turned parts for pumps.', 'website': 'vaigai.example', 'year_founded': 2004, 'employees': '51-200',
            'capabilities': ['cnc_turning', 'milling'], 'materials': ['stainless_steel'], 'contact_email': 'sales@vaigai.example',
            'typical_lead_time_days': 21}))
        self.assertEqual((saved['website'], saved['capabilities'], saved['materials']),
                         ('https://vaigai.example', ['cnc_turning', 'milling'], ['stainless_steel']))
        self.assertEqual(saved['missing'], ["Photos of your shop floor or parts"])
        for bad, message in (({'employees': 'lots'}, "how many people"), ({'capabilities': ['welding?']}, "from the lists"),
                             ({'year_founded': 3000}, "year"), ({'contact_email': 'nope'}, "contact email")):
            self.assertIn(message, self.refused(self.api('put', self.path, bad)))

    def test_photos_and_certifications(self):
        photo = SimpleUploadedFile('floor.png', png(), 'image/png')
        profile = self.ok(self.client.post(f"/api/v1{self.path}/photos", {'file': photo, 'caption': 'Machine shop'}))
        self.assertEqual(profile['photos'][0]['caption'], 'Machine shop')
        fake = SimpleUploadedFile('fake.png', b'not an image', 'image/png')
        self.refused(self.client.post(f"/api/v1{self.path}/photos", {'file': fake}))
        profile = self.ok(self.client.post(f"/api/v1{self.path}/certifications", {
            'name': 'ISO 9001:2015', 'valid_until': '2020-01-31',
            'file': SimpleUploadedFile('iso.pdf', b'%PDF-1.4 cert', 'application/pdf')}))
        [cert] = profile['certifications']
        self.assertEqual((cert['name'], cert['expired'], bool(cert['document_url'])), ('ISO 9001:2015', True, True))
        profile = self.ok(self.api('delete', f"{self.path}/photos/{profile['photos'][0]['id']}"))
        profile = self.ok(self.api('delete', f"{self.path}/certifications/{cert['id']}"))
        self.assertEqual((profile['photos'], profile['certifications']), ([], []))

    def test_only_people_with_the_permission_change_it(self):
        operator = add_member(self.company, 'op@vaigai.example', 'machine_operator')
        self.login(operator.user)
        self.assertFalse(self.ok(self.api('get', self.path))['can_edit'])
        self.assertEqual(self.api('put', self.path, {'about': 'x'}).status_code, 403)
        # Another organization's photo can't be removed from here.
        self.login(self.supplier_admin.user)
        theirs = self.ok(self.client.post(f"/api/v1{self.path}/photos", {'file': SimpleUploadedFile('a.png', png(), 'image/png')}))
        self.login(self.admin.user)
        self.assertEqual(self.api('delete', f"{self.path}/photos/{theirs['photos'][0]['id']}").status_code, 404)
