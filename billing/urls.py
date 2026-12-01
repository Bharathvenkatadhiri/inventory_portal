from django.urls import path

from . import views

urlpatterns = [
    path('erp/payments/<int:pk>/return/', views.ERPPaymentReturnView.as_view(), name='billing-erp-return'),
    path('webhook/<str:gateway>/', views.WebhookView.as_view(), name='billing-webhook'),
    path('mock/checkout/<str:order_id>/', views.MockCheckoutView.as_view(), name='billing-mock-checkout'),
]
