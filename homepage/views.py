import logging

from django.conf import settings
from django.templatetags.static import static
from django.shortcuts import render, redirect, get_object_or_404
from django.http import Http404, HttpResponseRedirect
from django.urls import reverse
from django.utils.http import urlencode
from django.views.generic import View, TemplateView
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth import get_user_model, logout as auth_logout
from django.contrib.auth.views import (
    LoginView, LogoutView, PasswordChangeView, PasswordResetConfirmView, PasswordResetView,
)
from django.contrib import messages
from django.utils import timezone
from core import audit, login_throttle, session_security
from core.emails import send_template_email
from django.contrib.auth.mixins import UserPassesTestMixin
from accounts import otp
from plans import erp
from organizations import workspace
from .feedback import staff_summary
from .forms import PortalFeedbackForm
from .models import PortalFeedback

logger = logging.getLogger(__name__)


@login_not_required
def custom_404_view(request, exception):
    return render(request, '404.html', status=404)


class StaffRequiredMixin(UserPassesTestMixin):
    """Platform-staff screens. Being logged in is not enough, and every POST
    needs a recently entered password, so a hijacked staff session can't act
    on its own."""
    raise_exception = True

    def test_func(self):
        return self.request.user.is_staff

    def dispatch(self, request, *args, **kwargs):
        if request.method == 'POST' and request.user.is_authenticated and request.user.is_staff:
            reauth = session_security.require_recent_auth(request, request.get_full_path())
            if reauth is not None:
                return reauth
        return super().dispatch(request, *args, **kwargs)


class HomeView(View):
    """The public landing page; signed in, the app."""

    def get(self, request):
        if not request.user.is_authenticated:
            return render(request, "landing.html")
        if workspace.is_member(request.user):
            return redirect('erp-app')
        if request.user.is_staff:
            return redirect('admin:index')
        return render(request, 'organizations/no_access.html', status=403)


class AboutView(TemplateView):
    template_name = "about.html"


class HowItWorksView(TemplateView):
    template_name = "how_it_works.html"


class BuyerDemoView(TemplateView):
    """Public, no-login page that plays the buyer walkthrough video —
    reached by clicking "Watch Buyer Demo" on the marketing pages."""
    template_name = "demo_video.html"

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            role="buyer",
            page_title="Buyer Demo",
            video_url=static("videos/buyer-walkthrough.mp4"),
            heading="See the buyer workflow in action.",
            sub="Post an RFQ, compare quotes and track an order to delivery — in under a minute.",
            other_role_name="Supplier",
            other_role_url_name="demo-supplier",
            **kwargs,
        )


class SupplierDemoView(TemplateView):
    """Public, no-login page that plays the supplier walkthrough video —
    reached by clicking "Watch Supplier Demo" on the marketing pages."""
    template_name = "demo_video.html"

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            role="supplier",
            page_title="Supplier Demo",
            video_url=static("videos/supplier-walkthrough.mp4"),
            heading="See the supplier workflow in action.",
            sub="See matched RFQs, submit a quote and get awarded an order — in under a minute.",
            other_role_name="Buyer",
            other_role_url_name="demo-buyer",
            **kwargs,
        )


class FeaturesView(TemplateView):
    """The ERP's modules, and which plan includes each (plans.erp)."""
    template_name = "features.html"

    def get_context_data(self, **kwargs):
        return super().get_context_data(plans=erp.cards(), **kwargs)


class PricingView(TemplateView):
    """The public pricing page: the ERP plans, straight from plans.erp so
    it can't drift from what's enforced."""
    template_name = "pricing.html"

    def get_context_data(self, **kwargs):
        cards = erp.cards()
        return super().get_context_data(plans=cards, rows=erp.comparison_rows(), **kwargs)


class ContactView(TemplateView):
    template_name = "contact.html"


class PrivacyPolicyView(TemplateView):
    template_name = "privacy_policy.html"


class TermsOfServiceView(TemplateView):
    template_name = "terms_of_service.html"


class CareersView(TemplateView):
    template_name = "careers.html"


class SupplierCodeOfConductView(TemplateView):
    template_name = "supplier_code_of_conduct.html"


