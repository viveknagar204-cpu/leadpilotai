"""Opportunity agents. Deterministic and evidence-first: every recommendation lists the signals behind it,
a recommendation needs at least one *observed* signal, and unreviewed items stay 'unknown'.

Evidence strength: observed signal = strong, industry context = weak (an assumption, labelled as such)."""
from dataclasses import dataclass, field

SERVICES = {
    "website_development": "Website development",
    "ecommerce_development": "E-commerce development",
    "business_process_automation": "Business process automation",
    "ai_chatbot": "AI chatbot development",
    "ai_agent_development": "AI agent development",
    "crm_development": "CRM development",
    "mobile_app_development": "Mobile application development",
    "api_integration": "API integration",
    "custom_software": "Custom software development",
    "digital_transformation": "Digital transformation",
}
THRESHOLD = 0.5
STRONG, WEAK = 0.35, 0.15

APPOINTMENT = ("health", "hospital", "dental", "dentist", "clinic", "doctor", "salon", "beauty", "spa", "fitness",
               "gym", "yoga", "coaching", "tutor", "veterinar", "physio", "legal", "law", "repair", "wellness")
ENQUIRY_HEAVY = ("restaurant", "cafe", "hotel", "hospitality", "travel", "real estate", "school", "college", "education",
                 "coaching", "retail", "clinic", "dental", "event", "salon", "gym", "fitness", "tour")
FOLLOWUP_HEAVY = ("real estate", "education", "coaching", "finance", "insurance", "legal", "law", "construction",
                  "automotive", "event", "travel", "manufactur", "wholesale", "logistics", "software", "agency")
APP_FRIENDLY = ("restaurant", "cafe", "retail", "fitness", "gym", "education", "salon", "delivery", "logistics", "hotel", "coaching")
RETAIL = ("retail", "store", "shop", "boutique", "e-commerce", "ecommerce", "wholesale", "grocery", "jewel", "furniture", "fashion")


def industry_in(industry: str | None, group: tuple[str, ...]) -> bool:
    i = (industry or "").lower()
    return any(g in i for g in group)


@dataclass
class Signal:
    key: str
    kind: str  # detected | not_detected | unknown | context
    text: str


@dataclass
class Draft:
    service: str
    agent: str
    evidence: list[Signal] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    questions: list[str] = field(default_factory=list)
    score: float = 0.0
    observed: int = 0

    def add(self, sig: Signal | None, problem: str | None = None, weight: float = STRONG):
        if sig is None:
            return
        self.evidence.append(sig)
        self.score += weight if sig.kind != "context" else WEAK
        if sig.kind in ("detected", "not_detected"):
            self.observed += 1
        if problem:
            self.problems.append(problem)

    @property
    def confidence(self) -> float:
        c = min(0.95, round(self.score, 2))
        return min(c, 0.4) if self.observed == 0 else c  # assumptions alone can never clear the bar


class Ctx:
    def __init__(self, industry, signals: list[Signal], location_count: int = 1):
        self.industry, self.signals = industry, {s.key: s for s in signals}
        self.location_count = location_count

    def det(self, key):  # observed present
        s = self.signals.get(key)
        return s if s and s.kind == "detected" else None

    def nd(self, key):  # looked and not seen
        s = self.signals.get(key)
        return s if s and s.kind == "not_detected" else None

    def context(self, key):
        s = self.signals.get(key)
        return s if s and s.kind == "context" else None


