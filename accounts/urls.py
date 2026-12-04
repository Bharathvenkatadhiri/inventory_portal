from django.contrib.auth.decorators import login_not_required
from django.urls import path
from django.views.generic import RedirectView

from . import views

urlpatterns = [
    path('register', views.register, name='register'),
    path('verify-email', views.verify_email, name='verify-email'),
    # login_not_required must wrap the as_view() result, not decorate the
    # class itself: View.as_view() doesn't propagate class-level
    # attributes to the callable that LoginRequiredMiddleware inspects.
    path('register-organization', login_not_required(views.CreateOrganization.as_view()), name='register-organization'),
    # The old profile page: everything about the person and the company is in the app now.
    path('profile', RedirectView.as_view(url='/app/settings/company', permanent=False), name='profile'),
]
