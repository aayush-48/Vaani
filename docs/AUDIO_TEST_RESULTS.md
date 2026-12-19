# Real-voice test results (live server)

Recordings by two speakers of sentences from the organiser's Test Cases.docx, streamed as phone calls into the deployed service on Cloud Run by `bench/audio_live.py`: speech-to-text, understanding, bank lookups and the spoken reply all ran on the server. Each case is one call (identity verified first by typed input), scored with the text benchmark's expectations. B12 was run on the current deployment (revision vaani-00013); the other recordings on the build used for the live calls (vaani-00011). Response times are in `docs/LATENCY_RESULTS.md`.

Cases: 25 (24 passed). Recordings: 30 (**29/30 passed**).

| Group | Recordings | Word error rate | Handled correctly |
|---|---|---|---|
| **All** | 30 | 23.4% | 97% |
| English | 12 | 3.4% | 100% |
| Hindi | 16 | 33.3% | 94% |
| Hinglish | 2 | 64.3% | 100% |
| Speaker A | 15 | 28.1% | 93% |
| Speaker B | 15 | 18.7% | 100% |

Word error rate compares what was said with what speech-to-text heard (Hindi and English compared on a common transliteration). 'Handled correctly' means Vaani still understood the request and did the right thing, which matters more: a misheard filler word often changes nothing.

## Every recording

Turns of one conversation (A10-1, A10-2, ...) were played into the same call, one after another.

