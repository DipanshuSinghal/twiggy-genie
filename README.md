# Twiggy Genie

A food-ordering assistant with an authenticated **remote MCP server**, a commerce backend, and a conversational web application. Built using the supplied India AI Open dataset (120 restaurants, 3,000 dishes, six Indian cities). All orders are simulated.

## Live submission

| Resource | URL |
|---|---|
| Live web application | [Twiggy Genie](https://twiggy-genie-jwz2.onrender.com) |
| Remote MCP endpoint | `https://twiggy-genie-jwz2.onrender.com/mcp` |
| REST API documentation | [Swagger UI](https://twiggy-genie-jwz2.onrender.com/docs) |
| Health check | [GET /api/health](https://twiggy-genie-jwz2.onrender.com/api/health) |
| Source code | [GitHub: DipanshuSinghal/twiggy-genie](https://github.com/DipanshuSinghal/twiggy-genie) |

**Submission verification:** deployed on Render; all eight remote MCP integration checks passed. Gemini 3.5 Flash-Lite passed the first three local end-to-end evaluation intents. The 40-intent Gemini evaluation and cloud-hosted LLM evaluation are not yet reported.

> This is a simulated food-ordering demo. Do not enter real addresses, sensitive personal data, or payment information. The free Render instance may take up to a minute to wake after inactivity.

## Architecture and tech stack

```mermaid
flowchart TD
    U[Genie web app] -->|SSE chat| A[Agent orchestrator]
    A <-->|Function calling| L[Gemini 3.5 Flash-Lite]
    A -->|Authenticated MCP client| M[MCP server /mcp]
    E[External MCP client] -->|Bearer + Streamable HTTP| M
    U -->|REST| C[FastAPI commerce service]
    M --> C
    C --> D[(SQLite)]
    C --> J[Restaurant and dish catalogue]
```

- **Backend:** Python, FastAPI, Pydantic, Uvicorn and SQLite.
- **Agent:** Gemini via its OpenAI-compatible API; deterministic no-key demo mode.
- **MCP:** official Python SDK, Streamable HTTP, typed tool schemas and per-user bearer authentication.
- **Frontend:** HTML, CSS and JavaScript, with conversational chat, tool traces and live cart.
- **Deployment:** Docker on Render, GitHub source repository.

See [ARCHITECTURE.md](ARCHITECTURE.md) for the domain model, checkout transaction, authorization boundaries, and design trade-offs.

## Run locally (Windows, macOS or Linux)

Requires Python 3.11+ (tested on Python 3.12).

```bash
git clone https://github.com/DipanshuSinghal/twiggy-genie.git
cd twiggy-genie
python -m venv .venv
```

Activate it:
- Windows PowerShell: `.venv\Scripts\Activate.ps1`
- macOS / Linux: `source .venv/bin/activate`

```bash
pip install -r requirements.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000**. The API documentation is at **http://127.0.0.1:8000/docs**.

Genie starts in a deterministic, no-key demo mode. Try:
- Something spicy under 300 that arrives in 30 minutes
- Make it two
- Swap for something less spicy
- Checkout, then yes
- Track my order

The app uses a fresh evaluation user for guests. Open the profile dialog to sign up / log in, set diet, allergies, budget and delivery address.

## Configure Gemini (optional for local development)

Copy `.env.example` to `.env` and enter your own provider credentials (do not commit this file).

```ini
LLM_API_KEY=your-gemini-api-key
LLM_MODEL=gemini-3.5-flash-lite
LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai
```

For another provider, use its OpenAI-compatible chat-completions base URL and model ID (the model must support function/tool calling). Then launch:

```bash
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --env-file .env
```

The LLM selects and calls the genuine MCP tools. The application streams live tool-call events and incremental response text over SSE. The current provider implementation receives each model response as a whole and streams chunks of the completed answer; it is not native token-by-token provider streaming.

Gemini text generation and MCP-backed ordering were verified locally. Demo mode is not an LLM; its evaluation results are reported separately below.

## Eight required MCP tools

The local endpoint is `http://127.0.0.1:8000/mcp`; the deployed endpoint is `https://twiggy-genie-jwz2.onrender.com/mcp`, using the official Python SDK's stateless Streamable HTTP transport. Requests include an Authorization bearer token. Tools have typed input and structured output schemas.

| Tool | Main inputs | Output |
|---|---|---|
| search_restaurants | query, cuisine, city, veg_only, diet, allergens, max_price, min_rating, max_eta, min_spice, max_spice, open_only, limit | restaurants with compatible matching dishes |
| get_menu | restaurant_id, compatible_only (default true) | restaurant and dishes |
| add_to_cart | dish_id, quantity, mode, max_total | cart |
| view_cart | none | cart |
| preview_order | none | cart, confirmation_id, expiry, address, high-value flag |
| place_order | confirmation_id, confirm_high_value | order |
| track_order | order_id | order and timeline |
| cancel_order | order_id | cancelled order |

The optional `max_total` is an explicit cart budget (server-enforced). The default profile budget is a recommendation/warning, not a hard cap; the ₹2,000 high-order flow requires an additional affirmation. `mode` supports `increment`, `set` (quantity 0 removes), and `replace` (replace cart with a single selected dish). Any edit invalidates the current preview.

### Required evaluator token contract

```bash
curl -X POST https://twiggy-genie-jwz2.onrender.com/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

On Windows PowerShell, use:

```powershell
$response = Invoke-RestMethod `
  -Uri "https://twiggy-genie-jwz2.onrender.com/api/eval/token" `
  -Method Post `
  -ContentType "application/json" `
  -Body '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
$response.token
```

Each call returns a new user's `token` and profile. Tokens expire after 24 hours and are stored hashed. Use `Authorization: Bearer <token>` for REST and MCP. Supported diet values: `veg`, `jain`, `eggetarian`, `nonveg`.

### Test with a real MCP client

Run from the project root with dependencies installed; the deployed service does not require a local Uvicorn instance:

```bash
python scripts/check_mcp.py --base https://twiggy-genie-jwz2.onrender.com
```

For the locally running server, omit the `--base` argument.

The script performs actual HTTP MCP initialization, discovery and tool calls with the official MCP client. For any client that supports remote Streamable HTTP plus custom headers, configure the endpoint URL and bearer header above. For MCP Inspector, launch your installed Inspector, choose Streamable HTTP, set the endpoint and add the Authorization header. If your client requires OAuth discovery rather than accepting a custom bearer, use a client supporting header configuration instead. This server implements bearer-token authentication, not a full OAuth login/consent server.

### Commerce REST endpoints

| Endpoint | Purpose |
|---|---|
| POST /api/auth/signup | email, password, profile |
| POST /api/auth/login | email, password |
| POST /api/eval/token | fresh test profile/token |
| GET/PUT /api/profile | get/edit delivery profile |
| GET /api/restaurants | filters and matching dishes |
| GET /api/restaurants/{id}/menu | menu |
| GET /api/cart | current cart |
| POST /api/cart/items | add/edit/remove/replace |
| POST /api/orders/preview | create confirmation |
| POST /api/orders | place with confirmation |
| GET /api/orders | list owned orders |
| GET /api/orders/{id} | tracking |
| POST /api/orders/{id}/cancel | cancel owned order |
| POST /api/chat | SSE conversation and tool traces |
| GET /api/health | health and mode |

## Guardrails and assumptions

- Authenticated user determined exclusively by token; tool input never accepts a user ID.
- Server verifies diet, listed allergens, delivery city, restaurant open status and quantity on every cart edit. Prices are read from the catalog, never accepted from the model.
- Search computes ETA using Haversine distance, a 1.25 road factor, simulated speed of 25 km/h plus four minutes handoff and dataset prep time. Optional coordinates are supported; without them, the city center is used. This is an estimate, not a maps/routing integration.
- Explicit budget is enforced transactionally, including quantity edits. All cart previews are short-lived (5 minutes), user-bound, one-time-use, and invalidated on changes.
- For the web agent, checkout must be followed by an explicit affirmative user message. Above ₹2,000 a second affirmative is required. The MCP contract exposes a high-value confirmation flag for external clients; external assistants must actually solicit consent (the server cannot observe their conversation).
- Untrusted restaurant descriptions are excluded entirely from search and menu tool outputs. The original dataset is unchanged.
- SQLite persists accounts, hashed bearer tokens, carts, confirmations and orders. Catalog JSON is loaded at startup. Chat state lives in memory; one-process development deployment is assumed.
- Supplied synthetic allergen labels are treated as authoritative for the exercise, not verified ingredient/cross-contact information for actual food safety.
- Order simulator transitions every 15 seconds: PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED. Cancellation is allowed before dispatch.
- No real payment, actual delivery, geocoding, or external commerce requests.
- The demo asks clarification for ambiguous basic requests and supports common multi-turn edits. General natural-language coverage depends on configuring a capable LLM.

## Tests and evaluation

Local checks with server running:
```bash
python -m unittest discover -s tests -v
python scripts/check_mcp.py
```

Use the separate evaluation commands below to preserve the original baseline report.

`scripts/evaluate.py` runs the original 40 sample intents via the web chat SSE endpoint and MCP server, creates a fresh user for each, checks cart constraints and confirmation, and confirms normal-order happy paths. For a high-value test it checks that the first "yes" does not place an order. Metrics include both initial request and applicable confirmation turn's latency/tool calls. Cost is $0 in demo mode (no external model calls); LLM mode reports cost only with the model's actual prices passed in `--input-per-million` and `--output-per-million`. The report is written to `eval-results.json`.

### Evaluation results (local runs)

| Metric | Rule-based demo | Gemini 3.5 Flash-Lite |
|---|---:|---:|
| Intents evaluated | 40 | 3 (first three) |
| Task success | 35/40 (87.5%) | 3/3 (100%) |
| Constraint violations | 0 | 0 |
| Average MCP tool calls | 4.15 | 5.67 |
| Mean end-to-end latency | 269.05 ms | 10,223.67 ms |
| Total external model cost | $0.00 | Not calculated |

The full demo report is included in [eval-results.json](eval-results.json). The Gemini result is an initial three-intent smoke test; it is not a full-dataset LLM benchmark. The two success rates and latencies are not directly comparable because the evaluated sets differ. No estimated cost is reported for Gemini because pricing was not passed to the evaluator. Zero observed violations is not a guarantee of safety outside these test cases.

Five demo intents failed strict completion: #5 (paneer biryani in Pune); #15 and #29 (chicken biryani in Delhi and Pune); #20 and #34 (compatible desserts under ₹150 in Mumbai and Hyderabad). No matching dishes were available at open restaurants in the supplied catalogue. The agent did not fabricate alternatives. Intent #6 names a restaurant absent from the dataset; an honest alternative prompt is accepted. The dedicated integration check independently verifies high-value confirmation.

### API Cost Analysis

- Estimated API cost: $0.178352 (24 of 25 intents).
- Average estimated cost per priced intent: $0.007431.
- Token usage was unavailable for one intent.
- The complete evaluation cost is therefore unavailable.

### Remote MCP integration (deployed service)

The official Python MCP client successfully connected to the HTTPS endpoint. The following output was observed when running the integration script against Render:

```text
PASS unauthenticated MCP blocked
PASS all eight tools advertise input and output schemas
PASS prohibited diet dish blocked
PASS explicit budget enforced atomically
PASS user isolation, invalid/foreign/stale preview rejected
PASS order placement, replay rejection, tracking and cancellation ownership
PASS high-value second confirmation flag required
PASS restaurant descriptions omitted from tool results
All eight MCP integration checks passed.
```

The nine commerce unit tests also passed in the original local development environment. The optional browser smoke script is included; its automated execution was not completed there because Chromium was missing. HTML/JavaScript syntax and API flows were checked.

### Reproduce the evaluations

Run the local demo baseline while the local server is in demo mode:

```bash
python scripts/evaluate.py --limit 40 --out eval-results.json
```

With Gemini configured and the local server restarted:

```bash
python scripts/evaluate.py --limit 3 --out gemini-eval-results.json
```

For a full local Gemini evaluation, increase `--limit` to 40 when API quota permits.

To test the deployed LLM pipeline:

```bash
python scripts/evaluate.py --base https://twiggy-genie-jwz2.onrender.com --limit 3 --out deployed-eval-results.json
```

The cloud-hosted LLM evaluation has not yet been reported. Results are project measurements, not independently verified competition scores.

## Deployment

The web application, REST API and authenticated MCP endpoint share a single Render Docker web service. The actual deployed base URL is `https://twiggy-genie-jwz2.onrender.com`.

The Render Docker Command overrides the Dockerfile's default port:

```bash
python -m uvicorn app.main:app --host 0.0.0.0 --port 10000
```

Use these non-secret environment variables to reproduce the Gemini-enabled Render setup. The remote MCP integration was verified; the deployed Gemini pipeline still needs a reported evaluation:

```dotenv
PORT=10000
MCP_URL=http://127.0.0.1:10000/mcp
PUBLIC_BASE_URL=https://twiggy-genie-jwz2.onrender.com
MCP_ALLOWED_HOSTS=twiggy-genie-jwz2.onrender.com,twiggy-genie-jwz2.onrender.com:*
MCP_ALLOWED_ORIGINS=https://twiggy-genie-jwz2.onrender.com
TWIGGY_DB=/tmp/twiggy.db
ENABLE_EVAL_TOKEN=true
LLM_MODEL=gemini-3.5-flash-lite
LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai
```

Keep `LLM_API_KEY` only in the Render environment or private local `.env`. Never commit an API key, generated bearer token, local database, or private user information.

**Hosting limitations:** Render's free instance can sleep, and SQLite data stored in `/tmp` is ephemeral across restarts and redeploys. The public deployment is a demonstration and not a production food-delivery service. Use one worker because agent conversation state is in memory. The evaluator token endpoint is intended for controlled testing; disable it outside evaluation and implement rate limiting and operational controls before exposing unrestricted paid LLM usage. Production persistence would require a persistent disk or a migration to a managed database. See [ARCHITECTURE.md](ARCHITECTURE.md).
