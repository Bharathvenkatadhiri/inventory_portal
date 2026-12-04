
from django.conf import settings
from django.core import mail
from django.core.cache import cache
from django.test import TestCase, Client, override_settings
from django.urls import reverse
from django.utils import timezone

from core.models import User
from accounts.models import Company, PendingRegistration
from gst.models import GSTVerification
from gst.views import SESSION_KEY as GST_SESSION_KEY

# See homepage/tests.py's LoginViewTests for why: templates using {% static %}
# need this override under `manage.py test`'s settings — the manifest
# storage used in prod requires a `collectstatic` run this dev environment
# hasn't done.
DASHBOARD_TEST_STORAGES = override_settings(
    STORAGES={
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    }
)

ACTIVE_GSTIN = "33AAAAA0000A1Z5"


def verify_gstin_for_session(client, gstin=ACTIVE_GSTIN, **fields):
    """What gst.views.verify_gstin leaves behind for the sign-up step: a
    successful GSTVerification remembered in the session."""
    values = dict(
        gstin=gstin, provider="mock", status=GSTVerification.Status.SUCCESS,
        legal_name="Verified Legal Name Private Limited", trade_name="Verified Trade Name", gst_status="Active",
        business_constitution="Private Limited Company", taxpayer_type="Regular", state="Tamil Nadu",
        state_code=gstin[:2], pincode="600001", verified_at=timezone.now(),
        principal_address={"address": "1 Verified Street, Chennai - 600001", "city": "Chennai"},
    )
    values.update(fields)
    verification = GSTVerification.objects.create(**values)
    session = client.session
    session[GST_SESSION_KEY] = verification.pk
    session.save()
    return verification


@DASHBOARD_TEST_STORAGES
class SignUpAccountTests(TestCase):
    """Sign-up step one creates a person, not a buyer or supplier: they're
    an ERP member whose abilities come from their organization role. It
    must never make them a Django staff user (an old account-type field
    once did)."""

    def setUp(self):
        cache.clear()
        mail.outbox.clear()
        self.url = reverse("register")

    def _payload(self, email, **extra):
        data = {
            "first_name": "Test", "last_name": "User", "email": email, "phone": "+91 98765 43210",
            "password1": "A-strong-passw0rd", "password2": "A-strong-passw0rd",
        }
        data.update(extra)
        return data

    def _verify(self):
        for line in mail.outbox[-1].body.splitlines():
            line = line.strip()
            if line.isdigit() and len(line) == 6:
                return self.client.post(reverse("verify-email"), {"code": line})
        raise AssertionError(f"No 6-digit code found in email body: {mail.outbox[-1].body!r}")

    def test_sign_up_creates_a_member_with_the_email_as_username(self):
        response = self.client.post(self.url, data=self._payload("person1@example.com"))
        self.assertEqual(response.status_code, 302)
        # No User row until the email is verified.
        self.assertFalse(User.objects.filter(email="person1@example.com").exists())
        self._verify()
        user = User.objects.get(email="person1@example.com")
        self.assertEqual((user.role, user.username, user.phone), ("member", "person1@example.com", "+919876543210"))
        self.assertFalse(user.is_staff)

    def test_posted_account_type_or_staff_flags_are_ignored(self):
        self.client.post(self.url, data=self._payload("person2@example.com", account_type="supplier", is_staff="on",
                                                      role="admin", username="chosen"))
        self._verify()
        user = User.objects.get(email="person2@example.com")
        self.assertEqual((user.role, user.username, user.is_staff), ("member", "person2@example.com", False))

    def test_username_taken_by_an_older_account_gets_a_suffix(self):
        User.objects.create_user(username="person3@example.com", email="someone-else@example.com", password="x")
        self.client.post(self.url, data=self._payload("person3@example.com"))
        self._verify()
        user = User.objects.get(email="person3@example.com")
        self.assertTrue(user.username.startswith("person3@example.com-"))

    def test_phone_is_optional_but_checked(self):
        response = self.client.post(self.url, data=self._payload("person4@example.com", phone="12"))
        self.assertContains(response, "valid mobile number")
        self.client.post(self.url, data=self._payload("person5@example.com", phone=""))
        self._verify()
        self.assertEqual(User.objects.get(email="person5@example.com").phone, "")


