"""Refund-owed bookkeeping on a settled charge whose subject was cancelled.

Two nullable columns, so every existing row is untouched (both NULL) and the check
constraints hold trivially: on a deployment that never charged for a booking or an event
this migration changes nothing observable. The terminal-guard trigger additionally makes
each marker write-once once set; it is otherwise byte-for-byte the 0013 function, which the
reverse restores.
"""

from django.db import migrations, models


FORWARD_SQL = """CREATE OR REPLACE FUNCTION payments_payment_terminal_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF current_setting('app.allow_immutable_delete', true) = 'on' THEN RETURN OLD; END IF;
    RAISE EXCEPTION 'payment is immutable';
  END IF;
  IF TG_OP = 'UPDATE' AND (
    (OLD.refund_due_at IS NOT NULL AND NEW.refund_due_at IS DISTINCT FROM OLD.refund_due_at)
    OR (OLD.refunded_at IS NOT NULL AND NEW.refunded_at IS DISTINCT FROM OLD.refunded_at)
  ) THEN
    RAISE EXCEPTION 'payment refund markers are write-once';
  END IF;
  IF TG_OP = 'UPDATE' AND OLD.status <> 'pending' AND (NEW.status <> OLD.status OR NEW.amount <> OLD.amount) THEN
    IF current_setting('app.allow_waived_online_settlement', true) = 'on'
       AND OLD.status = 'waived' AND NEW.status = 'paid_online' AND NEW.amount = OLD.amount THEN
      RETURN NEW;
    END IF;
    RAISE EXCEPTION 'terminal payment is immutable';
  END IF;
  RETURN COALESCE(NEW, OLD);
END; $$;"""

REVERSE_SQL = """CREATE OR REPLACE FUNCTION payments_payment_terminal_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF current_setting('app.allow_immutable_delete', true) = 'on' THEN RETURN OLD; END IF;
    RAISE EXCEPTION 'payment is immutable';
  END IF;
  IF TG_OP = 'UPDATE' AND OLD.status <> 'pending' AND (NEW.status <> OLD.status OR NEW.amount <> OLD.amount) THEN
    IF current_setting('app.allow_waived_online_settlement', true) = 'on'
       AND OLD.status = 'waived' AND NEW.status = 'paid_online' AND NEW.amount = OLD.amount THEN
      RETURN NEW;
    END IF;
    RAISE EXCEPTION 'terminal payment is immutable';
  END IF;
  RETURN COALESCE(NEW, OLD);
END; $$;"""


class Migration(migrations.Migration):
    dependencies = [("payments", "0014_default_currency_inr")]

    operations = [
        migrations.AddField(
            model_name="payment",
            name="refund_due_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="payment",
            name="refunded_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddConstraint(
            model_name="payment",
            constraint=models.CheckConstraint(
                condition=models.Q(refund_due_at__isnull=True)
                | models.Q(status__in=("paid_online", "paid_offline")),
                name="payment_refund_due_only_when_paid",
            ),
        ),
        migrations.AddConstraint(
            model_name="payment",
            constraint=models.CheckConstraint(
                condition=models.Q(refunded_at__isnull=True)
                | models.Q(refund_due_at__isnull=False),
                name="payment_refunded_requires_refund_due",
            ),
        ),
        # Function replaced AFTER the columns exist, and restored BEFORE they are dropped
        # on reverse (operations unwind in reverse order), so neither direction ever has a
        # trigger body naming a missing column.
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
    ]
