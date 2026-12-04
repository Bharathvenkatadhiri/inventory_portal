"""The public supplier directory (/suppliers/): manufacturers that chose to have
a public page (MarketplaceProfile.public_page), for anyone to find without
signing in. Only what they put on their marketplace profile is shown: never
contact details or the GSTIN; buyers ask for quotes through MakeSetu."""
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404
from django.shortcuts import redirect
from django.utils import timezone
from django.utils.text import slugify
from django.views.generic import TemplateView

from accounts.models import ManufacturingTech, MaterialCapability

from .models import MarketplaceProfile

PAGE_SIZE = 24
TECH = dict(ManufacturingTech.TECH_CHOICES)
MATERIALS = dict(MaterialCapability.MATERIAL_CHOICES)


def public_profiles():
    return (MarketplaceProfile.objects.filter(public_page=True, listed=True, company__selling_enabled=True,
                                              company__memberships__is_active=True)
            .select_related('company').distinct())


def slug_of(profile):
    return slugify(profile.company.name or profile.company.legal_name)[:60] or 'supplier'


def public_url(profile):
    return f"/suppliers/{profile.company_id}-{slug_of(profile)}/"


def _url(field):
    try:
        return field.url if field else ''
    except Exception:
        return ''


def _card(profile, ratings):
    company = profile.company
    photo = profile.photos.first()
    rating, count = ratings.get(company.pk, (None, 0))
    return {
        'name': company.name or company.legal_name, 'url': public_url(profile),
        'place': ', '.join(p for p in (company.city, company.state) if p),
        'about': profile.about, 'photo_url': _url(photo.image) if photo else '',
        'processes': [TECH[c.technology_type] for c in profile.capabilities.all() if c.technology_type in TECH],
        'materials': [MATERIALS[m.material_type] for m in profile.materials.all() if m.material_type in MATERIALS],
        'rating': rating, 'ratings': count,
    }


class SupplierDirectoryView(TemplateView):
    template_name = 'organizations/public_suppliers.html'

    def get_context_data(self, **kwargs):
        from sales.progress import ratings_of

        q = (self.request.GET.get('q') or '').strip()[:80]
        process = self.request.GET.get('process') or ''
        material = self.request.GET.get('material') or ''
        state = (self.request.GET.get('state') or '').strip()[:40]
        profiles = public_profiles()
        if q:
            profiles = profiles.filter(Q(company__name__icontains=q) | Q(about__icontains=q) | Q(company__city__icontains=q))
        if process in TECH:
            profiles = profiles.filter(capabilities__technology_type=process)
        if material in MATERIALS:
            profiles = profiles.filter(materials__material_type=material)
        if state:
            profiles = profiles.filter(company__state__icontains=state)
        page = Paginator(profiles.prefetch_related('capabilities', 'materials', 'photos').order_by('company__name'),
                         PAGE_SIZE).get_page(self.request.GET.get('page'))
        ratings = ratings_of([p.company_id for p in page])
        return super().get_context_data(
            cards=[_card(p, ratings) for p in page], page=page, q=q, process=process, material=material, state=state,
            process_options=list(TECH.items()), material_options=list(MATERIALS.items()), **kwargs)


class SupplierPageView(TemplateView):
    template_name = 'organizations/public_supplier.html'

    def get(self, request, *args, **kwargs):
        profile = (public_profiles().prefetch_related('capabilities', 'materials', 'photos', 'certifications')
                   .filter(company_id=kwargs['company_id']).first())
        if profile is None:
            raise Http404
        if kwargs['slug'] != slug_of(profile):
            return redirect(public_url(profile), permanent=True)
        self.profile = profile
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        from sales.progress import rating_of

        profile = self.profile
        rating, count = rating_of(profile.company)
        today = timezone.localdate()
        return super().get_context_data(
            supplier={**_card(profile, {profile.company_id: (rating, count)}),
                      'website': profile.website, 'year_founded': profile.year_founded, 'employees': profile.employees,
                      'capacity': profile.capacity, 'minimum_order_quantity': profile.minimum_order_quantity,
                      'typical_lead_time_days': profile.typical_lead_time_days, 'gst_verified': profile.company.gst_verified,
                      'photos': [{'url': _url(p.image), 'caption': p.caption} for p in profile.photos.all()],
                      'certifications': [c.name for c in profile.certifications.all()
                                         if not (c.valid_until and c.valid_until < today)]},
            **kwargs)
