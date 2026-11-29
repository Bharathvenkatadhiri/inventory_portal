"""A marketplace award becoming the buyer's ERP purchase order."""
from decimal import Decimal

from accounts.models import ConsumerProfile, ManufacturerProfile
from marketplace.models import Order, Quote, Requirement, RequirementPart
from organizations.models import BusinessRelationship

from .models import PurchaseOrder
from .tests import PurchaseTestCase


class MarketplaceAwardTests(PurchaseTestCase):
    """Vaigai's buyer account awarded Kaveri's marketplace quote: 200 brackets + 50 flanges at ₹42 each, ₹3,000 tooling."""

    def setUp(self):
        super().setUp()
        BusinessRelationship.objects.filter(buyer=self.company, supplier=self.supplier).delete()  # never partners in the ERP
        consumer = ConsumerProfile.objects.create(user=self.admin.user, Name="Vaigai", type_of_business="engineering", city="Madurai",
                                                  state="TN", country="India", phone="9000000001", email="admin@vaigai.example",
                                                  company=self.company)
        maker = ManufacturerProfile.objects.create(user=self.supplier_admin.user, phone="9000000002", address="Pune", city="Pune",
                                                   state="MH", country="India", amount_of_employees="10-20", turnover_per_year="<1",
                                                   certificates="", email="admin@kaveri.example", company=self.supplier)
        self.requirement = Requirement.objects.create(user=self.admin.user, title="Brackets and flanges", rfq_desc="Machined parts",
                                                      quote_currency="INR", request_reason="second_source")
        self.bracket = RequirementPart.objects.create(requirement=self.requirement, part_name="Bracket", technology="Milling",
                                                      Material="Aluminium", quantity=200)
        self.flange = RequirementPart.objects.create(requirement=self.requirement, part_name="Flange", technology="Turning",
                                                     Material="Stainless steel", quantity=50)
        quote = Quote.objects.create(requirement=self.requirement, supplier=maker, quote_price="42.00", tooling_cost="3000",
                                     lead_time_value=3, lead_time_unit="weeks")
        self.order = Order.objects.create(requirement=self.requirement, quote=quote, supplier=maker, customer=consumer)
        self.order.mark_quoted()
        self.order.select_quote()
        self.order.save()
        from inventory.models import Item
        self.tooling = Item.objects.create(company=self.company, code="SVC-TOOL", name="Tooling charges", kind="service", hsn_code="998898")

    def path(self):
        return f"/purchase/marketplace-awards/{self.order.pk}/purchase-order"

    def test_award_becomes_a_draft_po_and_the_supplier_a_partner(self):
        [award] = self.ok(self.api('get', '/purchase/marketplace-awards'))
        self.assertEqual((award['title'], award['supplier'], award['can_raise'], len(award['parts'])), ("Brackets and flanges", "Kaveri", True, 2))
        self.assertIn("Choose one of your items for Flange", self.refused(self.api('post', self.path(), {
            'ship_to_id': self.store.pk, 'lines': [{'part_id': self.bracket.pk, 'item_id': self.bolt.pk}]})))
        po = self.ok(self.api('post', self.path(), {'ship_to_id': self.store.pk, 'tooling_item_id': self.tooling.pk, 'lines': [
            {'part_id': self.bracket.pk, 'item_id': self.bolt.pk}, {'part_id': self.flange.pk, 'item_id': self.bar.pk}]}))
        order = PurchaseOrder.objects.get(pk=po['id'])
        self.assertEqual([(l.item.code, l.quantity, l.rate) for l in order.lines.order_by('position')],
                         [('BOLT', Decimal('200'), Decimal('42.00')), ('BAR', Decimal('50'), Decimal('42.00')),
                          ('SVC-TOOL', Decimal('1'), Decimal('3000.00'))])
        self.assertEqual((order.status, order.supplier_reference), ('draft', f"Marketplace quote #{self.order.quote.pk}"))
        self.assertEqual((order.expected_date - order.order_date).days, 21)
        rel = BusinessRelationship.objects.get(buyer=self.company, supplier=self.supplier)
        self.assertEqual(rel.status, 'active')
        [award] = self.ok(self.api('get', '/purchase/marketplace-awards'))
        self.assertEqual((award['purchase_order_number'], award['can_raise']), (order.number, False))
        self.assertIn("already raised", self.refused(self.api('post', self.path(), {'ship_to_id': self.store.pk, 'lines': []})))

    def test_foreign_currency_and_other_companies(self):
        Requirement.objects.filter(pk=self.requirement.pk).update(quote_currency="USD")
        self.assertIn("rupees", self.refused(self.api('post', self.path(), {'ship_to_id': self.store.pk, 'lines': []})))
        self.login(self.supplier_admin.user)
        self.assertEqual(self.api('post', self.path(), {'ship_to_id': self.store.pk, 'lines': []}).status_code, 404)
        self.assertEqual(self.ok(self.api('get', '/purchase/marketplace-awards')), [])
