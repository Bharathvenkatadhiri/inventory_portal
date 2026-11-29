"""Importing mfportal masters from an SQLite database."""
import io
import sqlite3
import tempfile
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from organizations.models import BusinessRelationship
from organizations.tests import GSTIN, make_organization

from .models import Item

PARTMASTER = """CREATE TABLE portal_partmaster (id INTEGER PRIMARY KEY, part_master_name TEXT, part_name TEXT, part_number TEXT,
    raw_material TEXT, shape TEXT, "Diameter_mm" REAL, "Length_mm" REAL, width_mm REAL, thickness_mm REAL,
    weight_of_the_part_kg REAL, weight_of_the_part_grams REAL, "Density_g_cc" REAL)"""
VENDORS = """CREATE TABLE portal_vendormaster (id INTEGER PRIMARY KEY, vendor_master_name TEXT, vendor_name TEXT, part_number TEXT,
    "Address" TEXT, "GST_number" TEXT)"""


class MfportalImportTests(TestCase):
    def setUp(self):
        self.company, self.admin = make_organization("Vaigai", GSTIN, "admin@vaigai.example")
        self.dir = tempfile.TemporaryDirectory()
        self.db = str(Path(self.dir.name) / 'mfportal.sqlite3')
        con = sqlite3.connect(self.db)
        con.execute(PARTMASTER)
        con.execute(VENDORS)
        con.execute("CREATE TABLE portal_purchaseorder (id INTEGER PRIMARY KEY, purchase_order_name TEXT)")
        con.executemany("INSERT INTO portal_partmaster (id, part_master_name, part_name, part_number, raw_material, shape, \"Diameter_mm\", "
                        "\"Length_mm\", weight_of_the_part_kg, \"Density_g_cc\") VALUES (?,?,?,?,?,?,?,?,?,?)", [
                            (1, 'PM-0001', 'Gear shaft', 'gs 120', 'EN8', 'Round', 40, 120, 1.18, 7.85),
                            (2, 'PM-0002', 'Flange', None, 'SS304', 'Plate', None, None, 0.6, None),
                        ])
        con.executemany('INSERT INTO portal_vendormaster (id, vendor_name, "GST_number", part_number) VALUES (?,?,?,?)', [
            (1, 'Kaveri Castings', '27AADCK5678M1Z3', 'GS 120'), (2, 'Kaveri Castings', '27AADCK5678M1Z3', 'Flange'),
            (3, 'Local turner', None, None)])
        con.execute("INSERT INTO portal_purchaseorder (id, purchase_order_name) VALUES (1, 'PO-1')")
        con.commit()
        con.close()

    def tearDown(self):
        self.dir.cleanup()

    def run_import(self, *extra):
        out = io.StringIO()
        call_command('import_mfportal', self.db, '--gstin', GSTIN, '--user', 'admin@vaigai.example', *extra, stdout=out)
        return out.getvalue()

    def test_parts_become_items_and_vendors_suppliers(self):
        output = self.run_import()
        gear = Item.objects.get(company=self.company, code='GS-120')
        self.assertEqual((gear.name, gear.kind, gear.unit), ('Gear shaft', 'finished_good', 'NOS'))
        self.assertIn('EN8 round · 40 mm dia × 120 mm long · 1.18 kg · density 7.85 g/cc', gear.description)
        self.assertTrue(Item.objects.filter(company=self.company, code='PM-0002').exists())
        [rel] = BusinessRelationship.objects.filter(buyer=self.company)
        self.assertEqual((rel.supplier.gstin, rel.status), ('27AADCK5678M1Z3', 'active'))
        self.assertIn("Local turner: no GSTIN", output)
        self.assertIn("1 purchaseorder", output)
        # Running it again changes nothing.
        output = self.run_import()
        self.assertIn("Items: 0 created, 2 skipped", output)
        self.assertEqual(Item.objects.filter(company=self.company).count(), 2)

    def test_dry_run_and_checks(self):
        self.assertIn("dry run", self.run_import('--dry-run'))
        self.assertFalse(Item.objects.filter(company=self.company).exists())
        with self.assertRaises(CommandError):
            call_command('import_mfportal', self.db, '--gstin', GSTIN, '--user', 'nobody@example.com', stdout=io.StringIO())
        empty = str(Path(self.dir.name) / 'empty.sqlite3')
        sqlite3.connect(empty).close()
        with self.assertRaises(CommandError):
            call_command('import_mfportal', empty, '--gstin', GSTIN, '--user', 'admin@vaigai.example', stdout=io.StringIO())
