"""/api/v1 endpoints for the organization's marketplace profile (Settings →
Marketplace profile): how it appears to buyers in Discover, and what Find
work matches RFQs against. Anyone in the organization can see it; changing
it needs marketplace.profile."""
from datetime import date
from typing import List, Optional

from django.core.exceptions import ValidationError
from django.core.validators import EmailValidator, URLValidator
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja import File, Form, Router, Schema
from ninja.errors import HttpError
from ninja.files import UploadedFile

from accounts.models import ManufacturingTech, MaterialCapability

from . import access
from .app_api import membership_for
from .models import MarketplaceCertification, MarketplacePhoto, MarketplaceProfile
from .public_views import public_url

router = Router(tags=['marketplace'])
EMPLOYEE_BANDS = ['1-10', '11-50', '51-200', '201-500', '500+']
MAX_PHOTOS = 12
MAX_CERTIFICATIONS = 20
PHOTO_MAX_BYTES = 5 * 1024 * 1024
PERMISSION = 'marketplace.profile'


class OptionOut(Schema):
    key: str
    label: str


class PhotoOut(Schema):
    id: int
    url: str
    caption: str


class CertificationOut(Schema):
    id: int
    name: str
    valid_until: Optional[date]
    document_url: str
    expired: bool


class RatingRowOut(Schema):
    stars: int
    comment: str
    buyer: str
    order_number: str
    created_at: date


class MarketplaceProfileIn(Schema):
    listed: bool = True
    public_page: bool = False  # a page on the public website, /suppliers/...
    about: str = ''
    website: str = ''
    year_founded: Optional[int] = None
    employees: str = ''
    annual_turnover: str = ''
    capacity: str = ''
    minimum_order_quantity: Optional[int] = None
    typical_lead_time_days: Optional[int] = None
    capabilities: List[str] = []   # ManufacturingTech keys
    materials: List[str] = []      # MaterialCapability keys
    contact_name: str = ''
    contact_role: str = ''
    contact_phone: str = ''
    contact_email: str = ''


class MarketplaceProfileOut(MarketplaceProfileIn):
    photos: List[PhotoOut]
    certifications: List[CertificationOut]
    capability_options: List[OptionOut]
    material_options: List[OptionOut]
    employee_bands: List[str]
    can_edit: bool
    # What a buyer would most miss, for the page to point out.
    missing: List[str]
    rating: Optional[float]
    ratings: int
    recent_ratings: List[RatingRowOut]
    public_url: str  # '' while the public page is off


def _url(field):
    try:
        return field.url if field else ''
    except Exception:
        return ''


def _profile(company):
    """The organization's profile, made the first time it's changed (so a company
    shows in Discover only once it has saved a profile)."""
    profile, _ = MarketplaceProfile.objects.get_or_create(company=company)
    return profile


def _existing(company):
    """The saved profile, or an unsaved blank one: reading never creates it."""
    return MarketplaceProfile.objects.filter(company=company).first() or MarketplaceProfile(company=company)


def _random_name(filename):
    import os
    import uuid
    return f"{uuid.uuid4().hex}{os.path.splitext(filename)[1].lower()[:10]}"


def _missing(profile, capabilities):
    gaps = []
    if not profile.about.strip():
        gaps.append("A few lines about what you make")
    if not capabilities:
        gaps.append("Your processes, so matching RFQs reach you")
    if not (profile.pk and profile.photos.exists()):
        gaps.append("Photos of your shop floor or parts")
    if not (profile.contact_phone or profile.contact_email):
        gaps.append("A contact phone or email")
    return gaps


