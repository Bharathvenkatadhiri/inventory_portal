"""The ERP's platform tables. An organization is accounts.Company: it
registers once, with its GST identity, and switches on the sides it uses
(Company.buying_enabled / selling_enabled). It is never "a buyer" or "a
supplier" as such:

- what a person may do inside an organization is their Role there, held
  through a Membership. One person can belong to several organizations, with
  a different role in each.
- who buys from whom is a BusinessRelationship between two organizations,
  one row per direction, each with its own terms.
"""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.db.models.signals import m2m_changed
from django.dispatch import receiver

from .catalog import FULL, LIGHT, LIGHT_PERMISSIONS, USER_TYPE_CHOICES


class Permission(models.Model):
    """One thing a role can allow, e.g. 'po.create'. The rows mirror
    organizations.catalog.PERMISSIONS (synced after every migrate)."""
    code = models.CharField(max_length=60, unique=True)
    label = models.CharField(max_length=120)
    module = models.CharField(max_length=30)

    class Meta:
        ordering = ['module', 'code']

    def __str__(self):
        return self.code


class Role(models.Model):
    """A named set of permissions inside one organization. New organizations
    get the defaults in organizations.catalog.DEFAULT_ROLES (is_system);
    they can edit those or add their own."""
    company = models.ForeignKey('accounts.Company', on_delete=models.CASCADE, related_name='roles')
    key = models.SlugField(max_length=40)
    name = models.CharField(max_length=60)
    description = models.CharField(max_length=200, blank=True)
    is_system = models.BooleanField(default=False)
    # Full or light (organizations.catalog). A light role is for shop-floor
    # and support staff and can only hold catalog.LIGHT_PERMISSIONS; plans
    # count full and light users separately.
    user_type = models.CharField(max_length=5, choices=USER_TYPE_CHOICES, default=FULL)
    permissions = models.ManyToManyField(Permission, blank=True, related_name='roles')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['company', 'name']
        constraints = [
            models.UniqueConstraint(fields=['company', 'key'], name='role_key_unique_per_company'),
            models.UniqueConstraint(fields=['company', 'name'], name='role_name_unique_per_company'),
        ]

    def __str__(self):
        return f"{self.name} ({self.company})"

    @property
    def is_light(self):
        return self.user_type == LIGHT

    def save(self, *args, **kwargs):
        # Turning an existing role light: it mustn't keep full-user permissions.
        if self.pk and self.is_light:
            _refuse_full_permissions(self.permissions.values_list('code', flat=True))
        super().save(*args, **kwargs)


def _refuse_full_permissions(codes):
    full_only = sorted(set(codes) - LIGHT_PERMISSIONS)
    if full_only:
        raise ValidationError(f"A light-user role can't have: {', '.join(full_only)}.")


@receiver(m2m_changed, sender=Role.permissions.through)
def _light_roles_keep_light_permissions(sender, instance, action, reverse, pk_set, **kwargs):
    # role.permissions.add()/set() never call Role.save(), so check here too.
    if action != 'pre_add' or not pk_set:
        return
    if not reverse:
        if instance.is_light:
            _refuse_full_permissions(Permission.objects.filter(pk__in=pk_set).values_list('code', flat=True))
    elif instance.code not in LIGHT_PERMISSIONS and Role.objects.filter(pk__in=pk_set, user_type=LIGHT).exists():
        _refuse_full_permissions([instance.code])


