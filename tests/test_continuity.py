"""Repeat callers: "I can see you called on <date> about <issue>. Are you calling about that?"

Rules: only issues from the last CONTINUITY_DAYS days; "no" (or moving straight on to something new)
closes the issue for good; "yes" keeps it open for the next call unless it gets settled in this call.
"""
import asyncio
import sqlite3
from datetime import datetime, timedelta

import pytest

from tests.helpers import DEMO_NAME, fresh, run
from app.config import settings
from app.core import audit
from app.mockbank import bank

OPENER = "unblock my debit card"     # a card request: Vaani verifies, then follows up the earlier block
TOPIC = "temporarily blocking your debit card ending 3257"


@pytest.fixture(autouse=True)
def _fresh():
    fresh()
    yield
    bank.reset_runtime_state()


def call(lines, end=True):
    conv, out = asyncio.run(run(lines))
    if end and not conv.ended:
        conv.finalize()
    return conv, out


def block_card_temporarily():
    """Call 1: the caller temporarily blocks their debit card, leaving an open issue."""
    conv, _ = call(["block my debit card temporarily", DEMO_NAME, "#3257", "#OTP", "yes", "no", "5"])
    assert conv.ended
    return conv


def asked(out):
    return any(TOPIC in r.text for r in out)


def backdate(call_id, days):
    con = sqlite3.connect(settings.ops_db)
    when = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
    con.execute("UPDATE caller_memory SET created_at=? WHERE call_id=?", (when, call_id))
    con.commit()
    con.close()
    return when[:10]


def test_vaani_asks_about_the_open_issue_on_the_next_call():
    block_card_temporarily()
    conv, out = call([OPENER, DEMO_NAME, "#3257"], end=False)
    assert TOPIC in out[-1].text and "Are you calling about that?" in out[-1].text
    assert conv.stage == "continuity_q"


def test_no_closes_the_issue_for_good():
    block_card_temporarily()
    call([OPENER, DEMO_NAME, "#3257", "no"])
    _, out = call([OPENER, DEMO_NAME, "#3257"])
    assert not asked(out)


def test_moving_on_to_a_new_request_also_closes_it():
    block_card_temporarily()
    call([OPENER, DEMO_NAME, "#3257", "What is the FD rate for senior citizens for 3 years?"])
    _, out = call([OPENER, DEMO_NAME, "#3257"])
    assert not asked(out)


def test_yes_keeps_it_open_so_the_next_call_asks_again():
    block_card_temporarily()
    # caller says it's the same issue but hangs up before anything is settled
    call([OPENER, DEMO_NAME, "#3257", "yes"])
    _, out = call([OPENER, DEMO_NAME, "#3257"])
    assert asked(out)


def test_settling_it_in_the_call_closes_it():
    block_card_temporarily()
    conv, out = call([OPENER, DEMO_NAME, "#3257", "yes", "#OTP", "yes"], end=False)
    assert any("active again" in r.text for r in out), [r.text for r in out]
    conv.finalize()
    _, out = call([OPENER, DEMO_NAME, "#3257"])
    assert not asked(out)


def test_issues_older_than_the_window_are_not_raised():
    first = block_card_temporarily()
    backdate(first.call_id, settings.continuity_days + 1)
    _, out = call([OPENER, DEMO_NAME, "#3257"])
    assert not asked(out)


def test_date_is_from_the_call_where_the_issue_was_raised():
    first = block_card_temporarily()
    raised_on = backdate(first.call_id, 3)
    # a later call that only mentions the issue in passing (unrelated request) leaves it open
    middle, out = call(["what is my balance", DEMO_NAME, "#3257", "both"])
    assert asked(out)
    mem = audit.recent_memory(first.policy.auth.cif, 3, settings.continuity_days)
    assert mem[0]["call_id"] == middle.call_id          # the newest call is not where the issue came from
    conv, out = call([OPENER, DEMO_NAME, "#3257"], end=False)
    assert conv.continuity_item["from_call"] == first.call_id
    assert conv.continuity_item["date"] == raised_on
