from django.apps import AppConfig


class MrpConfig(AppConfig):
    """Material requirements planning: what to make and buy, and by when."""
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'mrp'
    verbose_name = 'MRP'