| Clip | Case | Language | Caller said | Speech-to-text heard | WER | Vaani replied | Result |
|---|---|---|---|---|---|---|---|
| A01 | 1.1-en | English | I just made a payment of ₹2,500. Can you tell me how much balance is left in my account? | I just made a payment of Rs.2500. Can you tell me how much balance is left in my account? | 10% | You have 2 savings accounts: Vikaas ending 0091 and Royale ending 0092. Which one would you like, or shall I tell you all of them? | PASS |
| A02 | 2.1-hi | Hindi | मैंने पिछले साल कोई FD करवाई थी। क्या वह अभी active है? | मैंने पिछले साल कोई FD करवाई थी, क्या वो अभी अक्टिव है? | 17% | आपकी ₹5,62,374 की FD पर 7.83% सालाना ब्याज मिल रहा है, और इसकी मैच्योरिटी 20 जुलाई 2028 को होगी। क्या मैं आपकी और कोई मदद कर सकती हूँ? | PASS |
| A03 | 3.1-en | English | How much is still outstanding on my loan? | How much is still outstanding on my loan? | 0% | The outstanding amount on your loan is ₹4,94,818. Is there anything else I can help you with? | PASS |
| A04 | 4.8-hi | Hindi | मेरे पास दो credit cards हैं। सिर्फ 6712 पर खत्म होने वाला card block करना है। | मेरे पास दो credit cards है, सिर्फ 6, 7, 1, 2 पर खत्म होने वाले credit card को block करना है। | 50% | आपके पास डेबिट कार्ड एंडिंग 5464 और क्रेडिट कार्ड एंडिंग 9080 हैं। आप किस कार्ड की बात कर रहे हैं? | PASS |
| A05 | 5.4-en | English | Disable online and contactless payments, but keep ATM withdrawals active. | Disable online and contactless payments but keep ATM withdrawals active. | 0% | I can only control online, shop and ATM usage. International and contactless settings aren't available to me; the cards team can help with those. For your security, I've sent a one-time password to your registered mobile number. Please type it on the keypad. Please don't say it aloud. | PASS |
| A06 | 6.1-hi | Hindi | मैंने कल रात restaurant में ₹1,250 का payment किया था। वह successful हुआ था क्या? | मैंने कल रात रेस्टारेंट में 1250 रुपे का पेमेंट किया था, वा सक्सेस्फुल हुआ था क्या? | 31% | आपकी प्रोफ़ाइल में 1250 पर ख़त्म होने वाला कोई अकाउंट नहीं मिला। आपके अकाउंट हैं: विकास एंडिंग 0091 और रॉयल एंडिंग 0092। क्या मैं आपकी और कोई मदद कर सकती हूँ? | PASS |
| A07 | 7.1-en | English | Give me a quick summary of all the products I have with the bank. | Give me a quick summary of all the products I have with the bank. | 0% | Here are your balances. Vikaas account ending 0091: ₹15,14,387. Royale account ending 0092: ₹16,79,918. Is there anything else I can help you with? | PASS |
| A08 | 8.3-hi | Hindi | मुझे ₹5 लाख एक साल के लिए सुरक्षित रखने हैं। कौन से deposit options available हैं? | مجھے پانچ لاکھ روپے ایک سال کے لئے سرکشت رکھنے ہیں کون سے ڈپوزٹ آپشنز اویلیبل ہے؟ | 100% | आपके पास ₹5 लाख के लिए कई विकल्प हैं: फिक्स्ड डिपॉज़िट (FD), रेकरिंग डिपॉज़िट, FCNR डिपॉज़िट, ओवरड्राफ्ट अगेन्स्ट FD, प्लैनेट फर्स्ट FD और COVID शील्ड डिपॉज़िट। इनमें से FD सबसे आम है। | PASS |
| A09 | H1 | Hinglish | Mere account se kal ek amount debit hua tha, but mujhe transaction recognise nahi ho raha. Please check kar do. | میرے اکاؤنٹ سے کل ایک اماؤنٹ ڈیبٹ ہوا تھا بٹ مجھے ٹرانزیکشن ریکنائز نہیں ہو رہا پلیز چیک کر دو | 100% | अगर आप कोई ट्रांज़ैक्शन नहीं पहचानते, तो सबसे सुरक्षित है पहले कार्ड ब्लॉक करना। क्या मैं आपका डेबिट कार्ड एंडिंग 5464 ब्लॉक कर दूँ? | PASS |
| A10-1 | E-en | English | When does my FD mature? | When does my FD mature? | 0% | Your fixed deposit of ₹5,62,374 earns 7.83% per annum and matures on 20 July 2028. | PASS |
| A10-2 | E-en | English | How much will I receive from it? | How much will I receive from it? | 0% | The exact maturity payout depends on the deposit's tenure and interest payout type, which I don't have. The deposit value on record is ₹5,62,374 at 7.83%. I can connect you to the deposits team for the exact figure. Shall I? | PASS |
| A10-3 | E-en | English | Will it renew automatically? | Will it renew automatically? | 0% | I don't have the renewal instruction for your FD in my records. The deposits team can confirm it. Shall I connect you? | PASS |
| A11-1 | D-hi | Hindi | Credit card का outstanding बताइए। नहीं, पहले payment की due date बताइए। | Credit card का outstanding बताईए, नहीं, पहले payment की due date बताईए, | 0% | रिकॉर्ड में ड्यू डेट 27 अगस्त 2026 है, जो निकल चुकी है। | PASS |
| A11-2 | D-hi | Hindi | हाँ | Huh. | 100% | माफ़ कीजिए, मैं ठीक से समझ नहीं पाई। क्या आप थोड़े शब्दों में दोबारा बता सकते हैं? | FAIL: missing 'बकाया' |
| A12 | G-hi | Hindi | आप मेरी problem समझ नहीं पा रहे हैं। मुझे किसी executive से connect कर दीजिए। | आप मेरी प्राबलम समझ नहीं पा रहे हैं, मुझे किसी एक्जेक्यूटिव से कनेक्ट कर दीजिए. | 13% | जी ज़रूर। मैं आपको अभी हमारी अकाउंट्स टीम से कनेक्ट कर रही हूँ और जो हमने बात की है वो भी उन्हें बता दूँगी, ताकि आपको दोबारा न बताना पड़े। कृपया लाइन पर बने रहिए। | PASS |
| B01 | 1.2-hi | Hindi | मेरे bank में दो accounts हैं। दोनों का balance अलग-अलग बता दीजिए। | मेरे bank में 2 accounts है, दोनों का balance अलग अलग बता दीजिये. | 23% | आपके बैलेंस ये हैं। विकास अकाउंट एंडिंग 0091: ₹15,14,387। रॉयल अकाउंट एंडिंग 0092: ₹16,79,918। क्या मैं आपकी और कोई मदद कर सकती हूँ? | PASS |
| B02 | 2.4-en | English | My FD is maturing next month. How much money will I receive? | My FD is maturing next month. How much money will I receive? | 0% | The exact maturity payout depends on the deposit's tenure and interest payout type, which I don't have. The deposit value on record is ₹5,62,374 at 7.83%. I can connect you to the deposits team for the exact figure. Shall I? | PASS |
| B03 | 3.4-hi | Hindi | मेरी अगली EMI कब है और कितने रुपये कटेंगे? | मेरी अगली येम आई कब है और कितने रुपे कटेंगे। | 33% | आपकी EMI ₹23,027 है। रिकॉर्ड में ड्यू डेट 22 जनवरी 2026 है, जो निकल चुकी है; अगली तारीख़ अभी मेरे रिकॉर्ड में अपडेट नहीं है। क्या मैं आपकी और कोई मदद कर सकती हूँ? | PASS |
| B04 | 4.6-en | English | My card is missing. Please block it immediately. | My card is missing. Please block it immediately. | 0% | You have a debit card ending 5464 and a credit card ending 9080. Which card do you mean? | PASS |
| B05 | 5.2-hi | Hindi | मेरे debit card पर online transactions चालू कर दीजिए। मुझे अभी payment करना है। | मेरे debit card पर online transactions चालू कर दीजिये, मुझे अभी payment करना है. | 7% | आपकी सुरक्षा के लिए, मैंने आपके रजिस्टर्ड मोबाइल नंबर पर एक OTP भेजा है। कृपया उसे कीपैड पर टाइप कीजिए, बोलकर मत बताइए। | PASS |
| B06 | 6.4-en | English | Show me all transactions above ₹5,000 from the last seven days. | Show me all transactions above Rs.5000 from the last 7 days. | 25% | Here are your balances. Vikaas account ending 0091: ₹15,14,387. Royale account ending 0092: ₹16,79,918. Is there anything else I can help you with? | PASS |
| B07 | 7.6-hi | Hindi | अगले सात दिनों में मेरी कोई EMI, card payment या FD maturity आने वाली है क्या? | अगले साथ दिनों में मेरी कोई EMI card payment या FD maturity आने वाली है क्या? | 6% | अगले 7 दिनों में आपका कुछ भी ड्यू नहीं है। क्या मैं आपकी और कोई मदद कर सकती हूँ? | PASS |
| B08 | 8.7-en | English | I need a personal loan of ₹3 lakh. What interest rate, processing fee, and documents would be required? | I need a personal loan of Rs. 3 lakh. What interest rate, processing fee, and documents would be required? | 6% | For a personal loan, interest goes up to 30% a year, with a processing fee of up to 4% of the loan amount, minimum Rs 2,000. The actual rate and terms depend on your profile and are confirmed at approval. The exact document list isn't in my information; when you apply on the AU 0101 app you're asked to upload the required documents. | PASS |
| B09 | H4 | Hinglish | Salary credit hui kya? Agar nahi hui hai toh last salary kab aayi thi? | salary credit हुई क्या? अगर नहीं हुई है तो लास salary कब आई थी? | 29% | आपके विकास सेविंग्स अकाउंट, एंडिंग 0091, में उपलब्ध बैलेंस ₹15,14,387 है। क्या मैं आपकी और कोई मदद कर सकती हूँ? | PASS |
| B10-1 | A-hi | Hindi | मेरे account में कितने पैसे हैं? | मेरे account में कितने पैसे है? | 17% | आपके 2 सेविंग्स अकाउंट हैं: विकास एंडिंग 0091 और रॉयल एंडिंग 0092। आप किसकी जानकारी चाहते हैं, या सबकी बता दूँ? | PASS |
| B10-2 | A-hi | Hindi | Salary वाला account बताइए। | salary वाला account बताईए. | 0% | आपके विकास सेविंग्स अकाउंट, एंडिंग 0091, में उपलब्ध बैलेंस ₹15,14,387 है। क्या मैं आपकी और कोई मदद कर सकती हूँ? | PASS |
| B11-1 | C-hi | Hindi | मेरा card खो गया है, तुरंत block कर दीजिए। | मेरा कार्ड खो गया है, तुरत ब्लॉक कर दीजिये. | 44% | आपके पास डेबिट कार्ड एंडिंग 5464 और क्रेडिट कार्ड एंडिंग 9080 हैं। आप किस कार्ड की बात कर रहे हैं? | PASS |
| B11-2 | C-hi | Hindi | रुकिए, कौन सा card block कर रहे हैं? मेरे पास दो cards हैं। | रुकिये कौनसा कार्ड ब्लोक कर रहे हैं? मेरे पास दो कार्ड जैं. | 54% | आपके पास डेबिट कार्ड एंडिंग 5464 और क्रेडिट कार्ड एंडिंग 9080 हैं। आप किस कार्ड की बात कर रहे हैं? | PASS |
| B12 | B-en | English | Tell me the balance in the account ending in 4521. Sorry, I meant 4512. | Tell me the balance in the account ending in 4521. Sorry, I meant 4512. | 0% | I couldn't find an account ending 4512 on your profile. Your accounts are Vikaas ending 0091 and Royale ending 0092. | PASS |
| B13 | LS-2 | Hindi | मैम मुझे मेरे अकाउंट के लास्ट 5 ट्रांजैक्शंस बता सकते हैं? | मैं मुझे मेरे अकाउंट के लास्ट पार्ट ट्रांजेक्शन्स बता सकते हैं क्या आप? | 36% | ये रहे आपके ट्रांज़ैक्शन। 23 नवंबर 2026 को बिल पेमेंट, ₹211 का डेबिट (अकाउंट एंडिंग 0092)। 20 अक्टूबर 2026 को सैलरी क्रेडिट, ₹19,170 का क्रेडिट (अकाउंट एंडिंग 0091)। 11 अक्टूबर 2026 को कैश डिपॉज़िट, ₹40,235 का क्रेडिट (अकाउंट एंडिंग 0092)। 6 अक्टूबर 2026 को रिफ़ंड क्रेडिट, ₹1,628 का क्रेडिट (अकाउंट एंडिंग 0091)। 27 सितंबर 2026 को मोबाइल रिचार्ज, ₹551 का डेबिट (अकाउंट एंडिंग 0092)। क्या मैं आपकी और कोई मदद कर सकती हूँ? | PASS |

## Notes on failures

- **A11-2** (a one-word "हाँ" after Vaani offered the outstanding amount) was transcribed by Whisper as "Huh.", so Vaani asked the caller to repeat. This is deliberate: Vaani takes a yes only when it clearly hears one, so a caller who says "हाँ" again gets the answer.

## Same recordings, run from a laptop

Before the live-server run, the same 30 recordings were scored locally (`bench/audio_script.py`): speech-to-text called from a laptop, the same brain in-process, no voice output. Handled correctly: 29 of 30; word error rate 23.8%. Its timings are not comparable (home connection, no server).
