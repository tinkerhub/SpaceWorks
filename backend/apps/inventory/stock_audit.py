def stock_snapshot(product):
    """Safe inventory values for before/after audit entries."""
    return {
        field: getattr(product, field)
        for field in (
            "total_quantity", "available_quantity", "reserved_quantity", "issued_quantity",
            "damaged_quantity", "lost_quantity", "needs_fix_quantity",
        )
    }
