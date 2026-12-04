from django.apps import AppConfig


class MaintenanceConfig(AppConfig):
    """Machine maintenance: preventive plans, breakdowns, spares and downtime."""
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'maintenance'
    verbose_name = 'Maintenance'