class CustomLoginView(LoginView):
    template_name = 'landing.html'

    def post(self, request, *args, **kwargs):
        # Checked before the password is, so a locked-out attacker learns
        # nothing more — not even whether the email is registered.
        if login_throttle.is_locked_out(request, self._posted_email()):
            minutes = settings.LOGIN_FAILURE_WINDOW_SECONDS // 60
            messages.error(request, f"Too many failed login attempts. Please try again in {minutes} minutes or reset your password.")
            return redirect(self._login_url())
        return super().post(request, *args, **kwargs)

    def _posted_email(self):
        return (self.request.POST.get('username') or '').strip()

    def _login_url(self):
        # Keep a (validated) ?next= across a failed attempt, so someone
        # sent here from the admin or a deep link still lands there after
        # they get the password right.
        next_url = self.get_redirect_url()
        return f"{reverse('login')}?{urlencode({'next': next_url})}" if next_url else reverse('login')

    def form_valid(self, form):
        login_throttle.clear_failures(self._posted_email())
        response = super().form_valid(form)
        # Default session behaviour (set globally) expires at browser close;
        # "Remember me" opts into a longer-lived session instead.
        if self.request.POST.get('remember_me'):
            self.request.session.set_expiry(60 * 60 * 24 * 14)  # 2 weeks
        else:
            self.request.session.set_expiry(0)
        return response

    def form_invalid(self, form):
        # Django's default LoginView re-renders the form in place (200) on
        # a bad login, which leaves the browser sitting on a POST response
        # — hitting refresh then pops a "Confirm Form Resubmission" prompt
        # (and can look like the page is just stuck). Redirect back to a
        # fresh GET instead and surface the error via the messages
        # framework, matching how register/logout feedback is shown.
        email = self._posted_email()
        login_throttle.record_failure(self.request, email)
        hint_allowed = login_throttle.ip_failure_count(self.request) <= settings.LOGIN_UNREGISTERED_HINT_LIMIT
        if hint_allowed and email and not get_user_model().objects.filter(email__iexact=email).exists():
            # The "unregistered" tag tells landing.html to add a Register
            # link and keep the toast up long enough to click it.
            messages.error(
                self.request,
                "The email ID you entered is not registered.",
                extra_tags='unregistered',
            )
        else:
            messages.error(self.request, "Incorrect email or password. Please try again.")
        return redirect(self._login_url())


class ReauthView(View):
    """Confirm your password before a high-value action (see
    core/session_security.py). Wrong passwords count toward the same
    lockout as the login form, so this can't be used to guess a password
    on an already-open session either."""
    template_name = 'registration/reauth.html'

    def _next(self, request):
        return session_security.safe_next(request, request.POST.get('next') or request.GET.get('next'))

    def get(self, request):
        return render(request, self.template_name, {'next': self._next(request)})

    def post(self, request):
        next_url = self._next(request)
        email = request.user.email
        if login_throttle.is_locked_out(request, email):
            minutes = settings.LOGIN_FAILURE_WINDOW_SECONDS // 60
            messages.error(request, f"Too many failed attempts. Please try again in {minutes} minutes.")
            return render(request, self.template_name, {'next': next_url})
        if not request.user.check_password(request.POST.get('password', '')):
            login_throttle.record_failure(request, email)
            messages.error(request, "That password isn't right. Please try again.")
            return render(request, self.template_name, {'next': next_url})
        login_throttle.clear_failures(email)
        session_security.mark_recently_authenticated(request)
        return redirect(next_url)


class ThrottledPasswordResetView(PasswordResetView):
    """Django's reset view sends an email on every submission. Past the
    per-IP or per-email limit (login_throttle.password_reset_allowed) it
    still shows the usual "check your email" page, so the limit reveals
    nothing, but sends no email."""
    template_name = 'registration/password_reset_form.html'
    email_template_name = 'registration/password_reset_email.html'
    subject_template_name = 'registration/password_reset_subject.txt'

    def form_valid(self, form):
        if not login_throttle.password_reset_allowed(self.request, form.cleaned_data.get('email', '')):
            logger.warning("Password reset throttled for IP %s", self.request.META.get('REMOTE_ADDR', 'unknown'))
            return HttpResponseRedirect(self.get_success_url())
        return super().form_valid(form)


class ThrottledPasswordResetConfirmView(PasswordResetConfirmView):
    """The "forgot password" link's reset-confirm step. Django's own
    SetPasswordForm already runs every AUTH_PASSWORD_VALIDATORS entry
    (including core.validators.PasswordHistoryValidator) before saving, so
    this only needs to record the new hash afterwards — the same bookkeeping
    every other place a password gets saved does."""

    def form_valid(self, form):
        response = super().form_valid(form)
        from core.password_history import record
        record(form.user, form.user.password)
        return response


class ThrottledPasswordChangeView(PasswordChangeView):
    """Change your own password (the account menu), step 1: the current
    password and the new one. Wrong current passwords count toward the same
    lockout as login and reauth. Nothing changes yet: the new password waits
    in this session and a code is emailed (accounts.otp); step 2,
    PasswordChangeVerifyView, applies it once the code is entered."""
    template_name = 'registration/password_change.html'

    def post(self, request, *args, **kwargs):
        if login_throttle.is_locked_out(request, request.user.email):
            minutes = settings.LOGIN_FAILURE_WINDOW_SECONDS // 60
            messages.error(request, f"Too many failed attempts. Please try again in {minutes} minutes.")
            return redirect('password_change')
        return super().post(request, *args, **kwargs)

    def form_invalid(self, form):
        if form.has_error('old_password'):
            login_throttle.record_failure(self.request, self.request.user.email)
        return super().form_invalid(form)

    def form_valid(self, form):
        user = self.request.user
        login_throttle.clear_failures(user.email)
        if not otp.password_change_resend_allowed(user):
            messages.error(self.request, "Too many codes requested. Please wait a few minutes and try again.")
            return redirect('password_change')
        otp.start_password_change(self.request, form.cleaned_data['new_password1'])
        return redirect('password_change_verify')


