from django.views.generic import RedirectView
import functools

from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import re_path, path, include
from django.conf import settings
from django.conf.urls.static import static
from django.conf.urls import handler404
from django.contrib.auth.decorators import login_not_required
from django.http import Http404
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme, urlencode
from core.api import api
from homepage import retired_pwa
from homepage.views import (
    CustomLoginView, CustomLogoutView, PasswordChangeVerifyView, ReauthView, ThrottledPasswordChangeView,
    ThrottledPasswordResetConfirmView, ThrottledPasswordResetView,
)

handler404 = 'homepage.views.custom_404_view'


def _api_urls():
    # The API answers 401 itself (core/api.py), so LoginRequiredMiddleware
    # mustn't turn its requests into redirects to the login page.
    # Some of Ninja's views are bound methods, which can't carry the
    # attribute, so each is wrapped (functools.wraps keeps csrf_exempt).
    patterns, app_name, namespace = api.urls
    for pattern in patterns:
        view = pattern.callback

        @functools.wraps(view)
        def exempt(request, *args, _view=view, **kwargs):
            return _view(request, *args, **kwargs)

        exempt.login_required = False
        pattern.callback = exempt
    return patterns, app_name, namespace


def _not_public(request, path):
    raise Http404


@login_not_required
def _admin_login(request):
    # Django admin's own login form has none of core/login_throttle's
    # brute-force lockout, so staff accounts — the most valuable ones —
    # could be password-guessed there without limit. Send it through the
    # throttled login page instead, coming back to the admin afterwards.
    next_url = request.GET.get('next') or reverse('admin:index')
    if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        next_url = reverse('admin:index')
    return redirect(f"{reverse('login')}?{urlencode({'next': next_url})}")


urlpatterns = [
    # Removes the service worker of the reverted installable-app release (see homepage/retired_pwa.py).
    path('sw.js', retired_pwa.service_worker, name='retired-service-worker'),
    path('admin/login/', _admin_login),
    path('admin/', admin.site.urls, name='admin'),
    path('login/', CustomLoginView.as_view(), name='login'),
    path('logout/', CustomLogoutView.as_view(), name='logout'),
    path('reauth/', ReauthView.as_view(), name='reauth'),
    path('password-change/', ThrottledPasswordChangeView.as_view(), name='password_change'),
    path('password-change/verify/', PasswordChangeVerifyView.as_view(), name='password_change_verify'),

    path('password-reset/', ThrottledPasswordResetView.as_view(), name='password_reset'),
    path('password-reset/done/', auth_views.PasswordResetDoneView.as_view(
        template_name='registration/password_reset_done.html',
    ), name='password_reset_done'),
    path('reset/<uidb64>/<token>/', ThrottledPasswordResetConfirmView.as_view(
        template_name='registration/password_reset_confirm.html',
    ), name='password_reset_confirm'),
    path('reset/done/', auth_views.PasswordResetCompleteView.as_view(
        template_name='registration/password_reset_complete.html',
    ), name='password_reset_complete'),

    path('api/gst/', include('gst.urls')),
    path('api/v1/', _api_urls()),

    path('', include('organizations.urls')),
    path('', include('homepage.urls')),
    path('accounts/', include('accounts.urls')),
    path('billing/', include('billing.urls')),
    # The old marketplace pages: the marketplace is part of the app now.
    re_path(r'^marketplace/', RedirectView.as_view(url='/app/', permanent=False)),
]

if settings.DEBUG:
    # Private uploads (drawings, quote documents, message attachments, progress
    # photos) are deliberately not served here: they go through views that check
    # the viewer may see them.
    urlpatterns += [
        # Same as nginx/test.conf: private uploads only go out through the app's own checks.
        re_path(rf"^{settings.MEDIA_URL.lstrip('/')}(rfq|messages|message_attachments|orders)/", _not_public),
    ] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)