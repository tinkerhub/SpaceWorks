from django.apps import AppConfig
from django.db.models.signals import post_migrate


class ProcurementConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.procurement"
    label = "procurement"

    def ready(self):
        from apps.separability.tombstones import register_separable_app

        # Retention, not runtime: the receiver removes the private receipt object
        # from storage on every delete path, including a purge of a tombstoned app.
        # Deregistering it when tombstoned is what would leak the bucket.
        from apps.procurement import signals

        post_migrate.connect(signals.reconcile_legacy_receipt_quantities, sender=self)
        register_separable_app("procurement")
