from django.apps import AppConfig


class MessagingConfig(AppConfig):
    """Conversations between organizations about an RFQ or an order, and
    notifications for people, across the app."""
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'messaging'
