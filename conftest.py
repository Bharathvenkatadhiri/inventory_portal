"""Test-run settings.

Django's default password hasher (PBKDF2, 870,000 iterations) takes ~0.3s
per hash by design; tests create users, log in and issue hashed OTP codes
hundreds of times, so it dominated the run. MD5 is what Django's docs
recommend for tests. Never use it outside tests.

Hidden options (organizations.hidden_options) are all shown in tests, so the
tests of hidden features keep proving they still work and can be switched
back on. Tests of the focused setup use
override_settings(HIDDEN_OPTIONS=hidden_options.DEFAULT_HIDDEN).
"""


def pytest_configure(config):
    from django.conf import settings

    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
    settings.HIDDEN_OPTIONS = []
