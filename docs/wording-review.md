# Customer wording for native-speaker review

Every string a customer can receive from the agent (LLD 09 §1.3). The source is `app/outbound/templates/<language>.yaml`; a unit test checks that this list matches it.

**Status: not reviewed by a native speaker.** It was written by Claude during the build.

Reviewers, please check: natural and polite wording, the right script (SD-30), and that nothing promises a refund, discount, free delivery or a time for a callback. `{...}` marks a value filled in by code: brand, item, `awb`, `items` and `address` come from the NDR (as written there, in Latin script), `ops_contact` from brand config, dates, lists and `payment` from the tables at the end. `{count}` is how many more items the order has.

## Messages

### `opener.CUSTOMER_NOT_REACHABLE`

| Language | Text | OK? |
|---|---|---|
| English | {greeting} This is Dellivery, delivering your {item} from {brand}. Our courier could not reach you. Which day and time should we try again: morning, afternoon or evening? | |
| Hinglish | {greeting} Hum Dellivery se hain, aapka {brand} ka {item} deliver kar rahe hain. Courier ka aapse contact nahi ho paaya. Dobara kis din aur kis time aayein: subah, dopahar ya shaam? | |
| Hindi | {greeting} हम डेलिवरी (Dellivery) से हैं, आपका {brand} का {item} पहुँचा रहे हैं। कूरियर का आपसे संपर्क नहीं हो पाया। हम दोबारा किस दिन और किस समय आएँ: सुबह, दोपहर या शाम? | |
| Tamil | {greeting} நாங்கள் டெலிவரி (Dellivery) நிறுவனத்திலிருந்து, உங்கள் {brand} {item} பொருளைக் கொண்டு வருகிறோம். கூரியரால் உங்களைத் தொடர்பு கொள்ள முடியவில்லை. மீண்டும் எந்த நாள், எந்த நேரத்தில் வர வேண்டும்: காலை, மதியம் அல்லது மாலை? | |

### `opener.FUTURE_DELIVERY_REQUESTED`

| Language | Text | OK? |
|---|---|---|
| English | {greeting} This is Dellivery, delivering your {item} from {brand}. A later delivery was requested. Which day and time suits you: morning, afternoon or evening? | |
| Hinglish | {greeting} Hum Dellivery se hain, aapka {brand} ka {item} deliver kar rahe hain. Delivery baad mein karne ko kaha gaya tha. Kaunsa din aur time theek rahega: subah, dopahar ya shaam? | |
| Hindi | {greeting} हम डेलिवरी (Dellivery) से हैं, आपका {brand} का {item} पहुँचा रहे हैं। डिलीवरी बाद में करने को कहा गया था। कौन सा दिन और समय ठीक रहेगा: सुबह, दोपहर या शाम? | |
| Tamil | {greeting} நாங்கள் டெலிவரி (Dellivery) நிறுவனத்திலிருந்து, உங்கள் {brand} {item} பொருளைக் கொண்டு வருகிறோம். பின்னர் டெலிவரி செய்யக் கேட்கப்பட்டது. எந்த நாள், எந்த நேரம் உங்களுக்கு வசதி: காலை, மதியம் அல்லது மாலை? | |

### `opener.ADDRESS_ISSUE`

| Language | Text | OK? |
|---|---|---|
| English | {greeting} This is Dellivery, delivering your {item} from {brand}. Our courier had a problem with the address. Please send the full address: house or flat number and street, a nearby landmark, and the 6-digit pincode. | |
| Hinglish | {greeting} Hum Dellivery se hain, aapka {brand} ka {item} deliver kar rahe hain. Courier ko address mein dikkat aayi. Poora address bhejiye: ghar ya flat number aur gali, paas ka koi landmark, aur 6 digit ka pincode. | |
| Hindi | {greeting} हम डेलिवरी (Dellivery) से हैं, आपका {brand} का {item} पहुँचा रहे हैं। कूरियर को पते में दिक्कत आई। कृपया पूरा पता भेजें: घर या फ़्लैट नंबर और गली, पास का कोई लैंडमार्क, और 6 अंकों का पिनकोड। | |
| Tamil | {greeting} நாங்கள் டெலிவரி (Dellivery) நிறுவனத்திலிருந்து, உங்கள் {brand} {item} பொருளைக் கொண்டு வருகிறோம். முகவரியில் கூரியருக்குச் சிக்கல் ஏற்பட்டது. முழு முகவரியை அனுப்புங்கள்: வீடு அல்லது பிளாட் எண் மற்றும் தெரு, அருகிலுள்ள ஒரு அடையாளம், 6 இலக்கப் பின்கோடு. | |

### `opener.COD_NOT_READY`

| Language | Text | OK? |
|---|---|---|
| English | {greeting} This is Dellivery, delivering your {item} from {brand}. The delivery could not be completed because the cash was not ready. Would you like to switch to online payment? The payment link comes from Dellivery. | |
| Hinglish | {greeting} Hum Dellivery se hain, aapka {brand} ka {item} deliver kar rahe hain. Cash taiyaar na hone se delivery nahi ho paayi. Kya aap online payment par switch karna chahenge? Payment link Dellivery se aayega. | |
| Hindi | {greeting} हम डेलिवरी (Dellivery) से हैं, आपका {brand} का {item} पहुँचा रहे हैं। नकद तैयार न होने से डिलीवरी नहीं हो पाई। क्या आप ऑनलाइन भुगतान करना चाहेंगे? भुगतान का लिंक डेलिवरी से आएगा। | |
| Tamil | {greeting} நாங்கள் டெலிவரி (Dellivery) நிறுவனத்திலிருந்து, உங்கள் {brand} {item} பொருளைக் கொண்டு வருகிறோம். பணம் தயாராக இல்லாததால் டெலிவரி செய்ய முடியவில்லை. ஆன்லைன் கட்டணத்திற்கு மாற விரும்புகிறீர்களா? கட்டண இணைப்பு டெலிவரி நிறுவனத்திலிருந்து வரும். | |

