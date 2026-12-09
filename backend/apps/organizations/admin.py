from django import forms
from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.db import transaction
from unfold.admin import ModelAdmin, TabularInline

from apps.accounts import rbac
from apps.audit import services as audit
from apps.organizations.models import (
    Organization,
    OrganizationMakerspace,
    OrganizationMembership,
)
from apps.organizations.admin_deletion import (
    OrganizationDeletionAudit, OrganizationLinkDeletionAudit, record_link_removal,
    membership_state,
)
from apps.organizations.governance import GOVERNANCE_ACTIONS
from config.admin_access import SuperuserOnlyModelAdmin


def _hidden_makerspace_ids():
    return rbac.superadmin_hidden_makerspace_ids()


class OrganizationMakerspaceInline(TabularInline):
    model = OrganizationMakerspace
    fk_name = "organization"
    fields = ("makerspace", "relationship", "created_by", "created_at", "updated_at")
    readonly_fields = ("created_by", "created_at", "updated_at")
    autocomplete_fields = ("makerspace",)
    extra = 0

    def get_queryset(self, request):
        """Hard-hidden makerspaces stay hidden even through a GLOBAL parent.

        Organization resolves as a global model, so this inline does not inherit the
        scoped admin's filtering. Without this, an org linked to a makerspace with
        superadmin_access_enabled=False would expose and allow edits to that link.
        """
        return super().get_queryset(request).exclude(
            makerspace_id__in=_hidden_makerspace_ids()
        )

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        # Also constrain the CHOICES: an unscoped field queryset would validate a crafted
        # POST naming a hidden makerspace id.
        if db_field.name == "makerspace":
            from apps.makerspaces.models import Makerspace

            kwargs["queryset"] = Makerspace.objects.exclude(
                pk__in=_hidden_makerspace_ids()
            )
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


@admin.register(Organization)
class OrganizationAdmin(OrganizationDeletionAudit, SuperuserOnlyModelAdmin, ModelAdmin):
    list_display = ("name", "slug", "legal_name", "is_active", "updated_at")
    list_filter = ("is_active",)
    search_fields = ("name", "slug", "legal_name", "registration_number")
    prepopulated_fields = {"slug": ("name",)}
    readonly_fields = ("created_by", "created_at", "updated_at", "logo_key")
    inlines = (OrganizationMakerspaceInline,)

    def _has_hidden_links(self, obj):
        return OrganizationMakerspace.objects.filter(
            organization=obj, makerspace_id__in=_hidden_makerspace_ids()
        ).exists()

    def has_delete_permission(self, request, obj=None):
        # Deleting the org cascades through OrganizationMakerspace.organization and would
        # remove a link belonging to a hard-hidden tenant.
        if obj is not None and self._has_hidden_links(obj):
            return False
        return super().has_delete_permission(request, obj=obj)

    def get_deleted_objects(self, objs, request):
        """Reject before the preview renders, not after.

        Django calls this ahead of delete_queryset() to build the confirmation page, and
        that page lists related OrganizationMakerspace rows whose __str__ includes the
        makerspace NAME. Guarding only in delete_queryset would still let a superadmin
        reveal a hard-hidden tenant just by selecting its organization for deletion.
        """
        hidden = _hidden_makerspace_ids()
        if OrganizationMakerspace.objects.filter(
            organization__in=[obj.pk for obj in objs] or [None],
            makerspace_id__in=hidden,
        ).exists():
            raise PermissionDenied(
                "One or more organisations link to a hidden makerspace."
            )
        return super().get_deleted_objects(objs, request)

    def save_model(self, request, obj, form, change):
        if not change:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)
        # Django's admin LogEntry is a separate, unscoped store, so governance changes
        # need an entry in the project's append-only audit log too.
        audit.record(
            request.user,
            "organization.updated" if change else "organization.created",
            target=obj,
            meta={"slug": obj.slug},
        )

    def save_formset(self, request, form, formset, change):
        instances = formset.save(commit=False)
        for deleted in formset.deleted_objects:
            record_link_removal(request.user, deleted)
            deleted.delete()
        for instance in instances:
            created = instance.pk is None
            if isinstance(instance, OrganizationMakerspace) and created:
                instance.created_by = request.user
            instance.save()
            if isinstance(instance, OrganizationMakerspace):
                audit.record(
                    request.user,
                    "organization.link_created" if created
                    else "organization.link_updated",
                    makerspace=instance.makerspace,
                    target=instance,
                    meta={
                        "organization_slug": instance.organization.slug,
                        "relationship": instance.relationship,
                    },
                )
        formset.save_m2m()


