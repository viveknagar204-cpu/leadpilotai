"""Personalised, factual message generation in en/hi/fr/es. Every message is built from observed evidence only;
if there is no observation we refuse rather than send a generic pitch. Add a language by adding a dict entry."""
from app.services import agents as ag
from app.services.llm import is_safe_copy

LANGS = ["en", "hi", "fr", "es"]
KINDS = {  # kind -> (channel family, service hint)
    "email_professional": ("email", None), "email_short_intro": ("email", None),
    "proposal_website": ("email", "website_development"), "proposal_automation": ("email", "business_process_automation"),
    "proposal_chatbot": ("email", "ai_chatbot"), "proposal_crm": ("email", "crm_development"),
    "proposal_mobile_app": ("email", "mobile_app_development"), "follow_up": ("email", None),
    "linkedin_connect": ("linkedin", None), "linkedin_follow_up": ("linkedin", None),
}
LINKEDIN_CONNECT_LIMIT = 300

# Observation sentences, phrased as what we saw on the pages we reviewed (never as a claim of loss).
OBS = {
    "en": {"website_missing": "we could not find an official website for {name}",
           "website_unreachable": "the website we have on record for {name} could not be reached when we checked",
           "mobile_viewport": "the homepage did not appear to have a mobile-friendly layout setting",
           "https": "the website was served without HTTPS",
           "online_booking": "an online appointment booking option was not visible on the pages we reviewed",
           "chat_widget": "a chat or assistant option was not visible on the pages we reviewed",
           "crm_tracking": "we did not see any customer-follow-up tooling on the pages we reviewed",
           "ecommerce": "an online shop was not visible on the pages we reviewed",
           "app_store_links": "we did not see a link to a mobile app on the pages we reviewed",
           "faq_content": "you have FAQ content that could answer common questions automatically",
           "whatsapp_link": "customers are invited to reach you on WhatsApp",
           "stale_site": "the website footer suggests it has not been updated in a few years",
           "performance": "the homepage loaded more slowly than we would expect"},
    "hi": {"website_missing": "हमें {name} की कोई आधिकारिक वेबसाइट नहीं मिली",
           "website_unreachable": "{name} की वेबसाइट, जो हमारे रिकॉर्ड में है, जाँचते समय खुल नहीं पाई",
           "mobile_viewport": "होमपेज पर मोबाइल-अनुकूल लेआउट की सेटिंग नहीं दिखी",
           "https": "वेबसाइट HTTPS के बिना चल रही थी",
           "online_booking": "देखे गए पेजों पर ऑनलाइन अपॉइंटमेंट बुकिंग का विकल्प दिखाई नहीं दिया",
           "chat_widget": "देखे गए पेजों पर चैट या सहायक का विकल्प दिखाई नहीं दिया",
           "crm_tracking": "देखे गए पेजों पर ग्राहक फॉलो-अप का कोई टूल दिखाई नहीं दिया",
           "ecommerce": "देखे गए पेजों पर ऑनलाइन दुकान दिखाई नहीं दी",
           "app_store_links": "देखे गए पेजों पर मोबाइल ऐप का लिंक दिखाई नहीं दिया",
           "faq_content": "आपके पास FAQ सामग्री है जिससे सामान्य सवालों के जवाब अपने-आप दिए जा सकते हैं",
           "whatsapp_link": "ग्राहकों को WhatsApp पर संपर्क करने के लिए कहा गया है",
           "stale_site": "वेबसाइट के फ़ुटर से लगता है कि उसे कई वर्षों से अपडेट नहीं किया गया",
           "performance": "होमपेज अपेक्षा से धीमा खुला"},
    "fr": {"website_missing": "nous n'avons pas trouvé de site web officiel pour {name}",
           "website_unreachable": "le site web que nous avons au dossier pour {name} était inaccessible lors de notre vérification",
           "mobile_viewport": "la page d'accueil ne semblait pas avoir de réglage d'affichage adapté aux mobiles",
           "https": "le site était servi sans HTTPS",
           "online_booking": "une option de réservation de rendez-vous en ligne n'était pas visible sur les pages examinées",
           "chat_widget": "une option de chat ou d'assistant n'était pas visible sur les pages examinées",
           "crm_tracking": "nous n'avons vu aucun outil de suivi client sur les pages examinées",
           "ecommerce": "une boutique en ligne n'était pas visible sur les pages examinées",
           "app_store_links": "nous n'avons pas vu de lien vers une application mobile sur les pages examinées",
           "faq_content": "votre contenu FAQ pourrait répondre automatiquement aux questions courantes",
           "whatsapp_link": "vos clients sont invités à vous contacter sur WhatsApp",
           "stale_site": "le pied de page du site laisse penser qu'il n'a pas été mis à jour depuis quelques années",
           "performance": "la page d'accueil s'est chargée plus lentement que prévu"},
    "es": {"website_missing": "no encontramos un sitio web oficial de {name}",
           "website_unreachable": "el sitio web que tenemos registrado para {name} no estaba accesible cuando lo revisamos",
           "mobile_viewport": "la página de inicio no parecía tener una configuración adaptada a móviles",
           "https": "el sitio se servía sin HTTPS",
           "online_booking": "no vimos una opción de reserva de citas en línea en las páginas que revisamos",
           "chat_widget": "no vimos una opción de chat o asistente en las páginas que revisamos",
           "crm_tracking": "no vimos herramientas de seguimiento de clientes en las páginas que revisamos",
           "ecommerce": "no vimos una tienda en línea en las páginas que revisamos",
           "app_store_links": "no vimos un enlace a una aplicación móvil en las páginas que revisamos",
           "faq_content": "su contenido de preguntas frecuentes podría responder automáticamente a consultas comunes",
           "whatsapp_link": "se invita a los clientes a contactarlos por WhatsApp",
           "stale_site": "el pie de página del sitio sugiere que no se ha actualizado en algunos años",
           "performance": "la página de inicio cargó más lento de lo esperado"},
}
SERVICE_NAMES = {
    "en": ag.SERVICES,
    "hi": {"website_development": "वेबसाइट विकास", "ecommerce_development": "ई-कॉमर्स विकास", "business_process_automation": "व्यावसायिक प्रक्रिया ऑटोमेशन",
           "ai_chatbot": "AI चैटबॉट", "ai_agent_development": "AI एजेंट", "crm_development": "CRM विकास", "mobile_app_development": "मोबाइल ऐप विकास",
           "api_integration": "API इंटीग्रेशन", "custom_software": "कस्टम सॉफ़्टवेयर", "digital_transformation": "डिजिटल परिवर्तन"},
    "fr": {"website_development": "développement de site web", "ecommerce_development": "développement e-commerce", "business_process_automation": "automatisation des processus",
           "ai_chatbot": "chatbot IA", "ai_agent_development": "agents IA", "crm_development": "développement CRM", "mobile_app_development": "applications mobiles",
           "api_integration": "intégration d'API", "custom_software": "logiciel sur mesure", "digital_transformation": "transformation numérique"},
    "es": {"website_development": "desarrollo web", "ecommerce_development": "desarrollo de comercio electrónico", "business_process_automation": "automatización de procesos",
           "ai_chatbot": "chatbots con IA", "ai_agent_development": "agentes de IA", "crm_development": "desarrollo de CRM", "mobile_app_development": "aplicaciones móviles",
           "api_integration": "integración de API", "custom_software": "software a medida", "digital_transformation": "transformación digital"},
}
# T[lang][kind] -> (subject, body). Placeholders: {name} {obs} {service} {sender} {company}. {greet}/{close} depend on tone.
T = {
    "en": {
        "email_professional": ("A note about {name}", "{greet}\n\nI'm {sender} from {company}. While reviewing {name}'s public web presence, we noticed that {obs}.\n\nWe help businesses with {service}, and it may be relevant here. I may be missing context, so could I ask how this is handled today?\n\nIf a short call would be useful, I'd be glad to arrange one. If not, no problem at all.\n\n{close}\n{sender}"),
        "email_short_intro": ("Quick question for {name}", "{greet}\n\nWe noticed that {obs}. {company} works on {service}. Is that something you're looking at?\n\n{close}\n{sender}"),
        "follow_up": ("Following up: {name}", "{greet}\n\nA brief follow-up on my earlier note. We had noticed that {obs}. Happy to share a few thoughts on {service} if useful, and equally happy to leave it there.\n\n{close}\n{sender}"),
        "linkedin_connect": (None, "Hi, I'm {sender} at {company}. We noticed that {obs}, and we work on {service}. Would be glad to connect."),
        "linkedin_follow_up": (None, "Thanks for connecting. As mentioned, we noticed that {obs}. If {service} is on your radar, I'd be glad to share ideas. No pressure either way."),
    },
    "hi": {
        "email_professional": ("{name} के बारे में एक संदेश", "{greet}\n\nमैं {company} से {sender} हूँ। {name} की सार्वजनिक वेब उपस्थिति देखते समय हमने पाया कि {obs}।\n\nहम {service} में व्यवसायों की मदद करते हैं और यह यहाँ प्रासंगिक हो सकता है। संभव है मेरे पास पूरी जानकारी न हो, इसलिए क्या आप बता सकते हैं कि अभी यह कैसे संभाला जाता है?\n\nयदि एक छोटी कॉल उपयोगी हो तो मैं व्यवस्था कर दूँगा/दूँगी। यदि नहीं, तो कोई बात नहीं।\n\n{close}\n{sender}"),
        "email_short_intro": ("{name} के लिए एक छोटा सवाल", "{greet}\n\nहमने पाया कि {obs}। {company} {service} पर काम करता है। क्या यह आपके लिए प्रासंगिक है?\n\n{close}\n{sender}"),
        "follow_up": ("फ़ॉलो-अप: {name}", "{greet}\n\nमेरे पिछले संदेश पर एक संक्षिप्त फ़ॉलो-अप। हमने पाया था कि {obs}। यदि उपयोगी हो तो {service} पर कुछ विचार साझा करके खुशी होगी, और यदि नहीं तो भी कोई बात नहीं।\n\n{close}\n{sender}"),
        "linkedin_connect": (None, "नमस्ते, मैं {company} से {sender} हूँ। हमने पाया कि {obs}, और हम {service} पर काम करते हैं। जुड़कर खुशी होगी।"),
        "linkedin_follow_up": (None, "जुड़ने के लिए धन्यवाद। जैसा बताया, हमने पाया कि {obs}। यदि {service} आपकी योजना में है तो विचार साझा करके खुशी होगी। कोई दबाव नहीं।"),
    },
    "fr": {
        "email_professional": ("Un mot à propos de {name}", "{greet}\n\nJe suis {sender} de {company}. En examinant la présence en ligne publique de {name}, nous avons remarqué que {obs}.\n\nNous aidons les entreprises dans le domaine suivant : {service}. Cela pourrait être pertinent ici. Il me manque peut-être du contexte : comment cela est-il géré actuellement ?\n\nSi un court échange vous est utile, je l'organiserai volontiers. Sinon, aucun souci.\n\n{close}\n{sender}"),
        "email_short_intro": ("Une question pour {name}", "{greet}\n\nNous avons remarqué que {obs}. {company} intervient dans le domaine suivant : {service}. Est-ce un sujet pour vous ?\n\n{close}\n{sender}"),
        "follow_up": ("Suite à mon message : {name}", "{greet}\n\nUn bref suivi de mon précédent message. Nous avions remarqué que {obs}. Je partagerai volontiers quelques idées sur le sujet suivant : {service}, et je comprendrai tout à fait si ce n'est pas le moment.\n\n{close}\n{sender}"),
        "linkedin_connect": (None, "Bonjour, je suis {sender} chez {company}. Nous avons remarqué que {obs}, et nous travaillons sur : {service}. Au plaisir d'échanger."),
        "linkedin_follow_up": (None, "Merci pour la mise en relation. Comme indiqué, nous avons remarqué que {obs}. Si le sujet « {service} » est d'actualité, je partagerai volontiers des idées. Sans pression."),
    },
    "es": {
        "email_professional": ("Una nota sobre {name}", "{greet}\n\nSoy {sender} de {company}. Al revisar la presencia pública en línea de {name}, notamos que {obs}.\n\nAyudamos a empresas con {service}, y podría ser relevante. Quizá me falte contexto: ¿cómo se gestiona esto actualmente?\n\nSi una llamada breve resulta útil, con gusto la organizo. Si no, no hay problema.\n\n{close}\n{sender}"),
        "email_short_intro": ("Una pregunta para {name}", "{greet}\n\nNotamos que {obs}. En {company} trabajamos en {service}. ¿Es algo que están considerando?\n\n{close}\n{sender}"),
        "follow_up": ("Seguimiento: {name}", "{greet}\n\nUn breve seguimiento a mi mensaje anterior. Habíamos notado que {obs}. Con gusto comparto ideas sobre {service}, y lo entenderé perfectamente si no es el momento.\n\n{close}\n{sender}"),
        "linkedin_connect": (None, "Hola, soy {sender} de {company}. Notamos que {obs}, y trabajamos en {service}. Me encantaría conectar."),
        "linkedin_follow_up": (None, "Gracias por conectar. Como mencioné, notamos que {obs}. Si {service} está en su radar, con gusto comparto ideas. Sin presión."),
    },
}
GREET = {"en": {"formal": "Dear {name} team,", "friendly": "Hello {name} team,"}, "hi": {"formal": "आदरणीय {name} टीम,", "friendly": "नमस्ते {name} टीम,"},
         "fr": {"formal": "Bonjour à l'équipe de {name},", "friendly": "Bonjour l'équipe de {name},"}, "es": {"formal": "Estimado equipo de {name}:", "friendly": "Hola equipo de {name}:"}}
