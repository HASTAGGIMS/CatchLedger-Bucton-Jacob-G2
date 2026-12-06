import os

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from accounts.models import User

DEMO_USERS = [
    ("demo_manager", "Manager", "Maria", "Santos"),
    ("demo_cashier", "Cashier", "Carlos", "Reyes"),
    ("demo_recorder", "Recorder", "Rosa", "Garcia"),
]


class Command(BaseCommand):
    help = (
        "Create one demo account per role, for local testing or for the grader's test "
        "accounts on a deployed site. Normally refuses to run unless DEBUG is True; on a "
        "production deploy (DEBUG=False), set DJANGO_ALLOW_SEED_DEMO_USERS=true and run this "
        "once by hand (e.g. in Render's Shell tab), then remove that env var."
    )

    def add_arguments(self, parser):
        parser.add_argument("--password", default="Demo-Pass-12345", help="Password for the demo accounts.")

    def handle(self, *args, **options):
        allow_in_production = os.getenv("DJANGO_ALLOW_SEED_DEMO_USERS", "").strip().lower() in ("1", "true", "yes")
        if not settings.DEBUG and not allow_in_production:
            raise CommandError(
                "Refusing to create demo accounts while DEBUG is False. To seed the three "
                "test accounts on a production deploy anyway, set DJANGO_ALLOW_SEED_DEMO_USERS=true "
                "for this one command run, then unset it."
            )
        for username, role, first, last in DEMO_USERS:
            user, created = User.objects.get_or_create(
                username=username,
                defaults={"email": f"{username}@example.com", "role": role, "first_name": first, "last_name": last},
            )
            user.set_password(options["password"])  # stored hashed, never plain text
            user.role, user.is_active = role, True
            user.save()
            self.stdout.write(f"{'Created' if created else 'Updated'} {role:<8} -> {username}")
        self.stdout.write(self.style.SUCCESS(f"Demo password: {options['password']}"))
