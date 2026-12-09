from django import forms
from django.db import connection
from rest_framework.exceptions import ValidationError as DRFValidationError

from apps.procurement import access
from apps.makerspaces.models import Makerspace
from apps.procurement.lifecycle import purchase_snapshot, validate_purchase_change
from apps.procurement.models import ToBuyItem


class ToBuyItemAdminForm(forms.ModelForm):
    class Meta:
        model = ToBuyItem
        fields = "__all__"

    def __init__(self, *args, actor, **kwargs):
        super().__init__(*args, **kwargs)
        self.actor = actor

    def clean(self):
        cleaned = super().clean()
        makerspace = cleaned.get("makerspace") if not self.instance.pk else self.instance.makerspace
        kind = cleaned.get("kind") if not self.instance.pk else self.instance.kind
        if makerspace is None or not kind:
            return cleaned
        previous = None
        if self.instance.pk:
            if connection.in_atomic_block:
                Makerspace.objects.select_for_update(no_key=True).get(pk=makerspace.pk)
                previous = ToBuyItem.objects.select_for_update().get(pk=self.instance.pk)
            else:
                previous = ToBuyItem.objects.get(pk=self.instance.pk)
        self.purchase_before = purchase_snapshot(previous) if previous else None
        try:
            validate_purchase_change(previous, cleaned)
            if "machine_type" in cleaned:
                machine_type = cleaned["machine_type"]
                access.validate_machine_type(self.actor, makerspace.pk, kind, machine_type)
                access.validate_machine_type_provenance(previous or self.instance, machine_type)
        except DRFValidationError as exc:
            raise forms.ValidationError(exc.detail) from exc
        return cleaned
