"""Date and number formatting shared by machine service report queries."""

from decimal import Decimal, ROUND_HALF_UP

from django.db.models import Q


CENT = Decimal("0.01")


def _date_filter(field, date_range):
    if not date_range:
        return Q()
    start, end = date_range
    query = Q()
    if start is not None:
        query &= Q(**{f"{field}__gte": start})
    if end is not None:
        query &= Q(**{f"{field}__lt": end})
    return query


def _hours(minutes):
    return round(float(minutes or 0) / 60, 2)


def _amount(value):
    return Decimal(value or 0).quantize(CENT, rounding=ROUND_HALF_UP)
