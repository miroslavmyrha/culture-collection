import re
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any
from unittest import mock

from django.db import connection

from cultures.audit import chain, context
from cultures.audit.context import audit_context
from cultures.audit.models import ActorKind, Channel
from cultures.users.models import User

LIMIT = 20  # seconds after which a race that stands still fails; a passing one never waits it out
TICK = 0.005  # seconds between two looks at the database


@contextmanager
def run_before(target: object, name: str, competitor: Callable[[], object]) -> Iterator[None]:
    """Run `competitor` once, right before the first call of target.name.

    Puts a competing write at an exact point of the code under test, with no
    threads: the deterministic way to test what happens when someone else wins.
    """
    original = getattr(target, name)
    done = False

    def wrapper(*args: Any, **kwargs: Any) -> Any:
        nonlocal done
        if not done:
            done = True
            competitor()
        return original(*args, **kwargs)

    with mock.patch.object(target, name, wrapper):
        yield


@dataclass(frozen=True)
class Raced:
    """How a race ended. `outcomes` in the order of the calls: "done", or the error's code or
    type. `waited_on` is the lock the second call stood at while the first held it: the table of
    a SELECT ... FOR UPDATE, "audit_chain", or "INSERT <table>" and the like when a trigger or an
    index made it wait. None when nothing stopped it."""

    outcomes: tuple[str, str]
    waited_on: str | None


def acting_as(
    actor: User | None, call: Callable[[], object], *, reason: str = ""
) -> Callable[[], object]:
    """`call` in its own audit context, as a thread needs it: a request of this user, or a
    command when there is no actor."""

    def acting() -> object:
        with audit_context(
            channel=Channel.API if actor else Channel.COMMAND,
            actor=actor,
            actor_kind=ActorKind.USER if actor else ActorKind.SYSTEM,
            actor_label="" if actor else "command:race",
            reason=reason,
        ):
            return call()

    return acting


class _Racer(threading.Thread):
    """One call in its own thread and connection, stopped once at the pause."""

    def __init__(self, call: Callable[[], object]) -> None:
        super().__init__(daemon=True)
        self.call = call
        self.paused, self.resume, self.ended = (threading.Event() for _ in range(3))
        self.pid = 0
        self.sql = ""
        self.outcome = "no outcome"

    def run(self) -> None:
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                self.pid = cursor.fetchone()[0]
            with connection.execute_wrapper(self._remember):
                self.call()
            self.outcome = "done"
        except Exception as error:  # noqa: BLE001 (the outcome is the assertion)
            self.outcome = getattr(error, "code", None) or type(error).__name__
        finally:
            connection.close()
            self.ended.set()

    def _remember(self, execute: Callable[..., Any], sql: str, *args: Any) -> Any:
        self.sql = sql
        return execute(sql, *args)

    def pause(self) -> None:
        if not self.paused.is_set():
            self.paused.set()
            if not self.resume.wait(LIMIT):
                raise TimeoutError("the race never went on")

    def stands(self) -> bool:
        """It will not move by itself: stopped at the pause, or over."""
        return self.paused.is_set() or self.ended.is_set()

    def waits_for(self, other: "_Racer") -> bool:
        with connection.cursor() as cursor:
            cursor.execute("SELECT %s = ANY(pg_blocking_pids(%s))", [other.pid, self.pid])
            return bool(cursor.fetchone()[0])


def race(
    first: Callable[[], object],
    second: Callable[[], object],
    *,
    pause: tuple[object, str],
    chain_lock: bool = False,
) -> Raced:
    """Two calls that meet at a lock, in real transactions (`django_db(transaction=True)`).

    `first` runs until target.name, the `pause`, has returned: past its locks and checks, before
    its writes. Then `second` starts. Either it stops at a lock `first` holds (`waited_on`), or
    nothing holds it and it passes the same pause, or ends. Then `first` goes on to its commit,
    and `second` after it. So with the lock the second call decides on what the first committed,
    and without it on what was there before, on every run: PostgreSQL itself says who waits for
    whom, no sleep guesses it.

    Every audited transaction takes the hash chain's lock first (audited_atomic), and two of them
    would meet there and never reach the lock a test names. So that lock is left out of the
    start of the transaction here, unless the test is about it (`chain_lock`); the chain's
    triggers still take it at the first write. This is what holds for a writer that does not
    pass through audited_atomic, and for the day the chain's lock moves.
    """
    target, name = pause
    original = getattr(target, name)
    racers = _Racer(first), _Racer(second)

    def stop_after(*args: Any, **kwargs: Any) -> Any:
        result = original(*args, **kwargs)
        thread = threading.current_thread()
        if isinstance(thread, _Racer):
            thread.pause()
        return result

    set_config = context._SET if chain_lock else context._SET.replace(chain.LOCK, "NULL")
    assert chain_lock or set_config != context._SET, "audited_atomic takes no chain lock any more"
    with (
        mock.patch.object(target, name, stop_after),
        mock.patch.object(context, "_SET", set_config),
    ):
        try:
            waited_on = _meet(*racers, name)
        finally:
            for racer in racers:
                racer.resume.set()
                if racer.ident is not None:
                    racer.join(LIMIT)
    return Raced((racers[0].outcome, racers[1].outcome), waited_on)


def _meet(first: _Racer, second: _Racer, name: str) -> str | None:
    first.start()
    _until(first.stands)
    assert first.paused.is_set(), f"the first call ended before {name}: {first.outcome}"
    second.start()
    _until(lambda: second.stands() or second.waits_for(first))
    waited_on = None if second.stands() else lock_in(second.sql)
    first.resume.set()
    _until(lambda: first.ended.is_set() or first.waits_for(second))
    return waited_on


def lock_in(sql: str) -> str:
    """The name of the lock a waiting statement stands at."""
    if chain.LOCK in sql:
        return "audit_chain"
    locked = re.search(r'FROM "(\w+)".* FOR (NO KEY )?UPDATE', sql, re.DOTALL)
    if locked:
        return locked[1]
    written = re.match(r'(INSERT|UPDATE|DELETE)\b(?: INTO| FROM)? "?(\w+)', sql)
    return f"{written[1]} {written[2]}" if written else sql


def _until(condition: Callable[[], bool]) -> None:
    end = time.monotonic() + LIMIT
    while not condition():
        assert time.monotonic() < end, "the race stands still"
        time.sleep(TICK)
