"""FastAPI service for the O2C AI Agent Suite demo. Read-only against SAP (mock adapter)."""
import base64
import os
import secrets
from pathlib import Path


def _load_dotenv():
    """Read KEY=VALUE lines from .env in the project root or backend folder. Real environment variables win."""
    here = Path(__file__).resolve()
    for f in (here.parents[2] / ".env", here.parents[1] / ".env"):
        if f.is_file():
            for line in f.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    v = v.split(" #")[0].strip().strip('"').strip("'")
                    if v and not os.environ.get(k.strip()):
                        os.environ[k.strip()] = v


_load_dotenv()

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from . import agent, llm
from .adapters import get_adapter
from .rules import DEFAULTS, FX, Engine
from .store import Store
from .tools import TOOLS, contracts, public_records

ROLES = {"Finance Analyst": set(), "Collections Specialist": set(), "Approver (Finance Manager)": {"approve"},
         "Platform Administrator": {"admin"}}
AGENTS = {"ar": "AR and Collections", "cash": "Cash Application", "proc": "O2C Process", "sys": "Platform"}
FRONTEND = Path(os.getenv("FRONTEND_DIR", Path(__file__).resolve().parents[2] / "frontend"))

app = FastAPI(title="O2C AI Agent Suite (demo)", version="0.1.0",
              description="Synthetic data only. Demo role header X-Demo-Role stands in for real authentication.")
adapter = get_adapter()
DEMO_USER, DEMO_PASSWORD = os.getenv("DEMO_USER", "demo"), os.getenv("DEMO_PASSWORD", "")


@app.middleware("http")
async def demo_gate(request, call_next):
    """Optional shared password (HTTP Basic) for a hosted demo. Off unless DEMO_PASSWORD is set. Not a substitute for real login."""
    if DEMO_PASSWORD and request.url.path != "/api/v1/health":
        ok, h = False, request.headers.get("authorization", "")
        if h.lower().startswith("basic "):
            try:
                u, _, p = base64.b64decode(h[6:]).decode().partition(":")
                ok = secrets.compare_digest(u, DEMO_USER) and secrets.compare_digest(p, DEMO_PASSWORD)
            except Exception:
                ok = False
        if not ok:
            return Response(status_code=401, headers={"WWW-Authenticate": 'Basic realm="O2C demo"'})
    return await call_next(request)

DATA = adapter.load()
store = Store(os.getenv("O2C_DB", "o2c_demo.db"))
store.log("system", "Platform", "session_start", {"adapter": adapter.name, "llm": llm.info()},
          f"Data loaded: {len(DATA['customers'])} customers, {len(DATA['invoices'])} invoices, "
          f"{len(DATA['payments'])} receipts, {len(DATA['orders'])} sales orders")


def engine() -> Engine:
    rev = store.reviews()
    for p in DATA["payments"]:
        p["review"] = rev.get(p["id"], "Proposed")
    return Engine(DATA, store.cfg())


def role_of(h: str | None) -> str:
    return h if h in ROLES else "Finance Analyst"


def need(role: str, perm: str, ag: str, tool: str, inp: dict):
    if perm not in ROLES[role]:
        store.log(role, AGENTS[ag], tool, inp, "Permission denied", "DENIED")
        who = "Approver (Finance Manager)" if perm == "approve" else "Platform Administrator"
        raise HTTPException(403, f"Your role ({role}) cannot do this. Switch to “{who}”.")


class ChatIn(BaseModel):
    agent: str = "ar"
    message: str
    selected_customer: str | None = None


class TextIn(BaseModel):
    text: str


class DecisionIn(BaseModel):
    decision: str
    body: str | None = None


class DraftIn(BaseModel):
    customer_id: str


class EventIn(BaseModel):
    tool: str
    input: dict = {}
    result: str = ""


@app.get("/api/v1/health")
def health():
    return {"status": "ok", "adapter": adapter.name, "llm": llm.info(), "synthetic_data": True, "sap_write_access": False}


@app.post("/api/v1/llm/test")
def llm_test(x_demo_role: str | None = Header(None)):
    r = llm.test()
    store.log(role_of(x_demo_role), AGENTS["sys"], "llm_connection_test", {"provider": r["provider"], "model": r["model"]},
              r["detail"][:300], "OK" if r["ok"] else "ERROR")
    return r


@app.get("/api/v1/o2c/state")
def state(x_demo_role: str | None = Header(None)):
    E = engine()
    return dict(cfg=E.cfg, defaults=DEFAULTS, fx=FX, customers=E.C, invoices=E.INV, payments_raw=E.PAY, orders_raw=E.SO,
                ar=E.ar(), payments=E.pay_rows(), matches={p["id"]: E.match(p) for p in E.PAY}, orders=E.so_rows(),
                cycle=E.cycle(), ageing=E.ageing(), tests=E.tests(), tools=contracts(E), drafts=store.drafts(),
                audit=store.audit(), llm=llm.info(), role=role_of(x_demo_role))


@app.get("/api/v1/o2c/tools")
def list_tools():
    return contracts(engine())


