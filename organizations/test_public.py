"""Phase 5: public supplier pages, only for companies that turn them on."""
from django.test import TestCase

from accounts.models import ManufacturingTech

from .models import MarketplaceProfile
from .tests import TEST_STORAGES, make_organization


@TEST_STORAGES
class PublicSupplierPageTests(TestCase):
    def setUp(self):
        self.company, self.admin = make_organization("Kaveri Castings", "27AADCK5678M1Z3", "admin@kaveri.example")
        self.company.city, self.company.state = 'Pune', 'Maharashtra'
        self.company.save(update_fields=['city', 'state'])
        self.profile = MarketplaceProfile.objects.create(company=self.company, about='Grey iron castings to drawing.',
                                                         contact_phone='9822045671', contact_email='sales@kaveri.example')
        self.profile.capabilities.set([ManufacturingTech.objects.get_or_create(technology_type='cnc_turning')[0]])

    def test_off_until_the_company_turns_it_on(self):
        self.assertNotContains(self.client.get('/suppliers/'), 'Kaveri Castings')
        self.assertEqual(self.client.get(f'/suppliers/{self.company.pk}-kaveri-castings/').status_code, 404)
        MarketplaceProfile.objects.filter(pk=self.profile.pk).update(public_page=True)
        listing = self.client.get('/suppliers/?process=cnc_turning')
        self.assertContains(listing, 'Kaveri Castings')
        self.assertNotContains(self.client.get('/suppliers/?process=sheet_metal'), 'Kaveri Castings')
        page = self.client.get(f'/suppliers/{self.company.pk}-kaveri-castings/')
        self.assertContains(page, 'Grey iron castings to drawing.')
        self.assertContains(page, 'CNC turning')
        # Never the contact details or the GSTIN.
        for private in ('9822045671', 'sales@kaveri.example', '27AADCK5678M1Z3'):
            self.assertNotContains(page, private)
        # An old or wrong slug goes to the right address.
        self.assertRedirects(self.client.get(f'/suppliers/{self.company.pk}-old-name/'), f'/suppliers/{self.company.pk}-kaveri-castings/',
                             status_code=301)

    def test_hidden_from_buyers_hides_the_public_page_too(self):
        MarketplaceProfile.objects.filter(pk=self.profile.pk).update(public_page=True, listed=False)
        self.assertEqual(self.client.get(f'/suppliers/{self.company.pk}-kaveri-castings/').status_code, 404)

    def test_the_profile_api_turns_it_on(self):
        self.client.login(username='admin@kaveri.example', password='A-strong-passw0rd')
        profile = self.client.put('/api/v1/organization/marketplace-profile', {'public_page': True, 'about': 'Castings.'},
                                  content_type='application/json').json()
        self.assertEqual((profile['public_page'], profile['public_url']), (True, f'/suppliers/{self.company.pk}-kaveri-castings/'))
