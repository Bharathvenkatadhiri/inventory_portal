"""Importing mfportal masters from an SQLite database."""
import io
from decimal import Decimal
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
        spec = gear.part_spec  # and as part details
        self.assertEqual((spec.raw_material, spec.shape, spec.diameter_mm, spec.length_mm, spec.finish_weight_kg),
                         ('EN8', 'Round', Decimal('40'), Decimal('120'), Decimal('1.18')))
        self.assertEqual(spec.estimated_raw_kg(), Decimal('1.1838'))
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


ORDERS = """CREATE TABLE portal_purchaseorder (id INTEGER PRIMARY KEY, "createdDate" TEXT, purchase_order_name TEXT,
    purchase_order_details TEXT, "Delivery_due_date" TEXT, project_status TEXT, "Comments" TEXT, "Detailed_comments" TEXT)"""
PARTS = """CREATE TABLE portal_part (id INTEGER PRIMARY KEY, part_master_id INTEGER, part_name TEXT, part_number TEXT,
    purchase_order_id INTEGER, "Quantity" REAL, unit_price REAL, "Total_Price" REAL, "Fulfilled_Quantity" REAL,
    "Total_raw_Material_Weight_to_be_ordered_kg" REAL)"""
INVOICES = """CREATE TABLE portal_vendorinvoice (id INTEGER PRIMARY KEY, vendor_master_id INTEGER, vendor_invoice_number TEXT,
    "Invoice_date" TEXT)"""
LINES = """CREATE TABLE portal_vendorinvoicetransaction (id INTEGER PRIMARY KEY, vendor_invoice_id INTEGER, purchase_order_id INTEGER,
    part_id INTEGER, vendor_invoice_transaction_name TEXT, "Description" TEXT, "Invoice_type" TEXT, is_asset INTEGER,
    "Amount" REAL, "Other_charges" REAL, "GST_amount" REAL, "Total" REAL, "Price" REAL, "Production_hours_today" REAL,
    "Non_prouction_hours" REAL, "Weight_quantity" REAL, "Transaction_date" TEXT)"""


class MfportalJobImportTests(MfportalImportTests):
    """On Growth: mfportal order PO-1 (100 gear shafts at ₹850, 40 flanges) with three costs becomes a job."""

    def setUp(self):
        super().setUp()
        from plans import erp
        self.company.erp_plan = erp.GROWTH
        self.company.save(update_fields=['erp_plan'])
        con = sqlite3.connect(self.db)
        con.execute("DROP TABLE portal_purchaseorder")
        for ddl in (ORDERS, PARTS, INVOICES, LINES):
            con.execute(ddl)
        con.execute('INSERT INTO portal_purchaseorder VALUES (1, \'2026-10-02 09:30:00\', \'TE/PO/88\', \'Gear shafts and flanges\', '
                    '\'2026-11-15\', \'In production\', \'Urgent\', NULL)')
        con.executemany("INSERT INTO portal_part VALUES (?,?,?,?,?,?,?,?,?,?)", [
            (1, 1, 'Gear shaft', 'GS 120', 1, 100, 850, None, 60, 240),
            (2, 2, 'Flange', None, 1, 40, None, 12000, 0, None),
            (3, None, 'Sample', 'X-1', None, 1, 10, None, 0, None)])  # on no order
        con.execute("INSERT INTO portal_vendorinvoice VALUES (1, 1, 'KC-INV-9', '2026-10-20')")
        con.executemany("INSERT INTO portal_vendorinvoicetransaction VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", [
            (1, 1, 1, 1, 'VIT-1', 'Turning', 'Service', 0, 20000, 500, 3690, None, None, 40, 4, None, '2026-10-18'),
            (2, None, 1, None, 'VIT-2', 'EN8 bar', 'Raw material', 0, None, None, 3456, 22656, None, None, None, 240, None),
            (3, None, 1, None, 'VIT-3', 'Fixture', 'Service', 1, 7500, None, 0, None, None, None, None, None, '2026-10-05'),
            (4, None, 1, None, 'VIT-4', 'Nothing', 'Service', 0, None, None, None, None, None, None, None, None, None),
            (5, None, None, None, 'VIT-5', 'Office', 'Service', 0, 100, None, 0, None, None, None, None, None, None)])
        con.commit()
        con.close()

    def test_parts_become_items_and_vendors_suppliers(self):
        pass  # covered on Starter above

    def test_orders_become_jobs_with_their_costs(self):
        from jobs.models import Job
        from jobs.services import sheet

        output = self.run_import()
        job = Job.objects.get(company=self.company)
        self.assertEqual((job.number[:4], job.customer_po_number, job.title, job.status, str(job.due_date), job.notes),
                         ('JOB-', 'TE/PO/88', 'Gear shafts and flanges', 'in_progress', '2026-11-15', 'Urgent'))
        lines = list(job.lines.order_by('id'))
        self.assertEqual([(l.item.code if l.item else None, l.quantity, l.unit_price, l.fulfilled_quantity) for l in lines],
                         [('GS-120', 100, 850, 60), ('PM-0002', 40, 300, 0)])
        costs = {c.description: c for c in job.costs.all()}
        turning = costs['Turning']
        self.assertEqual((turning.kind, turning.amount, turning.gst_amount, turning.reference, turning.vendor.gstin,
                          turning.production_hours, turning.line_id, str(turning.cost_date)),
                         ('vendor', 20500, 3690, 'KC-INV-9', '27AADCK5678M1Z3', 40, lines[0].pk, '2026-10-18'))
        self.assertEqual((costs['EN8 bar'].kind, costs['EN8 bar'].amount, costs['EN8 bar'].cost_date), ('material', 19200, job.order_date))
        self.assertEqual((costs['Fixture'].kind, costs['Fixture'].amount), ('asset', 7500))
        figures = sheet(job)
        self.assertEqual((figures['value'], figures['cost'], figures['margin']), (97000, 47200, 49800))
        self.assertIn("Jobs: 1 created with 3 costs, 0 skipped", output)
        self.assertIn("VIT-4: no amount", output)
        self.assertIn("1 parts not on an order, 1 vendor invoice lines not charged to an order", output)
        # Again: the job isn't imported twice.
        self.assertIn("TE/PO/88: already imported", self.run_import())
        self.assertEqual(Job.objects.filter(company=self.company).count(), 1)

    def test_customer_option(self):
        from accounts.models import Company
        from jobs.models import Job
        tejas = Company.objects.create(name='Tejas', legal_name='Tejas Pvt Ltd', gstin='36AAHCT9753L1Z4')
        with self.assertRaises(CommandError):
            self.run_import('--customer-gstin', '36AAHCT9753L1Z4')
        BusinessRelationship.objects.create(buyer=tejas, supplier=self.company, initiated_by=self.company, status='active')
        self.run_import('--customer-gstin', '36aahct9753l1z4')
        self.assertEqual(Job.objects.get(company=self.company).customer, tejas)