def _out(profile, membership):
    saved = profile.pk is not None
    capabilities = sorted(profile.capabilities.values_list('technology_type', flat=True)) if saved else []
    today = timezone.localdate()
    return {
        'public_page': profile.public_page,
        'public_url': public_url(profile) if profile.public_page and profile.listed else '',
        **{f: getattr(profile, f) for f in ('listed', 'about', 'website', 'year_founded', 'employees', 'annual_turnover',
                                            'capacity', 'minimum_order_quantity', 'typical_lead_time_days', 'contact_name',
                                            'contact_role', 'contact_phone', 'contact_email')},
        'capabilities': capabilities,
        'materials': sorted(profile.materials.values_list('material_type', flat=True)) if saved else [],
        'photos': [{'id': p.pk, 'url': _url(p.image), 'caption': p.caption} for p in profile.photos.all()] if saved else [],
        'certifications': [{'id': c.pk, 'name': c.name, 'valid_until': c.valid_until, 'document_url': _url(c.document),
                            'expired': bool(c.valid_until and c.valid_until < today)} for c in profile.certifications.all()]
                           if saved else [],
        'capability_options': [{'key': k, 'label': v} for k, v in ManufacturingTech.TECH_CHOICES],
        'material_options': [{'key': k, 'label': v} for k, v in MaterialCapability.MATERIAL_CHOICES],
        'employee_bands': EMPLOYEE_BANDS,
        'can_edit': bool(access.check(membership, PERMISSION)),
        'missing': _missing(profile, capabilities),
        **_own_ratings(profile.company),
    }


def _own_ratings(company):
    from purchase.models import SupplierRating
    from sales.progress import rating_of
    average, count = rating_of(company)
    recent = SupplierRating.objects.filter(supplier=company).select_related('order__company').order_by('-created_at')[:10]
    return {'rating': average, 'ratings': count, 'recent_ratings': [
        {'stars': r.stars, 'comment': r.comment, 'buyer': r.order.company.name or r.order.company.legal_name,
         'order_number': r.order.number, 'created_at': r.created_at.date()} for r in recent]}


def _editor(request):
    return membership_for(request, PERMISSION, write=True)


@router.get('/organization/marketplace-profile', response=MarketplaceProfileOut)
def get_marketplace_profile(request):
    membership = membership_for(request)
    return _out(_existing(membership.company), membership)


def _clean(data):
    text_limits = {'about': 3000, 'annual_turnover': 30, 'capacity': 300, 'contact_name': 100, 'contact_role': 100,
                   'contact_phone': 20, 'contact_email': 254, 'website': 200}
    for field, limit in text_limits.items():
        data[field] = data[field].strip()
        if len(data[field]) > limit:
            raise HttpError(400, f"Keep {field.replace('_', ' ')} under {limit} characters.")
    if data['website']:
        if '://' not in data['website']:
            data['website'] = f"https://{data['website']}"
        try:
            URLValidator(schemes=['http', 'https'])(data['website'])
        except ValidationError:
            raise HttpError(400, "That website address doesn't look right.")
    if data['contact_email']:
        try:
            EmailValidator()(data['contact_email'])
        except ValidationError:
            raise HttpError(400, "That contact email doesn't look right.")
    if data['employees'] and data['employees'] not in EMPLOYEE_BANDS:
        raise HttpError(400, "Choose how many people work there.")
    year = data['year_founded']
    if year is not None and not 1800 <= year <= timezone.localdate().year:
        raise HttpError(400, "Enter the year the company was founded.")
    for field, top in (('minimum_order_quantity', 10_000_000), ('typical_lead_time_days', 365)):
        if data[field] is not None and not 0 < data[field] <= top:
            raise HttpError(400, f"Enter a {field.replace('_', ' ')} between 1 and {top}.")
    tech_keys = dict(ManufacturingTech.TECH_CHOICES)
    material_keys = dict(MaterialCapability.MATERIAL_CHOICES)
    if any(k not in tech_keys for k in data['capabilities']) or any(k not in material_keys for k in data['materials']):
        raise HttpError(400, "Choose processes and materials from the lists.")
    return data


@router.put('/organization/marketplace-profile', response=MarketplaceProfileOut)
def update_marketplace_profile(request, payload: MarketplaceProfileIn):
    membership = _editor(request)
    data = _clean(payload.dict())
    capabilities, materials = set(data.pop('capabilities')), set(data.pop('materials'))
    with transaction.atomic():
        profile = _profile(membership.company)
        for field, value in data.items():
            setattr(profile, field, value)
        profile.save()
        profile.capabilities.set([ManufacturingTech.objects.get_or_create(technology_type=k)[0] for k in sorted(capabilities)])
        profile.materials.set([MaterialCapability.objects.get_or_create(material_type=k)[0] for k in sorted(materials)])
    return _out(profile, membership)


