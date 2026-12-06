"""ShowroomSaathi voice gateway: browser <-> FastAPI WebSocket <-> Gemini Live API."""
import asyncio
import contextlib
import json
import logging
import os
import time
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from google import genai
from google.genai import types

from .store import store
from .tools import DECLARATIONS, CallContext, detect_policy_triggers, run_tool, system_prompt

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("gateway")

MODEL = os.getenv("LIVE_MODEL", "gemini-3.8-live")
VOICE = os.getenv("VOICE", "Aoede")
STATIC = Path(__file__).resolve().parent.parent / "static"

app = FastAPI(title="ShowroomSaathi")
app.mount("/static", StaticFiles(directory=STATIC), name="static")
_client = None


def client():
    global _client
    if _client is None:
        # Live models are served on v1beta; newer SDKs default to v1, which 404s for Live.
        if os.getenv("GOOGLE_GENAI_USE_VERTEXAI", "").lower() in ("1", "true"):
            _client = genai.Client()
        else:
            api_version = os.getenv("GEMINI_API_VERSION", "v1beta")
            _client = genai.Client(http_options=types.HttpOptions(api_version=api_version))
    return _client


def live_config():
    return types.LiveConnectConfig(
        response_modalities=[types.Modality.AUDIO],
        system_instruction=system_prompt(),
        tools=[types.Tool(function_declarations=DECLARATIONS)],
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=VOICE))),
    )


@app.get("/")
def index():
    return FileResponse(STATIC / "call.html")


@app.get("/dashboard")
def dashboard():
    return FileResponse(STATIC / "dashboard.html")


@app.get("/healthz")
def healthz():
    return {"ok": True, "model": _working_model or MODEL}


@app.get("/api/state")
def state():
    calls = sorted(store.calls.values(), key=lambda c: c["started_at"], reverse=True)[:20]
    return JSONResponse({
        "metrics": store.metrics(),
        "calls": [{**c, "cost_inr": round(store.call_cost_inr(c), 2)} for c in calls],
        "handoffs": store.handoffs[::-1], "leads": store.leads[::-1], "tickets": store.tickets[::-1],
        "test_drives": store.test_drives[::-1], "whatsapp": store.whatsapp[::-1], "unanswered": store.unanswered[::-1],
        "model": MODEL,
    })


@app.post("/api/handoffs/{hid}/claim")
def claim(hid: str):
    for h in store.handoffs:
        if h["id"] == hid:
            h["status"] = "claimed"
            store.persist("handoffs", hid, h)
            return h
    return JSONResponse({"error": "not found"}, status_code=404)


class Turn:
    """Tracks transcript chunks and latency for one call."""

    def __init__(self, call, ws):
        self.call, self.ws = call, ws
        self.user_buf = ""
        self.last_user_ts = None  # time the caller last spoke/typed
        self.awaiting_first_audio = False

    async def send(self, obj):
        try:
            await self.ws.send_text(json.dumps(obj))
        except Exception:
            pass

    def _append(self, role, text):
        t = self.call["transcript"]
        if t and t[-1]["role"] == role and not t[-1].get("closed"):
            t[-1]["text"] += text
        else:
            t.append({"role": role, "text": text, "at": time.time()})

    async def user_text(self, text):
        self.user_buf += text
        self._append("user", text)
        self.last_user_ts = time.time()
        self.awaiting_first_audio = True
        await self.send({"type": "transcript", "role": "user", "text": text})

    async def agent_text(self, text, ctx):
        await self.close_user(ctx)
        self._append("agent", text)
        await self.send({"type": "transcript", "role": "agent", "text": text})

    async def close_user(self, ctx):
        if self.call["transcript"] and self.call["transcript"][-1]["role"] == "user":
            self.call["transcript"][-1]["closed"] = True
        if self.user_buf.strip():
            new = ctx.flag(detect_policy_triggers(self.user_buf), self.user_buf.strip())
            for r in new:
                await self.send({"type": "policy", "reason": r})
        self.user_buf = ""

    def first_audio(self):
        if self.awaiting_first_audio and self.last_user_ts:
            self.call["latencies_ms"].append(int((time.time() - self.last_user_ts) * 1000))
        self.awaiting_first_audio = False


FALLBACK_MODELS = [m for m in os.getenv(
    "LIVE_FALLBACK_MODELS",
    "gemini-3.8-live,gemini-3.1-flash-live-preview,gemini-2.5-flash-native-audio-latest").split(",") if m]
_working_model = None


