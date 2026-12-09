from django.core.management.base import BaseCommand

from apps.conversations.lifecycle import close_stale_conversations


class Command(BaseCommand):
    help = "End chats that nobody has written in for a long time (run it now and then, for example from cron)."

    def handle(self, *args, **options):
        self.stdout.write(f"Closed {close_stale_conversations()} forgotten chat(s).")
