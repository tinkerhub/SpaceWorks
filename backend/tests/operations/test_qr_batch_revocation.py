from io import BytesIO
from zipfile import ZipFile

import pytest

from apps.boxes.models import QrCode
from tests.operations.qr_safety_helpers import add_item, asset, batch, product, qr, qr_lab


@pytest.mark.django_db
def test_batch_preview_and_download_omit_revoked_label(settings):
    lab = qr_lab(settings)
    item = product(lab)
    active = qr(lab, asset(item))
    revoked = qr(lab, asset(item, tag="REVOKED-UNIT"))
    labels = batch(lab)
    assert add_item(lab, labels, active, label_text="Active unit").status_code == 201
    assert add_item(lab, labels, revoked, label_text="Revoked unit").status_code == 201
    assert lab.client.post(f"/api/v1/admin/qr/{revoked.pk}/revoke", {}, format="json").status_code == 200
    revoked.refresh_from_db()
    assert revoked.status == QrCode.Status.REVOKED

    path = f"/api/v1/admin/qr-print-batches/{labels.pk}"
    response = lab.client.get(path)
    assert response.status_code == 200
    entries = {row["label_text"]: row["qr_code"] for row in response.data["items"]}
    assert entries["Active unit"]["id"] == active.pk
    assert entries["Revoked unit"] is None

    download = lab.client.get(f"{path}/download")
    assert download.status_code == 200
    with ZipFile(BytesIO(download.content)) as archive:
        assert archive.namelist() == ["01-active-unit.svg"]
