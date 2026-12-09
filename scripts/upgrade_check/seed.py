"""Phase 3 of check-upgrade-from-main.sh, run with MAIN's code: seed the live TinkerSpace shape."""
import os, runpy
h = runpy.run_path(os.path.join(os.path.dirname(os.path.abspath(__file__)), "common.py"))
from apps.accounts.models import User
from apps.hardware_requests import workflow
from apps.hardware_requests.models import HardwareRequest
from apps.inventory.models import InventoryAsset, InventoryProduct, TrackingMode
from apps.makerspaces.models import Makerspace
from apps.makerspaces.module_install import apply_profile, install_module, uninstall_module
from apps.makerspaces.module_profiles import CHECKIN
from apps.makerspaces.request_access import MODE_CHECKED_IN, set_request_access

FORCED_ON = ("reports", "telegram", "guest_handover", "machines", "machine_service",
             "printing", "maintenance", "procurement")
operator = User.objects.create_user(
    username="upgrade-operator", email="upgrade-operator@upgrade.test", role=User.Role.SUPERADMIN,
    is_staff=True, is_superuser=True, access_status=User.AccessStatus.ACTIVE)

spaces = {}
for slug, (modules, mode, binding, public) in h["SPACES"].items():
    space = Makerspace.objects.create(name=slug.replace("-", " ").title(), slug=slug,
                                      public_inventory_enabled=public, checkin_space_id=binding)
    apply_profile(space, CHECKIN, actor=operator)
    space.refresh_from_db()
    for key in sorted((set(FORCED_ON) | modules) - set(space.enabled_modules)):
        install_module(space, key, actor=operator)
    space.refresh_from_db()
    for key in sorted(set(space.enabled_modules) - modules):
        uninstall_module(space, key, actor=operator)
    if mode == MODE_CHECKED_IN:
        set_request_access(space, MODE_CHECKED_IN, actor=operator)
    space.refresh_from_db()
    assert set(space.enabled_modules) == modules, (slug, sorted(space.enabled_modules))
    assert space.public_request_mode == mode, (slug, space.public_request_mode)
    spaces[slug] = space
kochi = spaces["tinkerspace-kochi"]

count = int(os.environ["UPGRADE_PRODUCTS"])
products = [InventoryProduct.objects.create(
    makerspace=kochi, name=f"Kochi part {n:04d}", total_quantity=5, available_quantity=5,
    is_public=True, is_archived=n < 2) for n in range(count - 1)]
scope = InventoryProduct.objects.create(
    makerspace=kochi, name="Kochi oscilloscope", tracking_mode=TrackingMode.INDIVIDUAL,
    total_quantity=1, available_quantity=1, is_public=True)
InventoryAsset.objects.create(makerspace=kochi, product=scope, asset_tag="KOCHI-OSC-01",
                              status=InventoryAsset.Status.AVAILABLE)


live = products[2:]  # non-archived quantity items
submit = h["submit_main_checkin_request"]
for n in range(3):
    workflow.accept_request(operator, submit(kochi, 1000 + n, live[n], n + 1))
cancelled = submit(kochi, 1003, live[3], 1)
workflow.accept_request(operator, cancelled)
workflow.cancel_request(operator, cancelled, "Borrower no longer needs it")
workflow.reject_request(operator, submit(kochi, 1004, live[4], 1), "Not lendable this week")
h["seed_backfill_cases"](kochi, spaces["tinkerspace-calicut"], operator, live[0])

bad = h["invariant_violations"]()
assert not bad, "main's own data already breaks the invariant:\n" + "\n".join(bad)
statuses = sorted(HardwareRequest.objects.values_list("status", flat=True))
assert statuses == ["accepted"] * 3 + ["cancelled", "rejected"], statuses
assert h["cnc_name"]() == "CNC Router", "main's machines/0027 restores the built-in name"
assert h["snapshot"]()["payments"] == 0
print(f"seeded {InventoryProduct.objects.count()} products; request statuses: {statuses}")
print("SNAPSHOT=" + h["json"].dumps(h["snapshot"](), sort_keys=True))
