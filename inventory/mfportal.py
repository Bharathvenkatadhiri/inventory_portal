"""Importing masters from an mfportal database (github.com/Bharathvenkatadhiri/mfportal).

mfportal's `portal` app has six tables. Its part masters become items and
its vendors become supplier partners. On Growth and Pro (job costing), its
customer purchase orders become jobs, their parts the job's lines, and
the vendor invoice transactions charged to them the job's costs (jobs
app); on Starter they're counted but not imported.

- Part master -> Item: code = part number (else the part master name),
  name = part name, a finished good counted in numbers; the raw material,
  shape, dimensions, density and weight go in its part details
  (inventory.PartSpec) and, as a sentence, in the description. An item
  whose code already exists is left alone, except that part details are
  added to it when it has none.
- Purchase order -> Job (number JOB-..., the mfportal name as the
  customer's PO number, its details as the title, due date, status from
  the project status, comments as notes). mfportal doesn't record the
  customer: pass one (customer=) to put on every job. Imported once: a job
  already imported from the same mfportal order is left alone.
- Part (on a purchase order) -> JobLine: item by part number, quantity,
  unit price (else total / quantity), quantity fulfilled, raw material kg.
- Vendor invoice transaction (on a purchase order) -> JobCost: an asset if
  marked so, material or labour if its invoice type says so, else vendor
  work; amount before GST (amount + other charges, else total - GST),
  the GST, hours and weight; the vendor (by GSTIN) and their invoice
  number from the vendor invoice.
- Vendor master -> supplier partner by GSTIN, through the usual partner
  flow (an off-network company is found from GST records and is active
  straight away). A vendor without a valid GSTIN, or one that's already a
  partner, is reported, not created.

read_database() reads the tables from an SQLite file or a PostgreSQL URL;
import_masters() writes; run() does both and returns a report.
"""
import re
import sqlite3
from decimal import Decimal, InvalidOperation

from django.db import transaction

TABLES = ['partmaster', 'vendormaster', 'purchaseorder', 'part', 'vendorinvoice', 'vendorinvoicetransaction']


def read_database(source, prefix='portal_'):
    """{table: [row dicts]} from an SQLite file path or a postgres:// URL."""
    if source.startswith(('postgres://', 'postgresql://')):
        import psycopg
        from psycopg.rows import dict_row

        connection = psycopg.connect(source, row_factory=dict_row)
        query = lambda table: connection.execute(f'SELECT * FROM "{prefix}{table}" ORDER BY id').fetchall()
    else:
        connection = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
        connection.row_factory = sqlite3.Row
        query = lambda table: [dict(r) for r in connection.execute(f'SELECT * FROM "{prefix}{table}" ORDER BY id')]
    try:
        out = {}
        for table in TABLES:
            try:
                out[table] = query(table)
            except Exception:  # a table the database doesn't have
                out[table] = None
                if not source.startswith(('postgres://', 'postgresql://')):
                    continue
                connection.rollback()
        return out
    finally:
        connection.close()


def _text(value):
    return ' '.join(str(value or '').split())


def _num(value):
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return number if number.is_finite() else None


def _fmt(value, unit):
    number = _num(value)
    return f"{number.normalize():f} {unit}" if number else ''


def describe_part(row):
    """'EN8 round bar · 40 mm dia × 120 mm long · 1.2 kg · density 7.85 g/cc'"""
    shape = ' '.join(p for p in (_text(row.get('raw_material')), _text(row.get('shape')).lower()) if p)
    size = ' × '.join(p for p in (
        _fmt(row.get('Diameter_mm'), 'mm dia'), _fmt(row.get('width_mm'), 'mm wide'),
        _fmt(row.get('thickness_mm'), 'mm thick'), _fmt(row.get('Length_mm'), 'mm long')) if p)
    weight = _fmt(row.get('weight_of_the_part_kg'), 'kg') or _fmt(row.get('weight_of_the_part_grams'), 'g')
    density = _fmt(row.get('Density_g_cc'), 'g/cc')
    parts = [shape, size, weight, f"density {density}" if density else '']
    name = _text(row.get('part_master_name'))
    return ' · '.join(p for p in parts if p) + (f" (mfportal part master {name})" if name else ' (from mfportal)')


def part_details(row):
    """PartSpec fields from a part master row."""
    grams = _num(row.get('weight_of_the_part_grams'))
    weight = _num(row.get('weight_of_the_part_kg'))
    if weight is None and grams is not None:
        weight = grams / 1000
    return {'raw_material': _text(row.get('raw_material')), 'shape': _text(row.get('shape')),
            'diameter_mm': _num(row.get('Diameter_mm')), 'width_mm': _num(row.get('width_mm')),
            'thickness_mm': _num(row.get('thickness_mm')), 'length_mm': _num(row.get('Length_mm')),
            'density_g_cc': _num(row.get('Density_g_cc')), 'finish_weight_kg': weight}