### `opener.CUSTOMER_REFUSED`

| Language | Text | OK? |
|---|---|---|
| English | {greeting} This is Dellivery, delivering your {item} from {brand}. Our courier reported that the order was not accepted. Could you tell us why? | |
| Hinglish | {greeting} Hum Dellivery se hain, aapka {brand} ka {item} deliver kar rahe hain. Courier ne bataya ki order accept nahi hua. Kya aap wajah bata sakte hain? | |
| Hindi | {greeting} हम डेलिवरी (Dellivery) से हैं, आपका {brand} का {item} पहुँचा रहे हैं। कूरियर ने बताया कि ऑर्डर स्वीकार नहीं किया गया। क्या आप वजह बता सकते हैं? | |
| Tamil | {greeting} நாங்கள் டெலிவரி (Dellivery) நிறுவனத்திலிருந்து, உங்கள் {brand} {item} பொருளைக் கொண்டு வருகிறோம். ஆர்டர் ஏற்றுக்கொள்ளப்படவில்லை என்று கூரியர் தெரிவித்தார். காரணத்தைச் சொல்ல முடியுமா? | |

### `opener.reschedule`

| Language | Text | OK? |
|---|---|---|
| English | {greeting} This is Dellivery, delivering your {item} from {brand}. We could not complete the delivery. Which day and time should we try again: morning, afternoon or evening? | |
| Hinglish | {greeting} Hum Dellivery se hain, aapka {brand} ka {item} deliver kar rahe hain. Delivery poori nahi ho paayi. Dobara kis din aur kis time aayein: subah, dopahar ya shaam? | |
| Hindi | {greeting} हम डेलिवरी (Dellivery) से हैं, आपका {brand} का {item} पहुँचा रहे हैं। डिलीवरी पूरी नहीं हो पाई। हम दोबारा किस दिन और किस समय आएँ: सुबह, दोपहर या शाम? | |
| Tamil | {greeting} நாங்கள் டெலிவரி (Dellivery) நிறுவனத்திலிருந்து, உங்கள் {brand} {item} பொருளைக் கொண்டு வருகிறோம். டெலிவரியை முடிக்க முடியவில்லை. மீண்டும் எந்த நாள், எந்த நேரத்தில் வர வேண்டும்: காலை, மதியம் அல்லது மாலை? | |

### `opener.general`

Sent when nobody could tell why the delivery failed (SD-59). `address` has no house or flat number.

| Language | Text | OK? |
|---|---|---|
| English | {greeting} This is Dellivery. Your order from {brand} could not be delivered.<br>Order: {awb}<br>Items: {items}<br>Address: {address}<br>Payment: {payment}<br>Is this your order, and are these details correct? | |
| Hinglish | {greeting} Hum Dellivery se hain. Aapka {brand} ka order deliver nahi ho paaya.<br>Order: {awb}<br>Items: {items}<br>Address: {address}<br>Payment: {payment}<br>Kya yeh aapka order hai, aur kya yeh details sahi hain? | |
| Hindi | {greeting} हम डेलिवरी (Dellivery) से हैं। आपका {brand} का ऑर्डर डिलीवर नहीं हो पाया।<br>ऑर्डर: {awb}<br>सामान: {items}<br>पता: {address}<br>भुगतान: {payment}<br>क्या यह आपका ऑर्डर है, और क्या यह जानकारी सही है? | |
| Tamil | {greeting} நாங்கள் டெலிவரி (Dellivery) நிறுவனத்திலிருந்து தொடர்பு கொள்கிறோம். உங்கள் {brand} ஆர்டரை டெலிவரி செய்ய முடியவில்லை.<br>ஆர்டர்: {awb}<br>பொருட்கள்: {items}<br>முகவரி: {address}<br>கட்டண முறை: {payment}<br>இது உங்கள் ஆர்டரா, இந்த விவரங்கள் சரியா? | |

### `reminder`

| Language | Text | OK? |
|---|---|---|
| English | {greeting} This is Dellivery again. We have not heard from you about your {item} from {brand}. Please reply here to tell us what you would like. | |
| Hinglish | {greeting} Dellivery se dobara message hai. Aapke {brand} ke {item} ke baare mein jawab nahi mila. Aap kya chahte hain, yahan reply karke bataiye. | |
| Hindi | {greeting} डेलिवरी (Dellivery) की ओर से दोबारा संदेश है। आपके {brand} के {item} के बारे में आपका जवाब नहीं मिला। आप क्या चाहते हैं, यहाँ लिखकर बताइए। | |
| Tamil | {greeting} இது டெலிவரி (Dellivery) நிறுவனத்திலிருந்து மீண்டும் ஒரு செய்தி. உங்கள் {brand} {item} பற்றி உங்களிடமிருந்து பதில் வரவில்லை. நீங்கள் என்ன விரும்புகிறீர்கள் என்று இங்கே பதில் அனுப்புங்கள். | |

### `ask_day`

| Language | Text | OK? |
|---|---|---|
| English | Which day should we try again? You can choose today or one of the next 3 days, except Sunday. | |
| Hinglish | Dobara kis din aayein? Aaj ya agle 3 din mein se koi din chuniye, Sunday chhodkar. | |
| Hindi | हम दोबारा किस दिन आएँ? आज या अगले 3 दिनों में से कोई दिन चुनें, रविवार को छोड़कर। | |
| Tamil | மீண்டும் எந்த நாளில் வர வேண்டும்? இன்று அல்லது அடுத்த 3 நாட்களில் ஒரு நாளைத் தேர்ந்தெடுங்கள், ஞாயிறு தவிர. | |