@admin.register(OrganizationMakerspace)
class OrganizationMakerspaceAdmin(OrganizationLinkDeletionAudit, SuperuserOnlyModelAdmin, ModelAdmin):
    list_display = (
        "organization",
        "makerspace",
        "relationship",
        "created_by",
        "created_at",
    )
    list_filter = ("relationship", "makerspace")
    search_fields = ("organization__name", "organization__slug", "makerspace__name")
    autocomplete_fields = ("organization", "makerspace")
    readonly_fields = ("created_by", "created_at", "updated_at")

    @transaction.atomic
    def save_model(self, request, obj, form, change):
        Organization.objects.select_for_update().get(pk=obj.organization_id)
        before = OrganizationMakerspace.objects.select_for_update().get(pk=obj.pk) if change else None
        if not change:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)
        audit.record(
            request.user,
            "organization.link_updated" if change else "organization.link_created",
            makerspace=obj.makerspace,
            target=obj,
            meta={
                "organization_slug": obj.organization.slug,
                "relationship": obj.relationship,
                "before": {"makerspace_id": before.makerspace_id, "relationship": before.relationship} if before else None,
                "after": {"makerspace_id": obj.makerspace_id, "relationship": obj.relationship},
            },
        )


class OrganizationMembershipForm(forms.ModelForm):
    class Meta:
        model = OrganizationMembership
        fields = "__all__"

    def clean_granted_actions(self):
        """Reject actions rbac would silently drop.

        `rbac._org_actions_for` filters unknown and forbidden values out before
        granting anything, so an unvalidated typo here would save cleanly and then
        confer nothing -- the operator has no way to tell a granted action from an
        ignored one. Same three rules as `role_services._clean_actions`.
        """
        actions = self.cleaned_data.get("granted_actions")
        if not isinstance(actions, list) or any(
            not isinstance(item, str) for item in actions
        ):
            raise forms.ValidationError("Use a list of action values.")
        values = set(actions)
        if values & rbac.ROLE_FORBIDDEN_ACTIONS:
            raise forms.ValidationError(
                "This action cannot be granted through an organisation."
            )
        unknown = values - rbac.ALL_ACTIONS
        if unknown:
            raise forms.ValidationError(f"Unknown action value: {sorted(unknown)[0]}.")
        if rbac.Action.MANAGE_MACHINES in values:
            # machines.role_scope.manage_scope_for() derives machine reach from a local
            # MakerspaceMembership role and resolves an organization-only actor to
            # NOTHING, so this action would read as effective in rbac while every
            # machine list and mutation stayed empty or denied. Refuse it rather than
            # grant something inert; machine scope for organization grants has to be
            # defined before it can be offered.
            raise forms.ValidationError(
                "manage_machines cannot be granted through an organisation yet: "
                "machine scope is derived from a makerspace membership."
            )
        return sorted(values)

    def clean_governance_actions(self):
        actions = self.cleaned_data.get("governance_actions")
        if actions in (None, ""):
            return []
        if not isinstance(actions, list) or any(
            not isinstance(item, str) for item in actions
        ):
            raise forms.ValidationError("Use a list of governance action values.")
        unknown = set(actions) - GOVERNANCE_ACTIONS
        if unknown:
            raise forms.ValidationError(
                f"Unknown governance action: {sorted(unknown)[0]}."
            )
        return sorted(set(actions))


@admin.register(OrganizationMembership)
class OrganizationMembershipAdmin(SuperuserOnlyModelAdmin, ModelAdmin):
    form = OrganizationMembershipForm
    list_display = (
        "organization",
        "user",
        "status",
        "created_by",
        "updated_at",
    )
    list_filter = ("status", "organization")
    search_fields = (
        "organization__name",
        "organization__slug",
        "user__username",
        "user__email",
    )
    autocomplete_fields = ("organization", "user")
    readonly_fields = ("created_by", "created_at", "updated_at")

    @transaction.atomic
    def save_model(self, request, obj, form, change):
        Organization.objects.select_for_update().get(pk=obj.organization_id)
        before = membership_state(OrganizationMembership.objects.select_for_update().get(pk=obj.pk)) if change else None
        if not change:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)
        audit.record(
            request.user,
            (
                "organization.membership_updated"
                if change
                else "organization.membership_created"
            ),
            target=obj,
            meta={
                "organization_slug": obj.organization.slug,
                "user_id": obj.user_id,
                "status": obj.status,
                "before": before,
                "after": membership_state(obj),
            },
        )

    # Deleting a membership revokes authority across every makerspace the organization
    # reaches, so it is a state-changing control-plane operation and must be audited.
    # Overriding save_model alone would leave both admin delete paths silent.
    @transaction.atomic
    def delete_model(self, request, obj):
        self._record_deletion(request, obj)
        super().delete_model(request, obj)

    @transaction.atomic
    def delete_queryset(self, request, queryset):
        for obj in queryset:
            self._record_deletion(request, obj)
        super().delete_queryset(request, queryset)

    def _record_deletion(self, request, obj):
        audit.record(
            request.user,
            "organization.membership_deleted",
            target=obj,
            meta={
                "organization_slug": obj.organization.slug,
                "user_id": obj.user_id,
                "granted_actions": sorted(obj.granted_actions or []),
                "before": membership_state(obj), "after": None,
            },
        )
