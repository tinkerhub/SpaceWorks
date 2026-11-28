"""The `/control/` sidebar, grouped by the task an operator is doing.

Order: tenants first, then day-to-day operations (inventory, QR, handovers, machines,
events, people), then configuration (notifications, payments, platform integrations),
then audit, recovery and the internal bookkeeping models last under **System**.

Every registered admin model has exactly one entry here;
`tests/test_admin_navigation.py` fails when a new admin is registered without one.
`show_all_applications` stays on as the safety net, so a model is never unreachable.

Imported by `config/unfold.py`, which settings imports, so nothing here may touch
settings or the app registry at import time -- `reverse_lazy` defers resolution.
"""

import os

from django.urls import reverse_lazy
from django.utils.translation import gettext_lazy as _

from apps.separability.tombstones import tombstoned_app_labels


def _is_active_superuser(request):
    user = getattr(request, "user", None)
    return bool(
        user
        and user.is_authenticated
        and user.is_active
        and user.is_superuser
        and getattr(user, "access_status", None)
        == getattr(getattr(user, "AccessStatus", None), "ACTIVE", "active")
    )


def _managed_active_superuser(request):
    return bool(os.environ.get("PLATFORM_DOMAIN_SUFFIX", "").strip()) and _is_active_superuser(request)


def _item(title, icon, model, app_label=None):
    """Build one sidebar entry for `<app_label>.<model>`'s changelist, or None when tombstoned.

    `model` is `"<app_label>_<model_name>"`, the admin URL-name prefix.

    Omitted rather than permission-hidden, which would not be enough: Unfold calls
    `str(link)` on every item to compute `active` *before* it consults the permission
    callback, so a `reverse_lazy` pointing at a route a tombstoned app no longer
    registers raises NoReverseMatch and 500s the entire console. `prune_navigation`
    drops the Nones once the list below is built.

    The tombstone list is read from the environment rather than from settings, because
    settings imports *this* module -- see `tombstones.tombstoned_app_labels`.

    `route` and `separable_app` are carried on the item so the drift-guard tests can
    read them back. Unfold copies items through and only ever reads keys it knows, so
    the extra pair is inert.
    """
    if app_label is not None and app_label in tombstoned_app_labels():
        return None
    route = f"admin:{model}_changelist"
    # Every admin model is superadmin-only (U-SEC), so a single permission gate
    # applies to the whole sidebar.
    return {
        "title": _(title),
        "icon": icon,
        "link": reverse_lazy(route),
        "permission": _is_active_superuser,
        "route": route,
        "separable_app": app_label,
    }


def _managed_item(title, icon, model, app_label=None):
    """An entry shown only on a managed (multi-domain SaaS) deployment."""
    item = _item(title, icon, model, app_label)
    if item is None:
        # `_item` returns None for a tombstoned app; subscripting it here would turn a
        # supported tombstone into a boot crash.
        return None
    item["permission"] = _managed_active_superuser
    return item


def _group(title, *items):
    return {"title": _(title), "separator": True, "collapsible": True, "items": list(items)}


