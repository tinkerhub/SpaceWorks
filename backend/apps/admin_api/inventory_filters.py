from django.db.models import F, Q

from apps.inventory.item_codes import item_code_q


def apply_inventory_list_filters(queryset, query_params):
    archived = query_params.get("archived")
    if archived in {"true", "false"}:
        queryset = queryset.filter(is_archived=(archived == "true"))
    q = (query_params.get("q") or "").strip()
    if q:
        queryset = queryset.filter(
            Q(name__icontains=q)
            | Q(description__icontains=q)
            | Q(tracking_mode__icontains=q)
            | Q(storage_location__icontains=q)
            | Q(category__name__icontains=q)
            | item_code_q(q)
        )
    if query_params.get("low_stock") == "true":
        # Exactly the public "Limited"/"Unavailable" rule (`public_availability`):
        # available <= ceil(total * 0.2), i.e. 5 * available <= total + 4 in integers.
        # A plain `5 * available <= total` called total 7 / available 2 healthy here
        # while the public page already showed it as Limited.
        queryset = queryset.annotate(available_x5=F("available_quantity") * 5).filter(
            available_x5__lte=F("total_quantity") + 4
        )
    return queryset
