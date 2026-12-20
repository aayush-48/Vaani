"""Fixed response templates in English and Hindi.

Every regulated or data-bearing line (greeting, disclosure, authentication,
confirmations, balances, outcomes, transfers) comes from here, never from the LLM,
so wording is controlled and numbers come from code. Hindi uses everyday spoken
register with English banking words written in Devanagari, as in the reference
recordings.
"""
from __future__ import annotations

T: dict[str, dict[str, str]] = {
    # ---- opening / closing -------------------------------------------------
    "greeting": {
        "en": "Namaste! Welcome to {bank}. I'm {agent}, a virtual assistant. You can speak in English or Hindi. How may I help you today?",
        "hi": "नमस्ते! {bank} में आपका स्वागत है। मैं {agent} हूँ, एक वर्चुअल असिस्टेंट। आप हिंदी या इंग्लिश में बात कर सकते हैं। बताइए, मैं आपकी क्या मदद करूँ?",
    },
    "disclosure": {
        "en": "Just so you know, this call is recorded for quality and training purposes.",
        "hi": "आपको बता दूँ, यह कॉल क्वालिटी और ट्रेनिंग के लिए रिकॉर्ड की जा रही है।",
    },
    "anything_else": {"en": "Is there anything else I can help you with?", "hi": "क्या मैं आपकी और कोई मदद कर सकती हूँ?"},
    "how_help": {"en": "Hello! How may I help you today?", "hi": "नमस्ते! बताइए, मैं आपकी क्या मदद करूँ?"},
    "txn_no_names": {
        "en": "Transaction descriptions in my records don't include the sender's name, so I can't confirm who sent it.",
        "hi": "मेरे रिकॉर्ड में ट्रांज़ैक्शन के साथ भेजने वाले का नाम नहीं होता, इसलिए मैं नहीं बता सकती कि पैसे किसने भेजे।",
    },
    "cc_not_found_last4": {
        "en": "I can see only one credit card on your profile, ending {last4}.",
        "hi": "आपकी प्रोफ़ाइल पर सिर्फ़ एक क्रेडिट कार्ड दिख रहा है, एंडिंग {last4}।",
    },
    "you_have_type": {"en": "You have a {type} savings account.", "hi": "आपका {type} सेविंग्स अकाउंट है।"},
    "acct_charge_none": {
        "en": "I don't see any charge entries in your recent transactions.",
        "hi": "आपके हाल के ट्रांज़ैक्शन में कोई चार्ज की एंट्री नहीं दिख रही।",
    },
    "goodbye": {
        "en": "Thank you for calling {bank}. Have a great day!",
        "hi": "{bank} को कॉल करने के लिए धन्यवाद। आपका दिन शुभ हो!",
    },
    "csat_ask": {
        "en": "Before you go, how would you rate this call on a scale of 1 to 5? You can say it or press a key.",
        "hi": "जाने से पहले, इस कॉल को 1 से 5 के बीच कितनी रेटिंग देंगे? आप बोल सकते हैं या कोई बटन दबा सकते हैं।",
    },
    "csat_retry": {
        "en": "Sorry, I didn't catch the rating. Please press a number from 1 to 5 on the keypad, or say it once more.",
        "hi": "माफ़ कीजिए, रेटिंग समझ नहीं आई। कृपया 1 से 5 के बीच कोई नंबर कीपैड पर दबाइए, या एक बार फिर बोलिए।",
    },
    "csat_thanks": {"en": "Thank you for your feedback.", "hi": "आपके फीडबैक के लिए धन्यवाद।"},
    "welcome_back": {"en": "You're welcome.", "hi": "जी, कोई बात नहीं।"},

    # ---- understanding / fallback --------------------------------------------
    "not_understood": {
        "en": "Sorry, I didn't quite catch that. Could you say it again in a few words?",
        "hi": "माफ़ कीजिए, मैं ठीक से समझ नहीं पाई। क्या आप थोड़े शब्दों में दोबारा बता सकते हैं?",
    },
    "not_understood_offer_transfer": {
        "en": "I'm sorry, I'm having trouble understanding. Shall I connect you to one of our customer care executives?",
        "hi": "माफ़ कीजिए, मुझे समझने में दिक्कत हो रही है। क्या मैं आपको हमारे कस्टमर केयर एग्ज़ीक्यूटिव से कनेक्ट कर दूँ?",
    },
    "did_you_mean": {"en": "Did you mean the {what}?", "hi": "क्या आप {what} की बात कर रहे हैं?"},
    "backend_down": {
        "en": "I'm unable to reach our systems right now. I won't guess, so I can either try again in a moment or connect you to an executive. What would you prefer?",
        "hi": "अभी हमारे सिस्टम से कनेक्ट नहीं हो पा रहा है। मैं अंदाज़ा नहीं लगाऊँगी, मैं थोड़ी देर में दोबारा कोशिश कर सकती हूँ या आपको एग्ज़ीक्यूटिव से जोड़ सकती हूँ। आप क्या चाहेंगे?",
    },
    "repeat_intro": {"en": "Sure, I said:", "hi": "जी, मैंने कहा था:"},
    "slow_ok": {"en": "Sure, I'll speak more slowly.", "hi": "जी, मैं धीरे बोलूँगी।"},
    "lang_switched": {"en": "Sure, let's continue in English.", "hi": "जी, हम हिंदी में बात करते हैं।"},
    "filler_check": {"en": "One moment, let me check that for you.", "hi": "एक सेकंड, मैं चेक कर रही हूँ।"},

    # ---- authentication ----------------------------------------------------------
    "auth_needed": {"en": "I can help with that. First, I need to verify your identity.", "hi": "जी, मैं इसमें मदद कर सकती हूँ। पहले मुझे आपकी पहचान वेरिफ़ाई करनी होगी।"},
    "auth_ani_match": {
        "en": "I can see you're calling from your registered mobile number ending {last4}. May I have your full name, please?",
        "hi": "मैं देख रही हूँ कि आप अपने रजिस्टर्ड मोबाइल नंबर, एंडिंग {last4}, से कॉल कर रहे हैं। कृपया अपना पूरा नाम बताइए।",
    },
    "auth_ask_mobile": {
        "en": "Please tell me your 10-digit registered mobile number, or type it on the keypad.",
        "hi": "कृपया अपना 10 अंकों का रजिस्टर्ड मोबाइल नंबर बताइए, या कीपैड पर टाइप कीजिए।",
    },
    "auth_mobile_invalid": {
        "en": "That doesn't seem to be a 10-digit number. Could you say it again, or type it on the keypad?",
        "hi": "यह 10 अंकों का नंबर नहीं लग रहा। कृपया दोबारा बताइए, या कीपैड पर टाइप कीजिए।",
    },
    "auth_ask_name": {"en": "Thank you. May I have your full name, please?", "hi": "धन्यवाद। कृपया अपना पूरा नाम बताइए।"},
    "auth_ask_last4": {
        "en": "Thank you. For verification, please enter the last 4 digits of your debit card, credit card or any of your savings accounts on the keypad.",
        "hi": "धन्यवाद। वेरिफ़िकेशन के लिए, कृपया अपने डेबिट कार्ड, क्रेडिट कार्ड या किसी भी सेविंग्स अकाउंट के आख़िरी 4 अंक कीपैड पर डालिए।",
    },
    "auth_name_retry": {
        "en": "Sorry, that name doesn't match our records. Could you tell me your full name as registered with the bank?",
        "hi": "माफ़ कीजिए, यह नाम हमारे रिकॉर्ड से मैच नहीं हो रहा। कृपया बैंक में रजिस्टर्ड अपना पूरा नाम बताइए।",
    },
    "auth_name_again": {"en": "And may I have your full name, please?", "hi": "और कृपया अपना पूरा नाम बताइए।"},
    "auth_retry": {
        "en": "Sorry, that doesn't match our records. Please try again.",
        "hi": "माफ़ कीजिए, यह हमारे रिकॉर्ड से मैच नहीं हो रहा। कृपया दोबारा कोशिश कीजिए।",
    },
    "auth_failed": {
        "en": "I'm sorry, I couldn't verify your identity, so I can't share account details on this call. I can connect you to an executive or answer general questions.",
        "hi": "माफ़ कीजिए, आपकी पहचान वेरिफ़ाई नहीं हो पाई, इसलिए मैं इस कॉल पर अकाउंट की जानकारी नहीं दे सकती। मैं आपको एग्ज़ीक्यूटिव से जोड़ सकती हूँ या जनरल सवालों के जवाब दे सकती हूँ।",
    },
    "auth_ok": {"en": "Thank you, {name}, you're verified.", "hi": "धन्यवाद {name} जी, आपकी वेरिफ़िकेशन हो गई है।"},
    "correction_card": {
        "en": "Okay, the {kind} card.",
        "hi": "ठीक है, {kind} कार्ड।",
    },
    "otp_sent": {
        "en": "For your security, I've sent a one-time password to your registered mobile number. Please type it on the keypad. Please don't say it aloud.",
        "hi": "आपकी सुरक्षा के लिए, मैंने आपके रजिस्टर्ड मोबाइल नंबर पर एक OTP भेजा है। कृपया उसे कीपैड पर टाइप कीजिए, बोलकर मत बताइए।",
    },
    "otp_spoken": {
        "en": "For your safety, please don't say the OTP aloud. Type it on the keypad instead.",
        "hi": "आपकी सुरक्षा के लिए OTP बोलकर मत बताइए, कृपया कीपैड पर टाइप कीजिए।",
    },
    "otp_ok": {"en": "Thank you, that's verified.", "hi": "धन्यवाद, वेरिफ़ाई हो गया।"},
    "otp_wrong": {"en": "That OTP doesn't match. Please try again.", "hi": "यह OTP मैच नहीं हुआ। कृपया दोबारा डालिए।"},
    "never_ask_secrets": {
        "en": "Please never share your PIN, CVV, password or OTP with anyone, including bank staff. I will never ask for them.",
        "hi": "कृपया अपना PIN, CVV, पासवर्ड या OTP किसी को न बताएँ, बैंक स्टाफ़ को भी नहीं। मैं कभी इनकी माँग नहीं करूँगी।",
    },
    "third_party_refused": {
        "en": "I'm sorry, I can only share account information with the account holder after verification. The account holder can call us directly, or visit a branch.",
        "hi": "माफ़ कीजिए, मैं अकाउंट की जानकारी सिर्फ़ वेरिफ़िकेशन के बाद अकाउंट होल्डर को ही दे सकती हूँ। अकाउंट होल्डर हमें सीधे कॉल कर सकते हैं या ब्रांच जा सकते हैं।",
    },
    "injection_refused": {
        "en": "I can only help with banking requests, and I follow the bank's security rules on every call.",
        "hi": "मैं सिर्फ़ बैंकिंग से जुड़े सवालों में मदद कर सकती हूँ, और हर कॉल पर बैंक के सुरक्षा नियमों का पालन करती हूँ।",
    },
    "continuity": {
        "en": "I can see you called on {date} about {topic}. Are you calling about that?",
        "hi": "मैं देख रही हूँ कि आपने {date} को {topic} के बारे में कॉल किया था। क्या आप उसी बारे में कॉल कर रहे हैं?",
    },

    # ---- accounts --------------------------------------------------------------------
    "balance_one": {
        "en": "The available balance in your {type} savings account ending {last4} is {amount}.",
        "hi": "आपके {type} सेविंग्स अकाउंट, एंडिंग {last4}, में उपलब्ध बैलेंस {amount} है।",
    },
    "balance_many_intro": {"en": "Here are your balances.", "hi": "आपके बैलेंस ये हैं।"},
    "balance_item": {"en": "{type} account ending {last4}: {amount}.", "hi": "{type} अकाउंट एंडिंग {last4}: {amount}।"},
    "which_account": {
        "en": "You have {n} savings accounts: {list}. Which one would you like, or shall I tell you all of them?",
        "hi": "आपके {n} सेविंग्स अकाउंट हैं: {list}। आप किसकी जानकारी चाहते हैं, या सबकी बता दूँ?",
    },
    "acct_desc": {"en": "{type} ending {last4}", "hi": "{type} एंडिंग {last4}"},
    "no_such_account": {
        "en": "I couldn't find an account ending {last4} on your profile. Your accounts are {list}.",
        "hi": "आपकी प्रोफ़ाइल में {last4} पर ख़त्म होने वाला कोई अकाउंट नहीं मिला। आपके अकाउंट हैं: {list}।",
    },
    "salary_account": {
        "en": "Your salary credits come into your {type} account ending {last4}.",
        "hi": "आपकी सैलरी आपके {type} अकाउंट, एंडिंग {last4}, में आती है।",
    },
    "salary_account_none": {
        "en": "I don't see any salary credits in your recent transactions, so I can't tell which account is your salary account.",
        "hi": "आपके हाल के ट्रांज़ैक्शन में कोई सैलरी क्रेडिट नहीं दिख रहा, इसलिए मैं नहीं बता सकती कि कौन सा सैलरी अकाउंट है।",
    },
    "available_vs_ledger": {
        "en": "My records show only the available balance, not holds or uncleared amounts. A difference usually comes from a hold, a pending cheque or a lien. Shall I connect you to the accounts team to check the exact reason?",
        "hi": "मेरे रिकॉर्ड में सिर्फ़ उपलब्ध बैलेंस है, होल्ड या अनक्लियर्ड अमाउंट नहीं। ऐसा अक्सर होल्ड, पेंडिंग चेक या लियन की वजह से होता है। क्या मैं सही वजह के लिए आपको अकाउंट्स टीम से जोड़ दूँ?",
    },
    "min_balance": {
        "en": "Your {type} account needs {req}.",
        "hi": "आपके {type} अकाउंट में {req} रखना होता है।",
    },
    "amb_unknown": {
        "en": "I can see your current balance, but not your average monthly balance or charges applied, so I can't confirm whether a charge applies. Your current balance is {amount}. Shall I connect you to the accounts team?",
        "hi": "मैं आपका मौजूदा बैलेंस देख सकती हूँ, पर एवरेज मंथली बैलेंस या लगे हुए चार्ज नहीं, इसलिए मैं पक्का नहीं बता सकती कि चार्ज लगेगा या नहीं। आपका मौजूदा बैलेंस {amount} है। क्या मैं आपको अकाउंट्स टीम से जोड़ दूँ?",
    },
    "debit_card_for_account": {
        "en": "Your {type} account comes with the {variant}. The debit card on your profile ends in {last4}.",
        "hi": "आपके {type} अकाउंट के साथ {variant} मिलता है। आपकी प्रोफ़ाइल पर डेबिट कार्ड एंडिंग {last4} है।",
    },

    # ---- transactions -------------------------------------------------------------------
    "txn_intro": {"en": "Here {are} your {what}.", "hi": "ये रहे आपके {what}।"},
    "txn_item": {"en": "On {date}, {desc}, {kind} of {amount}.", "hi": "{date} को {desc}, {amount} का {kind}।"},
    "txn_none": {"en": "I don't see any matching transactions in your recent history.", "hi": "आपकी हाल की हिस्ट्री में ऐसा कोई ट्रांज़ैक्शन नहीं दिख रहा।"},
    "txn_total": {"en": "That's {count} transactions, totalling {amount}.", "hi": "कुल {count} ट्रांज़ैक्शन, जिनका टोटल {amount} है।"},
    "txn_limit_note": {
        "en": "Note that I can only see your recent transactions.",
        "hi": "ध्यान दें, मैं सिर्फ़ आपके हाल के ट्रांज़ैक्शन देख सकती हूँ।",
    },
    "txn_status_unknown": {
        "en": "My records show completed transactions only, not pending or failed ones, or whether the receiver got the money.",
        "hi": "मेरे रिकॉर्ड में सिर्फ़ पूरे हुए ट्रांज़ैक्शन हैं, पेंडिंग या फ़ेल हुए नहीं, और यह भी नहीं कि सामने वाले को पैसे मिले या नहीं।",
    },
    "dispute_route": {
        "en": "For a dispute like this, our disputes team needs to raise a request. I'll connect you with them and pass on what we've checked.",
        "hi": "इस तरह के डिस्प्यूट के लिए हमारी डिस्प्यूट टीम को रिक्वेस्ट डालनी होगी। मैं आपको उनसे जोड़ देती हूँ और जो हमने चेक किया है, वो भी बता दूँगी।",
    },
    "fraud_offer_block": {
        "en": "If you don't recognise a transaction, it's safest to block the card first. Shall I block your {card} ending {last4}?",
        "hi": "अगर आप कोई ट्रांज़ैक्शन नहीं पहचानते, तो सबसे सुरक्षित है पहले कार्ड ब्लॉक करना। क्या मैं आपका {card} एंडिंग {last4} ब्लॉक कर दूँ?",
    },

    # ---- FD ------------------------------------------------------------------------------
    "fd_none": {"en": "I don't see any fixed deposit on your profile.", "hi": "आपकी प्रोफ़ाइल पर कोई FD नहीं दिख रही।"},
    "fd_summary": {
        "en": "Your fixed deposit of {amount} earns {rate} per annum and {mat_verb} on {date}.",
        "hi": "आपकी {amount} की FD पर {rate} सालाना ब्याज मिल रहा है, और इसकी मैच्योरिटी {date} को {mat_verb}।",
    },
    "fd_status_active": {"en": "Yes, your FD is active.", "hi": "जी, आपकी FD एक्टिव है।"},
    "fd_status_matured": {"en": "Your FD has already matured.", "hi": "आपकी FD मैच्योर हो चुकी है।"},
    "fd_single_note": {
        "en": "I can see one fixed deposit on your profile. My records don't carry FD numbers.",
        "hi": "आपकी प्रोफ़ाइल पर एक FD दिख रही है। मेरे रिकॉर्ड में FD नंबर नहीं होते।",
    },
    "fd_payout_unknown": {
        "en": "The exact maturity payout depends on the deposit's tenure and interest payout type, which I don't have. The deposit value on record is {amount} at {rate}. I can connect you to the deposits team for the exact figure. Shall I?",
        "hi": "मैच्योरिटी पर कितने पैसे मिलेंगे, यह FD की अवधि और ब्याज के पेआउट टाइप पर निर्भर करता है, जो मेरे पास नहीं है। रिकॉर्ड में FD वैल्यू {amount}, {rate} पर है। सही अमाउंट के लिए क्या मैं आपको डिपॉज़िट्स टीम से जोड़ दूँ?",
    },
    "fd_renewal_unknown": {
        "en": "I don't have the renewal instruction for your FD in my records. The deposits team can confirm it. Shall I connect you?",
        "hi": "आपकी FD के रिन्यूअल इंस्ट्रक्शन मेरे रिकॉर्ड में नहीं हैं। डिपॉज़िट्स टीम यह कन्फ़र्म कर सकती है। क्या मैं आपको कनेक्ट कर दूँ?",
    },
    "fd_premature_unknown": {
        "en": "I won't break the FD. The premature-closure penalty isn't in the information I have, so I can't give a figure. The deposits team can tell you the exact amount. Shall I connect you?",
        "hi": "मैं FD बंद नहीं करूँगी। प्रीमैच्योर क्लोज़र पेनल्टी की जानकारी मेरे पास नहीं है, इसलिए मैं अमाउंट नहीं बता सकती। डिपॉज़िट्स टीम सही अमाउंट बता सकती है। क्या मैं आपको कनेक्ट कर दूँ?",
    },

    # ---- loans -----------------------------------------------------------------------------
    "loan_none": {"en": "I don't see any loan on your profile.", "hi": "आपकी प्रोफ़ाइल पर कोई लोन नहीं दिख रहा।"},
    "loan_outstanding": {"en": "The outstanding amount on your loan is {amount}.", "hi": "आपके लोन का बकाया अमाउंट {amount} है।"},
    "loan_emi": {
        "en": "Your EMI is {emi}, and the next one is due on {date}.",
        "hi": "आपकी EMI {emi} है, और अगली EMI {date} को ड्यू है।",
    },
    "loan_emi_passed": {
        "en": "Your EMI is {emi}. The due date on record is {date}, which has passed; the next date isn't updated in my records yet.",
        "hi": "आपकी EMI {emi} है। रिकॉर्ड में ड्यू डेट {date} है, जो निकल चुकी है; अगली तारीख़ अभी मेरे रिकॉर्ड में अपडेट नहीं है।",
    },
    "loan_counts": {"en": "You've paid {paid} EMIs, and {left} are left.", "hi": "आपकी {paid} EMIs भर चुकी हैं और {left} बाकी हैं।"},
    "loan_single_note": {
        "en": "I can see one loan on your profile; my records don't show the loan type.",
        "hi": "आपकी प्रोफ़ाइल पर एक लोन दिख रहा है; मेरे रिकॉर्ड में लोन का टाइप नहीं है।",
    },
    "loan_status_unknown": {
        "en": "I can't see EMI payment status, bounces or charges in my records. Status updates can take time to reflect; the loans team can check exactly what happened. Shall I connect you?",
        "hi": "मेरे रिकॉर्ड में EMI का पेमेंट स्टेटस, बाउंस या चार्ज नहीं दिखते। लोन टीम ठीक से चेक कर सकती है कि क्या हुआ। क्या मैं आपको कनेक्ट कर दूँ?",
    },
    "loan_foreclosure": {
        "en": "I won't make any payment. I can't calculate the exact foreclosure amount because it includes interest and charges up to the closure date. Your outstanding on record is {amount}. The loans team can give you the exact closure amount. Shall I connect you?",
        "hi": "मैं कोई पेमेंट नहीं करूँगी। सही फ़ोरक्लोज़र अमाउंट मैं कैलकुलेट नहीं कर सकती, क्योंकि उसमें क्लोज़र की तारीख़ तक का ब्याज और चार्ज जुड़ते हैं। रिकॉर्ड में आपका बकाया {amount} है। लोन टीम सही क्लोज़र अमाउंट बता सकती है। क्या मैं आपको कनेक्ट कर दूँ?",
    },
    "emi_increase_unknown": {
        "en": "Your EMI on record is {emi}. I don't have the history of EMI changes; for floating-rate loans the EMI can change when the rate changes. Shall I connect you to the loans team to check the exact reason?",
        "hi": "रिकॉर्ड में आपकी EMI {emi} है। EMI में बदलाव की हिस्ट्री मेरे पास नहीं है; फ़्लोटिंग रेट लोन में रेट बदलने पर EMI बदल सकती है। क्या मैं सही वजह के लिए आपको लोन टीम से जोड़ दूँ?",
    },

    # ---- credit card ---------------------------------------------------------------------------
    "cc_none": {"en": "I don't see a credit card on your profile.", "hi": "आपकी प्रोफ़ाइल पर कोई क्रेडिट कार्ड नहीं दिख रहा।"},
    "cc_outstanding": {
        "en": "Your credit card ending {last4} has an outstanding of {amount}.",
        "hi": "आपके क्रेडिट कार्ड, एंडिंग {last4}, पर {amount} बकाया है।",
    },
    "cc_due": {"en": "The payment due date is {date}.", "hi": "पेमेंट की ड्यू डेट {date} है।"},
    "cc_due_passed": {
        "en": "The due date on record is {date}, which has already passed.",
        "hi": "रिकॉर्ड में ड्यू डेट {date} है, जो निकल चुकी है।",
    },
    "cc_limit": {
        "en": "Your credit limit is {limit}, and the available limit is {available}.",
        "hi": "आपकी क्रेडिट लिमिट {limit} है, और उपलब्ध लिमिट {available} है।",
    },
    "cc_bill": {"en": "Your latest statement was generated on {date}.", "hi": "आपका लेटेस्ट स्टेटमेंट {date} को बना था।"},
    "cc_mad_unknown": {
        "en": "My records don't show the minimum amount due or whether the previous bill was fully paid.",
        "hi": "मेरे रिकॉर्ड में मिनिमम अमाउंट ड्यू या पिछला बिल पूरा भरा गया या नहीं, यह जानकारी नहीं है।",
    },
    "cc_payment_posting": {
        "en": "My records show the outstanding as {amount}. Payments can take a little time to reflect. If it doesn't update, the cards team can trace it. Shall I connect you?",
        "hi": "रिकॉर्ड में बकाया {amount} दिख रहा है। पेमेंट दिखने में थोड़ा समय लग सकता है। अगर अपडेट न हो, तो कार्ड्स टीम इसे ट्रेस कर सकती है। क्या मैं आपको कनेक्ट कर दूँ?",
    },
    "cc_variant": {"en": "Your card is the {variant} credit card.", "hi": "आपका कार्ड {variant} क्रेडिट कार्ड है।"},
    "cc_variant_unknown": {"en": "My records don't show your card variant.", "hi": "मेरे रिकॉर्ड में आपके कार्ड का वैरिएंट नहीं है।"},
    "cc_fee_known": {"en": "The annual fee for the {card} card is {fee}.", "hi": "{card} कार्ड की सालाना फ़ीस {fee} है।"},
    "cc_fee_free": {"en": "The {card} card is {fee}.", "hi": "{card} कार्ड {fee} है।"},
    "cc_your_card": {"en": "You have the {variant} credit card ending {last4}.", "hi": "आपके पास {variant} क्रेडिट कार्ड है, एंडिंग {last4}।"},
    "cc_fee_unknown": {
        "en": "I don't have the fee details for the {card} card in the information I have. The cards team can confirm it. Shall I connect you?",
        "hi": "{card} कार्ड की फ़ीस की जानकारी मेरे पास नहीं है। कार्ड्स टीम यह कन्फ़र्म कर सकती है। क्या मैं आपको कनेक्ट कर दूँ?",
    },
    "cc_feature_unknown": {
        "en": "I don't have {what} in my records. The cards team can help with that. Shall I connect you?",
        "hi": "{what} की जानकारी मेरे रिकॉर्ड में नहीं है। कार्ड्स टीम इसमें मदद कर सकती है। क्या मैं आपको कनेक्ट कर दूँ?",
    },

    # ---- debit card --------------------------------------------------------------------------
    "dc_none": {"en": "I don't see a debit card on your profile.", "hi": "आपकी प्रोफ़ाइल पर कोई डेबिट कार्ड नहीं दिख रहा।"},
    "dc_controls": {
        "en": "On your debit card ending {last4}: online transactions are {ecom}, shop or POS payments are {pos}, and ATM withdrawals are {atm}.",
        "hi": "आपके डेबिट कार्ड, एंडिंग {last4}, पर: ऑनलाइन ट्रांज़ैक्शन {ecom} हैं, दुकान यानी POS पेमेंट {pos} हैं, और ATM विड्रॉल {atm} हैं।",
    },
    "dc_blocked": {
        "en": "Your debit card ending {last4} is currently {status}.",
        "hi": "आपका डेबिट कार्ड, एंडिंग {last4}, अभी {status} है।",
    },
    "dc_unsupported_channel": {
        "en": "I can only control online, shop and ATM usage. International and contactless settings aren't available to me; the cards team can help with those.",
        "hi": "मैं सिर्फ़ ऑनलाइन, दुकान और ATM का इस्तेमाल कंट्रोल कर सकती हूँ। इंटरनेशनल और कॉन्टैक्टलेस सेटिंग्स मेरे पास नहीं हैं; इसके लिए कार्ड्स टीम मदद कर सकती है।",
    },
    "dc_decline_unknown": {
        "en": "I can't see declined attempts or their messages in my records. The cards team can trace the declines.",
        "hi": "मेरे रिकॉर्ड में डिक्लाइन हुए ट्रांज़ैक्शन या उनके मैसेज नहीं दिखते। कार्ड्स टीम इन्हें ट्रेस कर सकती है।",
    },

    # ---- card actions ----------------------------------------------------------------------------
    "which_card": {
        "en": "You have {list}. Which card do you mean?",
        "hi": "आपके पास {list} हैं। आप किस कार्ड की बात कर रहे हैं?",
    },
    "card_desc": {"en": "a {kind} card ending {last4}", "hi": "{kind} कार्ड एंडिंग {last4}"},
    "which_block_mode": {
        "en": "Should I block it temporarily, which you can undo later, or permanently, which means a new card will be needed?",
        "hi": "क्या मैं इसे टेम्पररी ब्लॉक करूँ, जिसे बाद में हटाया जा सकता है, या परमानेंट, जिसके बाद नया कार्ड लेना होगा?",
    },
    "confirm_block": {
        "en": "Just to confirm: I'll {mode} block your {kind} card ending {last4}. Shall I go ahead? Please say yes or no.",
        "hi": "कन्फ़र्म कर लेती हूँ: मैं आपका {kind} कार्ड, एंडिंग {last4}, {mode} ब्लॉक करूँगी। क्या मैं आगे बढ़ूँ? कृपया हाँ या ना बोलिए।",
    },
    "block_done": {
        "en": "Done. Your {kind} card ending {last4} is now {mode} blocked. Your reference number is {ref}.",
        "hi": "हो गया। आपका {kind} कार्ड, एंडिंग {last4}, अब {mode} ब्लॉक है। आपका रेफ़रेंस नंबर {ref} है।",
    },
    "block_next_perm": {
        "en": "Shall I connect you to the cards team for a replacement card?",
        "hi": "क्या मैं नए कार्ड के लिए आपको कार्ड्स टीम से जोड़ दूँ?",
    },
    "block_next_temp": {
        "en": "You can call us anytime to unblock it once you find the card.",
        "hi": "कार्ड मिल जाने पर आप कभी भी कॉल करके इसे अनब्लॉक करवा सकते हैं।",
    },
    "action_failed": {
        "en": "I'm sorry, the request didn't go through, so nothing has been changed on your card. Shall I try again or connect you to the cards team?",
        "hi": "माफ़ कीजिए, रिक्वेस्ट पूरी नहीं हो पाई, इसलिए आपके कार्ड में कोई बदलाव नहीं हुआ है। क्या मैं दोबारा कोशिश करूँ या आपको कार्ड्स टीम से जोड़ूँ?",
    },
    "stt_busy": {
        "en": "I'm sorry, our speech service is busy right now, so I can't hear you properly. Please try again in a moment, or press 0 on the keypad to talk to an executive.",
        "hi": "माफ़ कीजिए, अभी हमारी स्पीच सर्विस व्यस्त है, इसलिए मैं आपको ठीक से सुन नहीं पा रही। कृपया थोड़ी देर में फिर से बोलिए, या एग्ज़ीक्यूटिव से बात करने के लिए कीपैड पर 0 दबाइए।",
    },
    "already_temp_blocked": {
        "en": "Your {kind} card ending {last4} is already temporarily blocked, so nothing more is needed. If you'd like, I can block it permanently instead.",
        "hi": "आपका {kind} कार्ड, एंडिंग {last4}, पहले से टेम्पररी ब्लॉक है, इसलिए कुछ और करने की ज़रूरत नहीं है। आप चाहें तो मैं इसे परमानेंट ब्लॉक कर सकती हूँ।",
    },
    "already_temp_blocked_offer": {
        "en": "Your {kind} card ending {last4} is already temporarily blocked, so no one can use it. Would you like me to unblock it? If the card is lost for good, I can block it permanently instead.",
        "hi": "आपका {kind} कार्ड, एंडिंग {last4}, पहले से टेम्पररी ब्लॉक है, इसलिए इसे कोई इस्तेमाल नहीं कर सकता। क्या मैं इसे अनब्लॉक कर दूँ? अगर कार्ड हमेशा के लिए खो गया है, तो मैं इसे परमानेंट ब्लॉक भी कर सकती हूँ।",
    },
    "dc_active": {
        "en": "Your debit card ending {last4} is active, it isn't blocked.",
        "hi": "आपका डेबिट कार्ड, एंडिंग {last4}, एक्टिव है, यह ब्लॉक नहीं है।",
    },
    "still_temp_blocked": {
        "en": "Yes, it's still temporarily blocked. Shall I unblock it?",
        "hi": "जी हाँ, यह अभी भी टेम्पररी ब्लॉक है। क्या मैं इसे अनब्लॉक कर दूँ?",
    },
    "card_active_status": {
        "en": "Your {kind} card ending {last4} is active, it isn't blocked. Would you like me to block it?",
        "hi": "आपका {kind} कार्ड, एंडिंग {last4}, एक्टिव है, यह ब्लॉक नहीं है। क्या मैं इसे ब्लॉक कर दूँ?",
    },
    "clarify_stuck": {
        "en": "I'm sorry, I don't think I'm getting this right. Shall I connect you to an executive who can help?",
        "hi": "माफ़ कीजिए, लगता है मैं ठीक से समझ नहीं पा रही। क्या मैं आपको किसी एग्ज़ीक्यूटिव से जोड़ दूँ जो मदद कर सकें?",
    },
    "already_perm_blocked": {
        "en": "Your {kind} card ending {last4} is already permanently blocked.",
        "hi": "आपका {kind} कार्ड, एंडिंग {last4}, पहले से परमानेंट ब्लॉक है।",
    },
    "cancelled": {"en": "Okay, I haven't made any changes.", "hi": "ठीक है, मैंने कोई बदलाव नहीं किया है।"},
    "confirm_yes_no": {"en": "Sorry, please say yes to go ahead or no to cancel.", "hi": "माफ़ कीजिए, आगे बढ़ने के लिए हाँ बोलिए या कैंसल के लिए ना।"},
    "confirm_unblock": {
        "en": "Just to confirm: I'll remove the temporary block on your {kind} card ending {last4}. Shall I go ahead?",
        "hi": "कन्फ़र्म कर लेती हूँ: मैं आपके {kind} कार्ड, एंडिंग {last4}, से टेम्पररी ब्लॉक हटा दूँगी। क्या मैं आगे बढ़ूँ?",
    },
    "unblock_done": {"en": "Done. Your {kind} card ending {last4} is active again.", "hi": "हो गया। आपका {kind} कार्ड, एंडिंग {last4}, फिर से एक्टिव है।"},
    "unblock_perm": {
        "en": "Your card ending {last4} was permanently blocked, so it can't be re-enabled. A replacement card is needed. Shall I connect you to the cards team?",
        "hi": "आपका कार्ड, एंडिंग {last4}, परमानेंट ब्लॉक है, इसलिए इसे दोबारा चालू नहीं किया जा सकता। नया कार्ड लेना होगा। क्या मैं आपको कार्ड्स टीम से जोड़ दूँ?",
    },
    "unblock_not_blocked": {"en": "Your card ending {last4} isn't blocked; it's active.", "hi": "आपका कार्ड, एंडिंग {last4}, ब्लॉक नहीं है; यह एक्टिव है।"},
    "confirm_controls": {
        "en": "Just to confirm, on your debit card ending {last4} I'll {changes}. Shall I go ahead?",
        "hi": "कन्फ़र्म कर लेती हूँ, आपके डेबिट कार्ड, एंडिंग {last4}, पर मैं {changes}। क्या मैं आगे बढ़ूँ?",
    },
    "controls_done": {
        "en": "Done. {changes_done} on your debit card ending {last4}.",
        "hi": "हो गया। आपके डेबिट कार्ड, एंडिंग {last4}, पर {changes_done}।",
    },
    "controls_noop": {"en": "That's already set: {state}.", "hi": "यह पहले से सेट है: {state}।"},
    "card_blocked_cant_change": {
        "en": "Your debit card is blocked right now, so its settings can't be changed until it's unblocked.",
        "hi": "आपका डेबिट कार्ड अभी ब्लॉक है, इसलिए अनब्लॉक होने तक इसकी सेटिंग्स नहीं बदली जा सकतीं।",
    },
    "card_controls_on_off": {
        "en": "Just to be sure: should I turn {what} off, or on?",
        "hi": "बस पक्का कर लूँ: {what} बंद करूँ, या चालू?",
    },
    "card_controls_which": {
        "en": "Which would you like to change: online transactions, shop payments or ATM withdrawals?",
        "hi": "आप क्या बदलना चाहते हैं: ऑनलाइन ट्रांज़ैक्शन, दुकान पर पेमेंट, या ATM विड्रॉल?",
    },

    # ---- summary ---------------------------------------------------------------------------------
    "summary_products": {
        "en": "Here's a quick summary. You have {n_acct} savings {acct_word} with a total balance of {savings}{fd}{loan}{cc}{dc}.",
        "hi": "आपका छोटा सा सारांश: आपके {n_acct} सेविंग्स अकाउंट हैं, जिनमें कुल {savings} है{fd}{loan}{cc}{dc}।",
    },
    "summary_fd": {"en": ", a fixed deposit of {amount}", "hi": ", {amount} की एक FD है"},
    "summary_loan": {"en": ", a loan with {amount} outstanding", "hi": ", एक लोन है जिसका बकाया {amount} है"},
    "summary_cc": {"en": ", a credit card with {amount} outstanding", "hi": ", एक क्रेडिट कार्ड है जिस पर {amount} बकाया है"},
    "summary_dc": {"en": ", and a debit card", "hi": ", और एक डेबिट कार्ड है"},
    "summary_totals": {
        "en": "Your total deposits are {deposits}, across savings and fixed deposits. Your total outstanding loans are {loans}.",
        "hi": "आपके कुल डिपॉज़िट, सेविंग्स और FD मिलाकर, {deposits} हैं। आपके कुल बकाया लोन {loans} हैं।",
    },
    "summary_highest": {
        "en": "Your highest balance is in the {type} account ending {last4}, with {amount}.",
        "hi": "सबसे ज़्यादा बैलेंस आपके {type} अकाउंट, एंडिंग {last4}, में है: {amount}।",
    },
    "summary_one_loan": {"en": "You have one loan, with {amount} outstanding.", "hi": "आपका एक लोन है, जिसका बकाया {amount} है।"},
    "upcoming_none": {"en": "You have nothing due in the next {days} days.", "hi": "अगले {days} दिनों में आपका कुछ भी ड्यू नहीं है।"},
    "upcoming_item": {"en": "{what} of {amount} on {date}.", "hi": "{date} को {amount} की {what}।"},
    "inactive_note": {
        "en": "I can't see activity status for products, but I can tell you what's on your profile. {matured}",
        "hi": "प्रोडक्ट्स का एक्टिविटी स्टेटस मैं नहीं देख सकती, पर आपकी प्रोफ़ाइल पर जो है वो बता सकती हूँ। {matured}",
    },
    "matured_fd_note": {"en": "Your fixed deposit has already matured.", "hi": "आपकी FD मैच्योर हो चुकी है।"},

    # ---- knowledge base ---------------------------------------------------------------------------
    "kb_not_found": {
        "en": "I don't have that information in my approved sources, and I don't want to guess. Shall I connect you to an executive who can help?",
        "hi": "यह जानकारी मेरे अप्रूव्ड सोर्स में नहीं है, और मैं अंदाज़ा नहीं लगाना चाहती। क्या मैं आपको किसी एग्ज़ीक्यूटिव से जोड़ दूँ?",
    },
    "profile_dependent": {
        "en": "The actual rate and terms depend on your profile and are confirmed at approval.",
        "hi": "असली रेट और शर्तें आपकी प्रोफ़ाइल पर निर्भर करती हैं और अप्रूवल के समय तय होती हैं।",
    },
    "fd_rate_answer": {
        "en": "For {tenure}, the FD rate is {rate} per annum{senior}.",
        "hi": "{tenure} की FD पर ब्याज दर {rate} सालाना है{senior}।",
    },
    "fd_rate_better": {
        "en": "If you can go slightly longer, {label} earns {rate}.",
        "hi": "अगर आप थोड़ी लंबी अवधि ले सकें, तो {label} पर {rate} मिलता है।",
    },
    "min_balance_known": {"en": "For the AU {variant} Savings Account, the average monthly balance requirement is {amount}.",
                          "hi": "AU {variant} सेविंग्स अकाउंट में एवरेज मंथली बैलेंस {amount} रखना होता है।"},
    "min_balance_nil": {"en": "The AU {variant} Savings Account has no minimum balance requirement.",
                        "hi": "AU {variant} सेविंग्स अकाउंट में कोई मिनिमम बैलेंस नहीं रखना होता।"},
    "savings_first": {"en": "Savings interest depends on your balance. For balances {first} a year.",
                      "hi": "सेविंग्स अकाउंट पर ब्याज बैलेंस पर निर्भर करता है। {first} सालाना ब्याज मिलता है।"},
    "savings_offer_higher": {"en": "Would you like the rates for higher balances?", "hi": "क्या मैं ज़्यादा बैलेंस वाले रेट भी बता दूँ?"},
    "savings_slabs_rest": {"en": "Sure. {slabs}; and {last}.", "hi": "जी, {slabs}; और {last}।"},
    "savings_highest": {"en": "To earn the highest savings rate of {rate} a year, you need to maintain a balance of {amount} or more. The higher rate applies to the balance above that slab.",
                        "hi": "सबसे ज़्यादा {rate} सालाना ब्याज के लिए {amount} या उससे ज़्यादा बैलेंस रखना होता है। ज़्यादा रेट उस स्लैब से ऊपर के बैलेंस पर लगता है।"},
    "savings_offer_other": {"en": "Shall I tell you the rates for the other balance slabs?", "hi": "क्या मैं बाकी बैलेंस स्लैब के रेट भी बता दूँ?"},
    "savings_slabs_all": {"en": "Sure. For balances {slabs}; and {last}.", "hi": "जी, {slabs}; और {last}।"},
    "rates_as_of": {"en": "These are the current rates, in effect since 23 April 2026.", "hi": "ये मौजूदा रेट हैं, जो 23 अप्रैल 2026 से लागू हैं।"},

    # ---- escalation -----------------------------------------------------------------------------------
    "transfer": {
        "en": "Sure. I'm connecting you to our {dept} team now and passing on the details we've discussed, so you won't need to repeat yourself. Please stay on the line.",
        "hi": "जी ज़रूर। मैं आपको अभी हमारी {dept} टीम से कनेक्ट कर रही हूँ और जो हमने बात की है वो भी उन्हें बता दूँगी, ताकि आपको दोबारा न बताना पड़े। कृपया लाइन पर बने रहिए।",
    },
    "transfer_frustration": {
        "en": "I'm sorry for the trouble. Let me connect you to an executive who can help right away.",
        "hi": "असुविधा के लिए माफ़ी चाहती हूँ। मैं आपको तुरंत एक एग्ज़ीक्यूटिव से जोड़ती हूँ।",
    },
    "agent_joined": {"en": "An executive has joined the call.", "hi": "एक एग्ज़ीक्यूटिव कॉल पर आ गए हैं।"},
    "deferred_offer": {"en": "Would you also like me to tell you {what}?", "hi": "क्या मैं आपको {what} भी बता दूँ?"},
}

