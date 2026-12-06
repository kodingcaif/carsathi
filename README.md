# ShowroomSaathi: multilingual voice agent for car dealerships

Team **Atomised** · Build with Google Gemini

ShowroomSaathi answers first-line car enquiries by voice in **Hindi, Tamil, English, Hinglish and Tanglish**, and callers can interrupt it at any time. It also **acts**: it quotes city-wise prices from the dealer's own price list, checks stock and waiting periods, books test drives, creates CRM leads, sends quotes on WhatsApp (mocked) and raises complaint tickets. It **hands off** discounts, finance, trade-ins, complaints and anything it is unsure about to a named staff member, along with a call summary.

```
Browser mic (16 kHz PCM) ──WebSocket──▶ FastAPI gateway (Cloud Run) ──▶ Gemini Live API (native audio)
        ▲                                   │  function calls                     │
        └──── 24 kHz audio + events ◀───────┤  tools.py: price / stock / slots /  │
                                            │  test drive / lead / WhatsApp /     │
Staff dashboard ◀── /api/state ─────────────┤  ticket / FAQ / escalate_to_human   │
                                            └─ store.py ─▶ Firestore (optional)
```

## Run locally (about 2 minutes)

1. Get a Gemini API key at https://aistudio.google.com/apikey
2. Set up and run:
   ```bash
   pip3 install --user -r requirements.txt
   cp .env.example .env        # paste your key into GEMINI_API_KEY
   ./run_local.sh
   ```
3. Open http://localhost:8080 (call screen) and http://localhost:8080/dashboard (staff view) side by side.
   Use headphones so the agent doesn't hear itself. Chrome or Edge recommended.

## Deploy to Cloud Run

The project needs billing enabled (the $100 credits cover it).

```bash
GEMINI_API_KEY=xxx ./deploy.sh <project-id> asia-south1
```
Cloud Run serves HTTPS, so the microphone works on the public URL. To use Vertex AI or Gemini Enterprise Agent Platform instead of an API key, set `GOOGLE_GENAI_USE_VERTEXAI=true`, `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION` and `LIVE_MODEL=gemini-live-2.5-flash-native-audio`. To persist records, set `USE_FIRESTORE=1` and run `python3 seed_firestore.py` once.

## What's in the prototype

| Pitch feature | Where |
|---|---|
| Real-time speech-to-speech, barge-in | `app/main.py` (Live API bridge), `static/call.html` (AudioWorklet capture, playback flush on `interrupted`) |
| Hindi / Tamil / English / Hinglish / Tanglish | system prompt in `app/tools.py`; native-audio model |
| Grounded prices with city, variant and validity date | `get_price_quote`; unknown models or cities return "not found" and are logged |
| Stock, colour, waiting period | `check_stock` |
| Test-drive booking + CRM lead | `get_test_drive_slots`, `book_test_drive` (refuses until `caller_confirmed=true`) |
| WhatsApp quote (mock) | `send_whatsapp_quote` → dashboard outbox |
| Complaint tickets | `raise_complaint_ticket` (also books a customer-care callback) |
| Handoff with reason + summary | `escalate_to_human` → handoff queue, routed to sales, finance or care |
| **Handoff rules enforced in code** | `detect_policy_triggers` scans what the caller says (English, Hindi, Tamil, Hinglish). If a call ends with a triggered rule but no handoff, the server creates one. |
| Unanswered questions → knowledge-base list | any "not found" from FAQ or price tools |
| KPIs: calls answered, resolved without a human, test drives, latency p50/p90, cost per resolved enquiry | `store.metrics()`, `/dashboard` |

All dealership, model and price data is fictional demo data (`app/data.py`).

## Demo video script (1–2 min)

1. **(Hinglish)** "Hi, Aurex ka Delhi mein on-road price kya hai?" → spoken quote; a price card appears showing the validity date.
2. **(Interrupt it mid-answer)** "Achha, ZXi automatic ka batao" → it stops at once and answers.
3. **(Tanglish)** "Chennai-la Vela SX automatic stock irukka?" → stock check plus waiting period.
4. "Book a test drive tomorrow 11:30, name Ravi, 98765 43210" → it reads the details back; you say yes → booked. The dashboard shows the test drive and the lead.
5. "WhatsApp pe quote bhej do" → it appears in the WhatsApp outbox.
6. "Thoda discount milega? EMI kitni banegi?" → policy trigger, handoff to the finance desk with a summary.
7. Cut to the dashboard: KPIs, the handoff queue (click **Take over**), the transcript, and unanswered questions.

## Deploy on Render (free, from GitHub)

1. Push this repo to GitHub.
2. On https://render.com, sign in with GitHub, then choose **New → Blueprint** and select this repo (it reads `render.yaml`).
3. When prompted, paste your Gemini key into `GEMINI_API_KEY`. Never commit the key.
4. Open the `https://carsathi-xxxx.onrender.com` URL. The free tier sleeps when idle, so open it a minute before you demo.
