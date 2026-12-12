"""Rebuilds docs/ERP_demo_data.xlsx from the seeded demo data.

    python manage.py seed_erp_demo --flush
    python manage.py export_demo_workbook                 # updates docs/ERP_demo_data.xlsx

The order-to-payment sheets (Part master, Sales orders, Sales invoices,
Purchase orders, Purchase bills, Bill lines, Purchase allocation, Payments)
and the Read Me are written from the database each time. The other sheets
(logins, organizations, partners, and the sheets of features hidden in this
release) are kept from the existing workbook as they are. Sheets for hidden
features get a grey tab and are listed in the Read Me.

Needs openpyxl (requirements-dev.txt). Only demo organizations are exported:
those with a member whose email ends in @demo.makesetu.test.
"""
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Sum

from accounts.models import Company
from finance import services as finance
from finance.models import Payment
from inventory.models import Item
from organizations.management.commands.seed_erp_demo import DEMO_DOMAIN, PASSWORD
from organizations.models import Membership
from purchase.models import PurchaseAllocation, PurchaseBill, PurchaseBillLine, PurchaseOrder
from sales.models import SalesInvoice, SalesOrder

DEFAULT_PATH = Path(settings.BASE_DIR) / 'docs' / 'ERP_demo_data.xlsx'
NAVY = '1F2A44'
GREY = 'A6A6A6'
ZERO = Decimal('0')

# Sheets kept from the existing workbook whose features are hidden in this release.
HIDDEN_SHEETS = {
    'Warehouses': 'inventory',
    'Stock': 'inventory',
    'Batches': 'inventory.batches',
    'Goods receipts': 'purchase.receipts',
    'Credit & debit notes': 'purchase.notes, sales.notes',
    'Costing': 'production.costing',
    'Jobs': 'production',
    'Quotations & RFQs': 'purchase.rfqs, sales.quotations',
    'Marketplace': 'settings.marketplace_profile, sales.find_work',
    'MSME suppliers': 'accounts.msme',
}
# Sheets this command replaces (old name -> removed before writing).
REPLACED = ['Items', 'Sales', 'Part master', 'Sales orders', 'Sales invoices', 'Purchase orders',
            'Purchase bills', 'Bill lines', 'Purchase allocation', 'Payments']
ORDER = ['Read Me', 'Logins', 'Organizations', 'Partners', 'Teams', 'Part master', 'Sales orders',
         'Sales invoices', 'Purchase orders', 'Purchase bills', 'Bill lines', 'Purchase allocation',
         'Payments', 'Messages & bell', 'GSTINs for sign-up', 'Test GSTINs']


def num(value):
    return float(value) if value is not None else None


def day(value):
    return value.isoformat() if value else None


def email(user):
    return user.email if user else None


def qty(value):
    value = Decimal(value or 0).normalize()
    return f"{value:f}"


