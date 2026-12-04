"""Phase 3c: the supplier's progress on the customer's PO, shipment tracking
and supplier ratings."""
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone

from inventory.models import StockEntry
from plans import erp
from messaging.models import Notification
from organizations.models import MarketplaceProfile
from organizations.tests import add_member, make_organization
from printouts.tests import png

from .models import SalesOrder
from .tests import SalesTestCase

STORAGE = override_settings(MEDIA_ROOT=tempfile.mkdtemp(prefix='progress-tests-'), STORAGES={
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
})


@STORAGE
class ProgressTests(SalesTestCase):
    def setUp(self):
        super().setUp()
        # Enough bolts to send the whole order.
        StockEntry.objects.filter(company=self.supplier, item=self.s_bolt, kind='opening').update(quantity=1300)
        self.po, self.order = self.accepted()  # signed in as Kaveri

    def post(self, **data):
        return self.client.post(f"/api/v1/sales-orders/{self.order['id']}/progress", data)

    def theirs(self):
        return self.ok(self.api('get', f"/purchase-orders/{self.po['id']}/progress"))

    def test_updates_and_photos_reach_the_customers_po(self):
        self.assertIn("Write an update", self.refused(self.post()))
        self.assertIn("stage from the list", self.refused(self.post(stage='painting')))
        self.ok(self.post(note='Bar cut; turning starts tomorrow.', stage='machining',
                          photo=SimpleUploadedFile('cut.png', png(), 'image/png')))
        mine = self.ok(self.api('get', f"/sales-orders/{self.order['id']}/progress"))
        self.assertEqual((mine['stage'], mine['can_post'], mine['updates'][0]['stage_label']), ('machining', True, 'Machining'))

        self.login(self.admin.user)
        theirs = self.theirs()
        self.assertEqual((theirs['available'], theirs['stage_label'], theirs['can_post']), (True, 'Machining', False))
        [update] = theirs['updates']
        self.assertEqual(update['note'], 'Bar cut; turning starts tomorrow.')
        self.assertEqual(self.client.get(update['photo_url']).status_code, 200)
        told = Notification.objects.get(user=self.admin.user, kind='order_progress')
        self.assertEqual((told.title, told.link), (f"Kaveri on {self.po['number']}: Machining", f"/purchase/orders/{self.po['id']}"))
        # Another company can see neither the progress nor the photo.
        _other, other_admin = make_organization("Godavari", "36GGGGG0000G1Z5", "admin@godavari.example")
        self.login(other_admin.user)
        self.assertEqual(self.api('get', f"/purchase-orders/{self.po['id']}/progress").status_code, 404)
        self.assertEqual(self.client.get(update['photo_url']).status_code, 404)

    def test_dispatch_and_receipt_move_the_stage_and_tracking_shows(self):
        self.ok(self.send(self.order, ['600', '250'], courier='Blue Dart', tracking_number='BD123456'))
        self.assertEqual(SalesOrder.objects.get(pk=self.order['id']).stage, 'confirmed')  # part sent
        dc = self.ok(self.send(self.order, ['400', '0']))
        self.assertEqual(SalesOrder.objects.get(pk=self.order['id']).stage, 'dispatched')
        shipment = self.ok(self.api('post', f"/dispatches/{dc['id']}/tracking", {'courier': 'VRL', 'tracking_number': 'VRL-99'}))
        self.assertEqual(shipment['tracking_number'], 'VRL-99')

        self.login(self.admin.user)
        theirs = self.theirs()
        self.assertEqual([(s['courier'], s['tracking_number']) for s in theirs['shipments']], [('Blue Dart', 'BD123456'), ('VRL', 'VRL-99')])
        self.assertEqual(theirs['stage'], 'dispatched')
        self.assertFalse(theirs['can_rate'])
        self.assertIn("once goods have come in", self.refused(self.api('post', f"/purchase-orders/{self.po['id']}/rating", {'stars': 5})))
        self.ok(self.receive(self.po, ['1000', '250']))
        self.assertEqual(self.theirs()['stage'], 'delivered')

    def test_only_the_supplier_posts(self):
        keeper = add_member(self.supplier, 'gate@kaveri.example', 'accounts')
        self.login(keeper.user)
        self.assertEqual(self.post(note='x').status_code, 400)
        self.login(self.admin.user)  # the buyer
        self.assertEqual(self.post(note='x').status_code, 404)


