"""Sign-up: the person (register, with the email confirmed by a one-time
code: verify_email), then their organization (CreateOrganization: GSTIN,
buying and/or selling, plan). Everything after that happens in the app."""
import logging

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_not_required
from django.db import transaction
from django.shortcuts import redirect, render
from django.views.generic import View

from core import login_throttle
from organizations import services as organization_services
from plans import erp

from . import otp
from .forms import OrganizationSetupForm, UserRegistrationForm
from .models import PendingRegistration
from .services import company_registration

User = get_user_model()

logger = logging.getLogger(__name__)


class CreateOrganization(View):
    """Sign-up step three: the person sets up their organization. Its GST
    identity comes only from this session's server-side GSTIN check; the
    form adds the sides it uses (buying, selling) and its plan. The person
    becomes its Org Admin. Inviting the team and connecting customers and
    suppliers happen after signing in."""
    template_name = 'register_organization.html'
    success_message = "Your organization is set up. Log in to get started."

    def dispatch(self, request, *args, **kwargs):
        self.signup_user = company_registration.signing_up_user(request)
        if self.signup_user is None:
            if request.session.get('pending_registration_id'):
                return redirect('verify-email')
            messages.error(request, "Start by creating your account.")
            return redirect('register')
        return super().dispatch(request, *args, **kwargs)

    def _render(self, form):
        return render(self.request, self.template_name, {
            'form': form,
            'first_name': self.signup_user.first_name,
            'plans': erp.cards(),
            'gst_verification': company_registration.session_verification(self.request),
        })

    def get(self, request):
        plan = request.session.get(SIGNUP_PLAN_SESSION_KEY)
        return self._render(OrganizationSetupForm(initial={'plan': plan if plan in erp.PLANS else erp.DEFAULT_PLAN}))

    def post(self, request):
        form = OrganizationSetupForm(request.POST)
        if not form.is_valid():
            return self._render(form)
        verification = company_registration.session_verification(request)
        if verification is None:
            form.add_error(None, "Please verify your company's GSTIN before submitting.")
            return self._render(form)
        conflict = company_registration.registration_conflict(request, verification.gstin)
        if conflict:
            form.add_error(None, conflict)
            return self._render(form)
        display_name = company_registration.display_name_from(request.POST.get('company_display_name'), verification)

        with transaction.atomic():
            company = company_registration.register_company(verification, display_name)
            company.save()
            organization_services.set_up_organization(
                company, self.signup_user, buying=form.cleaned_data['buying_enabled'],
                selling=form.cleaned_data['selling_enabled'], plan=form.cleaned_data['plan'],
            )

        company_registration.forget_session_verification(request)
        request.session.pop(SIGNUP_PLAN_SESSION_KEY, None)
        _end_profile_step(request)
        messages.success(request, self.success_message)
        return redirect('/')


def _start_profile_step(request, user):
    """Hands the new (not yet logged-in) user to the profile step via the session."""
    request.session['session_user_id'] = user.id
    request.session['session_username'] = user.username
    request.session['session_first_name'] = user.first_name
    request.session['session_last_name'] = user.last_name
    request.session['session_email'] = user.email


def _end_profile_step(request):
    for key in ('session_user_id', 'session_username', 'session_first_name', 'session_last_name', 'session_email'):
        request.session.pop(key, None)


SIGNUP_PLAN_SESSION_KEY = 'signup_plan'


def _remember_signup_plan(request):
    """A plan picked on the pricing page (register?plan=growth) is remembered
    through sign-up and preselected at the organization step."""
    plan = request.GET.get('plan')
    if plan is None:
        return
    if plan in erp.PLANS:
        request.session[SIGNUP_PLAN_SESSION_KEY] = plan
    else:
        request.session.pop(SIGNUP_PLAN_SESSION_KEY, None)