def _check_upload(upload, extensions, **kwargs):
    from core.validators import validate_upload
    try:
        validate_upload(upload, extensions, **kwargs)
    except ValidationError as exc:
        raise HttpError(400, ' '.join(exc.messages))


@router.post('/organization/marketplace-profile/photos', response=MarketplaceProfileOut)
def add_marketplace_photo(request, file: UploadedFile = File(...), caption: str = Form('')):
    from core.validators import IMAGE_EXTENSIONS

    membership = _editor(request)
    profile = _profile(membership.company)
    if profile.photos.count() >= MAX_PHOTOS:
        raise HttpError(400, f"Up to {MAX_PHOTOS} photos; remove one first.")
    _check_upload(file, IMAGE_EXTENSIONS, max_bytes=PHOTO_MAX_BYTES, verify_image=True)
    photo = MarketplacePhoto(profile=profile, caption=caption.strip()[:150])
    photo.image.save(_random_name(file.name), file, save=False)
    photo.save()
    return _out(profile, membership)


@router.delete('/organization/marketplace-profile/photos/{photo_id}', response=MarketplaceProfileOut)
def remove_marketplace_photo(request, photo_id: int):
    membership = _editor(request)
    profile = _profile(membership.company)
    photo = get_object_or_404(MarketplacePhoto, pk=photo_id, profile=profile)
    photo.image.delete(save=False)
    photo.delete()
    return _out(profile, membership)


@router.post('/organization/marketplace-profile/certifications', response=MarketplaceProfileOut)
def add_marketplace_certification(request, name: str = Form(...), valid_until: Optional[date] = Form(None),
                                  file: Optional[UploadedFile] = File(None)):
    from core.validators import IMAGE_EXTENSIONS

    membership = _editor(request)
    profile = _profile(membership.company)
    name = name.strip()
    if not name:
        raise HttpError(400, "Enter the certification, e.g. ISO 9001:2015.")
    if profile.certifications.count() >= MAX_CERTIFICATIONS:
        raise HttpError(400, f"Up to {MAX_CERTIFICATIONS} certifications; remove one first.")
    certification = MarketplaceCertification(profile=profile, name=name[:100], valid_until=valid_until)
    if file is not None:
        _check_upload(file, {'.pdf'} | IMAGE_EXTENSIONS)
        certification.document.save(_random_name(file.name), file, save=False)
    certification.save()
    return _out(profile, membership)


@router.delete('/organization/marketplace-profile/certifications/{certification_id}', response=MarketplaceProfileOut)
def remove_marketplace_certification(request, certification_id: int):
    membership = _editor(request)
    profile = _profile(membership.company)
    certification = get_object_or_404(MarketplaceCertification, pk=certification_id, profile=profile)
    if certification.document:
        certification.document.delete(save=False)
    certification.delete()
    return _out(profile, membership)


# --- Discover (Partners → Discover): buyers find suppliers on the marketplace ---------------------

DISCOVER_LIMIT = 100


class DiscoverRowOut(Schema):
    company_id: int
    name: str
    gstin: str
    city: str
    state: str
    about: str
    processes: List[str]
    materials: List[str]
    certifications: List[str]
    employees: str
    typical_lead_time_days: Optional[int]
    minimum_order_quantity: Optional[int]
    photo_url: str
    # Our relationship with them as their buyer: '' (none), invited, active, declined or blocked.
    partner_status: str
    rating: Optional[float]  # average stars from buyers' ratings on their orders
    ratings: int


class ContactOut(Schema):
    name: str
    role: str
    phone: str
    email: str


class DiscoverDetailOut(DiscoverRowOut):
    website: str
    year_founded: Optional[int]
    annual_turnover: str
    capacity: str
    photos: List[PhotoOut]
    certification_details: List[CertificationOut]
    contact: ContactOut


