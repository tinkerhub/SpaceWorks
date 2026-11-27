class InsufficientStock(Exception):
    pass


class TrackingModeChangeRefused(Exception):
    """A product's tracking mode cannot change while it still carries stock state."""


class StaleStockCount(Exception):
    """The counts an adjustment was computed from are no longer the item's counts."""
