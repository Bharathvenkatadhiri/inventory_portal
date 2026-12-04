# models.py
from django.db import models
#from django.contrib.auth.models import User
from django.conf import settings
from django.utils import timezone

from plans.erp import PLAN_CHOICES as ERP_PLAN_CHOICES


class ManufacturingTech(models.Model):
    TECH_CHOICES = [
        ('milling', 'Milling'),
        ('5_axis_milling', '5-axis milling machines'),
        ('form_milling', 'Form milling (3D)'),
        ('full_range_milling', 'Full-range milling (including turning)'),
        ('hsc_milling', 'HSC milling'),
        ('deep_hole_drilling', 'Deep-hole drilling'),
        ('ultrasonic_milling', 'Ultrasonic milling'),
        ('engraver_milling', 'Engraver milling'),
        ('turning', 'Turning'),
        ('full_range_turning', 'Full-range turning'),
        ('anodizing', 'Anodizing'),
        ('cnc_turning', 'CNC turning'),
        ('cmm_inspection', 'CMM inspection'),
        ('sheet_metal', 'Sheet metal fabrication'),
        ('injection_molding', 'Injection molding'),
        ('anodizing_partner', 'Anodizing (via partner)'),
    ]
    technology_type = models.CharField(
        max_length=50,
        choices=TECH_CHOICES,
        default='milling',
    )

    def __str__(self):
        return dict(self.TECH_CHOICES).get(self.technology_type, 'Other Technology')


class MaterialCapability(models.Model):
    MATERIAL_CHOICES = [
        ('structural_steel', 'Structural steel'),
        ('stainless_steel', 'Stainless steel'),
        ('aluminium', 'Aluminium'),
        ('case_hardening', 'Case hardening'),
        ('titanium', 'Titanium'),
        ('brass', 'Brass'),
        ('copper', 'Copper'),
        ('plastics', 'Plastics / polymers'),
    ]
    material_type = models.CharField(max_length=50, choices=MATERIAL_CHOICES, unique=True)

    def __str__(self):
        return dict(self.MATERIAL_CHOICES).get(self.material_type, 'Other Material')


