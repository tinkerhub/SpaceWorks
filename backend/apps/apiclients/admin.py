import secrets

from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from rest_framework.exceptions import ValidationError as DRFValidationError
from unfold.admin import ModelAdmin

from apps.apiclients.admin_forms import (
    ADMIN_INTEGRATION_FIELDS,
    ApiClientAdminForm,
    save_makerspace_settings,
)
from apps.apiclients.models import ApiClient, ApiClientImportApproval, ApiKeyRequest
from apps.apiclients.request_resolution import resolve_api_key_request
from apps.apiclients.services import client_audit_state, sync_makerspace_origins
from apps.integrations.integration_settings_validation import integration_audit_values
from apps.makerspaces.models import Makerspace
from config.admin_access import SuperuserOnlyModelAdmin
from config.admin_audit import AdminAuditMixin, record_admin_save


@admin.register(ApiClient)
class ApiClientAdmin(AdminAuditMixin, SuperuserOnlyModelAdmin, ModelAdmin):
    form = ApiClientAdminForm
    audit_secret_fields = ("telegram_bot_token", "smtp_password")
    list_display = (
        "label",
        "client_id",
        "makerspace",
        "makerspace_public_code",
        "is_active",
        "last_seen_at",
        "last_seen_ip",
        "created_at",
    )
    list_filter = ("is_active", "makerspace")
    readonly_fields = (
        "client_id",
        "makerspace_public_code",
        "makerspace_public_api_key",
        "created_by",
        "last_seen_at",
        "last_seen_ip",
        "created_at",
        "updated_at",
    )
    fields = (
        "label",
        "makerspace",
        "allowed_origins",
        "is_active",
        "telegram_group_chat_id",
        "telegram_bot_token",
        "smtp_host",
        "smtp_port",
        "smtp_username",
        "smtp_password",
        "smtp_use_tls",
        "smtp_use_ssl",
        "smtp_from_email",
        "client_id",
        "makerspace_public_code",
        "makerspace_public_api_key",
        "created_by",
        "last_seen_at",
        "last_seen_ip",
        "created_at",
        "updated_at",
    )

    # Generate + reveal the secret once at creation.
    @transaction.atomic
    def save_model(self, request, obj, form, change):
        new_secret = None
        if not change:
            obj.created_by = request.user
            new_secret = secrets.token_urlsafe(32)
            obj.set_secret(new_secret)
        previous_makerspace_id = (
            ApiClient.objects.values_list("makerspace_id", flat=True).get(pk=obj.pk)
            if change else None
        )
        ids = {previous_makerspace_id, obj.makerspace_id} - {None}
        spaces = {
            space.pk: space for space in
            Makerspace.objects.select_for_update(no_key=True).filter(pk__in=ids).order_by("pk")
        }
        if any(not space.superadmin_access_enabled for space in spaces.values()):
            raise PermissionDenied
        moved_from = None
        before = None
        if change:
            locked = ApiClient.objects.select_for_update().get(pk=obj.pk)
            if locked.makerspace_id != previous_makerspace_id:
                raise DjangoValidationError("The API client moved. Reload and try again.")
            before = client_audit_state(locked)
            changed = set(form.changed_data)
            for field in obj._meta.concrete_fields:
                if field.name not in changed:
                    setattr(obj, field.attname, getattr(locked, field.attname))
            if locked.makerspace_id != obj.makerspace_id:
                moved_from = spaces.get(locked.makerspace_id)
        obj.save()
        changed_fields = self.audit_changed_fields(form)
        scope = spaces.get(obj.makerspace_id)
        settings_detail = {}
        # The settings fields were filled from the OLD makerspace; copying them onto the
        # new one would overwrite its mail and chat config with another space's.
        if scope is not None and (not change or previous_makerspace_id == obj.makerspace_id):
            fields = sorted(set(changed_fields) & ADMIN_INTEGRATION_FIELDS)
            old_settings = integration_audit_values(scope, fields)
            save_makerspace_settings(scope, form)
            settings_detail = {
                "settings_before": old_settings,
                "settings_after": integration_audit_values(scope, fields),
            } if fields else {}
        sync_makerspace_origins(scope)
        if moved_from is not None:
            sync_makerspace_origins(moved_from)
        if not change or changed_fields:
            record_admin_save(
                request.user, obj, created=not change, changed_fields=changed_fields,
                makerspace=self.audit_makerspace(obj),
                detail={"before": before, "after": client_audit_state(obj), **settings_detail},
            )
        if new_secret:
            messages.warning(
                request,
                f"Client secret for {obj.client_id} (shown once - copy it now): {new_secret}",
            )

    def delete_model(self, request, obj):
        self.delete_queryset(request, ApiClient.objects.filter(pk=obj.pk))

    @transaction.atomic
    def delete_queryset(self, request, queryset):
        ids = set(queryset.values_list("makerspace_id", flat=True)) - {None}
        makerspaces = list(
            Makerspace.objects.select_for_update(no_key=True).filter(pk__in=ids).order_by("pk")
        )
        if any(not makerspace.superadmin_access_enabled for makerspace in makerspaces):
            raise PermissionDenied
        # A concurrently moved client can no longer be deleted under our tenant locks.
        locked = list(queryset.select_for_update(of=("self",)).order_by("pk"))
        if any(client.makerspace_id is not None and client.makerspace_id not in ids for client in locked):
            raise DjangoValidationError("An API client moved. Reload and try again.")
        super().delete_queryset(request, ApiClient.objects.filter(pk__in=[client.pk for client in locked]))
        for makerspace in makerspaces:
            sync_makerspace_origins(makerspace)

    @admin.display(description="Makerspace code")
    def makerspace_public_code(self, obj):
        return obj.makerspace.public_code if obj.makerspace_id else "-"

    @admin.display(description="Legacy public API key")
    def makerspace_public_api_key(self, obj):
        return obj.makerspace.public_api_key if obj.makerspace_id else "-"


