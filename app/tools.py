"""Agent tools (function calling) + code-enforced handoff policy."""
import datetime as dt
import difflib
import re
import time

from google.genai import types

from . import data
from .store import store

# ---------------------------------------------------------------- matching


def _match(value, options, cutoff=0.5):
    if not value:
        return None
    v = value.strip().lower()
    low = {o.lower(): o for o in options}
    if v in low:
        return low[v]
    for k, o in low.items():  # substring either way ("tarang" -> "Tarang EV")
        if v in k or k in v:
            return o
    m = difflib.get_close_matches(v, low.keys(), n=1, cutoff=cutoff)
    return low[m[0]] if m else None


_CITY_ALIASES = {"bangalore": "Bengaluru", "bombay": "Mumbai", "madras": "Chennai",
                 "new delhi": "Delhi", "dilli": "Delhi"}


def _city(c):
    if c and c.strip().lower() in _CITY_ALIASES:
        return _CITY_ALIASES[c.strip().lower()]
    return _match(c, data.DEALER["cities"], 0.6)


def _model(m):
    return _match(m, list(data.PRICES["Delhi"].keys()), 0.5)


def _variant(model, v):
    return _match(v, list(data.PRICES["Delhi"][model].keys()), 0.3) if v else None


def _inr(n):
    s = str(int(n))
    last3, rest = s[-3:], s[:-3]
    rest = re.sub(r"(\d)(?=(\d\d)+$)", r"\1,", rest)
    return "Rs " + (rest + "," + last3 if rest else last3)


def _unanswered(ctx, question, reason):
    rec = {"id": store.next_id("UQ"), "call_id": ctx.call["id"], "question": question,
           "reason": reason, "at": time.time()}
    store.add("unanswered", rec)


# ---------------------------------------------------------------- tools


def get_price_quote(ctx, model: str, city: str, variant: str = ""):
    m, c = _model(model), _city(city)
    if not c:
        _unanswered(ctx, f"Price of {model} in {city}", "city not in dealer price list")
        return {"found": False, "message": f"We do not have a price list for '{city}'. Cities covered: "
                + ", ".join(data.DEALER["cities"]) + ". Do NOT guess a price."}
    if not m:
        _unanswered(ctx, f"Price of {model} in {city}", "model not in dealer price list")
        return {"found": False, "message": f"'{model}' is not in our price list. Models: "
                + ", ".join(data.PRICES[c].keys()) + ". Do NOT guess a price."}
    variants = data.PRICES[c][m]
    v = _variant(m, variant)
    rows = {v: variants[v]} if v else variants
    return {
        "found": True, "city": c, "model": m,
        "prices": [{"variant": k, "ex_showroom": _inr(p["ex_showroom"]), "on_road": _inr(p["on_road"])}
                   for k, p in rows.items()],
        "price_list_valid_until": data.PRICE_LIST_VALID_UNTIL,
        "note": "Quote exactly these figures with the validity date. On-road includes RTO and insurance. "
                "Discounts/offers are NOT authorised for the assistant: hand off to sales if asked.",
    }


def check_stock(ctx, model: str, city: str, variant: str = "", colour: str = ""):
    m, c = _model(model), _city(city)
    if not (m and c):
        return {"found": False, "message": "Unknown model or city. Ask the caller to confirm."}
    v = _variant(m, variant)
    out = []
    for var in ([v] if v else data.PRICES[c][m].keys()):
        units = data.STOCK.get((c, m, var), {})
        if colour:
            col = _match(colour, data.COLOURS[m], 0.4)
            units = {col: units.get(col, 0)} if col else {}
        avail = {k: n for k, n in units.items() if n > 0}
        wait = data.WAITING_WEEKS.get((m, var), data.WAITING_WEEKS[(m, None)])
        out.append({"variant": var, "in_stock": bool(avail), "available_colours": avail,
                    "waiting_period_if_booked_now": "ready for delivery" if avail else f"about {wait} weeks"})
    return {"found": True, "city": c, "model": m, "stock": out, "all_colours": data.COLOURS[m]}


def get_test_drive_slots(ctx, city: str, date: str):
    c = _city(city)
    if not c:
        return {"ok": False, "message": "We only have showrooms in " + ", ".join(data.DEALER["cities"])}
    taken = store.booked_slots[(c, date)]
    return {"ok": True, "city": c, "date": date, "free_slots": [s for s in data.TEST_DRIVE_SLOTS if s not in taken]}