class Company(models.Model):
    """
    A business entity's current GST identity: the trusted state buyers,
    suppliers and (later) invoices read. How it got here — every lookup,
    including failed and lapsed ones — is in gst.GSTVerification. Only
    gst.services.verification.GSTVerificationService writes the GST fields.

    The organization itself: memberships, roles, partners and documents hang
    off it. Historical documents must copy the fields they need, since a
    re-verification can change this row.
    """

    # What the person called the company on MakeSetu. Not the legal identity:
    # that's legal_name, from GST.
    name = models.CharField(max_length=255, blank=True)
    legal_name = models.CharField(max_length=255)
    trade_name = models.CharField(max_length=255, blank=True)
    gstin = models.CharField(max_length=15, unique=True, null=True, blank=True)
    gst_verified = models.BooleanField(default=False)
    # As GSTN words it: "Active", "Cancelled", "Suspended", ...
    gst_status = models.CharField(max_length=50, blank=True)
    gst_registration_date = models.DateField(null=True, blank=True)
    gst_cancellation_date = models.DateField(null=True, blank=True)
    taxpayer_type = models.CharField(max_length=100, blank=True)
    business_constitution = models.CharField(max_length=100, blank=True)
    principal_address = models.TextField(blank=True)
    city = models.CharField(max_length=100, blank=True)
    state = models.CharField(max_length=100, blank=True)
    state_code = models.CharField(max_length=10, blank=True)
    pincode = models.CharField(max_length=10, blank=True)
    # ISO 3166 code. Companies outside India have no GSTIN; selling to one is an export (sales.currency).
    country = models.CharField(max_length=2, default='IN')
    # E-invoicing applies once turnover has crossed Rs 5 crore in any year (einvoice.services).
    einvoice_applicable = models.BooleanField(default=False)
    gst_verified_at = models.DateTimeField(null=True, blank=True)
    # Letter of Undertaking for zero-rated exports without paying IGST. Filed
    # on the GST portal once per financial year; the ARN is quoted on
    # export invoices. Leave blank if the company exports on payment of IGST.
    lut_reference = models.CharField('LUT ARN', max_length=30, blank=True)
    lut_valid_until = models.DateField('LUT valid until', blank=True, null=True)

    # --- ERP organization (organizations app) ---------------------------
    # Characters 3-12 of the GSTIN. Decides TDS rates on the other side.
    pan = models.CharField('PAN', max_length=10, blank=True)
    # The sides this organization uses: buying = the Purchase module (PO,
    # GRN, purchase bills); selling = the Sales module (quotation, sales
    # order, invoice, dispatch). A manufacturer normally has both.
    buying_enabled = models.BooleanField(default=False)
    selling_enabled = models.BooleanField(default=False)
    # The ERP plan (plans.erp). Blank for a company added by GSTIN that
    # hasn't signed up yet (no organization).
    erp_plan = models.CharField('ERP plan', max_length=20, choices=ERP_PLAN_CHOICES, blank=True)
    # Whether other organizations can find this one by name in partner
    # search (organizations.partners). Off: only someone who already knows
    # the GSTIN can send it a request.
    findable = models.BooleanField(default=True)
    # On the organization's printed documents (printouts): invoices,
    # delivery challans and purchase orders.
    logo = models.ImageField(upload_to='company/logos/', blank=True)
    signature = models.ImageField(upload_to='company/signatures/', blank=True)
    signatory_name = models.CharField(max_length=100, blank=True)  # "Authorised signatory" under the signature
    invoice_terms = models.TextField(blank=True)  # printed at the foot of every tax invoice
    # TDS (tds app): the tax deduction account number, and whether purchases
    # of goods attract 194Q (turnover over ₹10 crore in the previous year).
    tan = models.CharField('TAN', max_length=10, blank=True)
    tds_194q = models.BooleanField('Deducts TDS under 194Q', default=False)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = 'companies'

    def __str__(self):
        return self.legal_name or self.name or f"Company #{self.pk}"

    def has_valid_lut(self, on=None):
        from django.utils import timezone
        on = on or timezone.localdate()
        return bool(self.lut_reference.strip()) and (self.lut_valid_until is None or self.lut_valid_until >= on)

    @property
    def is_organization(self):
        """Set up as an ERP organization (has an ERP plan), as opposed to a
        company only added by GSTIN as someone's partner."""
        return bool(self.erp_plan)


class PendingRegistration(models.Model):
    """A registration that hasn't confirmed its email yet (accounts.otp,
    accounts.views.register/verify_email). Holds everything needed to create
    the real User once the OTP is confirmed, so an unverified signup never
    touches the users table — only accounts.views.verify_email ever creates
    a User from this."""
    email = models.EmailField(max_length=254, unique=True)
    username = models.CharField(max_length=150)
    first_name = models.CharField(max_length=150)
    last_name = models.CharField(max_length=150)
    phone = models.CharField(max_length=15, blank=True, default='', db_default='')
    password = models.CharField(max_length=128)  # already hashed by UserRegistrationForm
    role = models.CharField(max_length=20)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"pending signup for {self.email}"


class EmailVerification(models.Model):
    """One OTP sent to confirm a pending registration's email (accounts.otp,
    accounts.views.verify_email). Each row is one code; a fresh resend
    creates a new row rather than reusing one, so old codes simply expire
    instead of being extended."""
    pending_registration = models.ForeignKey(PendingRegistration, on_delete=models.CASCADE, related_name='codes')
    code_hash = models.CharField(max_length=128)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ['-created_at']
        indexes = [models.Index(fields=['pending_registration', 'consumed_at'])]

    def __str__(self):
        return f"OTP for {self.pending_registration_id} issued {self.created_at:%Y-%m-%d %H:%M}"
