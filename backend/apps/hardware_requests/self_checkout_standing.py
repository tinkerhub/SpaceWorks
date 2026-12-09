"""Borrower standing, re-checked on a locked row when a self-checkout or desk loan is written.

The views refuse a restricted or suspended borrower before any work starts (the member
presence guard, or check-in principal resolution). This is the authoritative repeat inside
the checkout transaction, the same `has_account_standing` rule the desk handout applies to
its borrower: once a RESTRICTED member can hold a return-only session, the account state
at the moment the loan row is written is what decides, not the state at sign-in or at the
start of the request. Locking the user row orders the checkout against a concurrent
restriction (a single UPDATE of that row): either the restriction commits first and this
refuses, or the loan commits first and the restriction then applies to it.

Returns use the same lock with restricted standing admitted.
"""

from django.db import connection

from apps.accounts.models import User
from apps.hardware_requests.workflow_errors import RequesterBlocked
from apps.presence.guard import has_account_standing


def require_borrowing_standing(requester, *, refusal=None):
    """Share-lock the borrower's user row and refuse unless it still has account standing.

    `refusal` is the exception class to raise instead of `RequesterBlocked`, so a caller
    whose pre-check already answers with another error (the desk handout's
    `MemberPresenceRequired`) refuses the same way from inside its transaction.
    When callers also lock the makerspace, they take that lock before this one,
    matching member checkout and presence.
    """
    return _require_standing(requester, refusal=refusal)


def require_return_standing(requester):
    return _require_standing(requester, allow_restricted=True)


def _require_standing(requester, *, refusal=None, allow_restricted=False):
    # FOR SHARE: conflicts with the restriction's UPDATE but not with another checkout's
    # FOR SHARE or with FK inserts (KEY SHARE), so two checkouts by the same borrower
    # still serialize on the makerspace row as before. Django's select_for_update has no
    # share mode, hence the raw lock; the ORM read after it is a new statement and so
    # sees any restriction that committed while this waited.
    with connection.cursor() as cursor:
        cursor.execute(
            f'SELECT 1 FROM "{User._meta.db_table}" WHERE id = %s FOR SHARE', [requester.pk],
        )
    current = User.objects.filter(pk=requester.pk).first()
    if not has_account_standing(current, allow_restricted=allow_restricted):
        if refusal is not None:
            raise refusal()
        message = (
            "This account cannot return hardware." if allow_restricted
            else "This account is restricted from borrowing."
        )
        raise RequesterBlocked(message)
    return current