@STORAGE
class RatingTests(SalesTestCase):
    def test_rate_after_receipt_and_it_shows_in_discover(self):
        po, order = self.accepted()
        self.ok(self.send(order, ['800', '250']))
        self.login(self.admin.user)
        self.ok(self.receive(po, ['800', '250']))
        self.assertTrue(self.theirs(po)['can_rate'])
        self.assertIn("1 to 5", self.refused(self.api('post', f"/purchase-orders/{po['id']}/rating", {'stars': 6})))
        rated = self.ok(self.api('post', f"/purchase-orders/{po['id']}/rating", {'stars': 4, 'comment': 'On time, good finish'}))
        self.assertEqual((rated['rating']['stars'], rated['rating']['comment']), (4, 'On time, good finish'))
        self.ok(self.api('post', f"/purchase-orders/{po['id']}/rating", {'stars': 5}))  # changed, not added
        self.assertEqual(Notification.objects.filter(kind='rated').count(), 1)

        MarketplaceProfile.objects.create(company=self.supplier, about='Castings.')
        [row] = self.ok(self.api('get', '/marketplace/suppliers'))
        self.assertEqual((row['rating'], row['ratings']), (5.0, 1))
        self.as_supplier()
        profile = self.ok(self.api('get', '/organization/marketplace-profile'))
        self.assertEqual((profile['rating'], profile['recent_ratings'][0]['buyer']), (5.0, 'Vaigai'))

    def theirs(self, po):
        return self.ok(self.api('get', f"/purchase-orders/{po['id']}/progress"))

    def test_an_order_not_on_makesetu_has_no_progress(self):
        po = self.issued()
        theirs = self.ok(self.api('get', f"/purchase-orders/{po['id']}/progress"))
        self.assertEqual((theirs['available'], theirs['updates']), (False, []))


class ProductionMovesTheStageTests(SalesTestCase):
    """Kaveri (Growth) runs Vaigai's order as a job, makes the bolts on a work order and passes them through QC:
    each step moves the stage Vaigai sees, forward only."""
    supplier_plan = erp.GROWTH

    def test_release_production_and_qc_move_the_stage(self):
        from inventory.models import Item
        from jobs import services as jobs
        from organizations.models import Membership
        from production import services as production
        from production.models import BillOfMaterials, WorkOrder
        from quality import services as quality
        from quality.models import InspectionLot

        po, order = self.accepted()
        kaveri = Membership.objects.select_related('company', 'role', 'user').get(pk=self.supplier_admin.pk)
        Item.objects.filter(pk=self.s_bolt.pk).update(inspection_required=True)
        wire = Item.objects.create(company=self.supplier, code="KC-WIRE", name="Wire rod", kind="raw_material", unit="KGS",
                                   hsn_code="7213", gst_rate=18)
        StockEntry.objects.create(company=self.supplier, item=wire, warehouse=self.fs, kind='opening', quantity=100,
                                  rate=1, entry_date=timezone.localdate())
        production.save_bom(kaveri, BillOfMaterials(), {'item_id': self.s_bolt.pk, 'output_quantity': '1',
                                                        'components': [{'item_id': wire.pk, 'quantity': '0.05'}]})
        job = jobs.Job.objects.get(sales_order_id=order['id'])  # opened when the order was accepted
        wo = production.save_work_order(kaveri, WorkOrder(), {
            'item_id': self.s_bolt.pk, 'quantity': '200', 'source_warehouse_id': self.fs.pk, 'target_warehouse_id': self.fs.pk,
            'job_id': job.pk})
        stage = lambda: SalesOrder.objects.get(pk=order['id']).stage
        production.release(kaveri, wo)
        self.assertEqual(stage(), 'material_received')
        production.record(kaveri, {'work_order_id': wo.pk, 'quantity_produced': '200', 'entry_date': timezone.localdate()})
        self.assertEqual(stage(), 'machining')
        lot = InspectionLot.objects.get(production_entry__work_order=wo)
        quality.inspect(kaveri, lot, {'accepted': '195', 'rejected': '5', 'remarks': 'Thread gauge'})
        self.assertEqual(stage(), 'finishing_qc')
        notes = [u.note for u in SalesOrder.objects.get(pk=order['id']).updates.all()]
        self.assertIn("Through QC: 195 passed, 5 rejected", notes)
        # Releasing another work order later doesn't move it back.
        second = production.save_work_order(kaveri, WorkOrder(), {
            'item_id': self.s_bolt.pk, 'quantity': '10', 'source_warehouse_id': self.fs.pk, 'target_warehouse_id': self.fs.pk,
            'job_id': job.pk})
        production.release(kaveri, second)
        self.assertEqual(stage(), 'finishing_qc')
        self.assertTrue(Notification.objects.filter(user=self.admin.user, kind='order_progress').exists())
