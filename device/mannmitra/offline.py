"""Simple replies when the online AI is not available: a few key words, no real conversation.

The point is safety and kindness, not cleverness: a student in crisis must still get the helpline
and the offer to inform their trusted contact.
"""
from __future__ import annotations

import re

_CRISIS = (r"\b(suicide|kill myself|end my life|want to die|don'?t want to live|hurt myself|harm myself)\b"
           r"|आत्महत्या|मर जाना|मरना चाहत|जीना नहीं|मरायचं|मरायचे|जगायचं नाही|जगायचे नाही|जीव द्या")
_NOT_HAPPY = r"\b(not|never|isn't|don't feel|no longer) (\w+ )?(happy|good|great|excited)\b|खुश नहीं|आनंदी नाही"
_WORDS = [
    ("stressed", r"\b(stress\w*|anxious|anxiety|worried|worry|tension|tensed|nervous|pressure|scared|afraid)\b"
                 r"|तनाव|टेंशन|चिंता|घबरा|डर|ताण|काळजी|भीती"),
    ("sad", r"\b(sad|upset|cry\w*|lonely|alone|depress\w*|unhappy|hurt|heartbroken)\b"
            r"|दुखी|उदास|अकेला|अकेली|रोना|रो रह|दुःख|एकट|रड|वाईट वाट"),
    ("happy", r"\b(happy|glad|excited|great|wonderful|awesome|good marks|passed)\b|खुश|मज़ा|आनंद|मस्त"),
]

_REPLIES = {
    "crisis": {
        "en": "I'm really worried about you, and you are not alone. Please call Tele-MANAS on 14416 now, it is free. Shall I inform your trusted contact?",
        "hi": "मुझे आपकी बहुत चिंता है, आप अकेले नहीं हैं। कृपया अभी 14416 पर टेली मानस को फ़ोन करें, यह मुफ़्त है। क्या मैं आपके भरोसेमंद व्यक्ति को बता दूँ?",
        "mr": "मला तुमची खूप काळजी वाटते, तुम्ही एकटे नाही. कृपया आत्ता 14416 वर टेली मानसला फोन करा, तो मोफत आहे. मी तुमच्या विश्वासू व्यक्तीला कळवू का?",
    },
    "stressed": {
        "en": "That sounds stressful. Take one slow, deep breath with me. Then pick just one small thing to do first.",
        "hi": "यह तनाव भरा लग रहा है। मेरे साथ एक धीमी, गहरी साँस लीजिए। फिर बस एक छोटा काम पहले चुनिए।",
        "mr": "हे ताणाचं वाटतंय. माझ्यासोबत एक हळू, खोल श्वास घ्या. मग फक्त एक छोटं काम आधी निवडा.",
    },
    "sad": {
        "en": "I'm sorry you're feeling low. I'm here with you. Talking to a friend or someone at home may help today.",
        "hi": "मुझे दुख है कि आप उदास हैं। मैं आपके साथ हूँ। आज किसी दोस्त या घर वालों से बात करना अच्छा रहेगा।",
        "mr": "तुम्हाला वाईट वाटतंय हे ऐकून मला वाईट वाटलं. मी तुमच्यासोबत आहे. आज मित्राशी किंवा घरच्यांशी बोला.",
    },
    "happy": {
        "en": "That's wonderful! I'm so happy for you.",
        "hi": "यह तो बहुत बढ़िया है! मैं आपके लिए बहुत खुश हूँ।",
        "mr": "हे तर खूपच छान! मला तुमच्यासाठी खूप आनंद झाला.",
    },
    "neutral": {
        "en": "I can't reach my online brain right now, so I can only give short answers. Please try again a little later. If you need help, say emergency.",
        "hi": "अभी मैं अपने ऑनलाइन दिमाग से नहीं जुड़ पा रहा हूँ। कृपया थोड़ी देर बाद फिर कोशिश करें। मदद चाहिए तो इमरजेंसी बोलिए।",
        "mr": "आत्ता मला ऑनलाइन मदत मिळत नाही. कृपया थोड्या वेळाने पुन्हा प्रयत्न करा. मदत हवी असेल तर इमर्जन्सी म्हणा.",
    },
}


def guess_emotion(text: str) -> str:
    if re.search(_CRISIS, text, re.I):
        return "crisis"
    if re.search(_NOT_HAPPY, text, re.I):
        return "sad"
    for emotion, pattern in _WORDS:
        if re.search(pattern, text, re.I):
            return emotion
    return "neutral"


def offline_reply(text: str, lang: str) -> dict:
    """Same shape as the AI's reply."""
    emotion = guess_emotion(text)
    replies = _REPLIES[emotion]
    return {"reply": replies.get(lang) or replies["en"], "language": lang, "emotion": emotion,
            "expression": "caring" if emotion in ("sad", "stressed", "crisis") else emotion,
            "intent": "crisis" if emotion == "crisis" else "chat", "alert": False}
