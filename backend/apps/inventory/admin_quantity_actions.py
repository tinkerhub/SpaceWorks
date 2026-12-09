"""Quantity actions on InventoryProduct in /control/: every bucket move goes through the
Availability module (the only place quantity counts change) and is audited."""

from django.contrib import admin
from django.contrib import messages
from django.contrib.admin.helpers import ACTION_CHECKBOX_NAME
from django.db import transaction
from django.template.response import TemplateResponse

from apps.inventory import availability
from apps.inventory.admin_forms import NeedsFixQuantityForm


class InventoryQuantityActionsMixin:
    @admin.action(description="Adjust selected inventory quantities")
    def adjust_quantities(self, request, queryset):
        if queryset.count() != 1:
            self.message_user(
                request,
                "Select exactly one inventory product to adjust quantities.",
                level=messages.ERROR,
            )
            return None

        product = queryset.first()
        if "apply" not in request.POST:
            context = {
                **self.admin_site.each_context(request),
                "title": "Adjust inventory quantities",
                "queryset": queryset,
                "opts": self.model._meta,
                "action_name": "adjust_quantities",
                "action_checkbox_name": ACTION_CHECKBOX_NAME,
                "product": product,
            }
            return TemplateResponse(
                request,
                "admin/inventory/adjust_quantities.html",
                context,
            )

        # The staff API's serializer, not a parallel form: the same +/-1,000,000 bound per
        # delta, at least one non-zero delta and a required reason, so /control/ cannot
        # write what the console would refuse (an overflow surfacing as a 500, an empty
        # audited no-op).
        from apps.admin_api.serializers_inventory import InventoryQuantityAdjustmentSerializer

        serializer = InventoryQuantityAdjustmentSerializer(data=request.POST)
        if not serializer.is_valid():
            errors = [
                f"{field}: {message}" if field != "non_field_errors" else str(message)
                for field, field_messages in serializer.errors.items()
                for message in field_messages
            ]
            self.message_user(request, " ".join(errors), level=messages.ERROR)
            return None

        data = serializer.validated_data
        try:
            locked = availability.adjust_manual_quantities(
                product,
                expected={
                    f"{bucket}_quantity": data[f"expected_{bucket}"]
                    for bucket in ("available", "damaged", "lost")
                    if data.get(f"expected_{bucket}") is not None
                },
                delta_available=data["delta_available"],
                delta_damaged=data["delta_damaged"],
                delta_lost=data["delta_lost"],
                reason=data["reason"],
                actor=request.user,
            )
        except (availability.InsufficientStock, availability.StaleStockCount) as exc:
            self.message_user(request, str(exc), level=messages.ERROR)
        else:
            self.message_user(
                request,
                (
                    f"Updated quantities for {locked}: available="
                    f"{locked.available_quantity}, damaged={locked.damaged_quantity}, "
                    f"lost={locked.lost_quantity}."
                ),
                level=messages.SUCCESS,
            )
        return None

    @admin.action(description="Repair units from the needs-fix shelf")
    def repair_needs_fix(self, request, queryset):
        return self._needs_fix_action(
            request,
            queryset,
            action_name="repair_needs_fix",
            action_label="repair",
            service=availability.repair_from_needs_fix,
        )

    @admin.action(description="Scrap units from the needs-fix shelf")
    def scrap_needs_fix(self, request, queryset):
        return self._needs_fix_action(
            request,
            queryset,
            action_name="scrap_needs_fix",
            action_label="scrap",
            service=availability.scrap_from_needs_fix,
        )

    def _needs_fix_action(self, request, queryset, *, action_name, action_label, service):
        if queryset.count() != 1:
            self.message_user(
                request,
                "Select exactly one inventory product.",
                level=messages.ERROR,
            )
            return None

        product = queryset.first()
        if "apply" not in request.POST:
            context = {
                **self.admin_site.each_context(request),
                "title": f"{action_label.title()} needs-fix units",
                "queryset": queryset,
                "opts": self.model._meta,
                "action_name": action_name,
                "action_label": action_label,
                "action_checkbox_name": ACTION_CHECKBOX_NAME,
                "product": product,
                "form": NeedsFixQuantityForm(initial={"expected_source": product.needs_fix_quantity}),
            }
            return TemplateResponse(
                request,
                "admin/inventory/needs_fix_quantity.html",
                context,
            )

        form = NeedsFixQuantityForm(request.POST)
        if not form.is_valid():
            self.message_user(request, form.errors, level=messages.ERROR)
            return None

        quantity = form.cleaned_data["quantity"]
        try:
            with transaction.atomic():
                locked = service(
                    product, quantity,
                    expected_source=form.cleaned_data.get("expected_source"), actor=request.user,
                )
        except (availability.InsufficientStock, availability.StaleStockCount) as exc:
            self.message_user(request, str(exc), level=messages.ERROR)
        else:
            self.message_user(
                request,
                f"{action_label.title()}ed {quantity} unit(s) for {locked}.",
                level=messages.SUCCESS,
            )
        return None
