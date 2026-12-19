"""Generic product / FAQ / eligibility / charges questions answered from the knowledge base (rules + fallback, no LLM)."""
import asyncio

from tests.helpers import fresh, run


def ask(q):
    fresh()
    conv, out = asyncio.run(run([q], ani=None))
    return conv, out[-1]


def test_product_minimum_balance_needs_no_verification():
    conv, r = ask("What is the minimum balance for AU Royale savings account?")
    assert conv.stage == "normal" or conv.stage == "offer"
    assert "1,00,000" in r.text and "verify" not in r.text.lower()


def test_own_minimum_balance_in_hindi_is_not_a_credit_card_question():
    from app.core.nlu_rules import parse
    assert parse("मेरे अकाउंट में मिनिमम बैलेंस कितना रखना है?").intent == "account_info"


def test_named_product_eligibility_comes_from_that_product():
    _, r = ask("Who is eligible for the AU Kisan savings account?")
    assert "Kisan" in r.text and "farmer" in r.text.lower()
    _, r = ask("Who can open an AU Kids savings account?")
    assert "Kids" in r.text and "18" in r.text


def test_named_product_never_answered_from_a_look_alike():
    # the AU Women account's section has no lockers; another account's locker line must not be used
    _, r = ask("Does the AU Women savings account give any locker discount?")
    assert "Company Secretaries" not in r.text and "Royale" not in r.text


def test_transfer_charges_from_the_rates_sheet():
    _, r = ask("What is the NEFT charge?")
    assert "NEFT" in r.text and "Rs 2" in r.text


def test_what_is_a_product_and_a_named_loan_product():
    _, r = ask("What is the AU 3-in-1 account?")
    assert "3-in-1" in r.text and "Trading" in r.text
    conv, r = ask("Tell me about AU Gold Loan")
    assert "Gold Loan" in r.text and conv.policy.auth.level == 0


def test_documents_without_a_product_does_not_quote_one_product():
    _, r = ask("What documents are needed to open a savings account?")
    assert "Kids" not in r.text


# product recommendations: name the options and say the terms depend on the caller's profile
RECO = [
    ("Which account is best for a salary person?", ["Vikaas", "Value", "profile"]),
    ("Which savings account is best for a salaried person?", ["Vikaas", "Value"]),
    ("Which account should I open?", ["Digital Savings", "Vikaas", "Value", "Royale", "profile"]),
    ("मेरे लिए कौन सा सेविंग अकाउंट बेहतर रहेगा?", ["डिजिटल", "विकास", "वैल्यू", "रॉयल", "प्रोफ़ाइल"]),
    ("Mujhe zero balance account chahiye, kaunsa sahi rahega?", ["डिजिटल", "BSBDA"]),
    ("मुझे ऐसा कार्ड चाहिए जिसमें लाउंज एक्सेस हो", ["रॉयल", "लाउंज"]),
]


def test_recommendations_answer_without_verification_and_name_the_options():
    import asyncio
    from tests.helpers import fresh, run
    for q, must in RECO:
        fresh()
        conv, out = asyncio.run(run([q]))
        assert conv.stage not in ("auth_name", "auth_last4"), q
        for m in must:
            assert m in out[-1].text, (q, m, out[-1].text)
    fresh()
    conv, out = asyncio.run(run(["Which savings account is best for a salaried person?"]))
    assert "term deposit" not in out[-1].text.lower()
