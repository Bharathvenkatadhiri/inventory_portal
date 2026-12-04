"""Settings → Names and sources: where documents come from (channels), how
the company names its customer POs, and the fields it adds to them.

PO name formats use these tokens, e.g. {MON}-OPN{n} gives DEC-OPN9:
  {n} the running number ({n:3} pads it: 009)   {MON} DEC   {MM} 12
  {YYYY} 2026   {YY} 26   {FY} 2627 (April to March)   {CUST} the customer's code
The running number can restart each month. The ERP's own order numbers and
GST invoice numbers are separate and never change.
"""
import re
from datetime import date
from decimal import Decimal, InvalidOperation

from django.db import transaction

from .models import Channel, CustomField, DocumentName

CUSTOMER_PO = DocumentName.Document.CUSTOMER_PO
BUILT_IN = (('Email', Channel.AsksFor.EMAIL, Channel.Direction.BOTH), ('Phone', Channel.AsksFor.PHONE, Channel.Direction.BOTH),
            ('MakeSetu', Channel.AsksFor.PARTNER, Channel.Direction.BOTH),
            ('With the goods', Channel.AsksFor.NOTE, Channel.Direction.OUT))
MAKESETU = 'MakeSetu'
MAX_CHANNELS = 30
MAX_FIELDS = 20
MAX_CHOICES = 50
TOKEN = re.compile(r'\{([A-Za-z]+)(?::(\d))?\}')
TOKENS = {'n', 'MON', 'MM', 'YYYY', 'YY', 'FY', 'CUST'}


class NamingError(ValueError):
    """A setting or value that isn't allowed; the message says why."""


# --- Channels ---------------------------------------------------------------------------

def ensure_channels(company):
    """Email, Phone and MakeSetu, for every company (added on first use)."""
    have = set(Channel.objects.filter(company=company, built_in=True).values_list('name', flat=True))
    for name, asks_for, direction in BUILT_IN:
        if name not in have:
            channel, made = Channel.objects.get_or_create(company=company, name=name,
                                                          defaults={'asks_for': asks_for, 'direction': direction, 'built_in': True})
            if not made and not channel.built_in:  # a company's own source of the same name becomes the built-in one
                channel.built_in, channel.is_active = True, True
                channel.save(update_fields=['built_in', 'is_active', 'updated_at'])


def channels(company, direction=None, active_only=False):
    ensure_channels(company)
    rows = Channel.objects.filter(company=company)
    if direction:
        rows = rows.filter(direction__in=[direction, Channel.Direction.BOTH])
    if active_only:
        rows = rows.filter(is_active=True)
    return rows


def makesetu(company):
    ensure_channels(company)
    return Channel.objects.get(company=company, name=MAKESETU, built_in=True)


def channel_for(company, channel_id, direction=Channel.Direction.IN):
    """An active channel of the company's, or None for no channel."""
    if not channel_id:
        return None
    channel = channels(company, direction, active_only=True).filter(pk=channel_id).first()
    if channel is None:
        raise NamingError("Choose one of your sources.")
    return channel


def save_channel(company, channel, data):
    name = ' '.join((data.get('name') or channel.name or '').split())[:40]
    if channel.built_in:
        if name != channel.name or data.get('is_active') is False:
            raise NamingError(f"{channel.name} is built in: it can't be renamed or switched off.")
        return channel
    if not name:
        raise NamingError("Name the source, e.g. WhatsApp.")
    if Channel.objects.filter(company=company, name__iexact=name).exclude(pk=channel.pk).exists():
        raise NamingError(f"You already have a source called {name}.")
    if channel.pk is None and Channel.objects.filter(company=company).count() >= MAX_CHANNELS:
        raise NamingError(f"A company can have up to {MAX_CHANNELS} sources.")
    asks_for = data.get('asks_for') or channel.asks_for
    direction = data.get('direction') or channel.direction
    if asks_for not in Channel.AsksFor.values:
        raise NamingError("Choose what the source asks for.")
    if direction not in Channel.Direction.values:
        raise NamingError("Choose whether documents come in, go out or both.")
    channel.company, channel.name, channel.asks_for, channel.direction = company, name, asks_for, direction
    if data.get('is_active') is not None:
        channel.is_active = bool(data['is_active'])
    channel.save()
    return channel


# --- Sent via / to (outgoing documents) ------------------------------------------------------

