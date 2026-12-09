from django.core.management.base import BaseCommand

from apps.core.retention import purge_old_data


class Command(BaseCommand):
    help = "Delete data older than each organization's retention setting and the platform log limits (run daily)."

    def handle(self, *args, **options):
        done = purge_old_data()
        self.stdout.write("Deleted " + ", ".join(f"{n} {k.replace('_', ' ')}" for k, n in done.items()) + ".")
