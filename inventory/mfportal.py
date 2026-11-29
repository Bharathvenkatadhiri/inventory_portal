"""Importing masters from an mfportal database (github.com/Bharathvenkatadhiri/mfportal).

mfportal's `portal` app has six tables. Its part masters become items and
its vendors become supplier partners; its purchase orders, parts, vendor
invoices and their transactions are counted but not imported (they're
job costing against customer orders, which don't record the customer).

- Part master -> Item: code = part number (else the part master name),
  name = part name, a finished good counted in numbers; the raw material,
  shape, dimensions, density and weight go in the description. An item
  whose code already exists is left alone.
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


def import_masters(company, user, data):
    """Writes items and supplier partners. Returns the report dict."""
    from organizations import partners

    from . import services
    from .models import Item

    report = {'items_created': [], 'items_skipped': [], 'vendors_connected': [], 'vendors_skipped': [], 'not_imported': {}}
    for row in data.get('partmaster') or []:
        code = re.sub(r'\s+', '-', _text(row.get('part_number')) or _text(row.get('part_master_name')) or f"MF-{row['id']}").upper()[:40]
        name = (_text(row.get('part_name')) or _text(row.get('part_master_name')) or code)[:200]
        if Item.objects.filter(company=company, code__iexact=code).exists():
            report['items_skipped'].append(f"{code}: an item with this code already exists")
            continue
        try:
            services.save_item(company, user, Item(), {'code': code, 'name': name, 'kind': 'finished_good', 'unit': 'NOS',
                                                       'gst_rate': Decimal('18'), 'description': describe_part(row)})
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
    for table in ('purchaseorder', 'part', 'vendorinvoice', 'vendorinvoicetransaction'):
        if data.get(table):
            report['not_imported'][table] = len(data[table])
    return report


def run(company, user, source, dry_run=False):
    data = read_database(source)
    missing = [t for t in ('partmaster', 'vendormaster') if data.get(t) is None]
    if len(missing) == 2:
        raise ValueError("That database has no mfportal tables (portal_partmaster, portal_vendormaster).")
    with transaction.atomic():
        report = import_masters(company, user, data)
        if dry_run:
            transaction.set_rollback(True)
    report['dry_run'] = dry_run
    return report