### `ask_slot`

| Language | Text | OK? |
|---|---|---|
| English | Which time suits you: morning, afternoon or evening? | |
| Hinglish | Kaunsa time theek rahega: subah, dopahar ya shaam? | |
| Hindi | कौन सा समय ठीक रहेगा: सुबह, दोपहर या शाम? | |
| Tamil | எந்த நேரம் உங்களுக்கு வசதி: காலை, மதியம் அல்லது மாலை? | |

### `ask_day_invalid`

| Language | Text | OK? |
|---|---|---|
| English | {day_reason} Please choose one of these days: {dates}. | |
| Hinglish | {day_reason} In dinon mein se ek chuniye: {dates}. | |
| Hindi | {day_reason} कृपया इनमें से एक दिन चुनें: {dates}। | |
| Tamil | {day_reason} இந்த நாட்களில் ஒன்றைத் தேர்ந்தெடுங்கள்: {dates}. | |

### `ask_address`

| Language | Text | OK? |
|---|---|---|
| English | Please send the correct address: house or flat number and street, a nearby landmark, and the 6-digit pincode. | |
| Hinglish | Sahi address bhejiye: ghar ya flat number aur gali, paas ka koi landmark, aur 6 digit ka pincode. | |
| Hindi | कृपया सही पता भेजें: घर या फ़्लैट नंबर और गली, पास का कोई लैंडमार्क, और 6 अंकों का पिनकोड। | |
| Tamil | சரியான முகவரியை அனுப்புங்கள்: வீடு அல்லது பிளாட் எண் மற்றும் தெரு, அருகிலுள்ள ஒரு அடையாளம், 6 இலக்கப் பின்கோடு. | |

### `ask_address_missing`

| Language | Text | OK? |
|---|---|---|
| English | Please also send: {missing}. | |
| Hinglish | Yeh bhi bhejiye: {missing}. | |
| Hindi | कृपया यह भी भेजें: {missing}। | |
| Tamil | இதையும் அனுப்புங்கள்: {missing}. | |

### `offer_prepaid`

| Language | Text | OK? |
|---|---|---|
| English | Would you like to switch this order to online payment? The payment link comes from Dellivery. | |
| Hinglish | Kya aap is order ko online payment par switch karna chahenge? Payment link Dellivery se aayega. | |
| Hindi | क्या आप इस ऑर्डर का भुगतान ऑनलाइन करना चाहेंगे? भुगतान का लिंक डेलिवरी से आएगा। | |
| Tamil | இந்த ஆர்டரை ஆன்லைன் கட்டணத்திற்கு மாற்ற விரும்புகிறீர்களா? கட்டண இணைப்பு டெலிவரி நிறுவனத்திலிருந்து வரும். | |

### `offer_reattempt`

| Language | Text | OK? |
|---|---|---|
| English | We can try the delivery again. Which day should we come? | |
| Hinglish | Hum dobara delivery ki koshish kar sakte hain. Kis din aayein? | |
| Hindi | हम दोबारा डिलीवरी की कोशिश कर सकते हैं। हम किस दिन आएँ? | |
| Tamil | மீண்டும் டெலிவரி செய்ய முயற்சிக்கலாம். எந்த நாளில் வர வேண்டும்? | |

### `offer_address`

| Language | Text | OK? |
|---|---|---|
| English | We can correct the delivery address. Please send the house or flat number and street, a nearby landmark, and the 6-digit pincode. | |
| Hinglish | Hum delivery address theek kar sakte hain. Ghar ya flat number aur gali, paas ka koi landmark, aur 6 digit ka pincode bhejiye. | |
| Hindi | हम डिलीवरी का पता ठीक कर सकते हैं। कृपया घर या फ़्लैट नंबर और गली, पास का कोई लैंडमार्क, और 6 अंकों का पिनकोड भेजें। | |
| Tamil | டெலிவரி முகவரியைத் திருத்தலாம். வீடு அல்லது பிளாட் எண் மற்றும் தெரு, அருகிலுள்ள ஒரு அடையாளம், 6 இலக்கப் பின்கோடு ஆகியவற்றை அனுப்புங்கள். | |

### `ask_refusal_reason`

| Language | Text | OK? |
|---|---|---|
| English | Could you tell us why you did not accept the order? | |
| Hinglish | Aapne order accept kyun nahi kiya, bata sakte hain? | |
| Hindi | क्या आप बता सकते हैं कि आपने ऑर्डर क्यों नहीं लिया? | |
| Tamil | ஆர்டரை ஏன் ஏற்கவில்லை என்று சொல்ல முடியுமா? | |

### `refusal_options`

| Language | Text | OK? |
|---|---|---|
| English | What would you like us to do?<br>{options} | |
| Hinglish | Aap kya chahenge?<br>{options} | |
| Hindi | आप क्या चाहेंगे?<br>{options} | |
| Tamil | நாங்கள் என்ன செய்ய வேண்டும்?<br>{options} | |

### `ask_order`

| Language | Text | OK? |
|---|---|---|
| English | Is this your order, and are the details correct? | |
| Hinglish | Kya yeh aapka order hai, aur kya details sahi hain? | |
| Hindi | क्या यह आपका ऑर्डर है, और क्या जानकारी सही है? | |
| Tamil | இது உங்கள் ஆர்டரா, விவரங்கள் சரியா? | |

### `ask_what_wrong`

