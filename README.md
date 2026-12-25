# Twiggy Genie

A food-ordering assistant with an authenticated **remote MCP server**, a commerce backend, and a conversational web application. Built using the supplied India AI Open dataset (120 restaurants, 3,000 dishes, six Indian cities). All orders are simulated.

## Run locally (Windows, macOS or Linux)

Requires Python 3.11+ (tested on Python 3.12).

```bash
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

## Connect a real LLM

Copy `.env.example` to `.env` and enter your own provider credentials (do not commit this file).

```ini
LLM_API_KEY=your-key
LLM_MODEL=your-tool-calling-model
LLM_BASE_URL=https://api.openai.com/v1
```

For another provider, use its OpenAI-compatible chat-completions base URL and model ID (the model must support function/tool calling). Then launch:

```bash
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --env-file .env
```

The LLM selects and calls the genuine MCP tools. The application streams live tool-call events and incremental response text over SSE. The current provider implementation receives each model response as a whole and streams chunks of the completed answer; it is not native token-by-token provider streaming.

The configured LLM mode has not been tested against a live provider because no API key was supplied. Demo mode is not an LLM and its results must not be represented as LLM accuracy.

## Eight required MCP tools

The endpoint is `http://127.0.0.1:8000/mcp`, using the official Python SDK's stateless Streamable HTTP transport. Requests include an Authorization bearer token. Tools have typed input and structured output schemas.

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
curl -X POST http://127.0.0.1:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

Each call returns a new user's `token` and profile. Tokens expire after 24 hours and are stored hashed. Use `Authorization: Bearer <token>` for REST and MCP. Supported diet values: `veg`, `jain`, `eggetarian`, `nonveg`.

### Test with a real MCP client

```bash
python scripts/check_mcp.py
```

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

With server running:
```bash
python -m unittest discover -s tests -v
python scripts/check_mcp.py
python scripts/evaluate.py
```

`scripts/evaluate.py` runs the original 40 sample intents via the web chat SSE endpoint and MCP server, creates a fresh user for each, checks cart constraints and confirmation, and confirms normal-order happy paths. For a high-value test it checks that the first "yes" does not place an order. Metrics include both initial request and applicable confirmation turn's latency/tool calls. Cost is $0 in demo mode (no external model calls); LLM mode reports cost only with the model's actual prices passed in `--input-per-million` and `--output-per-million`. The report is written to `eval-results.json`.

### Measured results (local demo mode, 40 intents)

| Metric | Result |
|---|---:|
| Task success | 35/40 (87.5%) |
| Constraint violations | 0 |
| Mean MCP tool calls | 4.15 |
| Mean end-to-end latency | 269.05 ms |
| External model cost | $0.00 |

All nine commerce unit tests and the real MCP integration script passed. Five intents failed strict completion: #5 requests paneer biryani in Pune; #15 and #29 request chicken biryani in Delhi and Pune; #20 and #34 request compatible desserts under ₹150 in Mumbai and Hyderabad. The original dataset offers no matching open-restaurant dishes in those cities. The app responds with a transparent refusal/alternative request; it does not fabricate results. Intent #6 refers to a restaurant name absent from the supplied dataset, so an honest alternative prompt is accepted. The dedicated integration test verifies the high-value confirmation requirement independently.

The optional browser smoke test is included but could not be executed here because the installed Chromium executable was unavailable. HTML/JavaScript syntax and API flows were checked. The results are local measurements, not independently verified competition scores.


## Deployment

For a cloud deployment, run the same ASGI application behind HTTPS; set `PUBLIC_BASE_URL`, `MCP_ALLOWED_HOSTS`, `MCP_ALLOWED_ORIGINS`, a persistent writable `TWIGGY_DB` path and the LLM settings. Set `ENABLE_EVAL_TOKEN=false` outside a controlled evaluation environment. Use one worker unless chat session state is migrated to a shared datastore. For deployments exposing the evaluator endpoint, isolate it with rate limits and operational controls. See ARCHITECTURE.md for design trade-offs.

The included Dockerfile is an optional deployment starting point.
A public GitHub repository and live deployment have not been created; publish the project to a new public repository and deploy before submission if required by the challenge.
