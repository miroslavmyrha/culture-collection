"""Second factor checks run before the transaction (#460): recovery and enrolment codes are
hashed and compared, TOTP codes checked and key signatures verified outside it.

audited_atomic takes the audit chain's lock as its first statement, and every audited write
waits for that lock. Each check below notes whether this connection holds the chain lock at that
moment, read from pg_locks in real transactions. Inside the transaction the row is locked and
the state the check read is checked again, so two uses of one code or one answer give one
success.
"""

from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pyotp
import pytest
import time_machine
from django.db import connection
from django.utils import timezone

from cultures.audit.context import audit_context, audited_atomic
from cultures.audit.models import AuditEvent, Channel
from cultures.core.testing import Raced, acting_as, race, run_before
from cultures.users import factors
from cultures.users.models import User

from .conftest import make_user
from .soft_key import SoftKey

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.slow]
WRONG = "aaaaa-bbbbb"
RP, ORIGINS = "localhost", ["http://localhost"]
# A bigint advisory key shows in pg_locks as its high half in classid, its low half in objid.
CHAIN_LOCK_HELD = """
    SELECT EXISTS (
        SELECT 1 FROM pg_locks, (SELECT hashtextextended('audit_chain', 0) AS lock_key) AS chain
        WHERE locktype = 'advisory' AND pid = pg_backend_pid() AND granted AND objsubid = 1
          AND classid = ((chain.lock_key >> 32) & 4294967295)::oid
          AND objid = (chain.lock_key & 4294967295)::oid
    )
"""


def chain_lock_held() -> bool:
    with connection.cursor() as cursor:
        cursor.execute(CHAIN_LOCK_HELD)
        return bool(cursor.fetchone()[0])


def as_user(user: User) -> Any:
    return audit_context(channel=Channel.COMMAND, actor=user)


@pytest.fixture
def person() -> User:
    return make_user("person")


@pytest.fixture
def roots() -> tuple[User, User]:
    """Two superusers: they reset the factors of a person in no lab."""
    return (
        make_user("first-root", is_staff=True, is_superuser=True),
        make_user("second-root", is_staff=True, is_superuser=True),
    )


def test_the_probe_sees_the_chain_lock_only_inside_an_audited_transaction(person: User) -> None:
    assert not chain_lock_held()
    with as_user(person), audited_atomic():
        assert chain_lock_held()
    assert not chain_lock_held()


def watch(
    monkeypatch: pytest.MonkeyPatch, names: tuple[str, ...] = ("check_password", "make_password")
) -> list[bool]:
    """Whether the chain lock was held, once per call of these functions of factors."""
    seen: list[bool] = []
    for name in names:
        original = getattr(factors, name)

        def call(*args: Any, _original: Callable[..., Any] = original, **kwargs: Any) -> Any:
            seen.append(chain_lock_held())
            return _original(*args, **kwargs)

        monkeypatch.setattr(factors, name, call)
    return seen


