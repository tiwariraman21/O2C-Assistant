# O2C AI Agent Suite — demo build (ECC first, Joule ready)

Prepared for the Eaton engagement. **All data is synthetic.** No SAP system is connected and the
application cannot post, release, change or send anything.

## Run it

```bash
# Option A — Python
cd backend
pip install -r requirements.txt
uvicorn app.main:app --port 8000        # open http://localhost:8000

# Option B — Docker
cp .env.example .env
docker compose up --build               # open http://localhost:8000
```

API documentation is generated at `http://localhost:8000/docs`.

`frontend/index.html` can also be opened directly as a file (double-click). In that mode it runs
on its own built-in rules and data, with no backend and no LLM. The blue bar at the top says which
mode you are in.

## Turn on a real LLM

Without configuration the agent runs in **rule mode**: a keyword router chooses the tool.
To use a model, set these before starting the server (or put them in `.env` for Docker):

```bash
# Groq
export LLM_PROVIDER=groq GROQ_API_KEY=gsk_...        # optional: GROQ_MODEL=<tool-use model>

# OpenAI-compatible endpoint (hosted or local)
export LLM_PROVIDER=openai LLM_BASE_URL=https://.../v1 LLM_API_KEY=... LLM_MODEL=...

# Azure OpenAI
export LLM_PROVIDER=azure AZURE_OPENAI_ENDPOINT=https://<resource>.openai.azure.com \
       AZURE_OPENAI_API_KEY=... AZURE_OPENAI_DEPLOYMENT=... AZURE_OPENAI_API_VERSION=...
```

Locally you can instead copy `.env.example` to `.env` and fill in the key; the server reads that file at start-up. If `LLM_PROVIDER` is left empty, the provider is picked from whichever key is present. To check the key, open Platform > Administration > Connections and press **Test LLM connection**: it shows the provider's real response.

The model must support function/tool calling. In LLM mode:

1. A deterministic guard refuses write requests and prompt-injection phrases before the model is called.
2. The model chooses which of the 18 tools to call and with what arguments.
3. The tools compute every figure from the rules in `rules.py`.
4. The model words the answer. If its text contains a number that is not in the tool results, the
   text is discarded and the rule-based summary is shown instead (logged as `output_validation`).
5. If the model cannot be reached, the request falls back to rule mode and says so.

The LLM path was tested with a stubbed model and a local OpenAI-compatible test server. It has
**not** been run against a real Azure OpenAI or hosted model in this build — do that first.

## Deploy on Render

1. Push this folder to a GitHub repository (private is fine). `.gitignore` already excludes `.env` and the database file.
2. In Render: **New > Blueprint**, pick the repository. `render.yaml` defines the service.
3. Enter `GROQ_API_KEY` and `DEMO_PASSWORD` when asked, then deploy.
4. Open the `onrender.com` URL and sign in with user `demo` and the password you set.

Manual alternative (**New > Web Service**): build `pip install -r backend/requirements.txt`, start
`cd backend && uvicorn app.main:app --host 0.0.0.0 --port $PORT`, plus the same environment variables.

On the free plan the service sleeps when idle, and the audit log, drafts and reviews reset on every restart
because the SQLite file is not on a persistent disk.

## What is in the box

| Path | Purpose |
|---|---|
| `backend/app/rules.py` | Deterministic business rules: ageing, risk, priority, payment matching, order exceptions, cycle time. No LLM or web framework dependency. |
| `backend/app/tools.py` | 18 read-only tools with JSON input/output contracts (the Joule/MCP-ready surface). |
| `backend/app/agent.py` | Policy guard, tool selection (LLM or router), answer validation. |
| `backend/app/llm.py` | Provider abstraction: mock, OpenAI-compatible, Azure OpenAI. Keys from environment only. |
| `backend/app/adapters.py` | SAP adapter interface. `MockEccAdapter` implemented; ECC and S/4 RISE are placeholders. |
| `backend/app/data.py` | Synthetic data generator (12 customers, ~80 invoices, 14 receipts, 56 sales orders). |
| `backend/app/store.py` | Audit log, email drafts, review decisions, rule values (SQLite). |
| `backend/app/main.py` | FastAPI routes, demo role check, serves the UI. |
| `backend/tests/test_o2c.py` | 43 tests: rules recomputed independently, API, permissions, routing, guard, LLM stub. Run `pytest -q` in `backend/`. |
| `frontend/index.html` | Single-file UI. Uses the backend when served by it, otherwise runs standalone. |

## Main endpoints

- `GET  /api/v1/health`
- `GET  /api/v1/o2c/tools` — tool contracts
- `POST /api/v1/o2c/tools/{tool_name}` — call one tool (dates returned as ISO strings)
- `POST /api/v1/o2c/chat` — `{agent, message, selected_customer}`
- `POST /api/v1/o2c/remittance/analyse` — `{text}`
- `POST /api/v1/o2c/payments/{id}/review`, `POST /api/v1/o2c/drafts`, `POST /api/v1/o2c/drafts/{id}/review` — review records only
- `PUT  /api/v1/o2c/rules`, `POST /api/v1/o2c/rules/reset` — Platform Administrator only

## Known gaps against the master prompt

- **Authentication is a demo header** (`X-Demo-Role`). There is no login or identity provider. Do not expose this build outside a demo network.
- **SAP adapters for ECC and S/4 RISE are not implemented.** Interfaces must be confirmed with Eaton first.
- **SQLite, not PostgreSQL.** The four tables map directly; swap when the platform database is available.
- **Frontend is one HTML file, not React/TypeScript.**
- **Remittance parsing uses fixed patterns**, no OCR or document-extraction service.
- **LangGraph is not used.** The agent loop is ~60 lines in `agent.py`; the lifecycle steps are the same.
- **Business thresholds, risk rules, priority weights and FX rates are placeholders** awaiting Eaton's approval.
- The client logo in the header is the file supplied by the project team; replace it from the header or Administration if a higher-resolution version is available.
- The standalone file and the backend generate their synthetic data separately, so the two modes show different numbers.
