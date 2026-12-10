"""P3f: available balance, debit, reserve, credit, release, capture."""
from app.session.state import Account, Hold, SessionState


def available(acct: Account) -> int:
    return acct.balance


def credit(acct: Account, amount: int) -> None:
    acct.balance += amount


def debit(acct: Account, amount: int) -> None:
    acct.balance -= amount


def reserve(state: SessionState, seq: int, acct: Account, amount: int, internal_to: str | None = None) -> None:
    acct.balance -= amount
    state.holds[seq] = Hold(
        account_id=acct.account_id,
        amount=amount,
        internal_to=internal_to,
        open=True,
    )


def release(state: SessionState, ref_seq: int) -> None:
    hold = state.holds.get(ref_seq)
    if hold is None or not hold.open:
        return
    hold.open = False
    state.accounts[hold.account_id].balance += hold.amount


def capture(state: SessionState, ref_seq: int) -> None:
    hold = state.holds.get(ref_seq)
    if hold is None or not hold.open:
        return
    hold.open = False
    if hold.internal_to is not None:
        state.accounts[hold.internal_to].balance += hold.amount