@DASHBOARD_TEST_STORAGES
class StrongPasswordTests(TestCase):
    """Registration only accepts a strong password, entered the same way
    twice (core.validators.StrongPasswordValidator plus Django's own)."""

    def setUp(self):
        cache.clear()
        mail.outbox.clear()

    def register(self, password, confirm=None):
        return self.client.post(reverse("register"), {
            "username": "pwuser", "first_name": "Priya", "last_name": "Sharma", "email": "pwuser@example.com",
            "password1": password, "password2": password if confirm is None else confirm, "account_type": "buyer",
        })

    def password_errors(self, response):
        form = response.context["form"]
        return list(form.errors.get("password1", [])), list(form.errors.get("password2", []))

    def test_each_missing_rule_is_reported_under_the_password(self):
        cases = {
            "lowercase-only-1!": "uppercase",
            "UPPERCASE-ONLY-1!": "lowercase",
            "No-Digits-Here!": "number",
            "NoSymbols123abc": "special character",
            "Sh0rt!": "too short",
        }
        for password, expected in cases.items():
            response = self.register(password)
            self.assertEqual(response.status_code, 200, password)
            password1, password2 = self.password_errors(response)
            self.assertTrue(any(expected in error for error in password1), (password, password1))
            self.assertEqual(password2, [], password)
        self.assertFalse(PendingRegistration.objects.exists())

    def test_common_or_personal_passwords_are_refused(self):
        password1, _ = self.password_errors(self.register("Password@123"))
        self.assertTrue(password1)
        password1, _ = self.password_errors(self.register("Pwuser@example1"))
        self.assertTrue(any("too similar" in error for error in password1), password1)

    def test_easy_patterns_are_refused(self):
        for password in ("Kaaa-river7", "Abcd-river7!", "River-1234!", "River-4321!", "River-ZYXW-7!"):
            password1, _ = self.password_errors(self.register(password))
            self.assertTrue(any("easy patterns" in error for error in password1), (password, password1))
        from core.validators import StrongPasswordValidator
        for password in ("Str0ng!Passphrase", "A-strong-passw0rd", "Abd-river-1357!", "Mill-77-Gear#"):
            self.assertFalse(StrongPasswordValidator._has_easy_pattern(password), password)

    def test_mismatched_confirmation_is_refused(self):
        response = self.register("Str0ng!Passphrase", confirm="Str0ng!Passphrasf")
        _, password2 = self.password_errors(response)
        self.assertTrue(any("match" in error for error in password2), password2)
        self.assertFalse(PendingRegistration.objects.exists())
        self.assertEqual(mail.outbox, [])

    def test_strong_matching_password_proceeds(self):
        response = self.register("Str0ng!Passphrase")
        self.assertRedirects(response, reverse("verify-email"), fetch_redirect_response=False)
        self.assertTrue(PendingRegistration.objects.filter(email="pwuser@example.com").exists())

    def test_page_lists_the_rules_and_the_match_check(self):
        page = self.client.get(reverse("register"))
        for text in ("At least 8 characters", "An uppercase letter", "A lowercase letter", "A number", "A special character",
                     "No easy patterns", 'id="password-match"', "Passwords match", 'id="password-strength"',
                     "Only strong passwords are accepted", "Very strong"):
            self.assertContains(page, text)

    def test_reset_confirm_page_shows_the_live_checks(self):
        from django.contrib.auth.tokens import default_token_generator
        from django.utils.encoding import force_bytes
        from django.utils.http import urlsafe_base64_encode
        user = User.objects.create_user(username="reset@example.com", email="reset@example.com", password="A-strong-passw0rd")
        url = reverse("password_reset_confirm", args=[urlsafe_base64_encode(force_bytes(user.pk)),
                                                      default_token_generator.make_token(user)])
        page = self.client.get(url, follow=True)
        for text in ('id="password-strength"', 'id="password-rules"', 'id="password-match"', 'id="password-reset-submit"'):
            self.assertContains(page, text)


