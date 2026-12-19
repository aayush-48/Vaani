"""SIMULATED core-banking interface over the organiser's dummy data.

Every response carries "simulated": True. Every call is scoped to one CIF, and
returns only the fields the journey needs (data minimisation). Full account and
card numbers never leave this module: callers get last-4 values only.

Failure injection (timeouts / errors / delay) lets the demo show graceful
fallback when a backend is unavailable.
"""
from __future__ import annotations

import random
import sqlite3
import threading
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from app.config import settings


class BankUnavailable(Exception):
    """Raised when the simulated backend is down (failure injection) or times out."""


@dataclass
class FailureInjection:
    force_fail: bool = False
    fail_rate: float = 0.0
    delay_ms: int = 0


FAILURES = FailureInjection()
_lock = threading.Lock()


def _conn() -> sqlite3.Connection:
    con = sqlite3.connect(settings.bank_db, check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con


def _maybe_fail(op: str) -> None:
    if FAILURES.delay_ms:
        time.sleep(FAILURES.delay_ms / 1000)
    if FAILURES.force_fail or (FAILURES.fail_rate and random.random() < FAILURES.fail_rate):
        raise BankUnavailable(f"simulated backend failure during {op}")


def last4(num: str | None) -> str | None:
    return None if not num else str(num)[-4:]


def today() -> date:
    return settings.as_of_date


def _d(s: str | None) -> date | None:
    return date.fromisoformat(s) if s else None


# ---------------------------------------------------------------------------
# identity lookups (used only by the control layer during authentication)
# ---------------------------------------------------------------------------

def find_cif_by_mobile(mobile: str) -> str | None:
    digits = "".join(ch for ch in str(mobile) if ch.isdigit())[-10:]
    if len(digits) != 10:
        return None
    with _conn() as con:
        row = con.execute("SELECT cif FROM customers WHERE mobile = ?", (digits,)).fetchone()
    return row["cif"] if row else None


def identity_record(cif: str) -> dict[str, Any]:
    """Internal only: the factors the control layer checks. Never sent to the LLM."""
    with _conn() as con:
        c = con.execute("SELECT name, mobile, debit_last4, cc_last4 FROM customers WHERE cif=?", (cif,)).fetchone()
        accts = [r["acct_no"] for r in con.execute("SELECT acct_no FROM accounts WHERE cif=?", (cif,))]
    if not c:
        return {}
    return {
        "name": c["name"], "mobile": c["mobile"],
        "last4_factors": sorted({x for x in [c["debit_last4"], c["cc_last4"], *[last4(a) for a in accts]] if x}),
        # which product each last-4 belongs to, so the audit can say what was matched without storing the digits
        "last4_kinds": {**{last4(a): "savings account" for a in accts},
                        **({c["cc_last4"]: "credit card"} if c["cc_last4"] else {}),
                        **({c["debit_last4"]: "debit card"} if c["debit_last4"] else {})},
    }


def first_name(cif: str) -> str:
    with _conn() as con:
        row = con.execute("SELECT name FROM customers WHERE cif=?", (cif,)).fetchone()
    return row["name"].split()[0] if row else ""


# ---------------------------------------------------------------------------
# read journeys
# ---------------------------------------------------------------------------

def _salary_accounts(con: sqlite3.Connection, cif: str) -> list[str]:
    rows = con.execute(
        """SELECT t.acct_no, MAX(t.txn_date) AS last_sal FROM transactions t JOIN accounts a ON a.acct_no=t.acct_no
           WHERE a.cif=? AND t.description='Salary Credit' GROUP BY t.acct_no ORDER BY last_sal DESC""",
        (cif,),
    ).fetchall()
    return [r["acct_no"] for r in rows]


def list_accounts(cif: str) -> dict[str, Any]:
    _maybe_fail("list_accounts")
    with _conn() as con:
        rows = con.execute(
            """SELECT a.acct_no, a.slot, a.acct_type, a.balance, m.debit_card
               FROM accounts a LEFT JOIN debit_card_mapping m ON m.acct_type=a.acct_type
               WHERE a.cif=? ORDER BY a.slot""",
            (cif,),
        ).fetchall()
        salary = _salary_accounts(con, cif)
    accounts = [
        {
            "ref": f"A{r['slot']}", "last4": last4(r["acct_no"]), "type": r["acct_type"], "balance": r["balance"],
            "debit_card_variant": r["debit_card"],
            "salary_credits_seen": r["acct_no"] in salary,
            "slot": r["slot"],
        }
        for r in rows
    ]
    return {"simulated": True, "accounts": accounts,
            "salary_account_ref": next((a["ref"] for a in accounts if salary and last4(salary[0]) == a["last4"]), None)}


def _acct_no(con: sqlite3.Connection, cif: str, ref: str) -> str | None:
    slot = int(ref[1:]) if ref and ref.startswith("A") and ref[1:].isdigit() else None
    row = con.execute("SELECT acct_no FROM accounts WHERE cif=? AND slot=?", (cif, slot)).fetchone()
    return row["acct_no"] if row else None


def get_transactions(cif: str, refs: list[str] | None = None, txn_type: str | None = None,
                     min_amount: int | None = None, max_amount: int | None = None,
                     since: date | None = None, until: date | None = None,
                     keyword: str | None = None, limit: int = 5) -> dict[str, Any]:
    _maybe_fail("get_transactions")
    with _conn() as con:
        all_refs = [f"A{r['slot']}" for r in con.execute("SELECT slot FROM accounts WHERE cif=? ORDER BY slot", (cif,))]
        refs = [r for r in (refs or all_refs) if r in all_refs]
        acct_map = {ref: _acct_no(con, cif, ref) for ref in refs}
        sql = "SELECT acct_no, txn_date, description, txn_type, amount FROM transactions WHERE acct_no IN (%s)" % ",".join("?" * len(acct_map))
        args: list[Any] = list(acct_map.values())
        sql += " AND txn_date <= ?"
        args.append(today().isoformat())
        if txn_type:
            sql += " AND txn_type = ?"
            args.append(txn_type.capitalize())
        if min_amount is not None:
            sql += " AND amount >= ?"
            args.append(min_amount)
        if max_amount is not None:
            sql += " AND amount <= ?"
            args.append(max_amount)
        if since:
            sql += " AND txn_date >= ?"
            args.append(since.isoformat())
        if until:
            sql += " AND txn_date <= ?"
            args.append(until.isoformat())
        if keyword:
            sql += " AND LOWER(description) LIKE ?"
            args.append(f"%{keyword.lower()}%")
        sql += " ORDER BY txn_date DESC, id DESC LIMIT ?"
        args.append(max(1, min(limit, 20)))
        rows = con.execute(sql, args).fetchall() if acct_map else []
    inv = {v: k for k, v in acct_map.items()}
    return {
        "simulated": True,
        "transactions": [
            {"account_ref": inv.get(r["acct_no"]), "account_last4": last4(r["acct_no"]), "date": r["txn_date"],
             "description": r["description"], "type": r["txn_type"], "amount": r["amount"]}
            for r in rows
        ],
        "note": "Transaction history in the simulated data is limited to the recent entries provided.",
    }


def get_fd(cif: str) -> dict[str, Any]:
    _maybe_fail("get_fd")
    with _conn() as con:
        c = con.execute("SELECT fd_balance, fd_rate, fd_maturity FROM customers WHERE cif=?", (cif,)).fetchone()
    if not c or c["fd_balance"] is None:
        return {"simulated": True, "fds": []}
    m = _d(c["fd_maturity"])
    status = "matured" if m and m <= today() else "active"
    return {"simulated": True, "fds": [{
        "value": c["fd_balance"], "rate_pa": c["fd_rate"], "maturity_date": c["fd_maturity"], "status": status,
        "days_to_maturity": (m - today()).days if m else None,
    }], "not_in_data": ["FD number", "start date / tenure", "payout type", "auto-renewal instruction", "premature-closure value"]}


def get_loan(cif: str) -> dict[str, Any]:
    _maybe_fail("get_loan")
    with _conn() as con:
        c = con.execute("SELECT loan_balance, emi_amount, emis_paid, emis_left, emi_due FROM customers WHERE cif=?", (cif,)).fetchone()
    if not c or c["loan_balance"] is None:
        return {"simulated": True, "loans": []}
    due = _d(c["emi_due"])
    return {"simulated": True, "loans": [{
        "outstanding": c["loan_balance"], "emi": c["emi_amount"], "emis_paid": c["emis_paid"], "emis_left": c["emis_left"],
        "next_emi_due": c["emi_due"], "due_passed": bool(due and due < today()),
    }], "not_in_data": ["loan type", "EMI payment status", "bounce/late charges", "foreclosure amount", "interest rate"]}


def get_credit_card(cif: str) -> dict[str, Any]:
    _maybe_fail("get_credit_card")
    with _conn() as con:
        c = con.execute("SELECT cc_last4, cc_type, cc_outstanding, cc_limit, cc_due, cc_bill FROM customers WHERE cif=?", (cif,)).fetchone()
        st = con.execute("SELECT status, block_mode FROM card_state WHERE cif=? AND card_kind='credit'", (cif,)).fetchone()
    if not c or not c["cc_last4"]:
        return {"simulated": True, "cards": []}
    return {"simulated": True, "cards": [{
        "kind": "credit", "last4": c["cc_last4"], "variant": c["cc_type"], "outstanding": c["cc_outstanding"],
        "limit": c["cc_limit"], "available": (c["cc_limit"] or 0) - (c["cc_outstanding"] or 0),
        "due_date": c["cc_due"], "bill_date": c["cc_bill"], "status": st["status"] if st else "ACTIVE",
    }], "not_in_data": ["minimum amount due", "previous bill payment status", "lounge visits", "international usage limit", "payment posting status"]}


def get_debit_card(cif: str) -> dict[str, Any]:
    _maybe_fail("get_debit_card")
    with _conn() as con:
        st = con.execute("SELECT last4, status, block_mode, ecom, pos, atm FROM card_state WHERE cif=? AND card_kind='debit'", (cif,)).fetchone()
        a1 = con.execute("""SELECT a.acct_type, m.debit_card FROM accounts a LEFT JOIN debit_card_mapping m ON m.acct_type=a.acct_type
                            WHERE a.cif=? AND a.slot=1""", (cif,)).fetchone()
    if not st:
        return {"simulated": True, "cards": []}
    return {"simulated": True, "cards": [{
        "kind": "debit", "last4": st["last4"], "status": st["status"], "block_mode": st["block_mode"],
        "controls": {"ecom": st["ecom"], "pos": st["pos"], "atm": st["atm"]},
        "variant": a1["debit_card"] if a1 else None, "linked_account_ref": "A1",
        "assumption": "The data gives one debit card per customer; it is treated as linked to savings account 1.",
    }], "not_in_data": ["international usage flag", "contactless flag", "decline history"]}


def relationship_summary(cif: str, upcoming_days: int = 7) -> dict[str, Any]:
    _maybe_fail("relationship_summary")
    accts = list_accounts(cif)["accounts"]
    fd = get_fd(cif)["fds"]
    loan = get_loan(cif)["loans"]
    cc = get_credit_card(cif)["cards"]
    dc = get_debit_card(cif)["cards"]
    upcoming = []
    horizon = today() + timedelta(days=upcoming_days)
    for f in fd:
        m = _d(f["maturity_date"])
        if m and today() <= m <= horizon:
            upcoming.append({"what": "fd_maturity", "date": f["maturity_date"], "amount": f["value"]})
    for l in loan:
        m = _d(l["next_emi_due"])
        if m and today() <= m <= horizon:
            upcoming.append({"what": "emi", "date": l["next_emi_due"], "amount": l["emi"]})
    for c in cc:
        m = _d(c["due_date"])
        if m and today() <= m <= horizon:
            upcoming.append({"what": "card_bill", "date": c["due_date"], "amount": c["outstanding"]})
    savings_total = sum(a["balance"] or 0 for a in accts)
    fd_total = sum(f["value"] or 0 for f in fd)
    return {
        "simulated": True,
        "savings_accounts": len(accts), "savings_total": savings_total,
        "highest_balance_account": max(accts, key=lambda a: a["balance"] or 0)["ref"] if accts else None,
        "fd_count": len(fd), "fd_total": fd_total, "matured_fds": sum(1 for f in fd if f["status"] == "matured"),
        "deposits_total": savings_total + fd_total,
        "loan_count": len(loan), "loan_outstanding_total": sum(l["outstanding"] or 0 for l in loan),
        "credit_cards": len(cc), "cc_outstanding_total": sum(c["outstanding"] or 0 for c in cc),
        "debit_cards": len(dc), "upcoming": sorted(upcoming, key=lambda u: u["date"]),
        "accounts": accts, "fds": fd, "loans": loan, "credit": cc, "debit": dc,
    }


# ---------------------------------------------------------------------------
# permitted actions -- called ONLY by the control layer after auth + confirmation
# ---------------------------------------------------------------------------

def _card_row(con, cif, kind):
    return con.execute("SELECT * FROM card_state WHERE cif=? AND card_kind=?", (cif, kind)).fetchone()


def block_card(cif: str, kind: str, mode: str) -> dict[str, Any]:
    assert mode in ("temporary", "permanent") and kind in ("debit", "credit")
    _maybe_fail("block_card")
    with _lock, _conn() as con:
        row = _card_row(con, cif, kind)
        if not row:
            return {"simulated": True, "ok": False, "reason": "no_such_card"}
        if row["status"] == "PERM_BLOCKED":
            return {"simulated": True, "ok": False, "reason": "already_permanently_blocked", "last4": row["last4"]}
        new = "PERM_BLOCKED" if mode == "permanent" else "TEMP_BLOCKED"
        if row["status"] == new:   # checked under the lock: two calls racing to block the same card change it once
            return {"simulated": True, "ok": False, "reason": "already_temporarily_blocked", "last4": row["last4"]}
        ref = f"SIM-BLK-{datetime.now().strftime('%H%M%S')}{random.randint(100, 999)}"
        con.execute("UPDATE card_state SET status=?, block_mode=?, updated_at=? WHERE cif=? AND card_kind=?",
                    (new, mode, datetime.now().isoformat(timespec="seconds"), cif, kind))
        con.commit()
        check = _card_row(con, cif, kind)
    return {"simulated": True, "ok": check["status"] == new, "status": check["status"], "last4": check["last4"], "reference": ref}


def unblock_card(cif: str, kind: str) -> dict[str, Any]:
    _maybe_fail("unblock_card")
    with _lock, _conn() as con:
        row = _card_row(con, cif, kind)
        if not row:
            return {"simulated": True, "ok": False, "reason": "no_such_card"}
        if row["status"] == "PERM_BLOCKED":
            return {"simulated": True, "ok": False, "reason": "permanent_block_cannot_be_reversed", "last4": row["last4"]}
        if row["status"] == "ACTIVE":
            return {"simulated": True, "ok": False, "reason": "not_blocked", "last4": row["last4"]}
        con.execute("UPDATE card_state SET status='ACTIVE', block_mode=NULL, updated_at=? WHERE cif=? AND card_kind=?",
                    (datetime.now().isoformat(timespec="seconds"), cif, kind))
        con.commit()
        check = _card_row(con, cif, kind)
    return {"simulated": True, "ok": check["status"] == "ACTIVE", "status": check["status"], "last4": check["last4"]}


def set_debit_controls(cif: str, changes: dict[str, bool]) -> dict[str, Any]:
    """changes: {"ecom": True, "pos": False, ...} -- only ecom/pos/atm exist in the data."""
    _maybe_fail("set_debit_controls")
    changes = dict(changes)
    allowed = {"ecom", "pos", "atm"}
    if not changes or not set(changes) <= allowed:
        return {"simulated": True, "ok": False, "reason": "unsupported_channel"}
    with _lock, _conn() as con:
        row = _card_row(con, cif, "debit")
        if not row:
            return {"simulated": True, "ok": False, "reason": "no_such_card"}
        if row["status"] != "ACTIVE":
            return {"simulated": True, "ok": False, "reason": "card_blocked", "last4": row["last4"]}
        for ch, on in changes.items():
            con.execute(f"UPDATE card_state SET {ch}=?, updated_at=? WHERE cif=? AND card_kind='debit'",  # ch is allow-listed
                        ("Enabled" if on else "Disabled", datetime.now().isoformat(timespec="seconds"), cif))
        con.commit()
        check = _card_row(con, cif, "debit")
    ok = all((check[ch] == ("Enabled" if on else "Disabled")) for ch, on in changes.items())
    return {"simulated": True, "ok": ok, "last4": check["last4"],
            "controls": {"ecom": check["ecom"], "pos": check["pos"], "atm": check["atm"]}}


def reset_runtime_state() -> None:
    """Restore card state from the Excel values (demo reset)."""
    with _lock, _conn() as con:
        con.execute("DELETE FROM card_state")
        for c in con.execute("SELECT * FROM customers").fetchall():
            now = datetime.now().isoformat(timespec="seconds")
            if c["debit_last4"]:
                con.execute("INSERT INTO card_state VALUES (?,?,?,?,?,?,?,?,?)",
                            (c["cif"], "debit", c["debit_last4"], "ACTIVE", None, c["ecom"], c["pos"], c["atm"], now))
            if c["cc_last4"]:
                con.execute("INSERT INTO card_state VALUES (?,?,?,?,?,?,?,?,?)",
                            (c["cif"], "credit", c["cc_last4"], "ACTIVE", None, None, None, None, now))
        con.commit()
