# What the provided data and knowledge base contain, and how Vaani handles the gaps

Generated facts come from `data/validation_report.md` (rebuilt by `scripts/load_bank.py`).

## Dummy data (4 sheets: Data Dictionary, Customer_Master, Acct Debit card Mapping, Last_5_Transactions)

| Finding | Handling |
|---|---|
| 100 customers, 177 savings accounts, 1,742 transactions; every transaction account exists in the master | loaded as-is |
| "Last_5_Transactions" holds 2–20 transactions per account, dated up to 31-Dec-2026 | simulated bank date pinned with `AS_OF_DATE` (default 2026-12-31) so "yesterday" and "last 7 days" are meaningful; Vaani says it can see only recent transactions |
| One FD, one loan, one debit card and one credit card per customer; no FD number, loan type, minimum due, lounge counters, international/contactless flags, card block status or birth date | Vaani says plainly when something isn't in its records and offers the right team, never invents it. Card status starts ACTIVE and changes only through actions taken in calls (no data extension) |
| 49 customers have several accounts of different types but one debit card | assumption, stated in the response data: the debit card is linked to savings account 1 |
| Credit-card last-4 "6070" is shared by two customers; 25 cards have no card type | last-4 is only checked within the verified customer's own products |
| 20 FDs had matured and 26 EMI due dates had passed by the simulated date | answers say "matured" / "the due date on record has passed" |
| Loan balance never equals EMI × EMIs left | foreclosure amounts are never calculated; Vaani gives the outstanding on record and offers the loans team |
| Salary account isn't flagged | derived from accounts receiving "Salary Credit" transactions |

## Knowledge base

| Finding | Handling |
|---|---|
| KB is small (about 13k words, 30 product sections after removing a duplicated Royale section) | product-level chunks + BM25; the full section goes into the LLM context |
| The rates sheet (effective 23 Apr 2026) and the KB disagree on FD maxima: KB says up to 7.40% / 7.90% (senior), sheet tops out at 7.25% / 7.75% retail (7.35% for ₹1–3 crore non-callable) | **rates sheet wins**; FD rates are answered by a deterministic tool over a hand-transcribed `rates.json` |
| No credit-card KB. Laksya and Ananta (the customers' card types) appear in neither the KB nor the rates sheet; Zenith+ appears only in the rates sheet | Zenith+ fee answered from the sheet; for Laksya/Ananta Vaani says it doesn't have the fee and offers the cards team. The reference recording's "₹1,000 + GST, waived on ₹2 lakh spend" is not in the material, so Vaani does not say it |
| FD premature-closure penalty and auto-renewal terms aren't specified | answered as "not in my information" + transfer |
| The KB itself flags a Vikaas inconsistency (₹1 lakh vs ₹5 lakh monthly credit) and a debit-card fee mismatch (₹200 in KB vs ₹349 on the sheet for RuPay Classic) | documented in `rates.json`; the agent avoids stating the conflicting figure |
| Personal-loan document list isn't given | Vaani says so and points to the in-app application |

## Reference recordings

The caller in the three recordings (Ayush Tiwari, 7355441186) is not in the dummy data, and the
reference agent verifies with birth year, which isn't in the data either. The recordings are used as
behaviour references (greeting → intent → disclosure → verification, fillers, masked numbers, mid-call
switch to Hindi, warm transfer, end-of-call rating) and as audio for `bench/audio_bench.py`. Verification
here uses fields that exist: registered mobile, name, last 4 digits of a held card/account, and an OTP for
actions.

## Questions worth asking the organisers

1. May teams add clearly labelled synthetic fields (birth year, card status, international flag)?
2. Will a credit-card product KB be shared (Laksya, Ananta, Zenith+ benefits and fees)?
3. Which source wins when the KB and the rates sheet disagree (assumed: the dated rates sheet)?