class Membership(models.Model):
    """A person's place in an organization, and their role there."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='memberships')
    company = models.ForeignKey('accounts.Company', on_delete=models.CASCADE, related_name='memberships')
    role = models.ForeignKey(Role, on_delete=models.PROTECT, related_name='memberships')
    is_active = models.BooleanField(default=True)
    invited_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['company', 'created_at']
        constraints = [models.UniqueConstraint(fields=['user', 'company'], name='one_membership_per_user_and_company')]

    def __str__(self):
        return f"{self.user} in {self.company} ({self.role.name})"

    def clean(self):
        if self.role_id and self.company_id and self.role.company_id != self.company_id:
            raise ValidationError({'role': "This role belongs to another organization."})

    def save(self, *args, **kwargs):
        # A role from another organization would hand its permissions across
        # companies; refuse it at the model, not only in forms.
        self.clean()
        super().save(*args, **kwargs)


class Team(models.Model):
    """A team or department inside an organization (Purchase, Sales, Store,
    Production, Accounts...), with an optional head. People can be in any
    number of teams; the plan limits how many teams there are (plans.erp),
    while users are one shared pool counted per organization, never per
    team. Teams will route approvals to their head, send alerts to the
    right people and group reports. They never grant or remove
    permissions: what someone may do is only ever their role
    (organizations.access), so being in several teams can't mix them."""
    company = models.ForeignKey('accounts.Company', on_delete=models.CASCADE, related_name='teams')
    name = models.CharField(max_length=60)
    head = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    members = models.ManyToManyField(settings.AUTH_USER_MODEL, through='TeamMembership', related_name='erp_teams')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['company', 'name']
        constraints = [models.UniqueConstraint(fields=['company', 'name'], name='team_name_unique_per_company')]

    def __str__(self):
        return f"{self.name} ({self.company})"

    def clean(self):
        if self.head_id and not _is_member(self.head_id, self.company_id):
            raise ValidationError({'head': "The team head must be a member of this organization."})

    def save(self, *args, **kwargs):
        self.clean()
        if self.pk is None:
            from plans import erp

            limit = (erp.PLANS.get(self.company.erp_plan) or {}).get('teams', 0)
            if limit is not None and Team.objects.filter(company_id=self.company_id).count() >= limit:
                raise ValidationError(_team_limit_message(self.company.erp_plan, limit))
        super().save(*args, **kwargs)


class TeamMembership(models.Model):
    team = models.ForeignKey(Team, on_delete=models.CASCADE, related_name='memberships')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='erp_team_memberships')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['team', 'user'], name='one_team_membership_per_user')]

    def __str__(self):
        return f"{self.user} in {self.team}"

    def save(self, *args, **kwargs):
        if not _is_member(self.user_id, self.team.company_id):
            raise ValidationError("Only members of this organization can join its teams.")
        super().save(*args, **kwargs)


def _is_member(user_id, company_id):
    return Membership.objects.filter(user_id=user_id, company_id=company_id).exists()


def _team_limit_message(plan_key, limit):
    from plans import erp

    bigger = next((k for k in erp.PLAN_ORDER[erp.PLAN_ORDER.index(plan_key) + 1:]
                   if erp.PLANS[k]['teams'] is None or erp.PLANS[k]['teams'] > limit), None) if plan_key in erp.PLANS else None
    hint = f" Move to {erp.PLANS[bigger]['label']} for more." if bigger else ""
    return f"Your plan includes {limit} team{'' if limit == 1 else 's'}.{hint}"


class Invitation(models.Model):
    """An emailed invitation for a person to join an organization with a
    role (and, optionally, teams). Only a hash of the link's token is
    stored, like a password reset token. An open invitation holds a seat
    of its role's type until it's accepted, revoked or expires."""
    company = models.ForeignKey('accounts.Company', on_delete=models.CASCADE, related_name='invitations')
    email = models.EmailField()
    first_name = models.CharField(max_length=150)
    last_name = models.CharField(max_length=150, blank=True)
    role = models.ForeignKey(Role, on_delete=models.PROTECT, related_name='invitations')
    teams = models.ManyToManyField(Team, blank=True, related_name='invitations')
    token_hash = models.CharField(max_length=64, unique=True)
    invited_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True, blank=True)
    accepted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [models.Index(fields=['company', 'email'])]

    def __str__(self):
        return f"Invitation for {self.email} to {self.company}"

    @property
    def is_open(self):
        from django.utils import timezone
        return self.accepted_at is None and self.revoked_at is None and self.expires_at > timezone.now()


class Address(models.Model):
    class Kind(models.TextChoices):
        REGISTERED = 'registered', 'Registered office'
        BILLING = 'billing', 'Billing'
        SHIPPING = 'shipping', 'Shipping'
        WORKS = 'works', 'Works / factory'
        WAREHOUSE = 'warehouse', 'Warehouse'

    company = models.ForeignKey('accounts.Company', on_delete=models.CASCADE, related_name='addresses')
    kind = models.CharField(max_length=12, choices=Kind.choices)
    label = models.CharField(max_length=80, blank=True)
    line1 = models.CharField(max_length=255)
    line2 = models.CharField(max_length=255, blank=True)
    city = models.CharField(max_length=100, blank=True)
    state = models.CharField(max_length=100, blank=True)
    state_code = models.CharField(max_length=2, blank=True)   # GST state code, e.g. 33
    pincode = models.CharField(max_length=10, blank=True)
    country = models.CharField(max_length=60, default='India')
    is_default = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name_plural = 'addresses'
        ordering = ['company', 'kind', '-is_default']

    def __str__(self):
        return f"{self.get_kind_display()}: {self.line1[:40]}"