| Language | Text | OK? |
|---|---|---|
| English | Which part is not right: the address, the payment, or is it not your order? | |
| Hinglish | Kya sahi nahi hai: address, payment, ya yeh aapka order hi nahi hai? | |
| Hindi | क्या सही नहीं है: पता, भुगतान, या यह आपका ऑर्डर ही नहीं है? | |
| Tamil | எது சரியில்லை: முகவரியா, கட்டணமா, அல்லது இது உங்கள் ஆர்டரே இல்லையா? | |

### `ask_whose`

| Language | Text | OK? |
|---|---|---|
| English | Did we reach a wrong number, or is the number right but you did not place this order? | |
| Hinglish | Kya humne galat number par message kiya hai, ya number sahi hai lekin yeh order aapne nahi kiya tha? | |
| Hindi | क्या हमने ग़लत नंबर पर संदेश भेजा है, या नंबर सही है लेकिन यह ऑर्डर आपने नहीं किया था? | |
| Tamil | நாங்கள் தவறான எண்ணுக்குச் செய்தி அனுப்பிவிட்டோமா, அல்லது எண் சரிதான், ஆனால் இந்த ஆர்டரை நீங்கள் செய்யவில்லையா? | |

### `bad_pincode`

| Language | Text | OK? |
|---|---|---|
| English | {pincode_reason} Please send the 6-digit pincode. | |
| Hinglish | {pincode_reason} 6 digit ka pincode bhejiye. | |
| Hindi | {pincode_reason} कृपया 6 अंकों का पिनकोड भेजें। | |
| Tamil | {pincode_reason} 6 இலக்கப் பின்கோடை அனுப்புங்கள். | |

### `pincode_not_serviceable`

| Language | Text | OK? |
|---|---|---|
| English | We can't deliver to that pincode. Please send a different pincode. | |
| Hinglish | Is pincode par hum delivery nahi kar sakte. Koi doosra pincode bhejiye. | |
| Hindi | इस पिनकोड पर हम डिलीवरी नहीं कर सकते। कृपया कोई दूसरा पिनकोड भेजें। | |
| Tamil | அந்தப் பின்கோடுக்கு டெலிவரி செய்ய முடியாது. வேறு பின்கோடை அனுப்புங்கள். | |

### `pincode_check_retry`

| Language | Text | OK? |
|---|---|---|
| English | We couldn't check that pincode just now. Please send it again. | |
| Hinglish | Abhi yeh pincode check nahi ho paaya. Ek baar phir bhejiye. | |
| Hindi | अभी यह पिनकोड जाँचा नहीं जा सका। कृपया इसे दोबारा भेजें। | |
| Tamil | இப்போது அந்தப் பின்கோடைச் சரிபார்க்க முடியவில்லை. மீண்டும் அனுப்புங்கள். | |

### `confirm_reattempt`

| Language | Text | OK? |
|---|---|---|
| English | Please confirm: try the delivery again on {date}, {slot}. Reply yes or no. | |
| Hinglish | Confirm kijiye: {date} ko {slot} mein dobara delivery. haan ya nahi likhiye. | |
| Hindi | कृपया पुष्टि करें: {date}, {slot} को दोबारा डिलीवरी। हाँ या नहीं लिखें। | |
| Tamil | உறுதிப்படுத்துங்கள்: {date}, {slot} மீண்டும் டெலிவரி. ஆம் அல்லது இல்லை என்று பதில் அனுப்புங்கள். | |

### `confirm_address`

| Language | Text | OK? |
|---|---|---|
| English | Please confirm the new address: {address}<br>Reply yes or no. | |
| Hinglish | Naya address confirm kijiye: {address}<br>haan ya nahi likhiye. | |
| Hindi | कृपया नए पते की पुष्टि करें: {address}<br>हाँ या नहीं लिखें। | |
| Tamil | புதிய முகவரியை உறுதிப்படுத்துங்கள்: {address}<br>ஆம் அல்லது இல்லை என்று பதில் அனுப்புங்கள். | |

### `confirm_prepaid`

| Language | Text | OK? |
|---|---|---|
| English | Please confirm: switch this order to online payment? The payment link comes from Dellivery. Reply yes or no. | |
| Hinglish | Confirm kijiye: is order ko online payment par switch karein? Payment link Dellivery se aayega. haan ya nahi likhiye. | |
| Hindi | कृपया पुष्टि करें: इस ऑर्डर को ऑनलाइन भुगतान पर बदलें? भुगतान का लिंक डेलिवरी से आएगा। हाँ या नहीं लिखें। | |
| Tamil | உறுதிப்படுத்துங்கள்: இந்த ஆர்டரை ஆன்லைன் கட்டணத்திற்கு மாற்றலாமா? கட்டண இணைப்பு டெலிவரி நிறுவனத்திலிருந்து வரும். ஆம் அல்லது இல்லை என்று பதில் அனுப்புங்கள். | |

### `confirm_cancel`

| Language | Text | OK? |
|---|---|---|
| English | Please confirm: cancel the order and return it? Reply yes or no. | |
| Hinglish | Confirm kijiye: order cancel karke wapas bhej dein? haan ya nahi likhiye. | |
| Hindi | कृपया पुष्टि करें: ऑर्डर रद्द करके वापस भेज दें? हाँ या नहीं लिखें। | |
| Tamil | உறுதிப்படுத்துங்கள்: ஆர்டரை ரத்து செய்து திருப்பி அனுப்பலாமா? ஆம் அல்லது இல்லை என்று பதில் அனுப்புங்கள். | |

### `booking_confirmed`

| Language | Text | OK? |
|---|---|---|
| English | Done. A new delivery attempt is booked for {date}, {slot}. | |
| Hinglish | Ho gaya. {date} ko {slot} mein dobara delivery book ho gayi hai. | |
| Hindi | हो गया। {date}, {slot} के लिए दोबारा डिलीवरी बुक हो गई है। | |
| Tamil | முடிந்தது. {date}, {slot} நேரத்திற்கு மீண்டும் டெலிவரி பதிவு செய்யப்பட்டுள்ளது. | |