async def open_session(stack):
    """Connect to the first Live model this key/region can use; remember it for later calls."""
    global _working_model
    order = [m for m in dict.fromkeys([_working_model, MODEL, *FALLBACK_MODELS]) if m]
    last = None
    for model in order:
        try:
            session = await stack.enter_async_context(client().aio.live.connect(model=model, config=live_config()))
            if model != _working_model:
                log.info("Live model in use: %s", model)
            _working_model = model
            return session, model
        except Exception as e:  # model not found / not enabled -> try the next one
            log.warning("Live model %s unavailable: %s", model, str(e)[:160])
            last = e
    raise last


@app.get("/api/diag")
def diag():
    """Which Live models the configured key can see (names only, no secrets)."""
    try:
        names = [m.name for m in client().models.list()]
        live = [n for n in names if "live" in n or "native-audio" in n]
        key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
        return {"configured": MODEL, "working": _working_model, "key_ends_with": key[-4:] if key else None,
                "key_length": len(key), "total_models_visible": len(names), "live_models_visible": live}
    except Exception as e:
        return JSONResponse({"error": f"{type(e).__name__}: {str(e)[:200]}"}, status_code=500)


@app.websocket("/ws/call")
async def ws_call(ws: WebSocket):
    await ws.accept()
    call = store.new_call(channel="web")
    ctx = CallContext(call)
    turn = Turn(call, ws)
    try:
        async with contextlib.AsyncExitStack() as stack:
            session, model = await open_session(stack)
            await turn.send({"type": "call", "call_id": call["id"], "model": model})
            await session.send_realtime_input(text="(The caller has just connected. Greet them briefly.)")

            async def upstream():
                while True:
                    msg = await ws.receive()
                    if msg.get("type") == "websocket.disconnect":
                        return
                    if msg.get("bytes"):
                        await session.send_realtime_input(
                            audio=types.Blob(data=msg["bytes"], mime_type="audio/pcm;rate=16000"))
                    elif msg.get("text"):
                        ev = json.loads(msg["text"])
                        if ev.get("type") == "text" and ev.get("text", "").strip():
                            await turn.user_text(ev["text"].strip() + " ")
                            await session.send_realtime_input(text=ev["text"].strip())
                        elif ev.get("type") == "end":
                            return

            async def downstream():
                while True:
                    got = False
                    async for m in session.receive():
                        got = True
                        if m.usage_metadata:
                            call["tokens_in"] += m.usage_metadata.prompt_token_count or 0
                            call["tokens_out"] += m.usage_metadata.response_token_count or 0
                        sc = m.server_content
                        if sc:
                            if sc.input_transcription and sc.input_transcription.text:
                                await turn.user_text(sc.input_transcription.text)
                            if sc.model_turn:
                                for p in sc.model_turn.parts or []:
                                    if p.inline_data and p.inline_data.data:
                                        turn.first_audio()
                                        await ws.send_bytes(p.inline_data.data)
                            if sc.output_transcription and sc.output_transcription.text:
                                await turn.agent_text(sc.output_transcription.text, ctx)
                            if sc.interrupted:
                                await turn.send({"type": "interrupted"})
                            if sc.turn_complete:
                                await turn.close_user(ctx)
                                if call["transcript"]:
                                    call["transcript"][-1]["closed"] = True
                        if m.tool_call:
                            await turn.close_user(ctx)
                            responses = []
                            for fc in m.tool_call.function_calls or []:
                                t0 = time.time()
                                result = await asyncio.to_thread(run_tool, ctx, fc.name, dict(fc.args or {}))
                                act = {"tool": fc.name, "args": dict(fc.args or {}), "result": result,
                                       "ms": int((time.time() - t0) * 1000), "at": time.time()}
                                call["actions"].append(act)
                                await turn.send({"type": "action", **act})
                                responses.append(types.FunctionResponse(id=fc.id, name=fc.name, response=result))
                            await session.send_tool_response(function_responses=responses)
                    if not got:  # session closed by the server
                        await turn.send({"type": "error", "message": "Gemini session ended"})
                        return

            tasks = [asyncio.create_task(upstream()), asyncio.create_task(downstream())]
            done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in pending:
                t.cancel()
            for t in done:
                if t.exception() and not isinstance(t.exception(), WebSocketDisconnect):
                    raise t.exception()
    except WebSocketDisconnect:
        pass
    except Exception as e:
        log.exception("call %s failed", call["id"])
        await turn.send({"type": "error", "message": f"{type(e).__name__}: {e}"})
    finally:
        ctx.enforce_at_end()
        store.end_call(call)
        try:
            await ws.close()
        except Exception:
            pass
