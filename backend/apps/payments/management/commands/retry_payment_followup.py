"""Recover a specific durable payment follow-up failure."""

from django.core.management.base import BaseCommand

from apps.payments.recovery_retry import retry_followup


class Command(BaseCommand):
    help = "Retry charge creation or release for a payment failure audit row."

    def add_arguments(self, parser):
        parser.add_argument("audit_id", type=int)

    def handle(self, *args, **options):
        payment_id = retry_followup(options["audit_id"])
        self.stdout.write(f"Payment {payment_id} follow-up complete.")
