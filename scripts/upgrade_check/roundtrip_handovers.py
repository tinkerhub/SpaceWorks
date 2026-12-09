from uuid import uuid4

from django.core.exceptions import FieldDoesNotExist

from apps.accounts.models import User
from apps.boxes.models import Box, BoxScan, QrCode
from apps.evidence.models import EvidencePhoto
from apps.hardware_requests import workflow
from apps.hardware_requests.direct_loan_returns import return_direct_loan
from apps.hardware_requests.direct_loan_workflow import issue_direct_loan
from apps.hardware_requests.models import HardwareRequest, PublicToolLoan, ReturnEvent
from apps.hardware_requests.workflow_errors import RequestValidationError, ReturnValidationError
from apps.inventory.models import InventoryAsset, InventoryProduct, TrackingMode
from apps.makerspaces.models import MakerspaceMembership, MakerspaceRole


def _photo(space, actor, kind):
    return EvidencePhoto.objects.create(
        makerspace=space, uploaded_by=actor, evidence_type=kind,
        object_key=f"evidence/{space.pk}/{kind}/upgrade-{uuid4().hex}",
    ).pk


def _borrower(space, suffix):
    user = User.objects.create_user(
        username=f"upgrade-{suffix}", display_name="Upgrade borrower",
        access_status=User.AccessStatus.ACTIVE,
    )
    MakerspaceMembership.objects.create(
        makerspace=space, user=user, role=MakerspaceMembership.Role.CUSTOM,
        assigned_role=MakerspaceRole.objects.get(makerspace=space, slug="member"),
    )
    return user


def _accepted(space, actor, borrower, product):
    from apps.hardware_requests.request_submission import RequesterSnapshot

    request = workflow.submit_request(
        space, [{"product": product, "quantity": 1}], "Upgrade rehearsal",
        requester_principal=borrower,
        contact_snapshot=RequesterSnapshot(borrower.username, borrower.display_name, "", "", True),
        audit_actor=borrower,
    )
    return workflow.accept_request(actor, request)


def _return(actor, loan, asset_id, label, **kwargs):
    return return_direct_loan(
        loan, actor, _photo(loan.makerspace, actor, "return"), "Upgrade rehearsal return",
        [{
            "item_id": loan.request.items.get().pk,
            "returned": 0, "damaged": 0, "missing": 0,
            "assets": [{"asset_id": asset_id, "outcome": "returned"}],
        }],
        qr_payload=label, **kwargs,
    )


def direct_loan(phase, space, actor, record):
    if phase == "seed":
        # The loan fields predate this change. The partial-return parameter is
        # the capability that distinguishes a capable candidate from 1.0.0.
        from inspect import signature

        if "allow_partial" not in signature(return_direct_loan).parameters:
            print("SKIP direct_loan: candidate lacks the partial-return workflow.")
            return None
        borrower = _borrower(space, "direct")
        product = InventoryProduct.objects.create(
            makerspace=space, name="Rollback serialized stock",
            tracking_mode=TrackingMode.INDIVIDUAL, total_quantity=2, available_quantity=2,
            is_public=True,
        )
        units = [
            InventoryAsset.objects.create(makerspace=space, product=product, asset_tag=f"UPGRADE-{index}")
            for index in (1, 2)
        ]
        labels = [
            QrCode.objects.create(makerspace=space, target_type=QrCode.TargetType.ASSET, target_id=asset.pk)
            for asset in units
        ]
        loan = issue_direct_loan(
            space, actor, borrower=borrower, evidence_id=_photo(space, actor, "issue"),
            remark="Upgrade rehearsal handout", qr_payloads=[label.payload for label in labels],
            items=[],
        )
        partial = _return(
            actor, loan, units[0].pk, labels[1].payload,
            allow_partial=True, operation_key="upgrade-partial-return",
        )
        assert partial.status == PublicToolLoan.Status.CHECKED_OUT

        # A different reviewed request reissues the first unit. Its ISSUED status is
        # now indistinguishable from the outstanding unit by status and product alone.
        reviewed = _accepted(space, actor, borrower, product)
        reviewed = workflow.issue_request(
            actor, reviewed, _photo(space, actor, "issue"), asset_qr_payloads=[labels[0].payload],
        )
        return {
            "loan": loan.pk, "reissued": units[0].pk, "outstanding": units[1].pk,
            "return_label": labels[1].payload, "reviewed": reviewed.pk, "product": product.pk,
        }

    loan = PublicToolLoan.objects.get(pk=record["loan"])
    if phase == "main":
        try:
            _return(actor, loan, record["reissued"], record["return_label"])
        except ReturnValidationError as exc:
            assert "does not belong" in str(exc), str(exc)
        else:
            raise AssertionError("1.0.0 settled the unit reissued on the reviewed request")
        assert loan.asset_ids == [record["outstanding"]], loan.asset_ids
        loan = _return(actor, loan, record["outstanding"], record["return_label"])

    product = InventoryProduct.objects.get(pk=record["product"])
    assert product.available_quantity == product.issued_quantity == 1
    assert loan.status == PublicToolLoan.Status.RETURNED
    assert loan.request.items.get().returned_quantity == 2
    assert ReturnEvent.objects.filter(request_id=loan.request_id).count() == 2
    assert InventoryAsset.objects.get(pk=record["reissued"]).status == InventoryAsset.Status.ISSUED
    assert InventoryAsset.objects.get(pk=record["outstanding"]).status == InventoryAsset.Status.AVAILABLE
    assert HardwareRequest.objects.get(pk=record["reviewed"]).status == HardwareRequest.Status.ISSUED
    from apps.hardware_requests.direct_loan_serializers import DirectLoanSerializer

    assert DirectLoanSerializer().get_return_items(loan) == []


def container(phase, space, actor, record):
    if phase == "seed":
        try:
            BoxScan._meta.get_field("capture_source")
        except FieldDoesNotExist:
            print("SKIP container: candidate BoxScan.capture_source is absent.")
            return None
        from apps.boxes.models import CaptureSource

        product = InventoryProduct.objects.create(
            makerspace=space, name="Rollback container stock", total_quantity=1,
            available_quantity=1, is_public=True,
        )
        box = Box.objects.create(makerspace=space, label="Rollback list selection")
        request = _accepted(space, actor, _borrower(space, "container"), product)
        assigned = workflow.assign_box(actor, request, box_id=box.pk, capture_source=CaptureSource.LIST)
        assert assigned.assigned_box_id == box.pk
        assert BoxScan.objects.filter(request=assigned, box=box, capture_source=CaptureSource.LIST).exists()
        return {"request": assigned.pk, "box": box.pk, "product": product.pk}

    request = HardwareRequest.objects.get(pk=record["request"])
    box = Box.objects.get(pk=record["box"])
    assert request.assigned_box_id == box.pk
    if phase == "main":
        photo = _photo(space, actor, "issue")
        try:
            workflow.issue_request(actor, request, photo)
        except RequestValidationError as exc:
            assert "Box scan required" in str(exc), str(exc)
        else:
            raise AssertionError("1.0.0 issued a list-assigned container without a physical scan")
        request.refresh_from_db()
        assert request.status == HardwareRequest.Status.ACCEPTED
        request = workflow.assign_box(actor, request, box.code)
        request = workflow.issue_request(actor, request, photo)

    assert request.status == HardwareRequest.Status.ISSUED
    assert BoxScan.objects.filter(request=request, box=box, context=BoxScan.Context.ISSUE).exists()
    assert InventoryProduct.objects.get(pk=record["product"]).issued_quantity == 1