# -- Agent 1 ------------------------------------------------------------------------------------
def website_analyst(c: Ctx) -> list[Draft]:
    out = []
    d = Draft("website_development", "website_analyst")
    d.add(c.det("website_missing"), "No official website was found in our records.", 0.7)
    d.add(c.det("website_unreachable"), "The listed website could not be reached.", 0.6)
    d.add(c.nd("mobile_viewport"), "The homepage has no responsive (mobile) viewport setting.")
    d.add(c.nd("https"), "The site is not served over HTTPS.", 0.3)
    d.add(c.det("stale_site"), "The footer copyright year suggests the site has not been updated for years.", 0.3)
    d.add(c.det("performance"), "The homepage loaded slowly or was heavy.", 0.25)
    d.add(c.det("accessibility"), "Basic accessibility gaps were found (image alt text or page language).", 0.15)
    d.questions = ["Who maintains the website today?", "Is a redesign or a mobile-first rebuild planned?"]
    out.append(d)
    e = Draft("ecommerce_development", "website_analyst")
    if industry_in(c.industry, RETAIL):
        e.add(c.context("industry_retail"))
        e.add(c.det("website_missing"), "No website means no online shop.", 0.35)
        e.add(c.nd("ecommerce"), "No online shop or cart was visible on the homepage.")
    e.questions = ["Do you sell any products online today?", "Which products would you list first?"]
    out.append(e)
    return out


# -- Agent 2 ------------------------------------------------------------------------------------
def automation_analyst(c: Ctx) -> list[Draft]:
    a = Draft("business_process_automation", "automation_analyst")
    if industry_in(c.industry, APPOINTMENT):
        a.add(c.context("industry_appointments"))
        a.add(c.nd("online_booking"), "Appointments cannot be booked online from the homepage.")
    a.add(c.det("whatsapp_link"), "Customers are asked to message on WhatsApp, which is likely handled by hand.", 0.15)
    if c.det("phone_visible") and c.nd("online_booking"):
        a.add(c.det("phone_visible"), "Enquiries appear to rely on phone calls.", 0.15)
    if c.det("contact_form") and c.nd("crm_tracking"):
        a.add(c.nd("crm_tracking"), "Form enquiries have no visible follow-up tooling.", 0.15)
    a.questions = ["How are bookings and enquiries tracked today?", "How much staff time goes into follow-ups?"]
    i = Draft("api_integration", "automation_analyst")
    tools = [k for k in ("online_booking", "ecommerce", "crm_tracking", "chat_widget") if c.det(k)]
    if len(tools) >= 2:
        for k in tools:
            i.add(c.det(k), None, 0.2)
        i.problems.append("Several separate tools are in use and may not share data.")
    i.questions = ["Do these tools share customer data today?"]
    return [a, i]


# -- Agent 3 ------------------------------------------------------------------------------------
def chatbot_analyst(c: Ctx) -> list[Draft]:
    if c.det("chat_widget"):
        return []  # a chat assistant is already installed; FAQ/WhatsApp signals are not a gap then
    b = Draft("ai_chatbot", "chatbot_analyst")
    if industry_in(c.industry, ENQUIRY_HEAVY):
        b.add(c.context("industry_enquiries"))
    b.add(c.nd("chat_widget"), "No chat assistant was detected on the homepage.", 0.3)
    b.add(c.det("faq_content"), "FAQ content exists and could power an automated assistant.", 0.25)
    b.add(c.det("whatsapp_link"), "A WhatsApp contact route exists that an assistant could handle.", 0.25)
    if c.det("contact_form") or c.det("phone_visible"):
        b.add(c.det("contact_form") or c.det("phone_visible"), "Enquiries come in through forms or phone.", 0.1)
    b.questions = ["Which customer questions come up repeatedly?", "Which channels do customers use most to reach you?"]
    return [b]


# -- Agent 4 ------------------------------------------------------------------------------------
def crm_analyst(c: Ctx) -> list[Draft]:
    r = Draft("crm_development", "crm_analyst")
    if industry_in(c.industry, FOLLOWUP_HEAVY):
        r.add(c.context("industry_followups"))
    r.add(c.nd("crm_tracking"), "No CRM or marketing-automation tooling was detected on the homepage.", 0.3)
    r.add(c.det("contact_form"), "The site collects enquiries that need tracking.", 0.2)
    if c.location_count > 1:
        r.add(Signal("multi_location", "detected", f"The business has {c.location_count} locations on record."),
              "Several locations make a shared customer view harder.", 0.15)
    r.questions = ["How do you track leads and follow-ups today?", "How many people handle sales enquiries?"]
    return [r]


