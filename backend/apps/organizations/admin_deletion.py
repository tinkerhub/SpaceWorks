"""Audit native-admin deletions that remove organization authority."""

from django.core.exceptions import PermissionDenied
from django.db import transaction

from apps.accounts import rbac
from apps.audit import services as audit
from apps.organizations.models import Organization, OrganizationMakerspace, OrganizationMembership


def membership_state(membership):
    return {
        "status": membership.status,
        "granted_actions": sorted(membership.granted_actions or []),
        "governance_actions": sorted(membership.governance_actions or []),
    }


def record_link_removal(actor, link):
    audit.record(
        actor, "organization.link_removed", makerspace=link.makerspace, target=link,
        meta={
            "organization_id": link.organization_id, "organization_slug": link.organization.slug,
            "relationship": link.relationship,
            "before": {"makerspace_id": link.makerspace_id, "relationship": link.relationship},
            "after": None,
        },
    )


def _delete_authority(request, organization_ids, *, link_ids=None):
    organizations = list(
        Organization.objects.select_for_update().filter(pk__in=organization_ids).order_by("pk")
    )
    links = OrganizationMakerspace.objects.select_for_update().filter(
        organization_id__in=[org.pk for org in organizations],
    )
    if link_ids is not None:
        links = links.filter(pk__in=link_ids)
    rows = list(links.order_by("pk"))
    hidden = rbac.superadmin_hidden_makerspace_ids()
    if any(rbac._id_in(row.makerspace_id, hidden) for row in rows):
        raise PermissionDenied("One or more organisations link to a hidden makerspace.")
    for row in rows:
        record_link_removal(request.user, row)
    if link_ids is not None:
        return
    memberships = OrganizationMembership.objects.select_for_update().filter(
        organization_id__in=[org.pk for org in organizations],
    ).order_by("pk")
    for membership in memberships:
        audit.record(
            request.user, "organization.membership_deleted", target=membership,
            meta={
                "organization_id": membership.organization_id, "user_id": membership.user_id,
                "before": membership_state(membership), "after": None,
            },
        )
    for org in organizations:
        audit.record(
            request.user, "organization.deleted", target=org,
            meta={
                "before": {
                    "is_active": org.is_active,
                    "links": [
                        {"id": row.pk, "makerspace_id": row.makerspace_id}
                        for row in rows if row.organization_id == org.pk
                    ],
                },
                "after": None,
            },
        )


class OrganizationDeletionAudit:
    @transaction.atomic
    def delete_model(self, request, obj):
        _delete_authority(request, [obj.pk])
        super().delete_model(request, obj)

    @transaction.atomic
    def delete_queryset(self, request, queryset):
        # `delete_selected` bypasses has_delete_permission per object, so guard bulk too.
        _delete_authority(request, list(queryset.values_list("pk", flat=True)))
        super().delete_queryset(request, queryset)


class OrganizationLinkDeletionAudit:
    @transaction.atomic
    def delete_model(self, request, obj):
        _delete_authority(request, [obj.organization_id], link_ids=[obj.pk])
        super().delete_model(request, obj)

    @transaction.atomic
    def delete_queryset(self, request, queryset):
        rows = list(queryset.values_list("organization_id", "pk"))
        _delete_authority(
            request, [organization_id for organization_id, _ in rows],
            link_ids=[pk for _, pk in rows],
        )
        super().delete_queryset(request, queryset)