@app.post("/api/v1/o2c/tools/{name}")
def call_tool(name: str, args: dict | None = None, x_demo_role: str | None = Header(None)):
    if name not in TOOLS:
        raise HTTPException(404, "NOT_FOUND: unknown tool")
    args, role, t = args or {}, role_of(x_demo_role), TOOLS[name]
    missing = [k for k in t["required"] if not args.get(k)]
    if missing:
        raise HTTPException(400, f"VALIDATION_ERROR: missing {', '.join(missing)}")
    res = t["run"](engine(), args, dict(store=store, role=role, agent=AGENTS[t["ag"]]))
    store.log(role, AGENTS[t["ag"]], name, args, f"{len(res.get('rows', []))} record(s) returned (API)")
    return {"summary": res["text"], "source": res.get("src"), "records": public_records(res), "draft_id": res.get("draft_id")}


@app.post("/api/v1/o2c/chat")
def chat(body: ChatIn, x_demo_role: str | None = Header(None)):
    ag = body.agent if body.agent in ("ar", "cash", "proc") else "ar"
    return agent.run_chat(engine(), store, AGENTS[ag], body.message, body.selected_customer, role_of(x_demo_role))


@app.post("/api/v1/o2c/remittance/analyse")
def remittance(body: TextIn, x_demo_role: str | None = Header(None)):
    p, m = engine().parse_remittance(body.text[:20000])
    store.log(role_of(x_demo_role), AGENTS["cash"], "match_incoming_payment",
              {"source": "remittance_text", "customer_id": p["cust"], "amount": p["amt"], "currency": p["cur"]},
              f"{m['type']} – confidence {m['conf']}%")
    return {"payment": p, "match": m}


@app.post("/api/v1/o2c/payments/{pid}/review")
def review_payment(pid: str, body: DecisionIn, x_demo_role: str | None = Header(None)):
    role, inp = role_of(x_demo_role), {"payment_id": pid, "decision": body.decision}
    need(role, "approve", "cash", "review_match_proposal", inp)
    if not any(p["id"] == pid for p in DATA["payments"]):
        raise HTTPException(404, "NOT_FOUND: unknown receipt")
    if body.decision not in ("Accepted for manual posting", "Rejected"):
        raise HTTPException(400, "VALIDATION_ERROR: decision")
    store.set_review(pid, body.decision)
    store.log(role, AGENTS["cash"], "review_match_proposal", inp, "Review recorded – no SAP posting")
    return {"ok": True}


@app.post("/api/v1/o2c/drafts")
def create_draft(body: DraftIn, x_demo_role: str | None = Header(None)):
    role, E = role_of(x_demo_role), engine()
    text = E.email_body(body.customer_id)
    if not text:
        raise HTTPException(400, "VALIDATION_ERROR: customer has no overdue items")
    d = store.add_draft(body.customer_id, text, role)
    store.log(role, AGENTS["ar"], "draft_collection_email", {"customer_id": body.customer_id}, f"Draft {d['id']} created – not sent")
    return d


@app.post("/api/v1/o2c/drafts/{did}/review")
def review_draft(did: str, body: DecisionIn, x_demo_role: str | None = Header(None)):
    role, inp = role_of(x_demo_role), {"draft_id": did, "decision": body.decision}
    need(role, "approve", "ar", "review_email_draft", inp)
    d = store.draft(did)
    if not d:
        raise HTTPException(404, "NOT_FOUND: unknown draft")
    store.set_draft(did, body.decision, body.body if body.body is not None else d["body"])
    store.log(role, AGENTS["ar"], "review_email_draft", inp, "Review recorded – no email sent")
    return {"ok": True}


@app.put("/api/v1/o2c/rules")
def set_rules(values: dict, x_demo_role: str | None = Header(None)):
    role = role_of(x_demo_role)
    need(role, "admin", "sys", "update_business_rule", values)
    old = store.cfg()
    for k, v in values.items():
        if k not in DEFAULTS or not isinstance(v, (int, float)) or v < 0:
            raise HTTPException(400, f"VALIDATION_ERROR: {k}")
        store.set_rule(k, v)
        store.log(role, AGENTS["sys"], "update_business_rule", {"rule": k, "from": old[k], "to": v}, "Rule updated")
    return store.cfg()


@app.post("/api/v1/o2c/rules/reset")
def reset_rules(x_demo_role: str | None = Header(None)):
    role = role_of(x_demo_role)
    need(role, "admin", "sys", "update_business_rule", {"reset": True})
    store.reset_rules()
    store.log(role, AGENTS["sys"], "update_business_rule", {"reset": True}, "Rules reset to defaults")
    return store.cfg()


@app.post("/api/v1/audit/event")
def audit_event(body: EventIn, x_demo_role: str | None = Header(None)):
    if body.tool not in ("export_analysis", "switch_role"):
        raise HTTPException(400, "VALIDATION_ERROR: tool")
    store.log(role_of(x_demo_role), AGENTS["sys"], body.tool, body.input, body.result[:200])
    return {"ok": True}


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(FRONTEND / "index.html")
