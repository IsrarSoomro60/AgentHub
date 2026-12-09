from django.core.management.base import BaseCommand

from apps.voice.engine import close_stale_calls


class Command(BaseCommand):
    help = "Close voice calls that nobody is on any more (run it every few minutes, for example from cron)."

    def handle(self, *args, **options):
        self.stdout.write(f"Closed {close_stale_calls()} abandoned call(s).")
