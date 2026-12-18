"""Load the organiser's dummy-data Excel (all 4 sheets) into the simulated bank DB.

Usage:  python -m scripts.load_bank            (from the repo root)

Writes data/bank.sqlite and data/validation_report.md. Nothing is invented: only
fields present in the Excel are loaded. Runtime card state (blocks made during
calls) lives in its own table and starts from the Excel ECOM/POS/ATM values.
"""
from __future__ import annotations

import sqlite3
import sys
from collections import Counter
from datetime import date, datetime
from pathlib import Path

import openpyxl

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.config import settings  # noqa: E402

XLSX = ROOT / "data" / "raw" / "Inbound_Voice_Agent_Dummy_Data.xlsx"
EXPECTED_SHEETS = {"Data Dictionary", "Customer_Master", "Acct Debit card Mapping", "Last_5_Transactions"}

SCHEMA = """
DROP TABLE IF EXISTS customers; DROP TABLE IF EXISTS accounts; DROP TABLE IF EXISTS transactions;
DROP TABLE IF EXISTS debit_card_mapping; DROP TABLE IF EXISTS data_dictionary; DROP TABLE IF EXISTS card_state;
CREATE TABLE customers (
  cif TEXT PRIMARY KEY, name TEXT, mobile TEXT,
  fd_balance INTEGER, fd_rate REAL, fd_maturity TEXT,
  loan_balance INTEGER, emi_amount INTEGER, emis_paid INTEGER, emis_left INTEGER, emi_due TEXT,
  debit_last4 TEXT, ecom TEXT, pos TEXT, atm TEXT,
  cc_last4 TEXT, cc_type TEXT, cc_outstanding INTEGER, cc_limit INTEGER, cc_due TEXT, cc_bill TEXT
);
CREATE TABLE accounts (acct_no TEXT PRIMARY KEY, cif TEXT, slot INTEGER, acct_type TEXT, balance INTEGER);
CREATE TABLE transactions (id INTEGER PRIMARY KEY, acct_no TEXT, txn_date TEXT, description TEXT, txn_type TEXT, amount INTEGER);
CREATE TABLE debit_card_mapping (acct_type TEXT PRIMARY KEY, debit_card TEXT);
CREATE TABLE data_dictionary (section TEXT, field TEXT, description TEXT);
-- runtime state created by permitted actions during calls (not part of the organiser data)
CREATE TABLE card_state (
  cif TEXT, card_kind TEXT, last4 TEXT, status TEXT, block_mode TEXT,
  ecom TEXT, pos TEXT, atm TEXT, updated_at TEXT, PRIMARY KEY (cif, card_kind)
);
CREATE INDEX ix_txn_acct ON transactions(acct_no);
CREATE INDEX ix_acct_cif ON accounts(cif);
CREATE INDEX ix_cust_mobile ON customers(mobile);
"""


def to_iso(v) -> str | None:
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    s = str(v).strip()
    for fmt in ("%d-%b-%Y", "%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            pass
    raise ValueError(f"Unparseable date: {v!r}")


def to_rate(v) -> float | None:
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return float(v) * (100 if v < 1 else 1)
    return float(str(v).replace("%", "").strip())


def s(v) -> str | None:
    return None if v is None else str(v).strip()


def i(v) -> int | None:
    return None if v is None or v == "" else int(round(float(v)))


def main() -> None:
    wb = openpyxl.load_workbook(XLSX, data_only=True)
    missing = EXPECTED_SHEETS - set(wb.sheetnames)
    if missing:
        raise SystemExit(f"Missing sheets: {missing}")

    db_path = settings.bank_db
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db_path)
    con.executescript(SCHEMA)

    # --- Data Dictionary ---------------------------------------------------
    section = None
    for row in wb["Data Dictionary"].iter_rows(values_only=True):
        a, b = (row + (None, None))[:2]
        if a and b is None:
            section = a
        elif a and a != "Field":
            con.execute("INSERT INTO data_dictionary VALUES (?,?,?)", (section, a, b))

    # --- Mapping -------------------------------------------------------------
    for row in list(wb["Acct Debit card Mapping"].iter_rows(values_only=True))[1:]:
        if row[0]:
            con.execute("INSERT INTO debit_card_mapping VALUES (?,?)", (s(row[0]), s(row[1])))

    # --- Customer master --------------------------------------------------------
    rows = list(wb["Customer_Master"].iter_rows(values_only=True))
    header = [str(h).strip() for h in rows[0]]
    idx = {h: n for n, h in enumerate(header)}
    customers = []
    for r in rows[1:]:
        if not r[idx["CIF ID"]]:
            continue
        g = lambda k: r[idx[k]]  # noqa: E731
        cif = s(g("CIF ID"))
        customers.append(cif)
        con.execute(
            "INSERT INTO customers VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                cif, s(g("Customer Name")), s(g("Mobile No")),
                i(g("FD Balance")), to_rate(g("FD Interest Rate")), to_iso(g("FD Maturity Date")),
                i(g("Loan Balance")), i(g("EMI Amount")), i(g("EMIs Paid")), i(g("EMIs Left")), to_iso(g("Emi Due Date")),
                s(g("Debit Card Last4")), s(g("ECOM")), s(g("POS")), s(g("ATM")),
                s(g("Credit Card Last4")), s(g("Credit Card Type")), i(g("CC Outstanding")), i(g("CC Limit")),
                to_iso(g("CC Due Date")), to_iso(g("CC Bill Date")),
            ),
        )
        for slot in (1, 2, 3):
            acct = s(g(f"Savings Acct {slot}"))
            if acct:
                con.execute("INSERT INTO accounts VALUES (?,?,?,?,?)",
                            (acct, cif, slot, s(g(f"Savings Acct {slot} Type")), i(g(f"Balance {slot}"))))
        now = datetime.now().isoformat(timespec="seconds")
        if s(g("Debit Card Last4")):
            con.execute("INSERT INTO card_state VALUES (?,?,?,?,?,?,?,?,?)",
                        (cif, "debit", s(g("Debit Card Last4")), "ACTIVE", None, s(g("ECOM")), s(g("POS")), s(g("ATM")), now))
        if s(g("Credit Card Last4")):
            con.execute("INSERT INTO card_state VALUES (?,?,?,?,?,?,?,?,?)",
                        (cif, "credit", s(g("Credit Card Last4")), "ACTIVE", None, None, None, None, now))

    # --- Transactions -------------------------------------------------------------
    for r in list(wb["Last_5_Transactions"].iter_rows(values_only=True))[1:]:
        if r[0]:
            con.execute("INSERT INTO transactions (acct_no, txn_date, description, txn_type, amount) VALUES (?,?,?,?,?)",
                        (s(r[0]), to_iso(r[1]), s(r[2]), s(r[3]), i(r[4])))
    con.commit()
    report = validation_report(con)
    (ROOT / "data" / "validation_report.md").write_text(report, encoding="utf-8")
    print(report)
    con.close()