### `address_updated`

| Language | Text | OK? |
|---|---|---|
| English | Done. The delivery address is updated. Dellivery will arrange the next delivery attempt. | |
| Hinglish | Ho gaya. Delivery address update ho gaya hai. Agli delivery ki koshish Dellivery arrange karega. | |
| Hindi | हो गया। डिलीवरी का पता बदल दिया गया है। अगली डिलीवरी की कोशिश की व्यवस्था डेलिवरी करेगी। | |
| Tamil | முடிந்தது. டெலிவரி முகவரி மாற்றப்பட்டது. அடுத்த டெலிவரி முயற்சியை டெலிவரி நிறுவனம் ஏற்பாடு செய்யும். | |

### `prepaid_switched`

| Language | Text | OK? |
|---|---|---|
| English | Done. The order is switched to online payment. The payment link comes from Dellivery. | |
| Hinglish | Ho gaya. Order online payment par switch ho gaya hai. Payment link Dellivery se aayega. | |
| Hindi | हो गया। ऑर्डर ऑनलाइन भुगतान पर बदल दिया गया है। भुगतान का लिंक डेलिवरी से आएगा। | |
| Tamil | முடிந்தது. ஆர்டர் ஆன்லைன் கட்டணத்திற்கு மாற்றப்பட்டது. கட்டண இணைப்பு டெலிவரி நிறுவனத்திலிருந்து வரும். | |

### `rto_confirmed`

| Language | Text | OK? |
|---|---|---|
| English | Done. The order is cancelled and will be returned. | |
| Hinglish | Ho gaya. Order cancel ho gaya hai aur wapas bhej diya jaayega. | |
| Hindi | हो गया। ऑर्डर रद्द कर दिया गया है और वापस भेज दिया जाएगा। | |
| Tamil | முடிந்தது. ஆர்டர் ரத்து செய்யப்பட்டது, அது திருப்பி அனுப்பப்படும். | |

### `write_pending_notice`

| Language | Text | OK? |
|---|---|---|
| English | We are still confirming your request. It is not confirmed yet. | |
| Hinglish | Aapki request abhi confirm ho rahi hai. Abhi confirm nahi hui hai. | |
| Hindi | आपके अनुरोध की पुष्टि अभी हो रही है। अभी पुष्टि नहीं हुई है। | |
| Tamil | உங்கள் கோரிக்கை இன்னும் உறுதிப்படுத்தப்பட்டு வருகிறது. இன்னும் உறுதியாகவில்லை. | |

### `decline_discount`

| Language | Text | OK? |
|---|---|---|
| English | Sorry, we can't offer a discount or a refund. | |
| Hinglish | Maaf kijiye, hum koi discount ya refund nahi de sakte. | |
| Hindi | माफ़ कीजिए, हम कोई छूट या रिफंड नहीं दे सकते। | |
| Tamil | மன்னிக்கவும், தள்ளுபடி அல்லது பணத்தைத் திரும்பத் தர இயலாது. | |

### `steer_back`

| Language | Text | OK? |
|---|---|---|
| English | I can only help with this delivery. | |
| Hinglish | Main sirf is delivery mein madad kar sakta hoon. | |
| Hindi | मैं सिर्फ़ इस डिलीवरी में मदद कर सकता हूँ। | |
| Tamil | இந்த டெலிவரி தொடர்பாக மட்டுமே என்னால் உதவ முடியும். | |

### `no_clear_reason`

The answer to "why was it not delivered?" when we don't know (SD-62).

| Language | Text | OK? |
|---|---|---|
| English | Sorry, we don't have a clear reason why the order was not delivered. | |
| Hinglish | Maaf kijiye, delivery kyun nahi ho paayi, iski saaf wajah hamare paas nahi hai. | |
| Hindi | माफ़ कीजिए, डिलीवरी क्यों नहीं हो पाई, इसकी साफ़ वजह हमारे पास नहीं है। | |
| Tamil | மன்னிக்கவும், டெலிவரி ஏன் நடக்கவில்லை என்பதற்குத் தெளிவான காரணம் எங்களிடம் இல்லை. | |

### `clarify`

| Language | Text | OK? |
|---|---|---|
| English | Sorry, I didn't understand that. | |
| Hinglish | Maaf kijiye, samajh nahi aaya. | |
| Hindi | माफ़ कीजिए, यह समझ नहीं आया। | |
| Tamil | மன்னிக்கவும், புரியவில்லை. | |

### `ask_text_only`

| Language | Text | OK? |
|---|---|---|
| English | Please reply with a text message. I can't read photos, audio or stickers. | |
| Hinglish | Text message mein reply kijiye. Main photo, audio ya sticker nahi padh sakta. | |
| Hindi | कृपया लिखकर जवाब दें। मैं फ़ोटो, ऑडियो या स्टिकर नहीं पढ़ सकता। | |
| Tamil | தயவுசெய்து எழுத்தில் பதில் அனுப்புங்கள். புகைப்படம், ஆடியோ அல்லது ஸ்டிக்கரை என்னால் படிக்க முடியாது. | |

### `stop_confirm`

| Language | Text | OK? |
|---|---|---|
| English | Done. We will not send you any more messages. | |
| Hinglish | Theek hai. Ab hum aapko koi message nahi bhejenge. | |
| Hindi | ठीक है। अब हम आपको कोई संदेश नहीं भेजेंगे। | |
| Tamil | சரி. இனி உங்களுக்கு எந்தச் செய்தியும் அனுப்ப மாட்டோம். | |

