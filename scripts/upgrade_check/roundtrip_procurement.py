from django.core.exceptions import FieldDoesNotExist
from rest_framework.exceptions import ValidationError

from apps.inventory.models import InventoryProduct
from apps.procurement.models import ToBuyItem
from apps.procurement.services import MoveMode, move_to_inventory


def _order(space, actor, label):
    return ToBuyItem.objects.create(
        makerspace=space, created_by=actor, kind=ToBuyItem.Kind.HARDWARE,
        status=ToBuyItem.Status.RECEIVED, name=label, quantity=5,
    )


def _post(actor, order, product, quantity, **kwargs):
    return move_to_inventory(
        actor, order, mode=MoveMode.TOPUP, product_id=product.pk, quantity=quantity,
        is_public=False, public_availability_mode="hidden", show_public_count=False,
        public_self_checkout_enabled=False, **kwargs,
    )


def _assert_closed(actor, order, product, quantity, **kwargs):
    try:
        _post(actor, order, product, quantity, **kwargs)
    except ValidationError as exc:
        assert "Already moved" in str(exc.detail), exc.detail
    else:
        raise AssertionError(f"Re-posted closed procurement order {order.pk}")


def procurement(phase, space, actor, record):
    if phase == "seed":
        try:
            ToBuyItem._meta.get_field("inventory_received_quantity")
        except FieldDoesNotExist:
            print("SKIP procurement: candidate ToBuyItem.inventory_received_quantity is absent.")
            return None
        product = InventoryProduct.objects.create(makerspace=space, name="Rollback procurement stock")
        partial = _order(space, actor, "Rollback partial receipt")
        main_post = _order(space, actor, "Receipt to post under 1.0.0")
        _post(actor, partial, product, 2, idempotency_key="upgrade-partial")
        partial.refresh_from_db()
        assert partial.inventory_received_quantity == 2
        return {"partial": partial.pk, "main_post": main_post.pk, "product": product.pk}

    partial = ToBuyItem.objects.get(pk=record["partial"])
    main_post = ToBuyItem.objects.get(pk=record["main_post"])
    product = InventoryProduct.objects.get(pk=record["product"])
    if phase == "main":
        assert partial.moved_to_inventory_at is not None, "1.0.0 has no receipt fence for the partial order"
        _assert_closed(actor, partial, product, 5)
        product.refresh_from_db()
        assert product.total_quantity == product.available_quantity == 2
        _post(actor, main_post, product, 4)
        product.refresh_from_db()
        assert product.total_quantity == product.available_quantity == 6
        return

    assert product.total_quantity == product.available_quantity == 6
    assert partial.inventory_received_quantity == 2
    assert main_post.inventory_received_quantity == 4, "The 1.0.0 receipt counter was not reconciled"
    _assert_closed(actor, main_post, product, 1, idempotency_key="upgrade-legacy-extra")
    _post(actor, partial, product, 3, idempotency_key="upgrade-balance")
    partial.refresh_from_db()
    product.refresh_from_db()
    assert partial.inventory_received_quantity == 5
    assert product.total_quantity == product.available_quantity == 9