@override_settings(
    # register_first.html uses {% static %}; see DASHBOARD_TEST_STORAGES.
    STORAGES={
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    }
)
class RegisterViewTests(TestCase):
    """
    accounts.views.register(): an email that already belongs to someone in an
    organization gets a (capped) "already exists" error, not a silent re-render.
    """

    def setUp(self):
        cache.clear()  # the "already exists" hint shares login's per-IP throttle counter
        self.client = Client()
        self.url = reverse("register")

    def _payload(self, username, email, account_type):
        return {
            "username": username,
            "first_name": "Test",
            "last_name": "User",
            "password1": "A-strong-passw0rd",
            "password2": "A-strong-passw0rd",
            "email": email,
            "account_type": account_type,
        }

    def test_email_of_an_organization_member_shows_error(self):
        self._duplicate_owner("taken@example.com")
        response = self.client.post(self.url, data=self._payload("newsupplier", "taken@example.com", "supplier"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "An account with this email already exists")
        self.assertEqual(User.objects.filter(email="taken@example.com").count(), 1)

    def test_existing_user_without_profile_resumes_registration(self):
        # Simulates step 1 having completed in an earlier visit and its
        # email already verified, but the supplier/customer form (step 2)
        # never being submitted.
        User.objects.create_user(
            username="abandoned", email="abandoned@example.com", password="A-strong-passw0rd", role="manufacturer",
            email_verified=True,
        )
        response = self.client.post(self.url, data=self._payload("abandoned", "abandoned@example.com", "supplier"))
        self.assertRedirects(response, reverse("register-organization"))
        self.assertEqual(self.client.session["session_email"], "abandoned@example.com")

    def test_resuming_an_unverified_account_is_sent_back_to_verify_its_email(self):
        # Step one was submitted earlier but the OTP was never confirmed, so
        # there's a PendingRegistration but no User row yet.
        from django.contrib.auth.hashers import make_password
        from accounts.models import PendingRegistration
        PendingRegistration.objects.create(
            email="halfdone@example.com", username="halfdone", first_name="Test", last_name="User",
            password=make_password("A-strong-passw0rd"), role="manufacturer",
        )
        response = self.client.post(self.url, data=self._payload("halfdone", "halfdone@example.com", "supplier"))
        self.assertRedirects(response, reverse("verify-email"))
        self.assertFalse(User.objects.filter(email="halfdone@example.com").exists())

    def test_resuming_someone_elses_registration_needs_their_password(self):
        User.objects.create_user(username="victim", email="victim@example.com", password="their-own-passw0rd", role="manufacturer")
        response = self.client.post(self.url, data=self._payload("victim", "victim@example.com", "supplier"))
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("session_user_id", self.client.session)

    def _duplicate_owner(self, email):
        """Someone who finished signing up: they're in an organization."""
        from organizations.tests import make_organization
        number = Company.objects.count() + 1
        make_organization(f"Existing {number}", f"33AAAAA{number:04d}A1Z5", email)

    def test_already_exists_hint_is_capped_per_ip_then_falls_back_to_a_neutral_message(self):
        # Previously unlimited: this form alone let anyone script a check
        # of which emails have accounts, bypassing the login form's own
        # 3-hint cap. Now it shares that same per-IP budget.
        self._duplicate_owner("takenA@example.com")
        limit = settings.LOGIN_UNREGISTERED_HINT_LIMIT
        for _ in range(limit):
            response = self.client.post(self.url, data=self._payload("probeA", "takenA@example.com", "buyer"))
            self.assertContains(response, "An account with this email already exists")
        response = self.client.post(self.url, data=self._payload("probeA", "takenA@example.com", "buyer"))
        self.assertNotContains(response, "An account with this email already exists")
        self.assertContains(response, "sign in instead")

    def test_the_cap_is_shared_across_different_emails_checked_from_one_ip(self):
        # An IP-wide budget, not per-email: exhausting it on one probe
        # hides the hint for every other email too, so scripting through a
        # list still only gets a handful of confirmed hits.
        self._duplicate_owner("takenB1@example.com")
        self._duplicate_owner("takenB2@example.com")
        limit = settings.LOGIN_UNREGISTERED_HINT_LIMIT
        for _ in range(limit):
            self.client.post(self.url, data=self._payload("probeB", "takenB1@example.com", "buyer"))
        response = self.client.post(self.url, data=self._payload("probeB", "takenB2@example.com", "buyer"))
        self.assertNotContains(response, "An account with this email already exists")

    def test_the_cap_is_shared_with_logins_own_failure_counter(self):
        # registration_hint_allowed spends from the exact cache key/window
        # a failed login uses, so probing through one form eats the
        # other's budget too.
        from core import login_throttle
        self._duplicate_owner("takenC@example.com")

        class FakeRequest:
            META = {"REMOTE_ADDR": "127.0.0.1"}
        for _ in range(settings.LOGIN_UNREGISTERED_HINT_LIMIT):
            login_throttle.record_failure(FakeRequest(), "someone-else@example.com")
        response = self.client.post(self.url, data=self._payload("probeC", "takenC@example.com", "buyer"))
        self.assertNotContains(response, "An account with this email already exists")

    def test_a_different_ip_still_gets_its_own_hint(self):
        self._duplicate_owner("takenD@example.com")
        limit = settings.LOGIN_UNREGISTERED_HINT_LIMIT
        for _ in range(limit):
            self.client.post(self.url, data=self._payload("probeD", "takenD@example.com", "buyer"), REMOTE_ADDR="10.0.0.5")
        response = self.client.post(self.url, data=self._payload("probeD", "takenD@example.com", "buyer"), REMOTE_ADDR="10.0.0.6")
        self.assertContains(response, "An account with this email already exists")

    def test_a_brand_new_email_never_spends_the_budget(self):
        limit = settings.LOGIN_UNREGISTERED_HINT_LIMIT
        for i in range(limit + 2):
            response = self.client.post(self.url, data=self._payload(f"newuser{i}", f"newuser{i}@example.com", "buyer"))
            self.assertEqual(response.status_code, 302)  # registration proceeds every time


@override_settings(
    # register_first.html and verify_email.html use {% static %}; see the
    # identical note on CreateSupplierSecurityTests above.
    STORAGES={
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    }
)
class EmailVerificationTests(TestCase):
    """Registration pauses at an OTP step between account creation and the
    organization step (accounts.otp, accounts.views.verify_email)."""

    def setUp(self):
        cache.clear()
        mail.outbox.clear()
        self.url = reverse("register")

    def _payload(self, username, email, account_type="buyer"):
        return {
            "username": username, "first_name": "Test", "last_name": "User",
            "password1": "A-strong-passw0rd", "password2": "A-strong-passw0rd",
            "email": email, "account_type": account_type,
        }

    def _register(self, username="otpuser", email="otpuser@example.com", account_type="buyer"):
        return self.client.post(self.url, data=self._payload(username, email, account_type))

    def _sent_code(self):
        # The code isn't stored in the clear; pull it back out of the email
        # actually sent, the same way a real user would read it.
        for line in mail.outbox[-1].body.splitlines():
            line = line.strip()
            if line.isdigit() and len(line) == 6:
                return line
        raise AssertionError(f"No 6-digit code found in email body: {mail.outbox[-1].body!r}")

    def test_registering_sends_a_code_and_redirects_to_verify_without_creating_a_user(self):
        response = self._register()
        self.assertRedirects(response, reverse("verify-email"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("otpuser@example.com", mail.outbox[0].to)
        # Nothing lands in the users table until the code is confirmed.
        self.assertFalse(User.objects.filter(email="otpuser@example.com").exists())
        from accounts.models import PendingRegistration
        self.assertTrue(PendingRegistration.objects.filter(email="otpuser@example.com").exists())

    def test_cannot_reach_the_organization_step_before_verifying(self):
        self._register()
        response = self.client.get(reverse("register-organization"))
        self.assertRedirects(response, reverse("verify-email"))

    def test_correct_code_verifies_creates_the_user_and_moves_on_to_the_organization_step(self):
        self._register()
        code = self._sent_code()
        response = self.client.post(reverse("verify-email"), {"code": code})
        self.assertRedirects(response, reverse("register-organization"))
        user = User.objects.get(email="otpuser@example.com")
        self.assertTrue(user.email_verified)
        # The pending signup is consumed, not left behind.
        from accounts.models import PendingRegistration
        self.assertFalse(PendingRegistration.objects.filter(email="otpuser@example.com").exists())
        # And the organization step is reachable now.
        self.assertEqual(self.client.get(reverse("register-organization")).status_code, 200)

    def test_wrong_code_is_rejected_and_does_not_create_a_user(self):
        self._register()
        self._sent_code()
        response = self.client.post(reverse("verify-email"), {"code": "000000"})
        self.assertContains(response, "code isn")
        self.assertFalse(User.objects.filter(email="otpuser@example.com").exists())

    def test_too_many_wrong_attempts_locks_the_code(self):
        from accounts.otp import MAX_ATTEMPTS
        self._register()
        code = self._sent_code()
        for _ in range(MAX_ATTEMPTS):
            self.client.post(reverse("verify-email"), {"code": "000000"})
        response = self.client.post(reverse("verify-email"), {"code": code})  # even the real code, now locked
        self.assertContains(response, "Too many incorrect attempts")
        self.assertFalse(User.objects.filter(email="otpuser@example.com").exists())

    def test_resend_issues_a_new_code_and_is_rate_limited(self):
        from accounts.otp import RESEND_LIMIT
        self._register()  # counts as the first of RESEND_LIMIT sends in the window
        first_code = self._sent_code()
        for _ in range(RESEND_LIMIT - 1):
            self.client.post(reverse("verify-email"), {"action": "resend"})
        self.assertEqual(len(mail.outbox), RESEND_LIMIT)
        response = self.client.post(reverse("verify-email"), {"action": "resend"}, follow=True)
        self.assertContains(response, "Too many codes requested")
        self.assertEqual(len(mail.outbox), RESEND_LIMIT)  # the throttled attempt sent nothing
        # The very first code no longer verifies once a new one replaces it.
        response = self.client.post(reverse("verify-email"), {"code": first_code})
        self.assertContains(response, "code isn")

    def test_verify_email_without_a_pending_registration_sends_back_to_register(self):
        self.assertRedirects(self.client.get(reverse("verify-email")), reverse("register"))

    def test_revisiting_verify_email_after_completing_it_sends_back_to_register(self):
        # Once verified, the pending signup is gone and session no longer
        # points at it — register() is what resumes an already-verified,
        # profile-incomplete account from here.
        self._register()
        self.client.post(reverse("verify-email"), {"code": self._sent_code()})
        self.assertRedirects(self.client.get(reverse("verify-email")), reverse("register"))
