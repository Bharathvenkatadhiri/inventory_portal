"""/api/v1 endpoints for Settings → Names and sources (organizations.naming).
Anyone in the organization can read them (the sales order form needs
them); changing them needs org.manage."""
from datetime import datetime
from typing import List, Optional

from django.shortcuts import get_object_or_404
from ninja import Router, Schema
from ninja.errors import HttpError

from . import naming
from .app_api import membership_for
from .models import Channel, CustomField

router = Router(tags=['names and sources'])


class SentIn(Schema):
    """How an outgoing document went (recorded only: nothing is sent). No sent_via_id: not recorded."""
    sent_via_id: Optional[int] = None
    sent_to: str = ''  # the email address or phone number
    sent_at: Optional[datetime] = None  # defaults to now


class SentOut(Schema):
    sent_via_id: Optional[int]
    sent_via: str
    sent_to: str
    sent_at: Optional[datetime]


def record_sent(fn, *args):
    """Runs naming.record_sent (or a service calling it), turning its errors into a 400."""
    try:
        return fn(*args)
    except naming.NamingError as exc:
        raise HttpError(400, str(exc))


def _run(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except naming.NamingError as exc:
        raise HttpError(400, str(exc))


def _manager(request):
    return membership_for(request, 'org.manage', write=True)


# --- Sources ---------------------------------------------------------------------------------

class ChannelIn(Schema):
    name: str = ''
    asks_for: str = ''  # email, phone, partner, note
    direction: str = ''  # in, out, both
    is_active: Optional[bool] = None


class ChannelOut(Schema):
    id: int
    name: str
    asks_for: str
    asks_for_label: str
    direction: str
    direction_label: str
    built_in: bool
    is_active: bool


def _channel_out(c):
    return {'id': c.pk, 'name': c.name, 'asks_for': c.asks_for, 'asks_for_label': c.get_asks_for_display(),
            'direction': c.direction, 'direction_label': c.get_direction_display(), 'built_in': c.built_in,
            'is_active': c.is_active}


@router.get('/settings/channels', response=List[ChannelOut])
def list_channels(request, direction: str = ''):
    """Every source; with direction (in or out), the active ones used that way."""
    company = membership_for(request).company
    if direction:
        return [_channel_out(c) for c in naming.channels(company, direction, active_only=True)]
    return [_channel_out(c) for c in naming.channels(company)]


@router.post('/settings/channels', response=ChannelOut)
def add_channel(request, payload: ChannelIn):
    company = _manager(request).company
    return _channel_out(_run(naming.save_channel, company, Channel(), payload.dict()))


@router.put('/settings/channels/{channel_id}', response=ChannelOut)
def update_channel(request, channel_id: int, payload: ChannelIn):
    company = _manager(request).company
    channel = get_object_or_404(Channel, pk=channel_id, company=company)
    return _channel_out(_run(naming.save_channel, company, channel, payload.dict()))


# --- PO names --------------------------------------------------------------------------------

class PoNamingIn(Schema):
    format: Optional[str] = None
    next_number: Optional[int] = None
    reset_monthly: Optional[bool] = None
    allow_override: Optional[bool] = None


class PoNamingOut(Schema):
    format: str
    next_number: int
    reset_monthly: bool
    allow_override: bool
    example: str  # the next name, as the next customer PO would get it


def _naming_out(company, setting):
    return {'format': setting.format, 'next_number': setting.next_number, 'reset_monthly': setting.reset_monthly,
            'allow_override': setting.allow_override, 'example': naming.suggest(company)}


@router.get('/settings/po-names', response=PoNamingOut)
def get_po_naming(request):
    company = membership_for(request).company
    return _naming_out(company, naming.setting(company))


@router.put('/settings/po-names', response=PoNamingOut)
def update_po_naming(request, payload: PoNamingIn):
    company = _manager(request).company
    setting = _run(naming.save_setting, company, payload.dict(exclude_unset=True))
    return _naming_out(company, setting)


# --- The company's own fields ---------------------------------------------------------------

class CustomFieldIn(Schema):
    name: str
    kind: str = 'text'  # text, number, date, list
    choices: List[str] = []
    required: bool = False


class CustomFieldOut(Schema):
    id: int
    name: str
    kind: str
    choices: List[str]
    required: bool


def _field_out(f):
    return {'id': f.pk, 'name': f.name, 'kind': f.kind, 'choices': f.choices or [], 'required': f.required}


@router.get('/settings/custom-fields', response=List[CustomFieldOut])
def list_custom_fields(request):
    return [_field_out(f) for f in naming.fields(membership_for(request).company)]


@router.post('/settings/custom-fields', response=CustomFieldOut)
def add_custom_field(request, payload: CustomFieldIn):
    company = _manager(request).company
    return _field_out(_run(naming.save_field, company, CustomField(), payload.dict()))


@router.put('/settings/custom-fields/{field_id}', response=CustomFieldOut)
def update_custom_field(request, field_id: int, payload: CustomFieldIn):
    company = _manager(request).company
    field = get_object_or_404(CustomField, pk=field_id, company=company)
    return _field_out(_run(naming.save_field, company, field, payload.dict()))


@router.delete('/settings/custom-fields/{field_id}', response={204: None})
def delete_custom_field(request, field_id: int):
    """Orders keep the values they had, but they're no longer shown."""
    company = _manager(request).company
    get_object_or_404(CustomField, pk=field_id, company=company).delete()
    return 204, None
