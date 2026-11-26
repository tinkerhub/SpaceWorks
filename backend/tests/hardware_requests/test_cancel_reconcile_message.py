"""A cancellation refused over drifted stock says what drifted and what to do."""
import pytest

from apps.inventory.models import InventoryProduct
from tests.hardware_requests.cancellation_support import accepted_lab, refused

pytestmark = pytest.mark.django_db


def test_reserved_drift_refusal_names_the_product_counts_and_the_fix():
    lab = accepted_lab()
    InventoryProduct.objects.filter(pk=lab.product.pk).update(reserved_quantity=3, available_quantity=5)

    response = refused(lab)

    detail = response.json()["detail"]
    assert response.json()["code"] == "insufficient_stock"
    assert lab.product.name in detail
    assert "reserved count is 3" in detail
    assert "accepted requests account for 2" in detail
    assert "Reconcile this product's stock" in detail


def test_individual_available_drift_refusal_is_actionable():
    lab = accepted_lab(tracking="individual")
    InventoryProduct.objects.filter(pk=lab.product.pk).update(available_quantity=5)

    detail = refused(lab).json()["detail"]

    assert "8 available units, 5 counted available and 2 held by accepted requests" in detail
    assert "Reconcile this product's stock" in detail