### `abuse_close`

| Language | Text | OK? |
|---|---|---|
| English | I am ending this chat. If you need help with your delivery, contact {ops_contact}. | |
| Hinglish | Main yeh chat band kar raha hoon. Delivery mein madad chahiye to {ops_contact} par contact kijiye. | |
| Hindi | मैं यह चैट बंद कर रहा हूँ। डिलीवरी में मदद चाहिए तो {ops_contact} पर संपर्क करें। | |
| Tamil | இந்த உரையாடலை முடிக்கிறேன். டெலிவரிக்கு உதவி தேவைப்பட்டால் {ops_contact} என்ற எண்ணைத் தொடர்பு கொள்ளுங்கள். | |

### `off_topic_close`

Sent on the third off-topic message in a row (SD-61).

| Language | Text | OK? |
|---|---|---|
| English | I can only help with this delivery, so I am closing this chat now. If you need help with the delivery, please contact {ops_contact}. | |
| Hinglish | Main sirf is delivery mein madad kar sakta hoon, isliye ab yeh chat band kar raha hoon. Delivery mein madad chahiye to {ops_contact} par contact kijiye. | |
| Hindi | मैं सिर्फ़ इस डिलीवरी में मदद कर सकता हूँ, इसलिए अब यह चैट बंद कर रहा हूँ। डिलीवरी में मदद चाहिए तो कृपया {ops_contact} पर संपर्क करें। | |
| Tamil | இந்த டெலிவரி தொடர்பாக மட்டுமே என்னால் உதவ முடியும், அதனால் இந்த உரையாடலை இப்போது முடிக்கிறேன். டெலிவரிக்கு உதவி தேவைப்பட்டால் {ops_contact} என்ற எண்ணைத் தொடர்பு கொள்ளுங்கள். | |

### `handover_notice`

| Language | Text | OK? |
|---|---|---|
| English | I have passed this to our team. A team member will contact you. You can also reach us at {ops_contact}. | |
| Hinglish | Maine yeh hamari team ko de diya hai. Team ka koi member aapse contact karega. Aap {ops_contact} par bhi baat kar sakte hain. | |
| Hindi | मैंने यह मामला हमारी टीम को सौंप दिया है। टीम का कोई सदस्य आपसे संपर्क करेगा। आप {ops_contact} पर भी संपर्क कर सकते हैं। | |
| Tamil | இதை எங்கள் குழுவிடம் ஒப்படைத்துள்ளேன். குழு உறுப்பினர் ஒருவர் உங்களைத் தொடர்பு கொள்வார். {ops_contact} என்ற எண்ணிலும் எங்களைத் தொடர்பு கொள்ளலாம். | |

### `wrong_number_notice`

Goes to a stranger, so it must not promise that anybody will contact them (SD-62).

| Language | Text | OK? |
|---|---|---|
| English | Thank you for telling us, and sorry for the trouble. Our team has been told. You can ignore this chat. | |
| Hinglish | Batane ke liye dhanyavaad, aur pareshani ke liye maaf kijiye. Hamari team ko bata diya gaya hai. Aap is chat ko ignore kar sakte hain. | |
| Hindi | बताने के लिए धन्यवाद, और परेशानी के लिए माफ़ कीजिए। हमारी टीम को बता दिया गया है। आप इस चैट को अनदेखा कर सकते हैं। | |
| Tamil | தெரிவித்ததற்கு நன்றி, சிரமத்திற்கு மன்னிக்கவும். எங்கள் குழுவிடம் தெரிவிக்கப்பட்டுள்ளது. இந்த உரையாடலை நீங்கள் பொருட்படுத்த வேண்டாம். | |

### `booking_stands`

| Language | Text | OK? |
|---|---|---|
| English | What was confirmed earlier stays as it is. It can't be changed in this chat. For help, contact {ops_contact}. | |
| Hinglish | Pehle jo confirm hua tha, wahi rahega. Is chat mein use badla nahi ja sakta. Madad ke liye {ops_contact} par contact kijiye. | |
| Hindi | पहले जिसकी पुष्टि हुई थी, वही रहेगा। इस चैट में उसे बदला नहीं जा सकता। मदद के लिए {ops_contact} पर संपर्क करें। | |
| Tamil | முன்பு உறுதிப்படுத்தப்பட்டது அப்படியே இருக்கும். இந்த உரையாடலில் அதை மாற்ற முடியாது. உதவிக்கு {ops_contact} என்ற எண்ணைத் தொடர்பு கொள்ளுங்கள். | |

### `rto_override`

Sent when an RTO from the TMS side overrides a re-attempt the customer asked for (SD-53).

| Language | Text | OK? |
|---|---|---|
| English | Your order is being returned to the seller; for help contact {ops_contact}. | |
| Hinglish | Aapka order seller ko wapas bheja ja raha hai; madad ke liye {ops_contact} par contact kijiye. | |
| Hindi | आपका ऑर्डर विक्रेता को वापस भेजा जा रहा है; मदद के लिए {ops_contact} पर संपर्क करें। | |
| Tamil | உங்கள் ஆர்டர் விற்பனையாளருக்குத் திருப்பி அனுப்பப்படுகிறது; உதவிக்கு {ops_contact} என்ற எண்ணைத் தொடர்பு கொள்ளுங்கள். | |

### `fallback_safe`

| Language | Text | OK? |
|---|---|---|
| English | Sorry, something went wrong on our side. Please send your reply again. | |
| Hinglish | Maaf kijiye, hamari taraf se kuch gadbad hui. Apna reply dobara bhejiye. | |
| Hindi | माफ़ कीजिए, हमारी तरफ़ से कोई गड़बड़ी हुई। कृपया अपना जवाब दोबारा भेजें। | |
| Tamil | மன்னிக்கவும், எங்கள் பக்கத்தில் ஏதோ தவறு ஏற்பட்டது. உங்கள் பதிலை மீண்டும் அனுப்புங்கள். | |