def record_sent(company, document, data, counterparty):
    """How an outgoing document (purchase order, invoice, challan) went, and
    to whom. Recorded only: nothing is sent from here. MakeSetu only when the
    other company works on MakeSetu."""
    from django.core.exceptions import ValidationError
    from django.core.validators import validate_email
    from django.utils import timezone
    from .partners import on_network
    channel = channel_for(company, data.get('sent_via_id'), Channel.Direction.OUT)
    sent_to = ' '.join((data.get('sent_to') or '').split())[:200]
    if channel is None:
        document.sent_via, document.sent_to, document.sent_at = None, '', None
        return document
    if channel.built_in and channel.name == MAKESETU:
        if not on_network(counterparty):
            raise NamingError(f"{counterparty.name or counterparty.legal_name} isn't on MakeSetu: choose another way.")
        sent_to = sent_to or (counterparty.name or counterparty.legal_name or '')[:200]
    elif channel.asks_for == Channel.AsksFor.EMAIL:
        try:
            validate_email(sent_to)
        except ValidationError:
            raise NamingError("Enter the email address it was sent to.")
    elif channel.asks_for == Channel.AsksFor.PHONE and not sent_to:
        raise NamingError("Enter the phone number it was sent to.")
    document.sent_via, document.sent_to = channel, sent_to
    document.sent_at = data.get('sent_at') or timezone.now()
    return document


def sent_on_makesetu(company, document, counterparty):
    """A document the other company sees on MakeSetu (an issued PO, a posted
    invoice) went via MakeSetu, unless someone already recorded otherwise."""
    from django.utils import timezone
    from .partners import on_network
    if document.sent_via_id or not on_network(counterparty):
        return False
    document.sent_via = makesetu(company)
    document.sent_to = (counterparty.name or counterparty.legal_name or '')[:200]
    document.sent_at = timezone.now()
    return True


def sent_out(document):
    return {'sent_via_id': document.sent_via_id, 'sent_via': document.sent_via.name if document.sent_via_id else '',
            'sent_to': document.sent_to, 'sent_at': document.sent_at}


# --- PO names ----------------------------------------------------------------------------

def setting(company, document=CUSTOMER_PO):
    return DocumentName.objects.get_or_create(company=company, document=document)[0]


def check_format(fmt):
    fmt = (fmt or '').strip()
    if not fmt:
        return ''
    if len(fmt) > 80:
        raise NamingError("Keep the format under 80 characters.")
    tokens = [m.group(1) for m in TOKEN.finditer(fmt)]
    unknown = [t for t in tokens if t not in TOKENS]
    if unknown:
        raise NamingError(f"{{{unknown[0]}}} isn't a token. Use {{n}}, {{MON}}, {{MM}}, {{YYYY}}, {{YY}}, {{FY}} or {{CUST}}.")
    if tokens.count('n') != 1:
        raise NamingError("Put the running number {n} in the format once, e.g. {MON}-OPN{n}.")
    if re.search(r'[{}]', TOKEN.sub('', fmt)):
        raise NamingError("Check the braces: tokens look like {MON} or {n:3}.")
    return fmt


def _period(on):
    return f"{on:%Y-%m}"


def _fy(on):
    start = on.year if on.month >= 4 else on.year - 1
    return f"{start % 100:02d}{(start + 1) % 100:02d}"


def render(fmt, number, on, customer_code=''):
    def token(m):
        name, pad = m.group(1), m.group(2)
        if name == 'n':
            return str(number).zfill(int(pad)) if pad else str(number)
        return {'MON': f"{on:%b}".upper(), 'MM': f"{on:%m}", 'YYYY': f"{on:%Y}", 'YY': f"{on:%y}", 'FY': _fy(on),
                'CUST': (customer_code or '').upper()}[name]
    return TOKEN.sub(token, fmt)[:60]


def _number_for(doc_name, on):
    if doc_name.reset_monthly and doc_name.period != _period(on):
        return 1
    return doc_name.next_number


def customer_code(company, customer):
    from .models import BusinessRelationship
    if customer is None:
        return ''
    code = (BusinessRelationship.objects.filter(supplier=company, buyer=customer)
            .values_list('customer_code', flat=True).first())
    return code or ''


def _taken(company, name, exclude_pk=None):
    from sales.models import SalesOrder
    return SalesOrder.objects.filter(company=company, po_name__iexact=name).exclude(pk=exclude_pk).exists()


def suggest(company, customer=None, on=None):
    """The next PO name, without using it up; '' when the company has no format."""
    doc_name = setting(company)
    if not doc_name.format:
        return ''
    on = on or date.today()
    number, code = _number_for(doc_name, on), customer_code(company, customer)
    for _ in range(1000):
        name = render(doc_name.format, number, on, code)
        if not _taken(company, name):
            return name
        number += 1
    return name


