"""Items and quotations (phase 6), the item side: an item's category and
its part details (drawing, raw material, stock size, weights)."""
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile

from printouts.tests import STORAGE

from .tests import InventoryApiTestCase

SHAFT = {'code': 'GS-120', 'name': 'Gear shaft', 'kind': 'finished_good', 'unit': 'NOS', 'hsn_code': '8483', 'gst_rate': '18'}


class CategoryTests(InventoryApiTestCase):
    def test_category_filters_and_suggestions(self):
        shaft = self.item(**SHAFT, category='  Shafts ')
        self.assertEqual(shaft['category'], 'Shafts')
        self.item(category='Fasteners')
        self.assertEqual(self.ok(self.api('get', '/inventory/options'))['categories'], ['Fasteners', 'Shafts'])
        self.assertEqual([i['code'] for i in self.ok(self.api('get', '/items?category=shafts'))], ['GS-120'])
        # An update that leaves the category out keeps it.
        body = {k: v for k, v in SHAFT.items()}
        self.assertEqual(self.ok(self.api('put', f"/items/{shaft['id']}", {**body, 'name': 'Gear shaft 120'}))['category'], 'Shafts')
        self.assertEqual(self.ok(self.api('put', f"/items/{shaft['id']}", {**body, 'category': ''}))['category'], '')


class PartDetailsTests(InventoryApiTestCase):
    def setUp(self):
        super().setUp()
        self.shaft = self.item(**SHAFT)
        self.url = f"/items/{self.shaft['id']}/part-details"

    def test_part_details_and_the_raw_weight_worked_out(self):
        empty = self.ok(self.api('get', self.url))
        self.assertEqual((empty['drawing_number'], empty['estimated_raw_kg'], empty['editable']), ('', None, True))
        spec = self.ok(self.api('put', self.url, {
            'drawing_number': 'DRG-101', 'revision': 'B', 'raw_material': 'EN8', 'shape': 'Round bar',
            'diameter_mm': '40', 'length_mm': '120', 'density_g_cc': '7.85', 'finish_weight_kg': '0.95'}))
        self.assertEqual(Decimal(spec['estimated_raw_kg']), Decimal('1.1838'))
        # Fields left out keep their values.
        spec = self.ok(self.api('put', self.url, {'raw_weight_kg': '1.2'}))
        self.assertEqual((spec['drawing_number'], Decimal(spec['raw_weight_kg'])), ('DRG-101', Decimal('1.2')))
        [row] = self.ok(self.api('get', '/items?q=drg-101'))
        self.assertEqual(row['drawing'], 'DRG-101 rev B')

    def test_checks(self):
        self.assertIn("negative", self.refused(self.api('put', self.url, {'finish_weight_kg': '-1'})))
        self.assertIn("g/cc", self.refused(self.api('put', self.url, {'density_g_cc': '7850'})))
        service = self.item(code='SVC-1', name='Machining', kind='service', hsn_code='998898')
        self.assertIn("not services", self.refused(self.api('put', f"/items/{service['id']}/part-details", {'raw_material': 'EN8'})))

    @STORAGE
    def test_drawing_upload_download_and_remove(self):
        upload = SimpleUploadedFile('shaft.pdf', b'%PDF-1.4 drawing', content_type='application/pdf')
        response = self.client.post(f"/api/v1/items/{self.shaft['id']}/drawing", {'file': upload})
        spec = self.ok(response)
        self.assertEqual((spec['drawing_name'], spec['drawing_url']), ('shaft.pdf', f"/api/v1/items/{self.shaft['id']}/drawing"))
        download = self.client.get(spec['drawing_url'])
        self.assertEqual(b''.join(download.streaming_content), b'%PDF-1.4 drawing')
        self.assertEqual(self.ok(self.api('delete', f"/items/{self.shaft['id']}/drawing"))['drawing_url'], '')
        self.assertEqual(self.client.get(spec['drawing_url']).status_code, 404)
        bad = SimpleUploadedFile('run.exe', b'MZ', content_type='application/octet-stream')
        self.refused(self.client.post(f"/api/v1/items/{self.shaft['id']}/drawing", {'file': bad}))
