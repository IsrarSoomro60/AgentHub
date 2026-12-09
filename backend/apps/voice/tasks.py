from celery import shared_task

from .engine import close_stale_calls


@shared_task(name="voice.close_stale_calls")
def close_stale_calls_task():
    """Schedule this every few minutes (Celery beat or cron) so abandoned calls never stay open."""
    return close_stale_calls()
