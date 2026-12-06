"""In-memory store with optional Firestore write-through.

Set USE_FIRESTORE=1 (and run on GCP / with ADC) to persist calls, leads, tickets,
test drives, handoffs and unanswered questions to Firestore.
"""
import asyncio
import itertools
import logging
import os
import time
from collections import defaultdict

log = logging.getLogger("store")

USD_TO_INR = float(os.getenv("USD_TO_INR", "88"))
# Indicative Live API audio pricing (USD per 1M tokens); override via env.
PRICE_IN_PER_M = float(os.getenv("PRICE_IN_PER_M_USD", "3.0"))
PRICE_OUT_PER_M = float(os.getenv("PRICE_OUT_PER_M_USD", "12.0"))


class Store:
    def __init__(self):
        self.calls = {}  # call_id -> call dict
        self.leads, self.tickets, self.test_drives = [], [], []
        self.handoffs, self.whatsapp, self.unanswered = [], [], []
        self.booked_slots = defaultdict(set)  # (city, date) -> {time}
        self._ids = defaultdict(lambda: itertools.count(1001))
        self.listeners = set()  # asyncio.Queue for dashboard SSE
        self.db = None
        if os.getenv("USE_FIRESTORE") == "1":
            try:
                from google.cloud import firestore

                self.db = firestore.Client()
                log.info("Firestore enabled")
            except Exception as e:  # pragma: no cover
                log.warning("Firestore disabled: %s", e)

    def next_id(self, prefix):
        return f"{prefix}-{next(self._ids[prefix])}"

    def persist(self, collection, doc_id, data):
        if not self.db:
            return
        try:
            self.db.collection(collection).document(doc_id).set(data)
        except Exception as e:  # pragma: no cover
            log.warning("Firestore write failed: %s", e)

    def add(self, kind, record):
        getattr(self, kind).append(record)
        self.persist(kind, record.get("id", str(time.time())), record)
        self.emit({"type": kind, "record": record})
        return record

    # ---- live events to dashboard ----
    def emit(self, event):
        for q in list(self.listeners):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                pass

    # ---- calls ----
    def new_call(self, channel="web"):
        cid = self.next_id("CALL")
        self.calls[cid] = {
            "id": cid,
            "channel": channel,
            "started_at": time.time(),
            "ended_at": None,
            "transcript": [],
            "actions": [],
            "policy_flags": [],
            "handoff": None,
            "latencies_ms": [],
            "tokens_in": 0,
            "tokens_out": 0,
            "status": "live",
        }
        self.emit({"type": "call_started", "call_id": cid})
        return self.calls[cid]

    def end_call(self, call):
        call["ended_at"] = time.time()
        call["status"] = "handed_off" if call["handoff"] else "resolved_by_ai"
        self.persist("calls", call["id"], call)
        self.emit({"type": "call_ended", "call_id": call["id"]})

    @staticmethod
    def call_cost_inr(call):
        usd = call["tokens_in"] / 1e6 * PRICE_IN_PER_M + call["tokens_out"] / 1e6 * PRICE_OUT_PER_M
        return usd * USD_TO_INR

    def metrics(self):
        calls = list(self.calls.values())
        done = [c for c in calls if c["ended_at"]]
        resolved = [c for c in done if not c["handoff"] and c["transcript"]]
        lat = sorted(l for c in calls for l in c["latencies_ms"])
        total_cost = sum(self.call_cost_inr(c) for c in calls)
        return {
            "calls_answered": len(calls),
            "calls_live": len(calls) - len(done),
            "resolved_without_human": len(resolved),
            "resolution_rate": round(100 * len(resolved) / len(done)) if done else None,
            "handoffs": len(self.handoffs),
            "test_drives_booked": len(self.test_drives),
            "leads": len(self.leads),
            "tickets": len(self.tickets),
            "latency_p50_ms": lat[len(lat) // 2] if lat else None,
            "latency_p90_ms": lat[int(len(lat) * 0.9)] if lat else None,
            "total_cost_inr": round(total_cost, 2),
            "cost_per_resolved_inr": round(total_cost / len(resolved), 2) if resolved else None,
        }


store = Store()
