from django.contrib import admin

from .models import OrganizationPayment, OrganizationSubscription, WebhookEvent


@admin.register(WebhookEvent)
class WebhookEventAdmin(admin.ModelAdmin):
    list_display = ('received_at', 'gateway', 'event_type', 'event_id', 'processed_at', 'result')
    list_filter = ('gateway', 'event_type')
    search_fields = ('event_id',)
    readonly_fields = [f.name for f in WebhookEvent._meta.fields]

    def has_add_permission(self, request):
        return False


@admin.register(OrganizationSubscription)
class OrganizationSubscriptionAdmin(admin.ModelAdmin):
    list_display = ('company', 'plan', 'status', 'expires_at', 'auto_renew')
    list_filter = ('plan', 'status')
    search_fields = ('company__name', 'company__gstin')


@admin.register(OrganizationPayment)
class OrganizationPaymentAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'subscription', 'kind', 'plan', 'amount', 'status', 'applied', 'needs_refund')
    list_filter = ('status', 'kind', 'needs_refund', 'gateway')
    readonly_fields = [f.name for f in OrganizationPayment._meta.fields]

    def has_add_permission(self, request):
        return False
