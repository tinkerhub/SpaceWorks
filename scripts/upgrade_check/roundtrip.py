"""Run one phase of the retained-data rollback rehearsal with that phase's Django code."""

import argparse
import json
import os
from pathlib import Path
import runpy
import sys
from unittest.mock import patch


helpers = Path(__file__).resolve().parent
h = runpy.run_path(str(helpers / "common.py"))
sys.path.append(str(helpers))

from django.test import override_settings

from apps.accounts.models import User
from apps.evidence.storage import EvidenceValidationResult
from apps.makerspaces.models import Makerspace
from roundtrip_commerce import refunds, station
from roundtrip_handovers import container, direct_loan
from roundtrip_procurement import procurement


def run(phase):
    ledger = Path(os.environ["UPGRADE_SNAPSHOT_FILE"]).with_name("rollback-scenarios.json")
    actor = User.objects.get(username="upgrade-operator")
    space = Makerspace.objects.get(slug="tinkerspace-calicut")
    cases = (procurement, direct_loan, refunds, container, station)
    records = {} if phase == "seed" else json.loads(ledger.read_text(encoding="utf-8"))

    # Simulate uploaded bytes at the storage boundary. Authorization, evidence
    # attachment, state transitions and stock accounting use the real workflows.
    with (
        override_settings(
            STORAGE_PRESIGN_METHOD="post",
            EVENT_STATION_PIN_PEPPER="upgrade-rehearsal-test-only-station-pepper",
        ),
        patch("apps.evidence.storage.finalize_upload", return_value=EvidenceValidationResult(64, "image/jpeg")),
    ):
        for case in cases:
            name = case.__name__
            if phase == "seed":
                record = case(phase, space, actor, None)
                if record is None:
                    continue
                records[name] = record
            elif name in records:
                case(phase, space, actor, records[name])
            else:
                print(f"SKIP {name}: candidate did not have the required model field or service.")
                continue
            print(f"OK {phase}: {name}")

    if phase in ("seed", "reupgrade"):
        failures = h["invariant_violations"]()
        assert not failures, "\n".join(failures)
    if phase in ("seed", "main"):
        ledger.write_text(json.dumps(records, indent=2), encoding="utf-8")
        ledger.chmod(0o600)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("seed", "main", "reupgrade"))
    run(parser.parse_args().phase)
