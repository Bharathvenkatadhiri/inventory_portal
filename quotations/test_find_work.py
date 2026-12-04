"""Phase 3a: RFQs with an audience, processes, materials, drawings and an NDA;
Find work for manufacturers; Discover for buyers."""
import tempfile
from decimal import Decimal
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings

from accounts.models import ManufacturingTech, MaterialCapability
from organizations.models import BusinessRelationship, MarketplaceProfile
from organizations.tests import add_member, make_organization
from plans import erp
from purchase.models import PurchaseOrder

from .models import Rfq, RfqDelivery, RfqSupplier
from .tests import RfqTestCase

STORAGE = override_settings(MEDIA_ROOT=tempfile.mkdtemp(prefix='find-work-tests-'), STORAGES={
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
})
MAHANADI_GSTIN = "27DDDDD0000D1Z5"
GODAVARI_GSTIN = "36GGGGG0000G1Z5"


def profile(company, processes=(), materials=(), listed=True):
    p = MarketplaceProfile.objects.create(company=company, listed=listed, about=f"{company.name} makes parts.")
    p.capabilities.set([ManufacturingTech.objects.get_or_create(technology_type=k)[0] for k in processes])
    p.materials.set([MaterialCapability.objects.get_or_create(material_type=k)[0] for k in materials])
    return p


@STORAGE
class MarketplaceRfqCase(RfqTestCase):
    """Vaigai (buyer, signed in); Mahanadi turns steel, Godavari does sheet metal; neither is a partner."""

    def setUp(self):
        super().setUp()
        self.mahanadi, self.mahanadi_admin = make_organization("Mahanadi", MAHANADI_GSTIN, "admin@mahanadi.example")
        self.godavari, self.godavari_admin = make_organization("Godavari", GODAVARI_GSTIN, "admin@godavari.example")
        profile(self.mahanadi, ['cnc_turning'], ['stainless_steel'])
        profile(self.godavari, ['sheet_metal'], ['aluminium'])
        # Match scores need Growth; Godavari stays on Starter.
        self.mahanadi.erp_plan = erp.GROWTH
        self.mahanadi.save(update_fields=['erp_plan'])

    def marketplace_rfq(self, **extra):
        body = self.rfq_body(title='Turned bushes', supplier_ids=[], audience='marketplace', **extra)
        body['lines'][0].update(technology='cnc_turning', material='stainless_steel')
        rfq = self.ok(self.api('post', '/rfqs', body))
        return self.ok(self.api('post', f"/rfqs/{rfq['id']}/send"))

    def drawing(self, rfq, line_id, name='bush.pdf', content=b'%PDF-1.4 bush'):
        return self.client.post(f"/api/v1/rfqs/{rfq['id']}/lines/{line_id}/drawing",
                                {'file': SimpleUploadedFile(name, content, 'application/pdf')})