NAVIGATION = [
    _group(
        "Organizations & makerspaces",
        _item("Organizations", "corporate_fare", "organizations_organization"),
        _item("Organization makerspaces", "lan", "organizations_organizationmakerspace"),
        _item("Organization members", "groups", "organizations_organizationmembership"),
        _item("Makerspaces", "store", "makerspaces_makerspace"),
        _item("Archive requests", "archive", "makerspaces_makerspacearchiverequest"),
        _managed_item("Subdomain requests", "dns", "makerspaces_subdomainrequest"),
    ),
    _group(
        "Inventory",
        _item("Products", "inventory_2", "inventory_inventoryproduct"),
        _item("Categories", "category", "inventory_category"),
        _item("Asset units", "qr_code_2", "inventory_inventoryasset"),
        _item("Containers", "package_2", "boxes_box"),
        _item("Inventory adjustments", "tune", "operations_inventoryadjustment"),
        _item("Stock transfers", "swap_horiz", "operations_stocktransfer"),
        _item("Stocktakes", "fact_check", "operations_stocktakesession"),
        _item("Warranties", "verified", "warranty_warranty", "warranty"),
        _item("Warranty documents", "description", "warranty_warrantydocument", "warranty"),
        _item("To-buy list", "shopping_cart", "procurement_tobuyitem", "procurement"),
        _item("To-buy receipts", "receipt", "procurement_tobuyreceipt", "procurement"),
    ),
    _group(
        "QR codes & labels",
        _item("QR codes", "qr_code", "boxes_qrcode"),
        _item("QR print batches", "print", "operations_qrprintbatch"),
        _item("QR scans", "barcode_reader", "boxes_qrscanevent"),
        _item("Container scans", "qr_code_scanner", "boxes_boxscan"),
    ),
    _group(
        "Requests & handovers",
        _item("Hardware requests", "assignment", "hardware_requests_hardwarerequest"),
        _item("Tool loans", "outbound", "hardware_requests_publictoolloan"),
        _item("Return events", "assignment_return", "hardware_requests_returnevent"),
        _item("Problem reports", "report", "hardware_requests_publicproblemreport"),
        _item("Evidence photos", "photo_library", "evidence_evidencephoto"),
        _item("Accountability", "gavel", "hardware_requests_requesteraccountability"),
        _item("Issued asset links", "link", "hardware_requests_hardwarerequestitemasset"),
    ),
    _group(
        "Machines",
        _item("Machines", "precision_manufacturing", "machines_machine"),
        _item("Machine types", "category", "machines_machinetype"),
        _item("Machine operators", "engineering", "machines_machineoperator"),
        _item("Usage entries", "timelapse", "machines_machineusageentry"),
        _item("Machine documents", "description", "machines_machinedocument"),
        _item("Machine error logs", "error", "machines_machineerrorlog"),
        _item("Machine consumables", "deployed_code", "machines_machineconsumable"),
        _item("Consumable pools", "inventory", "machines_machineconsumablepool"),
        _item("Consumable adjustments", "tune", "machines_machineconsumableadjustment"),
    ),
    _group(
        "Service & maintenance",
        _item("Service queues", "format_list_numbered", "machines_servicequeue"),
        _item("Service buckets", "folder", "machines_servicebucket"),
        _item("Service requests", "build", "machines_machineservicerequest"),
        _item("Service request files", "attach_file", "machines_servicerequestfile"),
        _item("Service consumption", "receipt_long", "machines_servicerequestconsumption"),
        _item("Maintenance schedules", "event_repeat", "maintenance_maintenanceschedule", "maintenance"),
        _item("Maintenance logs", "handyman", "maintenance_maintenancelog", "maintenance"),
        _item("Maintenance log documents", "description", "maintenance_maintenancelogdocument", "maintenance"),
    ),
    _group(
        "Events, bookings & visits",
        _item("Event organizers", "co_present", "events_eventorganizer", "events"),
        _item("Event series organizers", "event_repeat", "events_eventseriesorganizer", "events"),
        _item("Bookable spaces", "meeting_room", "bookings_bookablespace", "bookings"),
        _item("Bookings", "event_available", "bookings_booking", "bookings"),
        _item("Presence sessions", "where_to_vote", "presence_presencesession", "presence"),
    ),
    _group(
        "People & access",
        _item("Users", "person", "accounts_user"),
        _item("Staff memberships", "badge", "makerspaces_makerspacemembership"),
        _item("Membership requests", "person_add", "makerspaces_membershiprequest"),
        _item("Member profiles", "account_circle", "makerspaces_memberprofile"),
        _item("Member projects", "construction", "makerspaces_memberproject"),
        _item("Waivers", "draw", "makerspaces_makerspacewaiver"),
        _item("Member claim codes", "key", "accounts_memberclaimcode"),
        _item("Role machine-type scopes", "rule", "machines_rolemachinetypescope"),
        _item("Role machine scopes", "rule_settings", "machines_rolemachinescope"),
        _item("Personal machine types", "person_pin", "machines_membershipmachinetypescope"),
    ),
    _group(
        "Notifications & messages",
        _item("Notification destinations", "campaign", "integrations_notificationdestination"),
        _item("Notification recipients", "contact_mail", "integrations_notificationrecipient"),
        _item("Notification preferences", "edit_notifications", "integrations_notificationpreference"),
        _item("Email mutes", "notifications_off", "integrations_emailnotificationmute"),
        _item("Email templates", "mail", "integrations_emailtemplate"),
        _item("Machine-type email templates", "forward_to_inbox", "integrations_machinetypeemailtemplate"),
        _item("Chat templates", "chat", "integrations_chattemplate"),
        _item("In-app notifications", "notifications", "notifications_notification", "notifications"),
        _item("Push devices", "phone_iphone", "integrations_pushdevice"),
        _item("Email logs", "mark_email_read", "integrations_emaillog"),
        _item("Delivery logs", "outbox", "integrations_notificationdeliverylog"),
    ),
    _group(
        "Payments",
        _item("Payment settings", "payments", "payments_makerspacepaymentsettings", "payments"),
        _managed_item("Stripe Connect", "account_balance", "payments_platformstripeconnectsettings", "payments"),
    ),
    _group(
        "Platform & integrations",
        _item("Platform email", "mail", "integrations_platformemailsettings"),
        _item("Platform SMS", "sms", "integrations_platformsmssettings"),
        _item("Platform push", "send_to_mobile", "integrations_platformpushsettings"),
        _item("API clients", "vpn_key", "apiclients_apiclient"),
        _item("API key requests", "approval", "apiclients_apikeyrequest"),
        _item("API client import approvals", "task_alt", "apiclients_apiclientimportapproval"),
        _item("Native app registrations", "app_registration", "accounts_nativeappregistration"),
    ),
    _group(
        "Audit & security",
        _item("Audit log", "history", "audit_auditlog"),
        _item("Login methods", "login", "accounts_platformloginmethods"),
        _item("Social sign-in", "share", "accounts_platformsocialauthsettings"),
        _item("OIDC providers", "verified_user", "accounts_oidcprovider"),
        _item("Social identities", "id_card", "accounts_socialidentity"),
        _item("Login lockouts", "lock_person", "axes_accessattempt"),
        _item("Outstanding tokens", "token", "token_blacklist_outstandingtoken"),
        _item("Blacklisted tokens", "block", "token_blacklist_blacklistedtoken"),
    ),
    _group(
        "Backup & recovery",
        _item("Backup settings", "settings_backup_restore", "backup_platformbackupsettings"),
        _item("Backup runs", "backup", "backup_backuprun"),
        _item("Backup archives", "folder_zip", "backup_backuparchive"),
        _item("Restore operations", "restore", "backup_restoreoperation"),
        _item("Deployment recovery state", "health_and_safety", "backup_deploymentrecoverystate"),
        _item("Archive custody", "lock", "backup_makerspacearchivecustodystate"),
        _item("Archive custody alarms", "notification_important", "backup_archivecustodyalarmdelivery"),
        _item("Tenant-exit custody", "logout", "backup_makerspacetenantexitcustodystate"),
        _item("Tenant-exit custody alarms", "crisis_alert", "backup_tenantexitcustodyalarmdelivery"),
    ),
    _group(
        "Exports, migration & purge",
        _item("Data export jobs", "download", "data_export_dataexportjob"),
        _item("Tenant migration exports", "move_up", "tenant_migration_tenantmigrationexportjob", "tenant_migration"),
        _item("Tenant dump captures", "database", "tenant_migration_tenantdumpcapture", "tenant_migration"),
        _item(
            "Disclosure closure approvals", "approval_delegation",
            "tenant_migration_disclosureclosureapproval", "tenant_migration",
        ),
        _item("Pending imported memberships", "pending_actions", "makerspaces_pendingimportedmembership"),
        _item("Imported user reconciliations", "sync_alt", "makerspaces_importeduserreconciliation"),
        _item("Purge receipts", "delete_forever", "makerspaces_purgereceipt"),
        _item("Module purge receipts", "auto_delete", "makerspaces_modulepurgereceipt"),
    ),
    # Read-only bookkeeping the recovery, audit-chain and sign-in machinery keeps for
    # itself. Listed so it stays one click away during an incident, but last.
    _group(
        "System",
        _item("Backup leases", "lock_clock", "backup_backuplease"),
        _item("Backup run coverage", "checklist", "backup_backupruncoverage"),
        _item("Backup artifact ledger", "list_alt", "backup_backupartifactledger"),
        _item("Backup artifact components", "widgets", "backup_backupartifactcomponent"),
        _item("Backup component recipients", "group", "backup_backupcomponentrecipient"),
        _item("Archive recipient reservations", "bookmark", "backup_archiverecipientreservation"),
        _item("Restore rollback objects", "undo", "backup_restorerollbackobject"),
        _item("B1 activation state", "toggle_on", "backup_b1activationstate"),
        _item("B1 restore operations", "restore_page", "backup_b1restoreoperationstate"),
        _item("B1 restore components", "extension", "backup_b1restorecomponentstate"),
        _item("B1 reservation entries", "bookmarks", "backup_b1reservationentry"),
        _item("B1 fence continuity", "fence", "backup_b1fencecontinuity"),
        _item("Deployment database identity", "fingerprint", "backup_deploymentdatabaseidentity"),
        _item("Audit batches", "inventory", "audit_auditbatch"),
        _item("Audit batch leaves", "account_tree", "audit_auditbatchleaf"),
        _item("Audit MAC keys", "key", "audit_auditmackey"),
        _item("Audit signing keys", "signature", "audit_auditsigningkey"),
        _item("Signing key rotations", "autorenew", "audit_auditsigningkeyrotation"),
        _item("Signing key rotation events", "event_note", "audit_auditsigningkeyrotationevent"),
        _item("Password reset envelopes", "lock_reset", "accounts_passwordresetenvelope"),
        _item("OIDC browser attempts", "travel_explore", "accounts_oidcbrowserattempt"),
        _item("Daily OTP SMS counters", "pin", "integrations_dailyotpsmscounter"),
    ),
]


def prune_navigation(navigation):
    """Drop the entries `_item` returned None for, and any group left empty.

    A group whose every item belonged to tombstoned apps would otherwise render as a
    bare heading with a separator under it.
    """
    return [
        {**group, "items": kept}
        for group in navigation
        if (kept := [item for item in group["items"] if item is not None])
    ]
