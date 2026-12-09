from types import SimpleNamespace

from apps.checkin.throttles import (
    CheckinMidReturnThrottle,
    CheckinMidReturnUploadThrottle,
    CheckinMidThrottle,
    CheckinMidUploadThrottle,
)


def test_return_budgets_have_independent_keys_even_with_default_rates():
    request = SimpleNamespace(checkin_mid=1903, checkin_makerspace_id=94)
    pairs = (
        (CheckinMidThrottle(), CheckinMidReturnThrottle()),
        (CheckinMidUploadThrottle(), CheckinMidReturnUploadThrottle()),
    )
    for ordinary, returning in pairs:
        assert ordinary.rate == returning.rate
        assert ordinary.get_cache_key(request, None) != returning.get_cache_key(request, None)