# -- Agent 5 ------------------------------------------------------------------------------------
def mobile_app_analyst(c: Ctx) -> list[Draft]:
    m = Draft("mobile_app_development", "mobile_app_analyst")
    if industry_in(c.industry, APP_FRIENDLY):
        m.add(c.context("industry_app"))
    m.add(c.nd("app_store_links"), "No mobile app was linked from the homepage.", 0.25)
    m.add(c.det("ecommerce"), "Customers already transact online, so an app could drive repeat orders.", 0.2)
    m.add(c.det("online_booking"), "Customers already book online, so an app could drive repeat bookings.", 0.15)
    m.questions = ["Do customers come back often enough to justify an app?", "Is there a loyalty or delivery need?"]
    return [m]


ANALYSTS = [website_analyst, automation_analyst, chatbot_analyst, crm_analyst, mobile_app_analyst]


# -- Agent 6: sales intelligence -------------------------------------------------------------------
def sales_intelligence(drafts: list[Draft]) -> list[Draft]:
    """Keeps only well-evidenced services (never every service for every business) and adds combined ones."""
    keep = {d.service: d for d in drafts if d.confidence >= THRESHOLD}
    auto, bot, crm = keep.get("business_process_automation"), keep.get("ai_chatbot"), keep.get("crm_development")
    if bot and auto and "ai_agent_development" not in keep:
        g = Draft("ai_agent_development", "sales_intelligence", evidence=bot.evidence + auto.evidence,
                  problems=["Enquiry handling and booking/follow-up are both manual."], observed=bot.observed + auto.observed)
        g.score = 0.5 + 0.05 * min(g.observed, 4)
        g.questions = ["Would an assistant that answers questions and books appointments be useful?"]
        keep["ai_agent_development"] = g
    if auto and crm and auto.confidence >= 0.6 and "custom_software" not in keep:
        g = Draft("custom_software", "sales_intelligence", evidence=auto.evidence + crm.evidence,
                  problems=["Workflow and customer tracking gaps point to a joined-up internal system."],
                  observed=auto.observed + crm.observed)
        g.score = 0.5 + 0.05 * min(g.observed, 4)
        g.questions = ["Would one internal system for bookings, customers and follow-ups help your team?"]
        keep["custom_software"] = g
    if len([s for s in keep if s not in ("ai_agent_development", "custom_software")]) >= 3 and "digital_transformation" not in keep:
        ev = []
        for d in keep.values():
            ev += [e for e in d.evidence if e.kind in ("detected", "not_detected")][:2]
        g = Draft("digital_transformation", "sales_intelligence", evidence=ev,
                  problems=["Gaps appear across website, customer handling and operations."], observed=len(ev))
        g.score = 0.55
        g.questions = ["Is there appetite for a broader digitisation plan rather than one-off projects?"]
        keep["digital_transformation"] = g
    return sorted(keep.values(), key=lambda d: -d.confidence)


def label_for(conf: float) -> str:
    return "high" if conf >= 0.75 else "medium" if conf >= 0.6 else "low"


def build_pitch(name: str, d: Draft) -> str:
    seen = [e.text for e in d.evidence if e.kind in ("detected", "not_detected")][:2]
    basis = " ".join(seen) if seen else "Our review of public information suggests this may be relevant."
    return (f"Lead with what was observed: {basis} Position {SERVICES[d.service].lower()} as a way to address it, "
            f"and confirm the real situation with {name} before proposing anything.")


def next_action(d: Draft) -> str:
    return {"website_development": "Send a short website review and offer a call.",
            "ecommerce_development": "Ask whether online selling is planned; share relevant examples."}.get(
        d.service, "Introduce the observation and ask the confirming questions on a short call.")
