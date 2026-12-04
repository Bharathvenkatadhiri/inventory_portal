"""Background jobs shared by every app."""
import io
import logging

from celery import shared_task
from django.core.cache import cache
from django.core.management import call_command

from .emails import send_template_email

logger = logging.getLogger(__name__)

# Management commands beat may run (CELERY_BEAT_SCHEDULE): nothing else.
SCHEDULED_COMMANDS = {'process_subscriptions', 'backup_database'}
# A run is skipped while the last one holds the lock; the lock lapses after this long
# in case a worker died mid-run.
LOCK_SECONDS = 60 * 60


@shared_task(bind=True, max_retries=3, default_retry_delay=60)
def send_template_email_task(self, to_email, subject_template, text_template, context, html_template=None):
    """core.emails.send_template_email as a job, retried if sending fails.
    `context` must be JSON-serialisable."""
    sent = send_template_email(to_email, subject_template, text_template, context, html_template=html_template)
    if not sent and not self.request.is_eager:
        raise self.retry()
    return sent


def queue_template_email(to_email, subject_template, text_template, context, html_template=None):
    """Sends the email from a worker, so the request doesn't wait on SMTP.
    If the broker can't be reached the email is sent inline instead: an
    OTP that never arrives is worse than a slower page. Like
    send_template_email, it never raises."""
    try:
        send_template_email_task.delay(to_email, subject_template, text_template, context, html_template)
    except Exception:
        logger.exception("Couldn't queue email (%s); sending it inline", text_template)
        send_template_email(to_email, subject_template, text_template, context, html_template=html_template)


@shared_task
def run_scheduled(command):
    """Runs one of SCHEDULED_COMMANDS (from Celery beat), unless the previous
    run is still going. Returns what it printed, or None when skipped."""
    if command not in SCHEDULED_COMMANDS:
        raise ValueError(f"{command!r} isn't a scheduled command.")
    lock = f"scheduled:{command}"
    if not cache.add(lock, 'running', LOCK_SECONDS):
        logger.warning("Skipped %s: the previous run hasn't finished", command)
        return None
    try:
        out = io.StringIO()
        call_command(command, stdout=out)
        logger.info("%s: %s", command, out.getvalue().strip())
        return out.getvalue()
    finally:
        cache.delete(lock)
