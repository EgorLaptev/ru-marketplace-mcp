"""A browser attempt's deadline that does not count the wait for a Chrome slot.

Why this exists. Every CDP connector bounds one browser attempt with its own
timeout (20 s by default): ``asyncio.wait_for(_attempt(), timeout=TIMEOUT)``.
``_attempt`` opens a page, and ``open_page`` first takes a navigation permit
from the shared ``NavigationBudget`` (one slot per host, three navigations at
once). In a full ``compare_prices`` fan-out about ten sources ask for a slot
at the same time, and the sources that waited long enough for their own
timeout to expire *in the queue* answered "CDP timeout after 20.0s" even
though the browser never refused them — Ozon and Avito did exactly that on
2026-11-18, while both read fine alone.

The timeout a connector means is "how long the work may take", not "how long
the work plus the queue may take". This module keeps the two apart. It runs
the attempt under one deadline and lends that deadline the seconds the
attempt spent waiting for a navigation permit — at most one timeout more, so
an attempt never runs longer than twice its timeout. The seconds come back
only if the attempt really waited: a timeout still raises ``TimeoutError``,
exactly as ``asyncio.wait_for`` does, and every caller keeps its own message.

The same credit can cover time spent starting a local browser. Neither wait
raises the absolute cap on the attempt.
"""
# START_MODULE_CONTRACT
# PURPOSE: Run a browser attempt under one deadline and account for local waits.
# SCOPE: The attempt deadline and its credit; no browser or connector state.
# DEPENDS: stdlib asyncio,collections.abc,contextlib,contextvars,dataclasses,inspect,math,time,typing.
# LINKS: M-ATTEMPT-DEADLINE; M-CAMOUFOX; M-CDP-BUDGET; R-CAMOUFOX; R-CDP-QUEUE-CREDIT.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# AttemptCredit: Carry the attempt's deadline, remaining credit and absolute 2x cap.
# current_attempt_credit: Read the credit of the attempt running in this task, if any.
# spend_attempt_credit: Account for a successful local browser startup.
# bounded_attempt: Run one browser attempt under a finite timeout that the queue may extend up to 2x.
# END_MODULE_MAP

from __future__ import annotations

import asyncio
import inspect
import math
import time
from collections.abc import Awaitable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass

__all__ = ["AttemptCredit", "bounded_attempt", "current_attempt_credit", "spend_attempt_credit"]


@dataclass
class AttemptCredit:
    """The deadline of one attempt and the credit it may still lend out.

    ``left_s`` is the number of seconds the attempt may still add to its own
    deadline; it starts as the attempt's timeout and only ever shrinks.
    ``max_deadline`` bounds ``move_deadline`` so concurrent tasks sharing the
    inherited context can never stretch an attempt past twice its timeout.
    """

    timeout: asyncio.Timeout
    left_s: float
    max_deadline: float | None = None

    def move_deadline(self, when: float) -> None:
        """Move the attempt's deadline, unless that deadline already fired or ``when`` is non-finite.

        A timeout that has fired is on its way to becoming a ``TimeoutError``;
        there is no deadline left to move, and the attempt is already leaving.
        """
        if not math.isfinite(when):
            return
        if self.max_deadline is not None:
            when = min(when, self.max_deadline)
        try:
            self.timeout.reschedule(when)
        except RuntimeError:
            return


_CREDIT: ContextVar[AttemptCredit | None] = ContextVar("mcp_core_attempt_credit", default=None)


def current_attempt_credit() -> AttemptCredit | None:
    """The credit of the attempt running in this task, or None outside one.

    A direct tool call and a test that drives the budget by hand have no
    attempt around them, and nothing changes for them.
    """
    return _CREDIT.get()


@contextmanager
def spend_attempt_credit() -> Iterator[None]:
    """Lend a successful local setup wait back to the current browser attempt."""
    credit = current_attempt_credit()
    if credit is None:
        yield
        return
    deadline = float(credit.timeout.when() or 0)
    started = time.monotonic()
    credit.move_deadline(deadline + credit.left_s)
    try:
        yield
    except BaseException:
        credit.move_deadline(deadline)
        raise
    else:
        extra = min(time.monotonic() - started, credit.left_s)
        credit.left_s -= extra
        credit.move_deadline(deadline + extra)


async def bounded_attempt[T](attempt: Awaitable[T], timeout_s: float) -> T:
    """Run ``attempt`` under ``timeout_s``; a navigation wait is lent back to it.

    While the attempt waits for a navigation permit the budget may push the
    deadline out by the seconds it waited, at most ``timeout_s`` more in
    total. A timeout still raises ``TimeoutError``, exactly as
    ``asyncio.wait_for`` does, so every caller's own message stays true.
    """
    if isinstance(timeout_s, bool) or not math.isfinite(timeout_s):
        if inspect.iscoroutine(attempt):
            attempt.close()
        raise ValueError(f"bounded_attempt requires a finite timeout_s, got {timeout_s!r}")
    credit_s = max(0.0, float(timeout_s))
    async with asyncio.timeout(credit_s) as deadline:
        initial_when = deadline.when()
        max_when = initial_when + credit_s if initial_when is not None else None
        credit = AttemptCredit(timeout=deadline, left_s=credit_s, max_deadline=max_when)
        token: Token[AttemptCredit | None] = _CREDIT.set(credit)
        try:
            return await attempt
        finally:
            _CREDIT.reset(token)