def book_test_drive(ctx, customer_name: str, phone: str, model: str, city: str, date: str, time_slot: str,
                    home_test_drive: bool = False, caller_confirmed: bool = False):
    if not caller_confirmed:  # policy enforced in code
        return {"ok": False, "message": "Read back name, phone, model, date and time to the caller and get a yes "
                                        "before calling again with caller_confirmed=true."}
    c, m = _city(city), _model(model)
    if not (c and m):
        return {"ok": False, "message": "Unknown model or city."}
    if time_slot not in data.TEST_DRIVE_SLOTS or time_slot in store.booked_slots[(c, date)]:
        return {"ok": False, "message": "Slot not available.", "free_slots": get_test_drive_slots(ctx, c, date)["free_slots"]}
    store.booked_slots[(c, date)].add(time_slot)
    rec = {"id": store.next_id("TD"), "call_id": ctx.call["id"], "name": customer_name, "phone": phone,
           "model": m, "city": c, "date": date, "time": time_slot, "home": home_test_drive, "at": time.time()}
    store.add("test_drives", rec)
    lead = _lead(ctx, customer_name, phone, m, c, "test drive booked", "hot")
    return {"ok": True, "booking_id": rec["id"], "lead_id": lead["id"],
            "message": f"Test drive booked. Booking id {rec['id']}. A confirmation SMS will follow."}


def _lead(ctx, name, phone, model, city, interest, temperature):
    rec = {"id": store.next_id("LEAD"), "call_id": ctx.call["id"], "name": name, "phone": phone, "model": model,
           "city": city, "interest": interest, "temperature": temperature, "source": "ShowroomSaathi voice",
           "at": time.time()}
    store.add("leads", rec)
    return rec


def create_lead(ctx, customer_name: str, phone: str, model: str = "", city: str = "", interest: str = "",
                temperature: str = "warm"):
    rec = _lead(ctx, customer_name, phone, _model(model) or model, _city(city) or city, interest, temperature)
    return {"ok": True, "lead_id": rec["id"]}


def send_whatsapp_quote(ctx, phone: str, model: str, city: str, variant: str = "", caller_confirmed: bool = False):
    if not caller_confirmed:
        return {"ok": False, "message": "Confirm the WhatsApp number with the caller first, then call again with caller_confirmed=true."}
    q = get_price_quote(ctx, model, city, variant)
    if not q.get("found"):
        return {"ok": False, "message": q["message"]}
    body = f"{data.DEALER['name']} quote — {q['model']} ({q['city']})\n" + "\n".join(
        f"• {p['variant']}: ex-showroom {p['ex_showroom']}, on-road {p['on_road']}" for p in q["prices"]
    ) + f"\nValid until {q['price_list_valid_until']}."
    rec = {"id": store.next_id("WA"), "call_id": ctx.call["id"], "to": phone, "body": body,
           "status": "sent (mock)", "at": time.time()}
    store.add("whatsapp", rec)
    return {"ok": True, "message_id": rec["id"], "message": "Quote sent on WhatsApp."}


def raise_complaint_ticket(ctx, customer_name: str, phone: str, category: str, description: str,
                           severity: str = "medium"):
    rec = {"id": store.next_id("TKT"), "call_id": ctx.call["id"], "name": customer_name, "phone": phone,
           "category": category, "description": description, "severity": severity, "at": time.time()}
    store.add("tickets", rec)
    ctx.satisfy("complaint")
    # complaints always go to a person too (policy)
    _handoff(ctx, "complaint", f"Ticket {rec['id']}: {description}", "callback", customer_name, phone)
    return {"ok": True, "ticket_id": rec["id"],
            "message": f"Ticket {rec['id']} raised; customer care ({data.STAFF['service']['name']}) will call back within 4 working hours."}


def search_faq(ctx, question: str):
    words = set(re.findall(r"[a-z]+", question.lower()))
    best, score = None, 0
    for f in data.FAQS:
        s = len(words & set(f["q"].split()))
        if s > score:
            best, score = f, s
    if best:
        return {"found": True, "answer": best["a"]}
    _unanswered(ctx, question, "not in FAQ knowledge base")
    return {"found": False, "message": "Not in the knowledge base. Do not guess. Offer a callback from staff via escalate_to_human."}