class BankAccount(models.Model):
    company = models.ForeignKey('accounts.Company', on_delete=models.CASCADE, related_name='bank_accounts')
    account_name = models.CharField(max_length=150)
    bank_name = models.CharField(max_length=100)
    account_number = models.CharField(max_length=34)
    ifsc = models.CharField('IFSC', max_length=11)
    branch = models.CharField(max_length=100, blank=True)
    is_default = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['company', '-is_default', 'bank_name']

    def __str__(self):
        return f"{self.bank_name} ····{self.account_number[-4:]}"


class BusinessRelationship(models.Model):
    """`buyer` buys from `supplier`. Two companies that buy from each other
    have two rows. A purchase order will carry both organizations, so the
    buyer sees it under Purchase and the supplier sees the same row under
    Sales, with nothing copied between them.

    It becomes active once the side that didn't start it accepts (or, for a
    new supplier, once the buyer's vendor approval passes)."""

    class Status(models.TextChoices):
        INVITED = 'invited', 'Invited'
        PENDING_APPROVAL = 'pending_approval', 'Pending approval'
        ACTIVE = 'active', 'Active'
        BLOCKED = 'blocked', 'Blocked'

    buyer = models.ForeignKey('accounts.Company', on_delete=models.PROTECT, related_name='supplier_relationships')
    supplier = models.ForeignKey('accounts.Company', on_delete=models.PROTECT, related_name='customer_relationships')
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.INVITED)
    initiated_by = models.ForeignKey('accounts.Company', on_delete=models.PROTECT, related_name='+')
    # The buyer's terms with this supplier.
    payment_terms_days = models.PositiveSmallIntegerField(null=True, blank=True)
    credit_limit = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    vendor_code = models.CharField(max_length=30, blank=True)    # the buyer's code for the supplier
    customer_code = models.CharField(max_length=30, blank=True)  # the supplier's code for the buyer
    # The buyer deducts TDS under this section when it pays the supplier (tds.rules).
    tds_section = models.CharField('TDS section', max_length=12, blank=True)
    # The buyer's record of the supplier's Udyam registration (finance.msme): micro and
    # small manufacturers and service providers must be paid within 45 days.
    msme_category = models.CharField(max_length=6, blank=True, choices=[('micro', 'Micro'), ('small', 'Small'), ('medium', 'Medium')])
    msme_activity = models.CharField(max_length=13, blank=True,
                                     choices=[('manufacturing', 'Manufacturing'), ('services', 'Services'), ('trading', 'Trading')])
    udyam_number = models.CharField(max_length=19, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    activated_at = models.DateTimeField(null=True, blank=True)
    # The side that blocked it; only that side can unblock.
    blocked_by = models.ForeignKey('accounts.Company', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(fields=['buyer', 'supplier'], name='one_relationship_per_direction'),
            models.CheckConstraint(condition=~Q(buyer=F('supplier')), name='relationship_between_two_companies'),
            models.CheckConstraint(
                condition=Q(initiated_by=F('buyer')) | Q(initiated_by=F('supplier')),
                name='relationship_initiated_by_a_party',
            ),
        ]

    def __str__(self):
        return f"{self.buyer} buys from {self.supplier} ({self.get_status_display()})"


class MarketplaceProfile(models.Model):
    """How an organization appears on the MakeSetu marketplace: in Discover
    for buyers, and for matching RFQs to it in Find work. One per
    organization; machines come from Production (production.Machine)."""
    company = models.OneToOneField('accounts.Company', on_delete=models.CASCADE, related_name='marketplace_profile')
    listed = models.BooleanField(default=True)  # shown in Discover
    # A public page on the website (/suppliers/...), for anyone to find; off until the company turns it on.
    public_page = models.BooleanField(default=False)
    about = models.TextField(blank=True)
    website = models.URLField(blank=True)
    year_founded = models.PositiveSmallIntegerField(null=True, blank=True)
    employees = models.CharField(max_length=20, blank=True)       # e.g. 50-100
    annual_turnover = models.CharField(max_length=30, blank=True)  # e.g. 5-10 crore
    capacity = models.CharField(max_length=300, blank=True)       # in their words: shifts, tonnage, volumes
    minimum_order_quantity = models.PositiveIntegerField(null=True, blank=True)
    typical_lead_time_days = models.PositiveSmallIntegerField(null=True, blank=True)
    capabilities = models.ManyToManyField('accounts.ManufacturingTech', blank=True, related_name='+')
    materials = models.ManyToManyField('accounts.MaterialCapability', blank=True, related_name='+')
    contact_name = models.CharField(max_length=100, blank=True)
    contact_role = models.CharField(max_length=100, blank=True)
    contact_phone = models.CharField(max_length=20, blank=True)
    contact_email = models.EmailField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Marketplace profile of {self.company}"


class MarketplacePhoto(models.Model):
    profile = models.ForeignKey(MarketplaceProfile, on_delete=models.CASCADE, related_name='photos')
    image = models.ImageField(upload_to='marketplace/photos/')
    caption = models.CharField(max_length=150, blank=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['uploaded_at', 'id']


class MarketplaceCertification(models.Model):
    profile = models.ForeignKey(MarketplaceProfile, on_delete=models.CASCADE, related_name='certifications')
    name = models.CharField(max_length=100)  # ISO 9001:2015, IATF 16949...
    valid_until = models.DateField(null=True, blank=True)
    document = models.FileField(upload_to='marketplace/certifications/', blank=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name', 'id']


# --- Names and sources (Settings → Names and sources) --------------------------------------

class Channel(models.Model):
    """A way documents come in or go out: Email, Phone, MakeSetu (built in,
    can't be removed) and the company's own (WhatsApp, courier...)."""
    class AsksFor(models.TextChoices):
        EMAIL = 'email', 'Email address'
        PHONE = 'phone', 'Phone number and caller'
        PARTNER = 'partner', 'Nothing (the partner is known)'
        NOTE = 'note', 'A note'

    class Direction(models.TextChoices):
        IN = 'in', 'Coming in'
        OUT = 'out', 'Going out'
        BOTH = 'both', 'Both'

    company = models.ForeignKey('accounts.Company', on_delete=models.CASCADE, related_name='channels')
    name = models.CharField(max_length=40)
    asks_for = models.CharField(max_length=10, choices=AsksFor.choices, default=AsksFor.NOTE)
    direction = models.CharField(max_length=4, choices=Direction.choices, default=Direction.BOTH)
    built_in = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-built_in', 'name', 'id']
        constraints = [models.UniqueConstraint(fields=['company', 'name'], name='channel_name_unique')]

    def __str__(self):
        return self.name


class DocumentName(models.Model):
    """How a company names a kind of document, e.g. customer POs as
    {MON}-OPN{n} → DEC-OPN9 (organizations.naming). The ERP's own numbers
    (SO-2627-0014, GST invoice numbers) never change."""
    class Document(models.TextChoices):
        CUSTOMER_PO = 'customer_po', 'Customer PO'

    company = models.ForeignKey('accounts.Company', on_delete=models.CASCADE, related_name='document_names')
    document = models.CharField(max_length=20, choices=Document.choices)
    format = models.CharField(max_length=80, blank=True)  # blank: no names suggested
    next_number = models.PositiveIntegerField(default=1)
    reset_monthly = models.BooleanField(default=False)
    period = models.CharField(max_length=7, blank=True)  # YYYY-MM next_number counts in, when reset monthly
    allow_override = models.BooleanField(default=True)  # people may type their own name
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['company', 'document'], name='document_name_unique')]


class CustomField(models.Model):
    """A field a company adds to its documents (Project, Plant...). Values
    are kept on the document (SalesOrder.extra), keyed by this field's id."""
    class Kind(models.TextChoices):
        TEXT = 'text', 'Text'
        NUMBER = 'number', 'Number'
        DATE = 'date', 'Date'
        LIST = 'list', 'List'

    company = models.ForeignKey('accounts.Company', on_delete=models.CASCADE, related_name='custom_fields')
    document = models.CharField(max_length=20, choices=DocumentName.Document.choices)
    name = models.CharField(max_length=40)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.TEXT)
    choices = models.JSONField(default=list, blank=True)  # for a list
    required = models.BooleanField(default=False)
    sequence = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['document', 'sequence', 'id']
        constraints = [models.UniqueConstraint(fields=['company', 'document', 'name'], name='custom_field_name_unique')]

    def __str__(self):
        return self.name


class SentVia(models.Model):
    """How an outgoing document went (Send via / Send to), recorded by hand or
    set to MakeSetu when the other company sees it there (organizations.naming)."""
    sent_via = models.ForeignKey('organizations.Channel', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    sent_to = models.CharField(max_length=200, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        abstract = True