class RfqFormTests(MarketplaceRfqCase):
    def test_a_marketplace_rfq_needs_no_suppliers_and_goes_on_the_marketplace_when_sent(self):
        rfq = self.marketplace_rfq()
        self.assertEqual((rfq['status'], rfq['audience'], rfq['on_marketplace'], rfq['suppliers']), ('sent', 'marketplace', True, []))
        line = rfq['lines'][0]['line']
        self.assertEqual((line['technology_label'], line['material_label']), ('CNC turning', 'Stainless steel'))
        partners_only = self.ok(self.api('post', '/rfqs', self.rfq_body(supplier_ids=[])))
        self.assertIn("put the RFQ on the marketplace", self.refused(self.api('post', f"/rfqs/{partners_only['id']}/send")))

    def test_bad_values_and_the_permission(self):
        body = self.rfq_body()
        body['lines'][0]['technology'] = 'welding?'
        self.assertIn("process from the list", self.refused(self.api('post', '/rfqs', body)))
        self.assertIn("Write the NDA", self.refused(self.api('post', '/rfqs', self.rfq_body(nda_required=True))))
        executive = add_member(self.company, 'exec@vaigai.example', 'purchase_executive')
        executive.role.permissions.remove(executive.role.permissions.get(code='marketplace.rfq'))
        self.login(executive.user)
        self.assertEqual(self.api('post', '/rfqs', self.rfq_body(audience='both')).status_code, 400)

    def test_the_monthly_limit_applies_when_sending(self):
        with mock.patch.dict(erp.MARKETPLACE_LIMITS[self.company.erp_plan], {erp.RFQS_POSTED: 0}):
            body = self.rfq_body(supplier_ids=[], audience='marketplace')
            rfq = self.ok(self.api('post', '/rfqs', body))
            self.assertIn("this month's are used", self.refused(self.api('post', f"/rfqs/{rfq['id']}/send")))
        self.assertEqual(Rfq.objects.get(pk=rfq['id']).status, 'draft')

    def test_drawings_stay_with_their_lines_and_need_the_buyer(self):
        draft = self.ok(self.api('post', '/rfqs', self.rfq_body()))
        line_id = draft['lines'][0]['line']['id']
        with_drawing = self.ok(self.drawing(draft, line_id))
        url = with_drawing['lines'][0]['line']['drawing_url']
        self.assertTrue(url)
        self.assertNotIn('bush', Rfq.objects.get(pk=draft['id']).lines.get(pk=line_id).drawing.name)  # random name
        download = self.client.get(url)
        self.assertEqual(b''.join(download.streaming_content), b'%PDF-1.4 bush')
        # Edited and saved again, the line keeps its drawing.
        body = self.rfq_body(title='Renamed')
        body['lines'][0]['id'] = line_id
        saved = self.ok(self.api('put', f"/rfqs/{draft['id']}", body))
        self.assertTrue(saved['lines'][0]['line']['drawing_url'])
        self.refused(self.drawing(draft, saved['lines'][0]['line']['id'], name='run.exe', content=b'MZ'))
        self.login(self.godavari_admin.user)
        self.assertEqual(self.client.get(saved['lines'][0]['line']['drawing_url']).status_code, 404)