def validation_report(con: sqlite3.Connection) -> str:
    q = lambda sql, *a: con.execute(sql, a).fetchall()  # noqa: E731
    asof = settings.as_of_date.isoformat()
    n_cust = q("SELECT COUNT(*) FROM customers")[0][0]
    n_acct = q("SELECT COUNT(*) FROM accounts")[0][0]
    n_txn = q("SELECT COUNT(*) FROM transactions")[0][0]
    per_acct = [c for (c,) in q("SELECT COUNT(*) FROM transactions GROUP BY acct_no")]
    orphan = q("SELECT COUNT(DISTINCT acct_no) FROM transactions WHERE acct_no NOT IN (SELECT acct_no FROM accounts)")[0][0]
    dup_cc = q("SELECT cc_last4, COUNT(*) FROM customers WHERE cc_last4 IS NOT NULL GROUP BY cc_last4 HAVING COUNT(*)>1")
    lines = [
        "# Data validation report (generated by scripts/load_bank.py)", "",
        f"Simulated bank 'today' (AS_OF_DATE): **{asof}**", "",
        f"- Customers: {n_cust}; savings accounts: {n_acct}; transactions: {n_txn}",
        f"- Transactions per account: min {min(per_acct)}, max {max(per_acct)} "
        "(the sheet is named Last_5_Transactions but holds more than 5 for many accounts)",
        f"- Transaction accounts missing from Customer_Master: {orphan}",
        f"- Transaction date range: {q('SELECT MIN(txn_date), MAX(txn_date) FROM transactions')[0]}",
        f"- Customers with 2+ savings accounts: {q('SELECT COUNT(*) FROM (SELECT cif FROM accounts GROUP BY cif HAVING COUNT(*)>1)')[0][0]}",
        f"- Customers without a debit card: {q('SELECT COUNT(*) FROM customers WHERE debit_last4 IS NULL')[0][0]}",
        f"- Credit cards without a card type: {q('SELECT COUNT(*) FROM customers WHERE cc_last4 IS NOT NULL AND cc_type IS NULL')[0][0]}",
        f"- Credit-card last-4 values shared by more than one customer: {dup_cc} -> last-4 is never used as a key on its own",
        f"- FDs already matured on or before {asof}: {q('SELECT COUNT(*) FROM customers WHERE fd_maturity <= ?', asof)[0][0]}",
        f"- EMI due dates on or before {asof}: {q('SELECT COUNT(*) FROM customers WHERE emi_due <= ?', asof)[0][0]}",
        f"- Loans where balance != EMI x EMIs left: {q('SELECT COUNT(*) FROM customers WHERE loan_balance IS NOT NULL AND loan_balance != emi_amount*emis_left')[0][0]} "
        "-> foreclosure amounts are never calculated by the agent",
        "- The data has one FD, one loan, one debit card and one credit card per customer, with no FD number, loan type, "
        "card block status, international/contactless flags, minimum amount due or birth date.",
        "- Card status is not in the data: every card starts ACTIVE in the simulation; blocks made during calls are stored as runtime state.",
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
