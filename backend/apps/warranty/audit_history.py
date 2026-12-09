def warranty_dates(warranty):
    return {
        "purchased_on": warranty.purchased_on.isoformat() if warranty.purchased_on else None,
        "warranty_expires_on": warranty.warranty_expires_on.isoformat() if warranty.warranty_expires_on else None,
    }


def warranty_metadata(warranty, before, changed):
    return {
        "asset_id": warranty.asset_id,
        "machine_id": warranty.machine_id,
        "before": before,
        "after": warranty_dates(warranty),
        "vendor_name_changed": "vendor_name" in changed,
        "vendor_contact_changed": "vendor_contact" in changed,
    }