class PasswordChangeVerifyView(View):
    """Step 2: the code emailed in step 1. Only a correct code changes the
    password. Then every session on the account is signed out, this one
    included, and the user logs in again with the new password."""
    template_name = 'registration/password_change_verify.html'

    def get(self, request):
        if otp.pending_password_change(request) is None:
            return redirect('password_change')
        return render(request, self.template_name, {'ttl_minutes': otp.TTL_MINUTES})

    def post(self, request):
        if otp.pending_password_change(request) is None:
            messages.error(request, "Start again: enter your current and new password.")
            return redirect('password_change')
        user = request.user
        if request.POST.get('action') == 'resend':
            if otp.password_change_resend_allowed(user):
                otp.send_password_change_code(request)
                messages.success(request, f"A new code was sent to {user.email}.")
            else:
                messages.error(request, "Too many codes requested. Please wait a few minutes and try again.")
            return redirect('password_change_verify')

        new_hash, reason = otp.verify_password_change(request, (request.POST.get('code') or '').strip())
        if new_hash is None:
            messages.error(request, {
                'expired': "That code has expired. Send a new one below.",
                'locked': "Too many incorrect attempts. Send a new code below.",
            }.get(reason, "That code isn't right. Please try again."))
            return redirect('password_change_verify')

        user.password = new_hash
        user.save(update_fields=['password'])
        from core.password_history import record
        record(user, new_hash)
        logger.info("User %s changed their password", user.email)
        send_template_email(
            user.email, 'emails/password_changed_subject.txt', 'emails/password_changed.txt',
            {'name': user.first_name or user.email, 'email': user.email, 'changed_at': timezone.now(),
             'reset_url': f"{settings.SITE_URL}{reverse('password_reset')}"},
        )
        # Other sessions are already invalid (their stored password hash no
        # longer matches); end this one too.
        auth_logout(request)
        messages.success(request, "Your password has been changed. Please log in with your new password.")
        return redirect('login')


class CustomLogoutView(LogoutView):
    next_page = 'home'

    def post(self, request, *args, **kwargs):
        response = super().post(request, *args, **kwargs)
        messages.success(request, "You've been logged out successfully.")
        return response


class PortalFeedbackView(View):
    """A buyer or manufacturer rates MakeSetu. Submitting again
    updates their earlier feedback."""
    template_name = "feedback/portal_feedback.html"

    def get(self, request):
        existing = PortalFeedback.objects.filter(user=request.user).first()
        return render(request, self.template_name, {'form': PortalFeedbackForm(instance=existing), 'existing': existing})

    def post(self, request):
        existing = PortalFeedback.objects.filter(user=request.user).first()
        old_comment = existing.comment if existing else None
        form = PortalFeedbackForm(request.POST, instance=existing)
        if not form.is_valid():
            return render(request, self.template_name, {'form': form, 'existing': existing})
        feedback = form.save(commit=False)
        feedback.user = request.user
        feedback.role = request.user.role
        if old_comment is not None and feedback.comment != old_comment:
            # Staff featured the old wording, not this one.
            feedback.is_featured = False
        feedback.save()
        logger.info("Portal feedback %s/5 saved by %s", feedback.rating, request.user)
        if request.POST.get('logout'):
            # Sent from the rating prompt on the Log out button.
            auth_logout(request)
            messages.success(request, "Thanks for your feedback! You've been logged out.")
            return redirect('home')
        messages.success(request, "Thanks for your feedback!")
        return redirect('portal-feedback')


class PortalFeedbackSummaryView(StaffRequiredMixin, View):
    def get(self, request):
        return render(request, "feedback/portal_feedback_summary.html", {'summary': staff_summary()})


class PortalFeedbackModerateView(StaffRequiredMixin, View):
    """Staff feature a review (pinned first on the public site) or hide it."""
    def get_reauth_return_url(self):
        return reverse('portal-feedback-summary') + '#reviews'

    def post(self, request, pk, action):
        feedback = get_object_or_404(PortalFeedback, pk=pk)
        if action == 'feature':
            feedback.is_featured = not feedback.is_featured
        elif action == 'hide':
            feedback.is_hidden = not feedback.is_hidden
        else:
            raise Http404
        feedback.save(update_fields=['is_featured', 'is_hidden'])
        state = feedback.is_featured if action == 'feature' else feedback.is_hidden
        audit.record(request, f"feedback.{action}", feedback, "on" if state else "off")
        return redirect(reverse('portal-feedback-summary') + '#reviews')
