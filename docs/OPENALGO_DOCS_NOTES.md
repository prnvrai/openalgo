# OpenAlgo Docs Notes & Key Reminders

Source: <https://docs.openalgo.in/> (checked `2026-12-19`)
Applies to: `F:\openalgo-trial\openalgo` (`fork`: `prnvrai/openalgo`, `origin`: `marketcalls/openalgo`) and Oracle VM `/opt/openalgo`.

---

## 1. Upgrading OpenAlgo Safely (CRITICAL)

Reference: <https://docs.openalgo.in/installation-guidelines/getting-started/upgrade>

- **NEVER run `cp .sample.env .env` on an existing install.**
  - Overwrites broker keys and replaces `API_KEY_PEPPER`, permanently invalidating stored password hashes and encrypted broker tokens.
- **When upstream adds new `.env` keys:** diff `.sample.env` against `.env` and manually append **only** the new lines.
- **Custom Repository Workflow (our fork `prnvrai/openalgo`):**
  - Reference: <https://docs.openalgo.in/installation-guidelines/getting-started/maintaining-a-custom-repository>
  - Before changing core files, prefer extension points (`strategies/scripts/`, `strategies/indicators/`, `.env` config) since they survive updates untouched.
  - Keep custom code on a dedicated branch inside `fork` (`prnvrai/openalgo`).
  - OpenAlgo's built-in updater runs `git pull` on the **current active branch** — it does not merge `origin` (`marketcalls/openalgo`) into your fork branch, and stashed changes are not auto-restored.
  - Safe procedure:
    1. Keep custom work committed on a dedicated branch in `fork` (`prnvrai/openalgo`). Never leave uncommitted changes (`app.py`, `frontend/dist/*`) when merging upstream.
    2. Merge `origin` (`marketcalls/openalgo`) into a temporary branch first and resolve conflicts.
    3. Sync Python dependencies: `uv sync`.
    4. Rebuild frontend **only if UI source changed**: `cd frontend && npm install && npm run build && cd ..`.
    5. Run DB migrations: `uv run upgrade/migrate_all.py`.
    6. Test (`uv run app.py`), then push/deploy.
    7. Leave `.env`, `db/*.db`, `strategies/scripts/`, `strategies/indicators/` untouched (gitignored).
  - Automated install scripts (`sudo bash install/update.sh` on Linux, `install\update.bat` on Windows) pull `origin` on the **current branch** — do not use them blindly on a customized fork branch.
- OpenAlgo checks GitHub for updates on startup and every 12 hours (header badge + optional Telegram/WhatsApp alert).

---

## 2. Historical Data & Rate Limits

- **Endpoint:** `POST /api/v1/history` (local: `http://127.0.0.1:5000/api/v1/history`)
- **Required fields:** `apikey`, `symbol`, `exchange`, `interval` (`1m`, `5m`, `D`, etc.), `start_date` (`YYYY-MM-DD`), `end_date` (`YYYY-MM-DD`).
- **Response:** `status: "success"`, `data: [{timestamp, open, high, low, close, volume, oi}, ...]`.
- **Rate Limits (`.env`):**
  - `API_RATE_LIMIT`: default `50/s` (covers history, quotes, multi-quotes, depth, ticker, intervals, search, options analytics).
  - `ORDER_RATE_LIMIT` / `SMART_ORDER_RATE_LIMIT`: default `10/s`.
  - Exceeding limits returns **HTTP 429**.
- **Remember:** Broker-side limits are usually tighter (e.g., Fyers free/standard history rate limit is lower than OpenAlgo's `50/s`).

---

## 3. Analyzer Mode (Sandbox)

- **Purpose:** Local paper/sandbox execution stored in `db/sandbox.db` — routes orders/positions/funds/PnL locally while **still pulling live quotes/history from the active broker**.
- **Endpoints:**
  - Status: `POST /api/v1/analyzer`
  - Toggle: `POST /api/v1/analyzer/toggle` with `{"apikey": "...", "mode": true}` (`true` = sandbox, `false` = live).
- **Rule:** Always start and verify new/converted strategies in Analyzer mode before any live approval.

---

## 4. Python Strategy Hosting (`/python`)

- Uploaded `.py` scripts (<= 1 MB) live in `strategies/scripts/`, metadata in `strategies/strategy_configs.json`.
- Each strategy runs as an isolated background subprocess with its own log file; lifecycle & scheduling are managed by the main OpenAlgo worker.
- **Scheduling is mandatory** (all times IST). Exchange calendar (holidays, partial sessions, special sessions) is enforced automatically for securities exchanges (`NSE`, `BSE`, `NFO`, `BFO`, `MCX`); `Run 24/7` bypasses holiday checks for crypto.
- For Docker deployments, mount/persist the `strategies` volume.

---

## 5. Static IP, WebSockets & Broker Setup

- **Static IP (SEBI / Exchange compliance):**
  - Live API order placement/modification/cancellation requires a registered **static public IP** whitelisted in the broker developer portal (Shoonya Prism / Fyers MyAPI).
  - Home broadband IPs are dynamic — order routing breaks when IP changes, and exchanges generally cap static IP changes to **once per calendar week**.
  - Pure market-data consumption (read-only WebSocket/history) is not the main order-routing trigger, though broker-specific portal rules still apply.
- **WebSocket Proxy:**
  - OpenAlgo multiplexes broker feeds through one internal proxy (`ws://127.0.0.1:8765` locally, `wss://<domain>/ws` in production). Connect multiple strategies/UIs to the proxy instead of opening separate broker sockets.
- **Shoonya (Finvasia):**
  - `BROKER_API_KEY` format in OpenAlgo `.env`: `userid:::client_id`; `BROKER_API_SECRET`: secret code; `REDIRECT_URL`: `https://openalgo.local/shoonya/callback`.
  - Session tokens expire daily (no refresh token). Our existing allowlisted Shoonya VM is **`137.23.56.37`** (`~/.config/shoonya-rebalance/{auto-login.json,oauth.json,session.json}`).
- **Fyers:**
  - Requires `APP ID`, `Secret ID`, and `Redirect URL` from Fyers MyAPI Dashboard.
  - Session tokens expire at midnight IST (re-auth via `/broker` daily).

---

## 6. Windows Local HTTPS (Caddy / `openalgo.local`)

Reference: <https://docs.openalgo.in/installation-guidelines/getting-started/windows-with-caddy>

1. Add `127.0.0.1 openalgo.local` to `C:\Windows\System32\drivers\etc\hosts` (as Admin); verify with `ping openalgo.local`.
2. In the OpenAlgo repo root, create `Caddyfile` (no `.txt` extension):
   ```caddy
   openalgo.local {
       reverse_proxy localhost:5000
   }
   ```
3. Run Caddy as Administrator on first launch so it installs its local root CA into Windows trust store (`https://openalgo.local` works without SSL warnings — required for broker callbacks like `https://openalgo.local/shoonya/callback`).