@admin.register(ApiKeyRequest)
class ApiKeyRequestAdmin(SuperuserOnlyModelAdmin, ModelAdmin):
    actions = ["approve_and_issue", "reject_selected"]
    list_display = ("label", "makerspace", "requester", "status", "created_at")
    list_filter = ("status", "makerspace")
    readonly_fields = (
        "requester",
        "created_at",
        "updated_at",
        "resolved_by",
        "resolved_at",
        # Approval issues the client and notifies; use the actions, not the field.
        "status",
    )
    search_fields = ("label",)

    def get_readonly_fields(self, request, obj=None):
        fields = super().get_readonly_fields(request, obj)
        # The note rides along in the requester's notification, so it is typed while the
        # request is pending and frozen once an action has resolved it.
        if obj is not None and obj.status != ApiKeyRequest.Status.PENDING:
            return (*fields, "resolution_note")
        return fields

    @admin.action(description="Approve selected API key requests and issue clients")
    def approve_and_issue(self, request, queryset):
        approved_count = 0
        skipped_count = 0
        for api_key_request in queryset:
            try:
                result = resolve_api_key_request(
                    actor=request.user, candidate=api_key_request, approve=True,
                )
            except DRFValidationError as exc:
                self.message_user(
                    request,
                    f"{api_key_request.pk}: {exc.detail}",
                    level=messages.ERROR,
                )
                continue
            except DjangoValidationError as exc:
                self.message_user(
                    request,
                    (
                        f"{api_key_request.pk}: "
                        f"{getattr(exc, 'message_dict', exc.messages)}"
                    ),
                    level=messages.ERROR,
                )
                continue
            if result is None:
                skipped_count += 1
                continue
            client, raw_secret = result
            self.message_user(
                request,
                (
                    f"Client secret for {client.client_id} "
                    f"(shown once - copy it now): {raw_secret}"
                ),
                level=messages.WARNING,
            )
            approved_count += 1

        if approved_count:
            self.message_user(
                request,
                f"Approved {approved_count} API key request(s).",
                level=messages.SUCCESS,
            )
        if skipped_count:
            self.message_user(
                request,
                f"Skipped {skipped_count} non-pending API key request(s).",
                level=messages.WARNING,
            )
    @admin.action(description="Reject selected API key requests")
    def reject_selected(self, request, queryset):
        rejected_count = 0
        skipped_count = 0
        for api_key_request in queryset:
            if resolve_api_key_request(
                actor=request.user, candidate=api_key_request, approve=False,
            ) is None:
                skipped_count += 1
                continue
            rejected_count += 1

        if rejected_count:
            self.message_user(
                request,
                f"Rejected {rejected_count} API key request(s).",
                level=messages.SUCCESS,
            )
        if skipped_count:
            self.message_user(
                request,
                f"Skipped {skipped_count} non-pending API key request(s).",
                level=messages.WARNING,
            )


@admin.register(ApiClientImportApproval)
class ApiClientImportApprovalAdmin(SuperuserOnlyModelAdmin, ModelAdmin):
    list_display = ("source_client_ref", "makerspace", "api_client", "approved_at")
    readonly_fields = tuple(field.name for field in ApiClientImportApproval._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