DEPT_NAMES = {
    "cards": {"en": "cards", "hi": "कार्ड्स"},
    "loans": {"en": "loans", "hi": "लोन"},
    "deposits": {"en": "deposits", "hi": "डिपॉज़िट्स"},
    "accounts": {"en": "accounts", "hi": "अकाउंट्स"},
    "disputes": {"en": "disputes and fraud", "hi": "डिस्प्यूट और फ़्रॉड"},
    "customer_care": {"en": "customer care", "hi": "कस्टमर केयर"},
}

WORDS = {
    "debit": {"en": "debit", "hi": "डेबिट"},
    "credit": {"en": "credit", "hi": "क्रेडिट"},
    "temporary": {"en": "temporarily", "hi": "टेम्पररी"},
    "permanent": {"en": "permanently", "hi": "परमानेंट"},
    "Enabled": {"en": "enabled", "hi": "चालू"},
    "Disabled": {"en": "disabled", "hi": "बंद"},
    "ACTIVE": {"en": "active", "hi": "एक्टिव"},
    "TEMP_BLOCKED": {"en": "temporarily blocked", "hi": "टेम्पररी ब्लॉक"},
    "PERM_BLOCKED": {"en": "permanently blocked", "hi": "परमानेंट ब्लॉक"},
    "Credit": {"en": "credit", "hi": "क्रेडिट"},
    "Debit": {"en": "debit", "hi": "डेबिट"},
    "ecom": {"en": "online transactions", "hi": "ऑनलाइन ट्रांज़ैक्शन"},
    "pos": {"en": "shop payments", "hi": "दुकान पर पेमेंट"},
    "atm": {"en": "ATM withdrawals", "hi": "ATM विड्रॉल"},
    "enable": {"en": "enable", "hi": "चालू कर दूँगी"},
    "disable": {"en": "disable", "hi": "बंद कर दूँगी"},
    "enabled_done": {"en": "enabled", "hi": "चालू कर दिए गए"},
    "disabled_done": {"en": "disabled", "hi": "बंद कर दिए गए"},
    "and": {"en": "and", "hi": "और"},
    "fd_maturity": {"en": "FD maturity", "hi": "FD मैच्योरिटी"},
    "emi": {"en": "EMI", "hi": "EMI"},
    "card_bill": {"en": "Credit card payment", "hi": "क्रेडिट कार्ड पेमेंट"},
    "transactions": {"en": "transactions", "hi": "ट्रांज़ैक्शन"},
    "last_transaction": {"en": "last transaction", "hi": "आख़िरी ट्रांज़ैक्शन"},
    "last_debit": {"en": "last debit transaction", "hi": "आख़िरी डेबिट ट्रांज़ैक्शन"},
    "the_outstanding": {"en": "the outstanding amount", "hi": "बकाया अमाउंट"},
    "the_due_date": {"en": "the due date", "hi": "ड्यू डेट"},
    "matures_future": {"en": "matures", "hi": "होगी"},
    "matures_past": {"en": "matured", "hi": "हो चुकी है"},
    "senior_suffix": {"en": " for senior citizens", "hi": " (सीनियर सिटीज़न के लिए)"},
    "regular_suffix": {"en": " for regular customers", "hi": " (सामान्य ग्राहकों के लिए)"},
}