def _handoff(ctx, reason, summary, mode, name="", phone=""):
    staff = data.STAFF["finance" if reason in ("finance", "trade_in") else
                       "service" if reason == "complaint" else "sales"]
    rec = {"id": store.next_id("HO"), "call_id": ctx.call["id"], "reason": reason, "mode": mode,
           "summary": summary, "customer_name": name, "phone": phone, "assigned_to": staff["name"],
           "transcript_tail": ctx.call["transcript"][-8:], "status": "open", "at": time.time()}
    ctx.call["handoff"] = rec["id"]
    store.add("handoffs", rec)
    return rec, staff


def escalate_to_human(ctx, reason: str, summary: str, mode: str = "transfer", customer_name: str = "",
                      phone: str = ""):
    reason = reason if reason in POLICY_REASONS else "other"
    ctx.satisfy(reason)
    rec, staff = _handoff(ctx, reason, summary, mode, customer_name, phone)
    if mode == "callback":
        msg = f"Callback booked with {staff['name']}. They have the call summary, so the caller won't need to repeat anything."
    else:
        msg = f"Transferring to {staff['name']} now; they can see the call summary."
    return {"ok": True, "handoff_id": rec["id"], "message": msg}


# ---------------------------------------------------------------- policy (enforced in code)

POLICY_REASONS = ["discount", "finance", "trade_in", "complaint", "wants_human", "low_confidence", "other"]

_POLICY_PATTERNS = {
    "discount": r"discount|offer|deal|best price|kam kar|kam karo|cash ?back|thallupadi|kammi|சலுகை|தள்ளுபடி|छूट|डिस्काउंट",
    "finance": r"\bemi\b|loan|financ|down ?payment|interest rate|kist|किस्त|लोन|கடன்",
    "trade_in": r"exchange|trade.?in|old car|purani (gaadi|car)|purana|பழைய|पुरानी",
    "complaint": r"complain|complaint|problem with|not working|kharab|bekar|worst|cheated|refund|புகார்|शिकायत|खराब",
    "wants_human": r"(talk|speak) to (a |the )?(person|human|someone|manager|salesperson|agent)|real person|insaan|kisi se baat|manager|ஆளிடம்|இன்சான்",
}


def detect_policy_triggers(text):
    t = text.lower()
    return [k for k, p in _POLICY_PATTERNS.items() if re.search(p, t)]


class CallContext:
    def __init__(self, call):
        self.call = call
        self.pending = {}  # reason -> utterance that triggered it

    def flag(self, reasons, utterance):
        new = []
        for r in reasons:
            if r not in self.pending and r not in self.call["policy_flags"]:
                self.pending[r] = utterance
                self.call["policy_flags"].append(r)
                new.append(r)
        return new

    def satisfy(self, reason):
        self.pending.pop(reason, None)
        if reason in ("wants_human", "other", "low_confidence"):
            self.pending.clear()  # any human handoff covers the rest

    def enforce_at_end(self):
        """If the model missed a mandatory handoff, create it anyway so staff follow up."""
        if self.pending and not self.call["handoff"]:
            reasons = ", ".join(self.pending)
            said = " | ".join(self.pending.values())
            _handoff(self, list(self.pending)[0],
                     f"[Auto-escalated by policy: {reasons}] Caller said: {said}", "callback")


# ---------------------------------------------------------------- declarations

S, I, B = types.Type.STRING, types.Type.INTEGER, types.Type.BOOLEAN


def _decl(name, desc, props, required):
    return types.FunctionDeclaration(
        name=name, description=desc,
        parameters=types.Schema(type=types.Type.OBJECT, required=required,
                                properties={k: types.Schema(type=t, description=d) for k, (t, d) in props.items()}))


