# Architecture

```mermaid
flowchart TD
    A["External MCP client"] -->|"Bearer + Streamable HTTP"| M["MCP server /mcp"]
    B["Genie responsive web UI"] -->|"SSE /api/chat"| G["Agent orchestrator"]
    G -->|"OpenAI-compatible tool calling (optional)"| L["LLM provider"]
    G -->|"Official MCP client + same bearer"| M
    B -->|"REST"| C["Commerce domain service"]
    M --> C
    C --> D[("SQLite transactional user state")]
    C --> E["Original dataset JSON catalogue"]
```

## Components

- `app/models.py`: Pydantic profile, catalog, cart, order and auth contracts.
- `app/commerce.py`: authorization lookups, scrypt passwords, token hashes, filter/ETA functions, transactional mutations, validation and order simulation.
- `app/mcp_server.py`: official FastMCP adapter with 8 typed tools; stateless Streamable HTTP, bearer-token verifier, per-request user identity.
- `app/agent.py`: actual MCP client, optional LLM function calling, developer-mode rule parser, per-user conversation state and confirmation gate.
- `app/main.py`: REST, SSE orchestration, server lifespan and static frontend.
- `app/static/`: dependency-free HTML, CSS and JavaScript, responsive three-column chat/cart dashboard, profile/auth, catalog explorer, orders and tool setup.
- `data/`: untouched JSON catalog and intent file.
- `tests/`, `scripts/`: unit and real MCP integration tests, browser test and end-to-end intent evaluation.

## Checkout transaction

1. Discover compatible choices through MCP search and menu.
2. Add a dish by ID; the service re-reads catalog price and checks profile, restaurant state and explicit budget before committing.
3. Preview locks the exact cart snapshot (including price, ETA, quantities and budget) into a per-user confirmation record with five-minute expiry.
4. The client presents preview and solicits consent. High-value order needs a second confirmation. The web agent does not expose place_order to the LLM.
5. Place checks owner, expiry, snapshot, high-value flag and revalidates cart in one SQLite write transaction, inserts order, consumes confirmation and clears cart. Replay cannot create a second order.
6. Track computes a simulated status using the order creation time. Cancellation is authorized to the order owner and only before dispatch.

## Data model

```
users (id PK, email UNIQUE, password_hash, profile JSON)
tokens (digest PK, user_id FK, expires)
cart (user_id FK, dish_id, qty, composite PK)
cart_limits (user_id PK/FK, max_total)
previews (id PK, user_id FK, snapshot JSON, expires)
orders (id PK, user_id FK, snapshot JSON, address, created, cancelled)
```

The read-only catalog preserves original IDs in memory; menus are indexed by restaurant ID. User data is stored in SQLite. IMMEDIATE transactions prevent checkout races. Profile changes clear cart and preview to prevent stale consent and address errors.

## Security model and limitations

Backend access control is authoritative; LLM output cannot decide ownership or prices. All SQL inputs are parameterized. Tool schemas validate types and ranges. Untrusted descriptions never enter model context. Token digests provide protection against disclosure from DB alone. Passwords use salted scrypt.

The evaluation endpoint creates guest accounts without credentials by design; disable it for ordinary deployment. A production service should include HTTPS, quotas and login rate limiting, email verification, token revocation/refresh, persistent cart/request policy storage beyond demo constraints, a managed database, shared chat state, monitoring, reviewed OAuth flow, privacy controls and stronger model-based red-team evaluations. The current app is a runnable first version rather than a production delivery system.

The direct MCP adapter requires a valid preview and high-value flag but cannot verify that an arbitrary external assistant asked a human for consent; the external client owns that interaction. The web orchestration enforces explicit affirmative messages before invoking placement.

The fallback parser is intentionally limited. LLM mode enforces profile-level prohibitions in commerce code and checks recognized additional request constraints against observed tool data. Arbitrary natural-language constraints are not guaranteed to be parsed or preserved in the initial version. Address coordinates are supplied via API or default to city centers. Synthetic data may lack a dish in a requested city; the agent does not fabricate it.