### `condolence`

| Language | Text | OK? |
|---|---|---|
| English | We are very sorry for your loss. Our team will take care of this order. If you need anything, please contact {ops_contact}. | |
| Hinglish | Yeh sunkar humein bahut dukh hua. Is order ko hamari team dekh legi. Kuch bhi zaroorat ho to {ops_contact} par contact kijiye. | |
| Hindi | यह सुनकर हमें बहुत दुख हुआ। इस ऑर्डर को हमारी टीम देख लेगी। कोई भी ज़रूरत हो तो कृपया {ops_contact} पर संपर्क करें। | |
| Tamil | இதைக் கேட்டு மிகவும் வருந்துகிறோம். இந்த ஆர்டரை எங்கள் குழு கவனித்துக்கொள்ளும். ஏதேனும் தேவை என்றால் {ops_contact} என்ற எண்ணைத் தொடர்பு கொள்ளுங்கள். | |

### `received_notice`

| Language | Text | OK? |
|---|---|---|
| English | Thank you for telling us. Our team will check our records. You can also reach us at {ops_contact}. | |
| Hinglish | Batane ke liye dhanyavaad. Hamari team record check karegi. Aap {ops_contact} par bhi baat kar sakte hain. | |
| Hindi | बताने के लिए धन्यवाद। हमारी टीम रिकॉर्ड जाँचेगी। आप {ops_contact} पर भी संपर्क कर सकते हैं। | |
| Tamil | தெரிவித்ததற்கு நன்றி. எங்கள் குழு பதிவுகளைச் சரிபார்க்கும். {ops_contact} என்ற எண்ணிலும் எங்களைத் தொடர்பு கொள்ளலாம். | |

### `other_parcel_notice`

| Language | Text | OK? |
|---|---|---|
| English | Your other parcel has its own chat. Please reply there for it. | |
| Hinglish | Aapke doosre parcel ki alag chat hai. Uske liye wahin reply kijiye. | |
| Hindi | आपके दूसरे पार्सल की अलग चैट है। उसके लिए वहीं जवाब दें। | |
| Tamil | உங்கள் மற்ற பார்சலுக்குத் தனி உரையாடல் உள்ளது. அதற்கு அங்கே பதில் அனுப்புங்கள். | |

### `day_not_chosen`

| Language | Text | OK? |
|---|---|---|
| English | With a new address, the delivery day can't be chosen here. | |
| Hinglish | Naye address ke saath delivery ka din yahan nahi chuna ja sakta. | |
| Hindi | नए पते के साथ डिलीवरी का दिन यहाँ नहीं चुना जा सकता। | |
| Tamil | புதிய முகவரி கொடுக்கும்போது, டெலிவரி நாளை இங்கே தேர்வு செய்ய முடியாது. | |

## Words filled into messages