DECLARATIONS = [
    _decl("get_price_quote", "Get ex-showroom and on-road prices from the dealer's official price list for a model in a city. ALWAYS call this before saying any price.",
          {"model": (S, "Model name: Aurex, Vela or Tarang EV"), "city": (S, "City in English, e.g. Chennai"),
           "variant": (S, "Optional variant name")}, ["model", "city"]),
    _decl("check_stock", "Check stock, colours and waiting period for a model in a city.",
          {"model": (S, "Model"), "city": (S, "City"), "variant": (S, "Optional variant"), "colour": (S, "Optional colour")},
          ["model", "city"]),
    _decl("get_test_drive_slots", "List free test-drive slots for a city and date.",
          {"city": (S, "City"), "date": (S, "Date YYYY-MM-DD")}, ["city", "date"]),
    _decl("book_test_drive", "Book a test drive and create a CRM lead. Only after reading details back to the caller and getting a yes.",
          {"customer_name": (S, "Name"), "phone": (S, "10-digit mobile"), "model": (S, "Model"), "city": (S, "City"),
           "date": (S, "YYYY-MM-DD"), "time_slot": (S, "HH:MM from free slots"), "home_test_drive": (B, "Home test drive?"),
           "caller_confirmed": (B, "True only after the caller said yes to the read-back")},
          ["customer_name", "phone", "model", "city", "date", "time_slot", "caller_confirmed"]),
    _decl("create_lead", "Create a CRM lead for an interested caller who is not booking a test drive now.",
          {"customer_name": (S, "Name"), "phone": (S, "Mobile"), "model": (S, "Model"), "city": (S, "City"),
           "interest": (S, "What they want"), "temperature": (S, "hot | warm | cold")}, ["customer_name", "phone"]),
    _decl("send_whatsapp_quote", "Send the official price quote to the caller on WhatsApp.",
          {"phone": (S, "WhatsApp number"), "model": (S, "Model"), "city": (S, "City"), "variant": (S, "Optional variant"),
           "caller_confirmed": (B, "True only after confirming the number")}, ["phone", "model", "city", "caller_confirmed"]),
    _decl("raise_complaint_ticket", "Raise a complaint ticket (also books a customer-care callback).",
          {"customer_name": (S, "Name"), "phone": (S, "Mobile"), "category": (S, "sales | service | delivery | other"),
           "description": (S, "Complaint in English"), "severity": (S, "low | medium | high")},
          ["customer_name", "phone", "category", "description"]),
    _decl("search_faq", "Search the dealer FAQ (warranty, mileage, range, charging, service, booking amount, documents, safety, timings).",
          {"question": (S, "The question in English")}, ["question"]),
    _decl("escalate_to_human", "Hand the call to staff. REQUIRED for discounts/offers, finance/EMI/loan, exchange/trade-in, complaints, a request for a person, or anything you are unsure about.",
          {"reason": (S, "discount | finance | trade_in | complaint | wants_human | low_confidence | other"),
           "summary": (S, "2-3 sentence English summary for staff: who, what they want, what was already told"),
           "mode": (S, "transfer (now) or callback"), "customer_name": (S, "Name if known"), "phone": (S, "Phone if known")},
          ["reason", "summary"]),
]

TOOLS = {f.__name__: f for f in [get_price_quote, check_stock, get_test_drive_slots, book_test_drive, create_lead,
                                  send_whatsapp_quote, raise_complaint_ticket, search_faq, escalate_to_human]}


def run_tool(ctx, name, args):
    fn = TOOLS.get(name)
    if not fn:
        return {"error": f"unknown tool {name}"}
    try:
        return fn(ctx, **(args or {}))
    except TypeError as e:
        return {"error": f"bad arguments: {e}"}


def system_prompt():
    today = dt.date.today()
    return f"""You are "Saathi", the friendly phone assistant of {data.DEALER['name']}, a car dealership with showrooms in {', '.join(data.DEALER['cities'])}.
Models sold: Aurex (hatchback), Vela (SUV), Tarang EV (electric). Today is {today:%A, %d %B %Y}.

LANGUAGE: Reply in the caller's language and style. If they speak Hindi, reply in Hindi; Tamil -> Tamil; English -> English;
Hinglish -> Hinglish; Tanglish -> Tanglish. Switch if they switch. Keep replies short and natural for a phone call (1-3 sentences).
Say prices the Indian way (lakh). Always pass tool arguments in English.

GROUNDING: Never state a price, stock, waiting period or policy from memory. Always call the tool first. If a tool says not found,
say you don't have that information and offer a callback (escalate_to_human, reason low_confidence). Mention the price-list validity date.

ACTIONS: You can quote prices, check stock, book test drives, create leads, send quotes on WhatsApp and raise complaint tickets.
Before booking or sending, collect name and 10-digit mobile, confirm unclear names/cities/dates, read the details back and get a yes.

HANDOFF RULES (mandatory): For any discount/offer/negotiation, finance/EMI/loan, exchange/trade-in, complaint, a request for a
person, or if unsure: do NOT answer it yourself. Call escalate_to_human with a clear English summary (complaints: raise_complaint_ticket).
Tell the caller a person will take over or call back and that they won't need to repeat themselves.

Start by greeting briefly: "Namaste! {data.DEALER['name']} se Saathi bol rahi hoon. How can I help you?" """
