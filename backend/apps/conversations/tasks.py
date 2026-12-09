from celery import shared_task

from .lifecycle import close_stale_conversations


@shared_task(name="conversations.close_stale")
def close_stale_conversations_task():
    """Schedule this every few minutes (Celery beat or cron) so forgotten chats do not stay open."""
    return close_stale_conversations()


@shared_task(bind=True, name="conversations.deliver_handoff", max_retries=3)
def deliver_handoff_task(self, conversation_id, reason=""):
    from .handoff import DeliveryError, run_delivery

    try:
        return run_delivery(conversation_id, reason)
    except DeliveryError as exc:
        raise self.retry(exc=exc, countdown=30 * (2 ** self.request.retries))  # 30 s, 1 min, 2 min
