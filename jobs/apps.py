from django.apps import AppConfig


class JobsConfig(AppConfig):
    """Job costing: a customer's order as a job, its costs and margin."""
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'jobs'
    verbose_name = 'Job costing'