def _add_part_details(item, row):
    from . import services
    details = part_details(row)
    if not any(v not in (None, '') for v in details.values()) or services.part_spec(item):
        return
    try:
        services.save_part_spec(item, details)
    except services.InventoryError:
        pass  # a value out of range (e.g. density in kg/m³): the description still has it


def import_masters(company, user, data):
    """Writes items and supplier partners. Returns the report dict."""
    from organizations import partners

    from . import services
    from .models import Item

    report = {'items_created': [], 'items_skipped': [], 'vendors_connected': [], 'vendors_skipped': [], 'not_imported': {}}
    for row in data.get('partmaster') or []:
        code = _code(row)
        name = (_text(row.get('part_name')) or _text(row.get('part_master_name')) or code)[:200]
        existing = Item.objects.filter(company=company, code__iexact=code).first()
        if existing:
            report['items_skipped'].append(f"{code}: an item with this code already exists")
            _add_part_details(existing, row)
            continue
        try:
            item = services.save_item(company, user, Item(), {'code': code, 'name': name, 'kind': 'finished_good', 'unit': 'NOS',
                                                              'gst_rate': Decimal('18'), 'description': describe_part(row)})
            _add_part_details(item, row)
            report['items_created'].append(code)
        except services.InventoryError as exc:
            report['items_skipped'].append(f"{code}: {exc}")
    seen = set()
    for row in data.get('vendormaster') or []:
        label = _text(row.get('vendor_name')) or _text(row.get('vendor_master_name')) or f"vendor {row['id']}"
        gstin = re.sub(r'\s+', '', str(row.get('GST_number') or '')).upper()
        if not gstin:
            report['vendors_skipped'].append(f"{label}: no GSTIN; add them under Partners by hand")
            continue
        if gstin in seen:
            continue  # mfportal has a row per vendor part: one partner per GSTIN
        seen.add(gstin)
        try:
            with transaction.atomic():
                relationship, _sent = partners.connect(company, user, partners.SUPPLIER, gstin=gstin)
            other = relationship.supplier
            report['vendors_connected'].append(f"{other.name or other.legal_name} ({gstin})")
        except partners.PartnerError as exc:
            report['vendors_skipped'].append(f"{label} ({gstin}): {exc}")
    return report


def _code(row):
    return re.sub(r'\s+', '-', _text(row.get('part_number')) or _text(row.get('part_master_name')) or f"MF-{row['id']}").upper()[:40]


def _day(value):
    from datetime import date, datetime
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def _status(text):
    from jobs.models import Job
    text = _text(text).lower()
    if any(w in text for w in ('cancel', 'drop', 'lost')):
        return Job.Status.CANCELLED
    if any(w in text for w in ('complete', 'closed', 'deliver', 'done', 'finish')):
        return Job.Status.COMPLETED
    if any(w in text for w in ('progress', 'production', 'running', 'wip', 'started')):
        return Job.Status.IN_PROGRESS
    return Job.Status.OPEN


def _kind(row):
    from jobs.models import JobCost
    if row.get('is_asset'):
        return JobCost.Kind.ASSET
    kind = _text(row.get('Invoice_type')).lower()
    if 'material' in kind:
        return JobCost.Kind.MATERIAL
    if 'labour' in kind or 'labor' in kind:
        return JobCost.Kind.LABOUR
    return JobCost.Kind.VENDOR


def _amount(row):
    """Before GST: amount + other charges, else total - GST, else price."""
    gst = _num(row.get('GST_amount')) or Decimal('0')
    amount = _num(row.get('Amount'))
    if amount is not None:
        return amount + (_num(row.get('Other_charges')) or Decimal('0')), gst
    total = _num(row.get('Total'))
    if total is not None:
        return total - gst, gst
    return _num(row.get('Price')), gst


