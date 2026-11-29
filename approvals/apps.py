from django.apps import AppConfig


class ApprovalsConfig(AppConfig):
    """Multi-level approvals: chains of approvers by document type and amount."""
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'approvals'
    verbose_name = 'Approvals'
