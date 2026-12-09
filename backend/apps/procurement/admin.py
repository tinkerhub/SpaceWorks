from apps.object_storage_admin import StorageDocumentDeleteAdminMixin
from django.contrib import admin
from django.core.exceptions import PermissionDenied

from apps.audit import services as audit
from apps.makerspaces.models import Makerspace
from unfold.admin import ModelAdmin

from apps.procurement.admin_forms import ToBuyItemAdminForm
from apps.procurement.lifecycle import purchase_snapshot, retains_purchase_history
from apps.procurement.models import ToBuyItem, ToBuyReceipt
from apps.procurement.receipt_audit import removed_receipt_metadata
from apps.procurement.services import stamp_status_change
from apps.separability.tombstones import app_is_tombstoned
from config.admin_access import SuperuserOnlyModelAdmin
from config.admin_audit import AdminAuditMixin, record_admin_save


class RetainPurchaseAdminMixin:
    def has_delete_permission(self, request, obj=None):
        return (
            (obj is None or not retains_purchase_history(obj))
            and super().has_delete_permission(request, obj)
        )

    def delete_model(self, request, obj):
        locked = self._lock_purchase_deletion(ToBuyItem.objects.filter(pk=obj.pk))
        locked[0]._storage_guard = obj._storage_guard
        return super().delete_model(request, locked[0])

    def delete_queryset(self, request, queryset):
        self._lock_purchase_deletion(queryset)
        return super().delete_queryset(request, queryset)

    def _lock_purchase_deletion(self, queryset):
        spaces = queryset.order_by().values_list("makerspace_id", flat=True).distinct()
        list(Makerspace.objects.select_for_update(no_key=True).filter(pk__in=spaces).order_by("pk"))
        items = list(queryset.select_for_update().order_by("pk"))
        if not items or any(retains_purchase_history(item) for item in items):
            raise PermissionDenied("Received purchases must be retained.")
        return items

    def _audit_delete(self, request, obj):
        audit.record(
            request.user, "procurement.item_removed", makerspace=obj.makerspace, target=obj,
            meta={"before": purchase_snapshot(obj)},
        )
        super()._audit_delete(request, obj)


class ToBuyItemAdmin(
    StorageDocumentDeleteAdminMixin, RetainPurchaseAdminMixin,
    AdminAuditMixin, SuperuserOnlyModelAdmin, ModelAdmin,
):
    storage_makerspace_path = "makerspace_id"
    form = ToBuyItemAdminForm
    list_display = (
        "name",
        "makerspace",
        "kind",
        "machine_type",
        "quantity",
        "status",
        "vendor_name",
        "purchaser",
        "created_by",
        "created_at",
    )
    list_filter = ("kind", "status", "machine_type", "makerspace")
    search_fields = ("name", "link", "vendor_name", "makerspace__name", "makerspace__slug")
    readonly_fields = ("created_by", "purchaser", "ordered_at", "received_at", "created_at", "updated_at")
    fields = (
        "makerspace",
        "kind",
        "machine_type",
        "name",
        "quantity",
        "link",
        "status",
        "estimated_unit_cost",
        "vendor_name",
        "actual_unit_cost",
        "purchaser",
        "ordered_at",
        "received_at",
        "created_by",
        "created_at",
        "updated_at",
    )

    def get_readonly_fields(self, request, obj=None):
        fields = super().get_readonly_fields(request, obj)
        # The API fixes both at creation; a moved or re-kinded item would carry the old
        # space's machine type and audit trail.
        return fields if obj is None else (*fields, "makerspace", "kind")

    def get_form(self, request, obj=None, **kwargs):
        form_class = super().get_form(request, obj, **kwargs)

        class RequestBoundForm(form_class):
            def __init__(self, *args, **form_kwargs):
                super().__init__(*args, actor=request.user, **form_kwargs)

        return RequestBoundForm

    def save_model(self, request, obj, form, change):
        before = form.purchase_before
        if change:
            obj.refresh_from_db(fields=["inventory_received_quantity", "purchaser", "ordered_at", "received_at"])
            # The admin form cannot write the receipt balance or overwrite unstated fields.
            fields = set(form.changed_data) - {"makerspace", "kind"}
            if fields:
                obj.save(update_fields=[*sorted(fields), "updated_at"])
        else:
            obj.created_by = request.user
            super().save_model(request, obj, form, change)
        stamp_status_change(obj, request.user, before["status"] if before else None)
        if not change or form.changed_data:
            audit.record(
                request.user, "procurement.item_updated" if change else "procurement.item_added",
                makerspace=obj.makerspace, target=obj,
                meta={"before": before, "after": purchase_snapshot(obj)},
            )
            if change:
                record_admin_save(
                    request.user, obj, created=False, changed_fields=self.audit_changed_fields(form),
                    makerspace=obj.makerspace,
                )


class ToBuyReceiptAdmin(StorageDocumentDeleteAdminMixin, AdminAuditMixin, SuperuserOnlyModelAdmin, ModelAdmin):
    storage_makerspace_path = "to_buy_item__makerspace_id"
    list_display = ("id", "to_buy_item", "uploaded_by", "created_at")
    search_fields = ("object_key", "to_buy_item__name", "to_buy_item__makerspace__name")
    readonly_fields = ("to_buy_item", "object_key", "uploaded_by", "created_at")

    def _audit_delete(self, request, obj):
        audit.record(
            request.user, "procurement.receipt_removed",
            makerspace=obj.to_buy_item.makerspace, target=obj,
            meta=removed_receipt_metadata(obj),
        )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


# Registered rather than decorated, because the admin surface is exactly what a
# tombstone removes: the rows are retained and still reachable through the ORM and
# the purge path, but the deployment does not offer a screen for a module it no
# longer ships. The classes stay defined either way so the module still imports.
if not app_is_tombstoned("procurement"):
    admin.site.register(ToBuyItem, ToBuyItemAdmin)
    admin.site.register(ToBuyReceipt, ToBuyReceiptAdmin)