| Group | Value | English | Hinglish | Hindi | Tamil | OK? |
|---|---|---|---|---|---|---|
| greeting | neutral | Hello! | Namaste! | नमस्ते! | வணக்கம்! | |
| greeting | warm | Hi there! | Hello ji! | नमस्ते जी! | வணக்கம், நலமா! | |
| greeting | formal | Dear customer, | Aadarniya grahak, | आदरणीय ग्राहक, | அன்புள்ள வாடிக்கையாளரே, | |
| slot | morning | morning | subah | सुबह | காலை | |
| slot | afternoon | afternoon | dopahar | दोपहर | மதியம் | |
| slot | evening | evening | shaam | शाम | மாலை | |
| day_reason | past | That day has already passed. | Woh din nikal chuka hai. | वह दिन निकल चुका है। | அந்த நாள் ஏற்கனவே கடந்துவிட்டது. | |
| day_reason | beyond_window | We can only book today or one of the next 3 days. | Hum sirf aaj ya agle 3 din mein se koi din book kar sakte hain. | हम सिर्फ़ आज या अगले 3 दिनों में से कोई दिन बुक कर सकते हैं। | இன்று அல்லது அடுத்த 3 நாட்களில் ஒரு நாளை மட்டுமே பதிவு செய்ய முடியும். | |
| day_reason | sunday | We can't book a delivery on a Sunday. | Sunday ko delivery book nahi ho sakti. | रविवार को डिलीवरी बुक नहीं हो सकती। | ஞாயிற்றுக்கிழமை டெலிவரி பதிவு செய்ய முடியாது. | |
| day_reason | slot_passed | That time today has already passed. | Aaj ka woh time nikal chuka hai. | आज का वह समय निकल चुका है। | இன்று அந்த நேரம் ஏற்கனவே கடந்துவிட்டது. | |
| day_reason | ambiguous | I couldn't tell which day you meant. | Aap kaunsa din keh rahe hain, yeh samajh nahi aaya. | आप कौन सा दिन कह रहे हैं, यह समझ नहीं आया। | நீங்கள் எந்த நாளைக் குறிப்பிடுகிறீர்கள் என்று புரியவில்லை. | |
| day_reason | tms | That day or time could not be booked. | Woh din ya time book nahi ho paaya. | वह दिन या समय बुक नहीं हो पाया। | அந்த நாள் அல்லது நேரத்தைப் பதிவு செய்ய முடியவில்லை. | |
| pincode_reason | too_short | That pincode has fewer than 6 digits. | Is pincode mein 6 se kam digits hain. | इस पिनकोड में 6 से कम अंक हैं। | இந்தப் பின்கோடில் 6 இலக்கங்களுக்குக் குறைவாக உள்ளது. | |
| pincode_reason | too_long | That pincode has more than 6 digits. | Is pincode mein 6 se zyada digits hain. | इस पिनकोड में 6 से ज़्यादा अंक हैं। | இந்தப் பின்கோடில் 6 இலக்கங்களுக்கு அதிகமாக உள்ளது. | |
| pincode_reason | leading_zero | A pincode can't start with 0. | Pincode 0 se shuru nahi hota. | पिनकोड 0 से शुरू नहीं होता। | பின்கோடு 0 இல் தொடங்காது. | |
| pincode_reason | not_digits | A pincode has digits only. | Pincode mein sirf digits hote hain. | पिनकोड में सिर्फ़ अंक होते हैं। | பின்கோடில் எண்கள் மட்டுமே இருக்கும். | |
| pincode_reason | unknown | We couldn't find that pincode. | Yeh pincode nahi mila. | यह पिनकोड नहीं मिला। | இந்தப் பின்கோடு கிடைக்கவில்லை. | |
| missing | line1 | house or flat number and street | ghar ya flat number aur gali | घर या फ़्लैट नंबर और गली | வீடு அல்லது பிளாட் எண் மற்றும் தெரு | |
| missing | landmark | a nearby landmark | paas ka koi landmark | पास का कोई लैंडमार्क | அருகிலுள்ள ஒரு அடையாளம் | |
| missing | pincode | the 6-digit pincode | 6 digit ka pincode | 6 अंकों का पिनकोड | 6 இலக்கப் பின்கோடு | |
| fix | reattempt | Try the delivery again on another day | Kisi aur din dobara delivery | किसी और दिन दोबारा डिलीवरी | வேறொரு நாளில் மீண்டும் டெலிவரி | |
| fix | address | Correct the delivery address | Delivery address theek karna | डिलीवरी का पता ठीक करना | டெலிவரி முகவரியைத் திருத்துதல் | |
| fix | prepaid | Switch to online payment | Online payment par switch karna | ऑनलाइन भुगतान पर बदलना | ஆன்லைன் கட்டணத்திற்கு மாறுதல் | |
| fix | cancel | Cancel the order | Order cancel karna | ऑर्डर रद्द करना | ஆர்டரை ரத்து செய்தல் | |
| payment | cod | cash on delivery | cash on delivery | डिलीवरी पर नकद | டெலிவரியின் போது பணம் | |
| payment | prepaid | online payment | online payment | ऑनलाइन भुगतान | ஆன்லைன் கட்டணம் | |
| items | more | +{count} more | +{count} aur | +{count} और | மேலும் {count} | |
| weekdays | 1 | Mon | Mon | सोमवार | திங்கள் | |
| weekdays | 2 | Tue | Tue | मंगलवार | செவ்வாய் | |
| weekdays | 3 | Wed | Wed | बुधवार | புதன் | |
| weekdays | 4 | Thu | Thu | गुरुवार | வியாழன் | |
| weekdays | 5 | Fri | Fri | शुक्रवार | வெள்ளி | |
| weekdays | 6 | Sat | Sat | शनिवार | சனி | |
| weekdays | 7 | Sun | Sun | रविवार | ஞாயிறு | |
| months | 1 | Jan | Jan | जनवरी | ஜனவரி | |
| months | 2 | Feb | Feb | फ़रवरी | பிப்ரவரி | |
| months | 3 | Mar | Mar | मार्च | மார்ச் | |
| months | 4 | Apr | Apr | अप्रैल | ஏப்ரல் | |
| months | 5 | May | May | मई | மே | |
| months | 6 | Jun | Jun | जून | ஜூன் | |
| months | 7 | Jul | Jul | जुलाई | ஜூலை | |
| months | 8 | Aug | Aug | अगस्त | ஆகஸ்ட் | |
| months | 9 | Sep | Sep | सितंबर | செப்டம்பர் | |
| months | 10 | Oct | Oct | अक्टूबर | அக்டோபர் | |
| months | 11 | Nov | Nov | नवंबर | நவம்பர் | |
| months | 12 | Dec | Dec | दिसंबर | டிசம்பர் | |

## Words that block a desk message (SD-24)

Source: `app/outbound/promise_terms.yaml`. Please say which promise phrasings are missing, and which entries would block harmless text.

- Whole words: `free delivery`, `free shipping`, `free of charge`, `free of cost`, `delivery free`, `delivery is free`, `for free`, `free mein`, `free me`, `free hai`, `money back`, `no charge`, `no extra charge`, `paisa wapas`, `paise wapas`, `paisa vapas`, `paise vapas`, `paise lauta`, `paisa lauta`, `chhoot`, `chhut`, `muft`, `charge maaf`, `charges maaf`
- Matched anywhere: छूट, रिफंड, रिफ़ंड, रीफंड, डिस्काउंट, कैशबैक, कैश बैक, वाउचर, कूपन, मुफ्त, फ्री डिल, फ्री में, पैसे वापस, पैसा वापस, पैसे लौटा, शुल्क माफ, चार्ज माफ, தள்ளுபடி, ரீஃபண்ட், ரிஃபண்ட், ரீபண்ட், ரிபண்ட், டிஸ்கவுண்ட், கேஷ்பேக், கூப்பன், வவுச்சர், இலவச, ஃப்ரீ, பணத்தைத் திரும்ப, பணத்தை திரும்ப, பணம் திரும்ப, பணத்தைத் திருப்பி, பணத்தை திருப்பி, பணம் திருப்பி, கட்டணம் தள்ளு
- Also: a number followed by a percent sign or word; `discount`, `refund`, `cashback`, `waive`, `voucher`, `coupon`, `reimburse`, `compensat` with any ending; `% off`.
