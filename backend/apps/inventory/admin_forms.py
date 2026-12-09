from django import forms
from rest_framework.exceptions import ValidationError as DRFValidationError

from apps.inventory import archive_quota
from apps.inventory.admin_image_uploads import PublicImageAdminForm
from apps.inventory.models import InventoryProduct


class NeedsFixQuantityForm(forms.Form):
    quantity = forms.IntegerField(required=True, min_value=1)
    expected_source = forms.IntegerField(required=False, min_value=0, widget=forms.HiddenInput)


def drf_messages(exc):
    """Flatten a DRF ValidationError's detail into plain strings for a Django form/message."""
    detail = exc.detail
    if isinstance(detail, dict):
        detail = [message for messages in detail.values() for message in (
            messages if isinstance(messages, list) else [messages]
        )]
    elif not isinstance(detail, list):
        detail = [detail]
    return [str(message) for message in detail]


class InventoryProductAdminForm(PublicImageAdminForm):
    class Meta:
        model = InventoryProduct
        fields = "__all__"

    def clean(self):
        cleaned = super().clean()
        # Unarchiving puts the item (and its live units) back under the managed quotas,
        # exactly like the staff API PATCH. The admin change view runs validation and
        # save in one transaction, so the row locks taken here hold through the save.
        unarchiving = (
            self.instance.pk is not None
            and "is_archived" in self.changed_data
            and cleaned.get("is_archived") is False
        )
        if unarchiving:
            try:
                archive_quota.lock_product(self.instance, unarchiving=True)
            except DRFValidationError as exc:
                self.add_error("is_archived", drf_messages(exc))
        return cleaned