@login_not_required
def register(request):
    _remember_signup_plan(request)
    if request.method == 'POST':
        email = request.POST.get('email')

        if User.objects.filter(email=email, memberships__isnull=False).exists():
            # An account under this email already completed registration (it's
            # in an organization). Confirming that outright is exactly what the
            # login form's own "not registered" hint is capped to stop an
            # attacker learning by the bucketful, so it's capped the same way
            # here: registration_hint_allowed shares login's per-IP counter and
            # limit, so probing through this form spends the same budget a
            # wrong login would.
            form = UserRegistrationForm(request.POST)
            if login_throttle.registration_hint_allowed(request):
                form.add_error('email', 'An account with this email already exists. Please log in instead.')
            else:
                form.add_error('email', "We couldn't register with these details. If you already have an account, sign in instead.")
            return render(request, 'register_first.html', {'form': form})

        existing_user = User.objects.filter(email=email).first()
        if existing_user is not None:
            # A verified User row exists but registration wasn't finished
            # (the organization step was abandoned): resume
            # from there instead of erroring. Only with the right password:
            # without this check, typing someone else's email was enough to
            # take over their half-finished account.
            if not existing_user.check_password(request.POST.get('password1', '')):
                form = UserRegistrationForm(request.POST)
                if login_throttle.registration_hint_allowed(request):
                    form.add_error('email', 'An account with this email already exists. Enter its password to finish registering, or log in.')
                else:
                    form.add_error('email', "We couldn't register with these details. If you already have an account, sign in instead.")
                return render(request, 'register_first.html', {'form': form})
            if existing_user.memberships.exists():
                # Already on a company account (e.g. joined through an
                # invitation): there's no company step left to resume.
                form = UserRegistrationForm(request.POST)
                form.add_error('email', 'An account with this email already exists. Please log in instead.')
                return render(request, 'register_first.html', {'form': form})
            _start_profile_step(request, existing_user)
            return redirect('register-organization')

        pending = PendingRegistration.objects.filter(email=email).first()
        if pending is not None:
            # Step one was already submitted for this email but never
            # verified — resume it rather than creating a second pending
            # signup. Same right-password check as the existing_user case.
            if not otp.password_matches(pending, request.POST.get('password1', '')):
                form = UserRegistrationForm(request.POST)
                if login_throttle.registration_hint_allowed(request):
                    form.add_error('email', 'An account with this email already exists. Enter its password to finish registering, or log in.')
                else:
                    form.add_error('email', "We couldn't register with these details. If you already have an account, sign in instead.")
                return render(request, 'register_first.html', {'form': form})
            request.session['pending_registration_id'] = pending.id
            if otp.resend_allowed(pending):
                otp.issue_and_send(pending)
            return redirect('verify-email')

        form = UserRegistrationForm(request.POST)
        if form.is_valid():
            pending = otp.start_registration(form)
            request.session['pending_registration_id'] = pending.id
            return redirect('verify-email')
    else:
        form = UserRegistrationForm()
    return render(request, 'register_first.html', {'form': form})


@login_not_required
def verify_email(request):
    """Between account creation and the profile step: confirms the user
    controls the email address before a User row is ever created for them
    (accounts.otp holds the actual OTP logic and the pending signup data).
    Reached only via the session the register flow sets up — there's
    nothing to verify without it."""
    pending = PendingRegistration.objects.filter(pk=request.session.get('pending_registration_id')).first()
    if pending is None:
        messages.error(request, "Start by creating your account.")
        return redirect('register')

    if request.method == 'POST':
        if request.POST.get('action') == 'resend':
            if otp.resend_allowed(pending):
                otp.issue_and_send(pending)
                messages.success(request, f"A new code was sent to {pending.email}.")
            else:
                messages.error(request, "Too many codes requested. Please wait a few minutes and try again.")
            return redirect('verify-email')

        code = (request.POST.get('code') or '').strip()
        ok, reason = otp.verify(pending, code)
        if ok:
            user = otp.complete_registration(pending)
            request.session.pop('pending_registration_id', None)
            _start_profile_step(request, user)
            messages.success(request, "Email verified.")
            return redirect('register-organization')
        errors = {
            'no_pending': "That code has expired. Request a new one below.",
            'expired': "That code has expired. Request a new one below.",
            'locked': "Too many incorrect attempts. Request a new code below.",
            'mismatch': "That code isn't right. Please try again.",
        }
        messages.error(request, errors.get(reason, "That code isn't right. Please try again."))
    elif not otp.has_pending_code(pending):
        # First visit after register(), or the earlier code has expired —
        # make sure there's always a live one to enter.
        otp.issue_and_send(pending)

    return render(request, 'registration/verify_email.html', {'email': pending.email})