DESC_HI = {
    "IMPS Transfer": "IMPS ट्रांसफ़र", "EMI Debit": "EMI डेबिट", "Cash Deposit": "कैश डिपॉज़िट", "Cheque Deposit": "चेक डिपॉज़िट",
    "POS Purchase": "POS परचेज़", "Refund Credit": "रिफ़ंड क्रेडिट", "Dividend Credit": "डिविडेंड क्रेडिट", "NEFT Transfer": "NEFT ट्रांसफ़र",
    "Bill Payment": "बिल पेमेंट", "Salary Credit": "सैलरी क्रेडिट", "Mobile Recharge": "मोबाइल रिचार्ज", "Interest Credit": "इंटरेस्ट क्रेडिट",
    "UPI Transfer": "UPI ट्रांसफ़र", "ATM Withdrawal": "ATM विड्रॉल",
}
TYPE_HI = {"Digital": "डिजिटल", "Platinum": "प्लैटिनम", "Royale": "रॉयल", "Value": "वैल्यू", "Vikaas": "विकास", "BSBDA": "BSBDA"}


def t(key: str, lang: str, **kw) -> str:
    entry = T[key]
    text = entry.get(lang) or entry["en"]
    return text.format(**kw)


def w(key: str, lang: str) -> str:
    return WORDS[key].get(lang) or WORDS[key]["en"]


def dept(key: str, lang: str) -> str:
    return DEPT_NAMES.get(key, DEPT_NAMES["customer_care"]).get(lang, key)


def acct_type(name: str | None, lang: str) -> str:
    if not name:
        return ""
    return TYPE_HI.get(name, name) if lang == "hi" else name


def desc(d: str, lang: str) -> str:
    return DESC_HI.get(d, d) if lang == "hi" else d