class Command(BaseCommand):
    help = "Rebuilds docs/ERP_demo_data.xlsx (the order-to-payment sheets) from the seeded demo data."

    def add_arguments(self, parser):
        parser.add_argument('--path', default=str(DEFAULT_PATH), help="Workbook to update (default docs/ERP_demo_data.xlsx).")

    def handle(self, *args, path, **options):
        try:
            import openpyxl  # noqa: F401
        except ImportError as exc:
            raise CommandError("openpyxl isn't installed: pip install -r requirements-dev.txt") from exc
        from openpyxl import Workbook, load_workbook

        self.companies = Company.objects.filter(
            pk__in=Membership.objects.filter(user__email__endswith=f"@{DEMO_DOMAIN}").values('company'))
        if not self.companies.exists():
            raise CommandError("No demo data. Run: python manage.py seed_erp_demo --flush")

        path = Path(path)
        wb = load_workbook(path) if path.exists() else Workbook()
        for name in REPLACED + ['Read Me', 'Sheet']:
            if name in wb.sheetnames:
                del wb[name]

        self._part_master(wb)
        self._sales_orders(wb)
        self._sales_invoices(wb)
        self._purchase_orders(wb)
        self._purchase_bills(wb)
        self._bill_lines(wb)
        self._allocations(wb)
        self._payments(wb)
        self._read_me(wb)

        for name, ws in zip(wb.sheetnames, wb.worksheets):
            if name in HIDDEN_SHEETS:
                ws.sheet_properties.tabColor = GREY
        first = [n for n in ORDER if n in wb.sheetnames]
        rest = [n for n in wb.sheetnames if n not in first]
        wb._sheets = [wb[n] for n in first + rest]
        wb.active = 0
        wb.save(path)
        self.stdout.write(self.style.SUCCESS(f"Wrote {path}"))

    # --- writing ---------------------------------------------------------------

    def _sheet(self, wb, title, columns, rows, wrap=()):
        """columns: [(header, width)]; wrap: headers whose cells wrap."""
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter
        ws = wb.create_sheet(title)
        ws.append([h for h, _ in columns])
        for row in rows:
            ws.append(list(row))
        head_font, fill = Font(bold=True, color='FFFFFF', size=10), PatternFill('solid', fgColor=NAVY)
        for i, (header, width) in enumerate(columns, start=1):
            letter = get_column_letter(i)
            ws.column_dimensions[letter].width = width
            cell = ws.cell(1, i)
            cell.font, cell.fill = head_font, fill
            cell.alignment = Alignment(wrap_text=True, vertical='top')
            for r in range(2, ws.max_row + 1):
                c = ws.cell(r, i)
                c.font = Font(size=10)
                c.alignment = Alignment(vertical='top', wrap_text=header in wrap)
                if '(₹)' in header:
                    c.number_format = '#,##0.00'
                elif header == 'GST rate':
                    c.number_format = '0%'
        ws.freeze_panes = 'A2'
        ws.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{max(ws.max_row, 1)}"
        return ws

    # --- sheets ----------------------------------------------------------------

    def _part_master(self, wb):
        items = Item.objects.filter(company__in=self.companies).select_related('company').order_by('company__name', 'code')
        rows = [(i.company.name, i.code, i.name, i.get_kind_display(), i.unit, i.category, i.hsn_code,
                 num(i.gst_rate / 100), num(i.purchase_price), num(i.sale_price), i.get_tracking_display(),
                 'Yes' if i.is_active else 'No') for i in items]
        self._sheet(wb, 'Part master', [
            ('Organization', 22), ('Part code', 16), ('Part name', 38), ('Type', 16), ('Unit (UQC)', 9),
            ('Category', 16), ('HSN/SAC', 10), ('GST rate', 9), ('Purchase price (₹)', 13), ('Sale price (₹)', 13),
            ('Tracked (when Inventory is on)', 16), ('Active', 8)], rows)

    def _sales_orders(self, wb):
        orders = (SalesOrder.objects.filter(company__in=self.companies)
                  .select_related('company', 'customer', 'purchase_order').prefetch_related('lines__item')
                  .order_by('company__name', 'number'))
        invoiced = defaultdict(lambda: ZERO)
        for row in (SalesInvoice.objects.filter(order__in=orders).exclude(status=SalesInvoice.Status.CANCELLED)
                    .values('order_id').annotate(t=Sum('total'))):
            invoiced[row['order_id']] = row['t']
        material = defaultdict(lambda: ZERO)
        for row in PurchaseAllocation.objects.filter(sales_order__in=orders).values('sales_order_id').annotate(t=Sum('value')):
            material[row['sales_order_id']] = row['t']
        rows = []
        for o in orders:
            lines = '\n'.join(f"{qty(l.quantity)} {l.unit} {l.item.code} @ {l.rate:.2f}" for l in o.lines.all())
            their_po = o.customer_po_number or (o.purchase_order.number if o.purchase_order else '')
            rows.append((o.number, o.company.name, o.customer.name, o.get_status_display(), day(o.order_date),
                         day(o.delivery_date), their_po, o.po_name, lines, num(o.total), num(invoiced[o.pk]),
                         num(material[o.pk])))
        self._sheet(wb, 'Sales orders', [
            ('Sales order', 16), ('Seller', 22), ('Customer', 22), ('Status', 16), ('Order date', 11),
            ('Deliver by', 11), ('Their PO / enquiry', 22), ('PO name', 18), ('Parts (qty, part, rate)', 34),
            ('Total (₹)', 13), ('Invoiced (₹)', 13), ('Material allocated (₹)', 14)], rows,
            wrap={'Parts (qty, part, rate)'})

    def _sales_invoices(self, wb):
        invoices = (SalesInvoice.objects.filter(company__in=self.companies)
                    .select_related('company', 'customer', 'order').order_by('company__name', 'invoice_date', 'number'))
        rows = []
        for i in invoices:
            money = finance.balance(i)
            rows.append((i.number or '(draft)', i.company.name, i.customer.name, i.order.number, day(i.invoice_date),
                         day(i.due_date), i.get_status_display(), num(i.taxable_value), num(i.cgst), num(i.sgst),
                         num(i.igst), num(i.total), num(money['paid']), num(money['outstanding']),
                         money['payment_status_label']))
        self._sheet(wb, 'Sales invoices', [
            ('Invoice', 16), ('Seller', 22), ('Customer', 22), ('Sales order', 16), ('Invoice date', 11),
            ('Due date', 11), ('Status', 10), ('Taxable (₹)', 13), ('CGST (₹)', 11), ('SGST (₹)', 11),
            ('IGST (₹)', 11), ('Total (₹)', 13), ('Received (₹)', 13), ('Balance (₹)', 13), ('Payment', 16)], rows)

    def _purchase_orders(self, wb):
        orders = (PurchaseOrder.objects.filter(company__in=self.companies)
                  .select_related('company', 'supplier', 'ship_to', 'created_by', 'approved_by')
                  .prefetch_related('lines__item').order_by('company__name', 'number'))
        billed = defaultdict(lambda: ZERO)
        for row in (PurchaseBillLine.objects.filter(order_line__order__in=orders)
                    .exclude(bill__status=PurchaseBill.Status.CANCELLED)
                    .values('order_line_id').annotate(q=Sum('quantity'))):
            billed[row['order_line_id']] = row['q']
        rows = []
        for o in orders:
            lines, billed_text = [], []
            for l in o.lines.all():
                what = l.item.code if l.item else (l.description or 'free text')
                text = f"{qty(l.quantity)} {l.unit} {what} @ {l.rate:.2f}"
                if l.remarks:
                    text += f" ({l.remarks})"
                lines.append(text)
                billed_text.append(f"{qty(billed[l.pk])} {l.unit} {what}")
            free = all(l.item_id is None for l in o.lines.all())
            r = len(rows) + 2
            rows.append((o.number, o.company.name, o.supplier.name, o.get_status_display(), day(o.order_date),
                         day(o.expected_date), o.ship_to.name if o.ship_to else '', 'Free text' if free else 'Part master',
                         '\n'.join(lines), '\n'.join(billed_text), num(o.taxable_value), num(o.cgst), num(o.sgst),
                         num(o.igst), f"=SUM(K{r}:N{r})", email(o.created_by), email(o.approved_by)))
        self._sheet(wb, 'Purchase orders', [
            ('PO number', 17), ('Buyer', 20), ('Supplier', 20), ('Status', 16), ('Order date', 11),
            ('Expected by', 11), ('Deliver to', 18), ('Lines from', 12), ('Lines (qty, item or description, rate)', 42),
            ('Billed so far', 28), ('Taxable (₹)', 13), ('CGST (₹)', 11), ('SGST (₹)', 11), ('IGST (₹)', 11),
            ('Total before rounding (₹)', 15), ('Raised by', 32), ('Approved by', 32)], rows,
            wrap={'Lines (qty, item or description, rate)', 'Billed so far'})

    def _bills(self):
        return (PurchaseBill.objects.filter(company__in=self.companies)
                .select_related('company', 'supplier', 'order', 'created_by').order_by('company__name', 'number'))

    def _purchase_bills(self, wb):
        rows = []
        for b in self._bills():
            money = finance.balance(b)
            r = len(rows) + 2
            rows.append((b.number, b.company.name, b.supplier.name, b.supplier_invoice_number, day(b.invoice_date),
                         day(b.due_date), b.order.number if b.order else 'No PO', b.get_status_display(),
                         num(b.taxable_value), num(b.cgst), num(b.sgst), num(b.igst), f"=SUM(I{r}:L{r})",
                         num(b.tds_amount), num(money['paid']), num(money['outstanding']),
                         money['payment_status_label'], email(b.created_by)))
        self._sheet(wb, 'Purchase bills', [
            ('Bill number', 17), ('Organization', 22), ('Supplier', 20), ("Supplier's invoice", 16),
            ('Invoice date', 12), ('Due date', 12), ('Against PO', 15), ('Status', 12), ('Taxable (₹)', 13),
            ('CGST (₹)', 11), ('SGST (₹)', 11), ('IGST (₹)', 11), ('Total before rounding (₹)', 15),
            ('TDS (₹)', 11), ('Paid (₹)', 13), ('Balance (₹)', 13), ('Payment', 16), ('Entered by', 34)], rows)

    def _bill_lines(self, wb):
        lines = (PurchaseBillLine.objects.filter(bill__in=self._bills())
                 .select_related('bill__company', 'bill__supplier', 'item')
                 .annotate(allocated=Sum('allocations__quantity'))
                 .order_by('bill__company__name', 'bill__number', 'position', 'id'))
        rows = []
        for l in lines:
            r = len(rows) + 2
            direct = l.line_type == PurchaseBillLine.LineType.DIRECT
            rows.append((l.bill.number, l.bill.company.name, l.bill.supplier.name, l.bill.supplier_invoice_number,
                         l.get_line_type_display(), l.item.code if l.item else '', l.description or (l.item.name if l.item else ''),
                         num(l.quantity), l.unit or (l.item.unit if l.item else ''), num(l.rate), num(l.gst_rate / 100),
                         num(l.taxable_value), num(l.allocated or ZERO) if direct else None,
                         f"=H{r}-M{r}" if direct else 'n/a (not Direct)'))
        self._sheet(wb, 'Bill lines', [
            ('Bill number', 17), ('Organization', 22), ('Supplier', 20), ("Supplier's invoice", 16), ('Line type', 10),
            ('Part master item', 14), ('Description', 30), ('Quantity', 10), ('Unit', 7), ('Rate (₹)', 11),
            ('GST rate', 9), ('Taxable (₹)', 13), ('Allocated qty', 11), ('Left to allocate', 14)], rows)

    def _allocations(self, wb):
        allocations = (PurchaseAllocation.objects.filter(company__in=self.companies)
                       .select_related('company', 'bill_line__bill__supplier', 'bill_line__item', 'sales_order__customer',
                                       'sales_order_line__item', 'created_by')
                       .order_by('company__name', 'allocated_on', 'id'))
        rows = []
        for a in allocations:
            line, so = a.bill_line, a.sales_order
            r = len(rows) + 2
            rows.append((a.company.name, line.bill.number, line.bill.supplier.name, line.bill.supplier_invoice_number,
                         line.item.code if line.item else '', line.description or (line.item.name if line.item else ''),
                         so.number, so.customer.name, a.sales_order_line.item.code, a.sales_order_line.item.name,
                         num(a.quantity), line.unit or (line.item.unit if line.item else ''), num(line.rate),
                         f"=K{r}*M{r}", day(a.allocated_on), a.notes, email(a.created_by)))
        self._sheet(wb, 'Purchase allocation', [
            ('Organization', 22), ('Bill number', 16), ('Supplier', 20), ("Supplier's invoice", 16),
            ('Material', 12), ('Material name', 24), ('Sales order', 16), ('Customer', 20), ('SO part', 14),
            ('SO part name', 26), ('Quantity', 10), ('Unit', 7), ('Bill rate (₹)', 11), ('Value (₹)', 13),
            ('Allocated on', 12), ('Notes', 24), ('By', 32)], rows)

    def _payments(self, wb):
        payments = (Payment.objects.filter(company__in=self.companies)
                    .select_related('company', 'party', 'sales_order', 'purchase_order')
                    .prefetch_related('allocations__sales_invoice', 'allocations__purchase_bill')
                    .order_by('company__name', 'payment_date', 'number'))
        rows = []
        for p in payments:
            settled = '\n'.join(
                f"{(a.sales_invoice or a.purchase_bill).number if (a.sales_invoice or a.purchase_bill) else '?'}"
                f"{' (' + a.purchase_bill.supplier_invoice_number + ')' if a.purchase_bill else ''}: {a.amount:.2f}"
                for a in p.allocations.all())
            rows.append((p.number, p.company.name, p.get_direction_display(), p.party.name, day(p.payment_date),
                         p.get_mode_display(), p.reference, num(p.amount),
                         p.sales_order.number if p.sales_order else '', p.purchase_order.number if p.purchase_order else '',
                         settled, p.get_status_display()))
        self._sheet(wb, 'Payments', [
            ('Number', 15), ('Organization', 22), ('Direction', 22), ('Party', 22), ('Date', 11), ('Mode', 26),
            ('UTR / reference', 22), ('Amount (₹)', 13), ('Sales order', 15), ('Purchase order', 15),
            ('Settled against', 34), ('Status', 10)], rows, wrap={'Settled against'})

    def _read_me(self, wb):
        from openpyxl.styles import Alignment, Font
        ws = wb.create_sheet('Read Me', 0)
        hidden = sorted(n for n in HIDDEN_SHEETS if n in wb.sheetnames)
        lines = [
            ('MakeSetu ERP demo data', 'title'),
            ('Local dev database only (seeded by: python manage.py seed_erp_demo). Order to payment (v2): the focused menu.', ''),
            ('Rebuilt by: python manage.py export_demo_workbook (run it after reseeding).', ''),
            (None, ''),
            ('Password for every demo login', 'head'),
            (PASSWORD, ''),
            ('Start as arjun@demo.makesetu.test (Org Admin, Sri Lakshmi Precision). The full list is on Logins and in docs/DEMO_LOGINS.md.', ''),
            (None, ''),
            ('Sheets for the focused menu (refreshed from the database)', 'head'),
            ('Part master: every part and material (the Items list under its business name).', ''),
            ('Sales orders: customer POs entered as sales orders, with what is invoiced and the material allocated to them.', ''),
            ('Sales invoices: each invoice with its sales order, what has been received and the balance.', ''),
            ('Purchase orders: optional POs; free-text lines; billed so far; statuses Issued, Partly billed, Billed.', ''),
            ('Purchase bills: bills with or without a PO, TDS, paid and balance, payment status.', ''),
            ('Bill lines: each bill line with its line type (Direct, Overhead, Asset), its Part master item and how much is left to allocate.', ''),
            ('Purchase allocation: Direct bill lines traced to sales order parts; value = quantity x the bill line rate.', ''),
            ('Payments: money received (always with its sales order) and paid (optionally with its purchase order), and what each settled.', ''),
            (None, ''),
            ('Other sheets (kept as they were)', 'head'),
            ('Logins, Organizations, Partners, Teams: the demo people and companies.', ''),
            ('Messages & bell, GSTINs for sign-up, Test GSTINs: still used in this release.', ''),
            (f"Grey tabs are for features hidden in this release, kept for a later phase: {', '.join(hidden)}." if hidden else None, ''),
            ('Their data is still seeded, but the screens are hidden; see docs/hidden-features.md.', ''),
            (None, ''),
            ('Things to try', 'head'),
            ("Purchase allocation: sign in as arjun@ and open Purchase allocation. Kaveri's bill KC/2627/1442 has Aluminium allocated to three SO parts and Steel rod left to allocate.", ''),
            ('Enter a bill: Purchase -> Bills -> Enter a bill. Try a Direct line without a Part master item (blocked), then an Overhead line (no item needed).', ''),
            ("Material cost: open the Tejas sales order for their PO TEJ/PO/2627/0411 to see the material allocated per part.", ''),
            ('Payments: Accounts -> Receivables -> Record receipt (needs a sales order); Accounts -> Payables -> Pay (PO optional).', ''),
            ('Free-text PO: Purchase -> Purchase orders -> the order to Kaveri Castings; Enter bill pre-fills it.', ''),
            ("Supplier's view: sign in as nikhil@ (Kaveri) to see the same PO and bill from the other side.", ''),
            ("Approvals: sign in as priya@ (Purchase Manager), open Karthik's order to Malabar Automation and approve it.", ''),
            ("Malabar Automation's trial has lapsed, so it is read-only. Tejas Electronics' renewal failed and it is in its grace period.", ''),
            ('Re-seed from scratch: python manage.py seed_erp_demo --flush, then python manage.py export_demo_workbook.', ''),
            ('All companies, people and GSTINs here are fictional.', ''),
        ]
        for text, kind in lines:
            ws.append([text])
            cell = ws.cell(ws.max_row, 1)
            cell.font = Font(bold=True, size=16, color=NAVY) if kind == 'title' else Font(bold=True, size=11) if kind == 'head' else Font(size=10)
            cell.alignment = Alignment(wrap_text=True, vertical='top')
        ws.column_dimensions['A'].width = 130