def _discoverable(membership):
    return (MarketplaceProfile.objects.filter(listed=True, company__selling_enabled=True,
                                              company__memberships__is_active=True)
            .exclude(company=membership.company).select_related('company').distinct())


def _discover_row(profile, statuses):
    company = profile.company
    tech, mat = dict(ManufacturingTech.TECH_CHOICES), dict(MaterialCapability.MATERIAL_CHOICES)
    photo = profile.photos.first()
    today = timezone.localdate()
    about = profile.about.strip()
    return {
        'company_id': company.pk, 'name': company.name or company.legal_name, 'gstin': company.gstin,
        'city': company.city or '', 'state': company.state or '',
        'about': about if len(about) <= 240 else about[:237].rsplit(' ', 1)[0] + '…',
        'processes': [tech[c.technology_type] for c in profile.capabilities.all() if c.technology_type in tech],
        'materials': [mat[m.material_type] for m in profile.materials.all() if m.material_type in mat],
        'certifications': [c.name for c in profile.certifications.all() if not (c.valid_until and c.valid_until < today)],
        'employees': profile.employees, 'typical_lead_time_days': profile.typical_lead_time_days,
        'minimum_order_quantity': profile.minimum_order_quantity,
        'photo_url': _url(photo.image) if photo else '', 'partner_status': statuses.get(company.pk, ''),
        'rating': None, 'ratings': 0,
    }


def _with_ratings(rows):
    from sales.progress import ratings_of
    found = ratings_of([r['company_id'] for r in rows])
    for row in rows:
        row['rating'], row['ratings'] = found.get(row['company_id'], (None, 0))
    return rows


def _statuses(membership, company_ids):
    from .models import BusinessRelationship
    return dict(BusinessRelationship.objects.filter(buyer=membership.company, supplier_id__in=company_ids)
                .values_list('supplier_id', 'status'))


@router.get('/marketplace/suppliers', response=List[DiscoverRowOut])
def discover_suppliers(request, q: str = '', process: str = '', material: str = '', state: str = ''):
    """Companies on the marketplace that sell, filtered by what they do and where."""
    from django.db.models import Q

    membership = membership_for(request, 'marketplace.rfq')
    profiles = _discoverable(membership)
    q = q.strip()
    if q:
        profiles = profiles.filter(Q(company__name__icontains=q) | Q(company__legal_name__icontains=q)
                                   | Q(about__icontains=q) | Q(capacity__icontains=q) | Q(company__city__icontains=q))
    if process:
        profiles = profiles.filter(capabilities__technology_type=process)
    if material:
        profiles = profiles.filter(materials__material_type=material)
    if state.strip():
        profiles = profiles.filter(company__state__icontains=state.strip())
    profiles = list(profiles.prefetch_related('capabilities', 'materials', 'certifications', 'photos')
                    .order_by('company__name')[:DISCOVER_LIMIT])
    statuses = _statuses(membership, [p.company_id for p in profiles])
    return _with_ratings([_discover_row(p, statuses) for p in profiles])


@router.get('/marketplace/suppliers/{company_id}', response=DiscoverDetailOut)
def discover_supplier(request, company_id: int):
    membership = membership_for(request, 'marketplace.rfq')
    profile = get_object_or_404(_discoverable(membership), company_id=company_id)
    today = timezone.localdate()
    return {
        **_with_ratings([_discover_row(profile, _statuses(membership, [company_id]))])[0],
        'website': profile.website, 'year_founded': profile.year_founded, 'annual_turnover': profile.annual_turnover,
        'capacity': profile.capacity,
        'photos': [{'id': p.pk, 'url': _url(p.image), 'caption': p.caption} for p in profile.photos.all()],
        'certification_details': [{'id': c.pk, 'name': c.name, 'valid_until': c.valid_until, 'document_url': _url(c.document),
                                   'expired': bool(c.valid_until and c.valid_until < today)} for c in profile.certifications.all()],
        'contact': {'name': profile.contact_name, 'role': profile.contact_role, 'phone': profile.contact_phone,
                    'email': profile.contact_email},
    }
