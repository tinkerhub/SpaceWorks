from apps.audit import services as audit


def record_item_logs(actor, action, makerspace, request, loan, *, event, stock, resolutions=None):
    items = list(request.items.select_related("product"))
    if not items and loan.container_id:
        audit.record(
            actor,
            action,
            makerspace=makerspace,
            target=loan.container,
            meta={
                "loan_id": loan.id,
                "request_id": request.id,
                "container_id": loan.container_id,
                "source": loan.source,
                **event,
            },
        )
        return

    balances = {row["product_id"]: row for row in stock}
    for item in items:
        if resolutions is None:
            quantity = item.issued_quantity
            movement = {"quantity": quantity, "delta_available": -quantity, "delta_issued": quantity}
        else:
            movement = resolutions[item.pk]
        audit.record(
            actor,
            action,
            makerspace=makerspace,
            target=item.product,
            meta={
                "loan_id": loan.id,
                "request_id": request.id,
                "product_id": item.product_id,
                "item_id": item.pk,
                **movement,
                "stock": balances.get(item.product_id),
                "source": loan.source,
                **event,
            },
        )