def import_jobs(company, user, data, customer=None):
    """mfportal's purchase orders, their parts and the costs charged to them, as jobs."""
    from django.utils import timezone

    from jobs.models import Job, JobCost, JobLine
    from organizations.models import BusinessRelationship
    from purchase.services import next_number

    from .models import Item

    report = {'jobs_created': [], 'jobs_skipped': [], 'costs_created': 0, 'costs_skipped': [], 'not_imported': {}}
    masters = {r['id']: r for r in data.get('partmaster') or []}
    vendors = {r['id']: r for r in data.get('vendormaster') or []}
    invoices = {r['id']: r for r in data.get('vendorinvoice') or []}
    items = {i.code.upper(): i for i in Item.objects.filter(company=company)}
    suppliers = {r.supplier.gstin.upper(): r.supplier for r in
                 BusinessRelationship.objects.filter(buyer=company).select_related('supplier') if r.supplier.gstin}
    parts_by_order, costs_by_order = {}, {}
    loose_parts = loose_costs = 0
    for row in data.get('part') or []:
        if row.get('purchase_order_id'):
            parts_by_order.setdefault(row['purchase_order_id'], []).append(row)
        else:
            loose_parts += 1
    for row in data.get('vendorinvoicetransaction') or []:
        if row.get('purchase_order_id'):
            costs_by_order.setdefault(row['purchase_order_id'], []).append(row)
        else:
            loose_costs += 1
    today = timezone.localdate()

    for order in data.get('purchaseorder') or []:
        source = f"mfportal purchase order {order['id']}"
        name = _text(order.get('purchase_order_name'))
        if Job.objects.filter(company=company, source=source).exists():
            report['jobs_skipped'].append(f"{name or source}: already imported")
            continue
        order_date = _day(order.get('createdDate')) or today
        notes = '\n'.join(p for p in (_text(order.get('Comments')), str(order.get('Detailed_comments') or '').strip()) if p)
        job = Job.objects.create(
            company=company, number=next_number(company, 'erp_job', 'JOB', order_date), customer=customer,
            title=(_text(order.get('purchase_order_details')) or name or f"mfportal order {order['id']}")[:200],
            customer_po_number=name[:80], order_date=order_date, due_date=_day(order.get('Delivery_due_date')),
            status=_status(order.get('project_status')), notes=notes, source=source, created_by=user)
        lines = {}
        for part in parts_by_order.get(order['id'], []):
            code = _code(part)
            master = masters.get(part.get('part_master_id'))
            item = items.get(code) or (items.get(_code(master)) if master else None)
            quantity = max(_num(part.get('Quantity')) or Decimal('0'), Decimal('0'))
            price = _num(part.get('unit_price'))
            if price is None:
                total = _num(part.get('Total_Price'))
                price = (total / quantity).quantize(Decimal('0.01')) if total and quantity else Decimal('0')
            lines[part['id']] = JobLine.objects.create(
                job=job, item=item, description=(_text(part.get('part_name')) or _text(part.get('part_number')) or code)[:255],
                quantity=quantity, unit_price=max(price, Decimal('0')),
                fulfilled_quantity=max(_num(part.get('Fulfilled_Quantity')) or Decimal('0'), Decimal('0')),
                material_kg=_num(part.get('Total_raw_Material_Weight_to_be_ordered_kg')))
        for row in costs_by_order.get(order['id'], []):
            amount, gst = _amount(row)
            label = _text(row.get('vendor_invoice_transaction_name')) or f"transaction {row['id']}"
            if not amount or amount <= 0:
                report['costs_skipped'].append(f"{name or source}, {label}: no amount")
                continue
            invoice = invoices.get(row.get('vendor_invoice_id')) or {}
            vendor_row = vendors.get(invoice.get('vendor_master_id')) or {}
            gstin = re.sub(r'\s+', '', str(vendor_row.get('GST_number') or '')).upper()
            vendor = suppliers.get(gstin) if gstin else None
            description = _text(row.get('Description')) or label
            if vendor is None and vendor_row:
                description = f"{description} ({_text(vendor_row.get('vendor_name')) or _text(vendor_row.get('vendor_master_name'))})"
            JobCost.objects.create(
                job=job, line=lines.get(row.get('part_id')), kind=_kind(row), vendor=vendor,
                cost_date=_day(row.get('Transaction_date')) or _day(invoice.get('Invoice_date')) or order_date,
                description=description[:255], reference=_text(invoice.get('vendor_invoice_number'))[:80],
                amount=amount, gst_amount=max(gst, Decimal('0')), production_hours=_num(row.get('Production_hours_today')),
                non_production_hours=_num(row.get('Non_prouction_hours')), weight_kg=_num(row.get('Weight_quantity')),
                source=f"mfportal transaction {row['id']}", created_by=user)
            report['costs_created'] += 1
        report['jobs_created'].append(f"{job.number} ({name or source})")
    if loose_parts:
        report['not_imported']['parts not on an order'] = loose_parts
    if loose_costs:
        report['not_imported']['vendor invoice lines not charged to an order'] = loose_costs
    return report


def run(company, user, source, dry_run=False, customer=None):
    data = read_database(source)
    missing = [t for t in ('partmaster', 'vendormaster') if data.get(t) is None]
    if len(missing) == 2:
        raise ValueError("That database has no mfportal tables (portal_partmaster, portal_vendormaster).")
    with transaction.atomic():
        report = import_masters(company, user, data)
        from jobs.services import available
        if available(company):
            jobs = import_jobs(company, user, data, customer)
            report.update({k: v for k, v in jobs.items() if k != 'not_imported'})
            report['not_imported'].update(jobs['not_imported'])
        else:
            for table in ('purchaseorder', 'part', 'vendorinvoice', 'vendorinvoicetransaction'):
                if data.get(table):
                    report['not_imported'][table] = len(data[table])
        if dry_run:
            transaction.set_rollback(True)
    report['dry_run'] = dry_run
    return report