def test_issuing_and_using_recovery_codes_hashes_outside_the_chain_lock(
    person: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = watch(monkeypatch)
    with as_user(person):
        codes = factors.recovery_codes_issue(user=person)
        assert len(seen) == 10
        assert factors.recovery_code_use(user=person, code=WRONG) is False
        assert len(seen) == 20  # compared with every unused code
        assert factors.recovery_code_use(user=person, code=codes[3])
    assert len(seen) > 20
    assert not any(seen)


def test_issuing_and_using_an_enrolment_code_hashes_outside_the_chain_lock(
    person: User, roots: tuple[User, User], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _ = roots
    seen = watch(monkeypatch)
    with as_user(root):
        code = factors.enrolment_code_issue(actor=root, user=person, lab=None, reason="New user.")
    with as_user(person):
        assert factors.enrolment_code_use(user=person, code=WRONG) is False
        assert factors.enrolment_code_use(user=person, code=code)
    assert len(seen) == 3
    assert not any(seen)


def test_a_confirmed_reset_hashes_its_enrolment_code_outside_the_chain_lock(
    person: User, roots: tuple[User, User], monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = roots
    with as_user(first):
        reset = factors.factor_reset_propose(
            actor=first, user=person, lab=None, reason="Lost the phone, checked in person."
        )
    seen = watch(monkeypatch)
    with as_user(second):
        _, code = factors.factor_reset_confirm(
            actor=second, reset=reset, reason="Checked again against the staff list."
        )
    assert code
    assert seen == [False]


def test_two_uses_of_one_recovery_code_give_one_success(person: User) -> None:
    """Both compare the code before their transaction. The first locks the row and marks it
    used; the second waits at that row and then finds the code used."""
    with as_user(person):
        code = factors.recovery_codes_issue(user=person)[0]
    results: dict[str, bool] = {}

    def use(name: str) -> Callable[[], object]:
        def call() -> None:
            results[name] = factors.recovery_code_use(user=person, code=code)

        return acting_as(person, call)

    raced = race(use("first"), use("second"), pause=(factors, "_still_open"))

    assert raced == Raced(("done", "done"), waited_on="users_recoverycode")
    assert results == {"first": True, "second": False}
    assert AuditEvent.objects.filter(event_type="recovery_code_used").count() == 1
    assert factors.unused_recovery_codes(person) == 9


# --- TOTP and security keys --------------------------------------------------------------------


def app_of(person: User) -> str:
    """An authenticator app enrolled a minute ago, so the current code is still unused."""
    secret = pyotp.random_base32()
    with time_machine.travel(timezone.now() - timedelta(minutes=1)), as_user(person):
        factors.totp_enrol(user=person, secret=secret, code=pyotp.TOTP(secret).now())
    return secret


def key_of(person: User) -> SoftKey:
    key = SoftKey()
    ceremony = factors.key_registration(person, RP)
    with as_user(person):
        factors.key_enrol(
            user=person,
            credential=key.register(ceremony.options),
            challenge=ceremony.challenge,
            rp_id=RP,
            origins=ORIGINS,
            name="Blue key",
        )
    return key


def key_use(person: User, key: SoftKey) -> Callable[[], bool]:
    """One signed answer to a fresh challenge; each call sends that same answer."""
    ceremony = factors.key_authentication(person, RP)
    credential = key.sign(ceremony.options)

    def use() -> bool:
        with as_user(person):
            return factors.key_verify(
                user=person,
                credential=credential,
                challenge=ceremony.challenge,
                rp_id=RP,
                origins=ORIGINS,
            )

    return use


def test_a_totp_code_is_checked_outside_the_chain_lock(
    person: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    code = pyotp.TOTP(app_of(person)).now()
    seen = watch(monkeypatch, ("_matching_step",))
    with as_user(person):
        assert factors.totp_verify(user=person, code=code)
    assert seen == [False]


def test_a_key_signature_is_verified_outside_the_chain_lock(
    person: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    use = key_use(person, key_of(person))
    seen = watch(monkeypatch, ("verify_authentication_response",))
    assert use()
    assert seen == [False]


def test_a_totp_code_taken_while_it_was_checked_is_refused(person: User) -> None:
    """Another use of the same code commits between the check and the transaction: the step
    is taken, and this use is refused."""
    code = pyotp.TOTP(app_of(person)).now()

    def verify() -> bool:
        with as_user(person):
            return factors.totp_verify(user=person, code=code)

    competitor: dict[str, bool] = {}
    with run_before(factors, "audited_atomic", lambda: competitor.update(won=verify())):
        assert verify() is False
    assert competitor == {"won": True}


def test_a_key_answer_used_while_it_was_verified_is_refused(person: User) -> None:
    """The same signed answer commits between the verification and the transaction: the sign
    count moved, and this use is refused."""
    use = key_use(person, key_of(person))
    competitor: dict[str, bool] = {}
    with run_before(factors, "audited_atomic", lambda: competitor.update(won=use())):
        assert use() is False
    assert competitor == {"won": True}