class FindWorkTests(MarketplaceRfqCase):
    def setUp(self):
        super().setUp()
        self.rfq = self.marketplace_rfq(nda_required=True, nda_text='Keep the drawings confidential.')
        self.line_id = self.rfq['lines'][0]['line']['id']
        self.rfq = self.ok(self.drawing(self.rfq, self.line_id))

    def test_find_open_quote_and_win(self):
        self.login(self.mahanadi_admin.user)
        found = self.ok(self.api('get', '/sales/find-work'))
        [row] = [r for r in found['items'] if r['rfq_id'] == self.rfq['id']]
        self.assertEqual((row['match_score'], row['opened'], row['nda_required'], row['processes']), (100, False, True, ['CNC turning']))
        self.assertTrue(found['profile_ready'])
        self.assertEqual(self.api('get', f"/sales/find-work/{self.rfq['id']}").status_code, 404)  # not opened yet
        opened = self.ok(self.api('post', f"/sales/find-work/{self.rfq['id']}/open"))
        self.assertEqual(self.ok(self.api('get', '/sales/find-work'))['opened_this_month']['used'], 1)
        line = opened['detail_lines'][0]
        self.assertEqual((line['has_drawing'], line['drawing_url'], opened['nda_text']), (True, '', 'Keep the drawings confidential.'))
        drawing_url = f"/api/v1/sales/rfqs/{self.rfq['id']}/lines/{self.line_id}/drawing"
        self.assertEqual(self.client.get(drawing_url).status_code, 404)
        self.assertIn("NDA", self.refused(self.api('post', f"/sales/find-work/{self.rfq['id']}/join")))
        accepted = self.ok(self.api('post', f"/sales/find-work/{self.rfq['id']}/nda"))
        self.assertEqual(accepted['detail_lines'][0]['drawing_url'], drawing_url)
        self.assertEqual(self.client.get(drawing_url).status_code, 200)
        invite_id = self.ok(self.api('post', f"/sales/find-work/{self.rfq['id']}/join"))['invite_id']
        self.assertEqual(self.ok(self.api('post', f"/sales/find-work/{self.rfq['id']}/join"))['invite_id'], invite_id)  # once
        received = self.ok(self.api('get', f"/sales/rfqs-received/{invite_id}"))
        self.assertEqual((received['via_marketplace'], received['can_quote'], received['nda_accepted']), (True, True, True))
        bolt, bar = self.lines()
        self.ok(self.api('post', f"/sales/rfqs-received/{invite_id}/quote", {
            'delivery_days': 14, 'lines': [{'rfq_line_id': bolt, 'rate': '6.10'}, {'rfq_line_id': bar, 'rate': '80'}]}))

        self.login(self.admin.user)
        rfq = self.ok(self.api('get', f"/rfqs/{self.rfq['id']}"))
        [mine] = rfq['suppliers']
        self.assertEqual((mine['supplier']['name'], mine['via_marketplace'], mine['status']), ('Mahanadi', True, 'quoted'))
        result = self.ok(self.api('post', f"/rfqs/{self.rfq['id']}/award", {'invite_id': mine['id']}))
        [order] = PurchaseOrder.objects.filter(pk__in=result['purchase_order_ids'])
        self.assertEqual(order.supplier, self.mahanadi)
        self.assertTrue(BusinessRelationship.objects.filter(buyer=self.company, supplier=self.mahanadi, status='active').exists())

    def test_matching_comes_first_and_the_monthly_limits(self):
        self.login(self.godavari_admin.user)
        [row] = [r for r in self.ok(self.api('get', '/sales/find-work'))['items'] if r['rfq_id'] == self.rfq['id']]
        self.assertIsNone(row['match_score'])  # Starter: no match scores, but still listed
        with mock.patch.dict(erp.MARKETPLACE_LIMITS[self.godavari.erp_plan], {erp.RFQS_RECEIVED: 0}):
            self.assertIn("this month's are used", self.refused(self.api('post', f"/sales/find-work/{self.rfq['id']}/open")))
        self.ok(self.api('post', f"/sales/find-work/{self.rfq['id']}/open"))
        self.ok(self.api('post', f"/sales/find-work/{self.rfq['id']}/nda"))
        invite_id = self.ok(self.api('post', f"/sales/find-work/{self.rfq['id']}/join"))['invite_id']
        bolt, _bar = self.lines()
        with mock.patch.dict(erp.MARKETPLACE_LIMITS[self.godavari.erp_plan], {erp.QUOTES_SENT: 0}):
            self.assertIn("this month's are used", self.refused(self.api('post', f"/sales/rfqs-received/{invite_id}/quote", {
                'lines': [{'rfq_line_id': bolt, 'rate': '7'}]})))
        # Passing on it moves it to the bottom.
        self.assertEqual(self.api('post', f"/sales/find-work/{self.rfq['id']}/decline", {'reason': 'No capacity'}).status_code, 204)
        self.assertTrue(RfqDelivery.objects.get(rfq_id=self.rfq['id'], company=self.godavari).declined_at)

    def test_what_find_work_leaves_out(self):
        partners_only = self.ok(self.api('post', '/rfqs', self.rfq_body(title='Partners only')))
        self.ok(self.api('post', f"/rfqs/{partners_only['id']}/send"))
        self.login(self.mahanadi_admin.user)
        ids = [r['rfq_id'] for r in self.ok(self.api('get', '/sales/find-work'))['items']]
        self.assertIn(self.rfq['id'], ids)
        self.assertNotIn(partners_only['id'], ids)
        self.assertEqual(self.api('post', f"/sales/find-work/{partners_only['id']}/open").status_code, 404)
        # Our own RFQs aren't work for us, and a storekeeper can't use Find work.
        self.login(self.admin.user)
        self.assertNotIn(self.rfq['id'], [r['rfq_id'] for r in self.ok(self.api('get', '/sales/find-work'))['items']])
        keeper = add_member(self.mahanadi, 'store@mahanadi.example', 'store_keeper')
        self.login(keeper.user)
        self.assertEqual(self.api('get', '/sales/find-work').status_code, 403)