@transaction.atomic
def name_order(order, typed, on):
    """Sets order.po_name. With a format, a blank name (or the suggested
    one) takes the next name in the series; a name typed by hand is kept if
    the company allows it. Without a format, the name is whatever was typed.
    Names are unique within the company."""
    company = order.company
    typed = ' '.join((typed or '').split())[:60]
    if order.po_name and typed == order.po_name:
        return  # unchanged
    doc_name = DocumentName.objects.select_for_update().filter(company=company, document=CUSTOMER_PO).first()
    if doc_name is None or not doc_name.format:
        if typed and _taken(company, typed, order.pk):
            raise NamingError(f"Another order is already called {typed}.")
        order.po_name = typed
        return
    code = customer_code(company, order.customer)
    number = _number_for(doc_name, on)
    generated = render(doc_name.format, number, on, code)
    while _taken(company, generated, order.pk):
        number += 1
        generated = render(doc_name.format, number, on, code)
    if typed and typed.lower() != generated.lower():
        if not doc_name.allow_override:
            raise NamingError(f"Your company names customer POs automatically: the next one is {generated}.")
        if _taken(company, typed, order.pk):
            raise NamingError(f"Another order is already called {typed}.")
        order.po_name = typed
        return
    order.po_name = generated
    doc_name.next_number, doc_name.period = number + 1, _period(on)
    doc_name.save(update_fields=['next_number', 'period', 'updated_at'])


def save_setting(company, data):
    doc_name = setting(company)
    if 'format' in data:
        doc_name.format = check_format(data['format'])
    if data.get('next_number') is not None:
        if int(data['next_number']) < 1:
            raise NamingError("The next number must be 1 or more.")
        doc_name.next_number = int(data['next_number'])
        doc_name.period = _period(date.today())
    for field in ('reset_monthly', 'allow_override'):
        if data.get(field) is not None:
            setattr(doc_name, field, bool(data[field]))
    doc_name.save()
    return doc_name


# --- The company's own fields -------------------------------------------------------------

def fields(company, document=CUSTOMER_PO):
    return CustomField.objects.filter(company=company, document=document)


def save_field(company, field, data):
    name = ' '.join((data.get('name') or '').split())[:40]
    if not name:
        raise NamingError("Name the field, e.g. Project.")
    if CustomField.objects.filter(company=company, document=field.document or CUSTOMER_PO, name__iexact=name).exclude(pk=field.pk).exists():
        raise NamingError(f"There's already a field called {name}.")
    if field.pk is None and fields(company).count() >= MAX_FIELDS:
        raise NamingError(f"Up to {MAX_FIELDS} fields can be added.")
    kind = data.get('kind') or field.kind
    if kind not in CustomField.Kind.values:
        raise NamingError("Choose text, number, date or list.")
    choices = []
    if kind == CustomField.Kind.LIST:
        for c in data.get('choices') or []:
            c = ' '.join(str(c).split())[:60]
            if c and c not in choices:
                choices.append(c)
        if not choices:
            raise NamingError("Give the list at least one choice.")
        if len(choices) > MAX_CHOICES:
            raise NamingError(f"A list can have up to {MAX_CHOICES} choices.")
    field.company, field.document = company, field.document or CUSTOMER_PO
    field.name, field.kind, field.choices = name, kind, choices
    field.required = bool(data.get('required'))
    if field.pk is None:
        field.sequence = (fields(company).order_by('-sequence').values_list('sequence', flat=True).first() or 0) + 1
    field.save()
    return field


def clean_values(company, raw, document=CUSTOMER_PO):
    """The order's own-field values, checked: {field id (str): value}. Values
    of fields since deleted are dropped."""
    raw = {str(k): v for k, v in (raw or {}).items()}
    out = {}
    for field in fields(company, document):
        value = raw.get(str(field.pk))
        value = value.strip() if isinstance(value, str) else value
        if value in (None, ''):
            if field.required:
                raise NamingError(f"Fill in {field.name}.")
            continue
        if field.kind == CustomField.Kind.NUMBER:
            try:
                value = str(Decimal(str(value)))
            except (InvalidOperation, ValueError):
                raise NamingError(f"{field.name} must be a number.")
        elif field.kind == CustomField.Kind.DATE:
            try:
                value = date.fromisoformat(str(value)).isoformat()
            except ValueError:
                raise NamingError(f"{field.name} must be a date.")
        elif field.kind == CustomField.Kind.LIST:
            if value not in field.choices:
                raise NamingError(f"Choose one of the {field.name} choices.")
        else:
            value = str(value)[:200]
        out[str(field.pk)] = value
    return out


def shown(company, extra, document=CUSTOMER_PO):
    """[(field, value)] for the order page, in the company's order."""
    extra = extra or {}
    return [(f, extra.get(str(f.pk), '')) for f in fields(company, document)]
