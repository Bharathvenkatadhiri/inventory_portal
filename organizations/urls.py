from django.urls import path, re_path

from django.contrib.auth.decorators import login_not_required

from . import public_views, views

urlpatterns = [
    path('app/', views.app_shell, name='erp-app'),
    re_path(r'^app/(?P<path>.+)$', views.app_shell, name='erp-app-path'),
    path('accounts/invitations/<str:token>/', views.accept_invitation, name='org-invitation-accept'),
    # The public supplier directory: no sign-in needed.
    path('suppliers/', login_not_required(public_views.SupplierDirectoryView.as_view()), name='public-suppliers'),
    path('suppliers/<int:company_id>-<slug:slug>/', login_not_required(public_views.SupplierPageView.as_view()),
         name='public-supplier'),
]