class DiscoverTests(MarketplaceRfqCase):
    def test_search_and_filters(self):
        names = lambda path: [r['name'] for r in self.ok(self.api('get', path))]
        self.assertEqual(names('/marketplace/suppliers'), ['Godavari', 'Mahanadi'])
        self.assertEqual(names('/marketplace/suppliers?process=cnc_turning'), ['Mahanadi'])
        self.assertEqual(names('/marketplace/suppliers?material=aluminium'), ['Godavari'])
        self.assertEqual(names('/marketplace/suppliers?q=mahanadi'), ['Mahanadi'])
        MarketplaceProfile.objects.filter(company=self.godavari).update(listed=False)
        self.assertEqual(names('/marketplace/suppliers'), ['Mahanadi'])
        self.assertEqual(self.api('get', f"/marketplace/suppliers/{self.godavari.pk}").status_code, 404)
        detail = self.ok(self.api('get', f"/marketplace/suppliers/{self.mahanadi.pk}"))
        self.assertEqual((detail['processes'], detail['partner_status']), (['CNC turning'], ''))

    def test_ask_a_marketplace_company_to_quote(self):
        # A partners-only RFQ can't ask companies that aren't partners: that would skip the monthly marketplace limit.
        self.rfq = self.ok(self.api('post', f"/rfqs/{self.rfq['id']}/send"))
        self.assertIn("Put the RFQ on the marketplace first",
                      self.refused(self.api('post', f"/rfqs/{self.rfq['id']}/suppliers", {'supplier_id': self.mahanadi.pk})))
        self.rfq = self.ok(self.api('post', f"/rfqs/{self.rfq['id']}/publish"))
        rfq = self.ok(self.api('post', f"/rfqs/{self.rfq['id']}/suppliers", {'supplier_id': self.mahanadi.pk}))
        invite = RfqSupplier.objects.get(rfq_id=rfq['id'], supplier=self.mahanadi)
        self.assertTrue(invite.via_marketplace)
        # A company that isn't on the marketplace can't be asked this way.
        stranger, _ = make_organization("Krishna", "37KKKKK0000K1Z5", "admin@krishna.example")
        self.assertIn("active supplier", self.refused(self.api("post", f"/rfqs/{self.rfq['id']}/suppliers", {"supplier_id": stranger.pk})))
        # Mahanadi quotes from RFQs received like a partner would.
        self.login(self.mahanadi_admin.user)
        [received] = self.ok(self.api('get', '/sales/rfqs-received'))
        self.assertEqual((received['via_marketplace'], received['can_quote']), (True, True))
        self.assertEqual(Decimal(self.ok(self.api('post', f"/sales/rfqs-received/{invite.pk}/quote", {
            'lines': [{'rfq_line_id': self.lines()[0], 'rate': '5.5'}]}))['lines'][0]['rate']), Decimal('5.5'))

    def test_only_buyers_with_the_permission(self):
        operator = add_member(self.company, 'op@vaigai.example', 'machine_operator')
        self.login(operator.user)
        self.assertEqual(self.api('get', '/marketplace/suppliers').status_code, 403)


class SecurityReviewTests(MarketplaceRfqCase):
    """Fixes from the marketplace security review (December 2026)."""

    def test_blocked_companies_dont_see_or_quote_on_each_others_rfqs(self):
        rfq = self.marketplace_rfq()
        BusinessRelationship.objects.create(buyer=self.company, supplier=self.mahanadi, initiated_by=self.company,
                                            status='blocked', blocked_by=self.company)
        self.login(self.mahanadi_admin.user)
        self.assertNotIn(rfq['id'], [r['rfq_id'] for r in self.ok(self.api('get', '/sales/find-work'))['items']])
        self.assertIn("isn't open", self.refused(self.api('post', f"/sales/find-work/{rfq['id']}/open")))
        self.assertIn("can't message", self.refused(self.api('post', '/messages/threads', {'rfq_id': rfq['id']})))
        # Godavari, not blocked, still can.
        self.login(self.godavari_admin.user)
        self.ok(self.api('post', f"/sales/find-work/{rfq['id']}/open"))

    def test_reading_the_profile_doesnt_list_the_company(self):
        newcomer, admin = make_organization("Krishna", "37KKKKK0000K1Z5", "admin@krishna.example")
        self.login(admin.user)
        profile = self.ok(self.api('get', '/organization/marketplace-profile'))
        self.assertEqual((profile['capabilities'], profile['photos']), ([], []))
        self.assertFalse(MarketplaceProfile.objects.filter(company=newcomer).exists())
        self.login(self.admin.user)
        self.assertNotIn('Krishna', [r['name'] for r in self.ok(self.api('get', '/marketplace/suppliers'))])

    def test_profile_files_get_random_names(self):
        from printouts.tests import png
        from organizations.models import MarketplacePhoto
        self.login(self.mahanadi_admin.user)
        self.ok(self.client.post('/api/v1/organization/marketplace-profile/photos', {'file': SimpleUploadedFile('a.png', png(), 'image/png')}))
        name = MarketplacePhoto.objects.get(profile__company=self.mahanadi).image.name
        self.assertNotIn(f"/{self.mahanadi.pk}.", name)
