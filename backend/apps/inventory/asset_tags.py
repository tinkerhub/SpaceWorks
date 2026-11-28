"""Collision-free numbering for generated unit asset tags.

Generated tags look like ``<product id>-0001``. Numbering from "how many assets does
this product have" collides as soon as a unit moves to another product, is renamed or a
lower number is retired: the next generated tag already exists and the makerspace-wide
``uniq_asset_tag_per_makerspace`` constraint turns the request into a 500. Numbering
from the highest numeric suffix already in use for the prefix -- across the whole
makerspace, because that is the uniqueness scope -- cannot collide.
"""

import re

from apps.inventory.models import InventoryAsset

_NUMERIC = re.compile(r"[0-9]+")


def asset_tag_prefix(product):
    return f"{product.pk}-"


def next_asset_tags(product, count):
    """Return ``count`` ``(number, tag)`` pairs that are free in the product's makerspace.

    The caller holds the product row lock, which serializes every generator for this
    prefix (the prefix is the product id, so no other product generates into it).
    """
    if count <= 0:
        return []
    prefix = asset_tag_prefix(product)
    taken = set(
        InventoryAsset.objects.filter(
            makerspace_id=product.makerspace_id, asset_tag__startswith=prefix
        ).values_list("asset_tag", flat=True)
    )
    highest = 0
    for tag in taken:
        suffix = tag[len(prefix):]
        if _NUMERIC.fullmatch(suffix):
            highest = max(highest, int(suffix))
    pairs = []
    number = highest
    while len(pairs) < count:
        number += 1
        tag = f"{prefix}{number:04d}"
        if tag not in taken:
            pairs.append((number, tag))
    return pairs