CLOSE = {"en": {"formal": "Kind regards,", "friendly": "Best,"}, "hi": {"formal": "सादर,", "friendly": "धन्यवाद,"},
         "fr": {"formal": "Cordialement,", "friendly": "Bien à vous,"}, "es": {"formal": "Atentamente,", "friendly": "Saludos,"}}


class MessageError(Exception):
    pass


def generate(*, kind: str, language: str, tone: str, business_name: str, recs: list[dict], service: str | None,
             sender: str, company: str) -> dict:
    """recs: active recommendations (dicts with service, evidence). Returns subject, body, evidence_used, warnings."""
    if kind not in KINDS:
        raise MessageError(f"Unknown message type '{kind}'.")
    if language not in LANGS:
        raise MessageError(f"Language '{language}' is not supported. Available: {', '.join(LANGS)}.")
    tone = tone if tone in ("formal", "friendly") else "formal"
    hint = KINDS[kind][1]
    wanted = service or hint
    rec = next((r for r in recs if r["service"] == wanted), None) if wanted else (recs[0] if recs else None)
    if rec is None:
        raise MessageError("There is no evidence-backed recommendation for this service yet. Analyse the lead first.")
    observed = [e for e in rec["evidence"] if e["kind"] in ("detected", "not_detected") and e["key"] in OBS["en"]]
    if not observed:
        raise MessageError("No verified observation is available to base a message on, so no message was generated.")
    warnings = []
    obs_map = OBS[language]
    sentences = []
    for e in observed[:2]:
        s = obs_map.get(e["key"])
        if s is None:
            s = OBS["en"][e["key"]]
            warnings.append(f"No {language} wording for '{e['key']}'; English was used for that part.")
        sentences.append(s.format(name=business_name))
    joiner = {"en": " and that ", "hi": " और यह कि ", "fr": " et que ", "es": " y que "}[language]
    obs = joiner.join(sentences)
    subj, body = T[language][kind]
    fields = dict(name=business_name, obs=obs, service=SERVICE_NAMES[language].get(rec["service"], rec["service"]),
                  sender=sender or "[your name]", company=company or "[your company]",
                  greet=GREET[language][tone].format(name=business_name), close=CLOSE[language][tone])
    subject = subj.format(**fields) if subj else None
    text = body.format(**fields)
    if not is_safe_copy(text):
        raise MessageError("Generated text failed the factual-claims check and was discarded.")
    if kind == "linkedin_connect" and len(text) > LINKEDIN_CONNECT_LIMIT:
        text = text[:LINKEDIN_CONNECT_LIMIT - 1].rstrip() + "…"
        warnings.append("Trimmed to LinkedIn's 300-character connection note limit.")
    if language != "en":
        warnings.append("Non-English wording was prepared in advance and should be reviewed by a native speaker before sending.")
    if not sender or not company:
        warnings.append("Sender name or company is not set; fill the placeholders before sending.")
    return {"subject": subject, "body": text, "service": rec["service"], "evidence_used": observed[:2], "warnings": warnings}
