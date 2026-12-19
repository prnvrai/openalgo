# OpenAlgo Repository Rules (`prnvrai/openalgo`)

See also [OPENALGO_DOCS_NOTES.md](docs/OPENALGO_DOCS_NOTES.md) for full details from <https://docs.openalgo.in/>.

## Upgrade & Custom Fork Rules (CRITICAL)

- **Remotes:** `fork` = `https://github.com/prnvrai/openalgo.git`, `origin` = `https://github.com/marketcalls/openalgo.git`.
- **NEVER run `cp .sample.env .env`** on an existing install — it overwrites broker keys and replaces `API_KEY_PEPPER`, permanently invalidating stored password hashes and encrypted broker tokens. Diff `.sample.env` against `.env` and append only new keys.
- **Prefer extension points over core edits:** put custom strategies in `strategies/scripts/`, custom indicators in `strategies/indicators/`, and config in `.env` so upgrades leave them untouched.
- **Keep custom work committed on a dedicated branch in `fork`.** Never run OpenAlgo's built-in updater / `git pull` on a dirty branch — it pulls `origin` on the active branch and does not auto-merge upstream or restore stashed edits.
- **Safe upstream merge:** fetch `origin`, merge into a temp branch, resolve conflicts, run `uv sync`, rebuild `frontend/dist` only if UI source changed (`cd frontend && npm install && npm run build && cd ..`), run `uv run upgrade/migrate_all.py`, test, then push/deploy. Do not run `install/update.sh` or `install\update.bat` blindly on a customized fork branch.
- Leave `.env`, `db/*.db`, `strategies/scripts/`, and `strategies/indicators/` untouched during updates.

## API, Sandbox & Hosting

- **Historical Data:** `POST /api/v1/history` (`apikey`, `symbol`, `exchange`, `interval`, `start_date`, `end_date`). Default `API_RATE_LIMIT` is `50/s` (`ORDER_RATE_LIMIT` / `SMART_ORDER_RATE_LIMIT` = `10/s`, HTTP `429` when exceeded). Broker limits are tighter than OpenAlgo's.
- **Analyzer Mode (Sandbox):** `POST /api/v1/analyzer` (status) and `POST /api/v1/analyzer/toggle` (`mode: true` = `db/sandbox.db`). Always verify new/converted strategies in Analyzer mode first.
- **Python Strategy Hosting (`/python`):** scripts <= 1 MB in `strategies/scripts/`, metadata in `strategies/strategy_configs.json`, IST scheduling mandatory (exchange calendar enforced).
- **WebSocket Proxy:** multiplex feeds through `ws://127.0.0.1:8765` (local) / `wss://<domain>/ws` (prod).

## Broker & Infrastructure Notes

- **Static IP (SEBI):** live order placement/modification/cancellation requires a registered static IP whitelisted in the broker portal (Shoonya Prism / Fyers MyAPI); exchanges cap updates to once per week.
- **Shoonya (Finvasia):**
  - OpenAlgo `.env` format: `BROKER_API_KEY=userid:::client_id`, `BROKER_API_SECRET=secret_code`.
  - Allowlisted Shoonya VM: **`137.23.56.37`** (`~/.config/shoonya-rebalance/`, `/opt/shoonya-collector/`). Daily 1m timers run there (`shoonya-1m-master.timer` `08:45 IST`, `shoonya-1m-nse-bse.timer` `15:35 IST`, `shoonya-1m-mcx.timer` `23:40 IST`).
  - `TPSeries` requires `Content-Type: application/x-www-form-urlencoded` and covers `EQ`, `NFO`, `BFO`, and `MCX` (index spot `26000` returns `Token not prsent`).
- **Fyers:** tokens expire at midnight IST (re-auth via `/broker` daily).
- **Daily EOD & 3-Way Sync:**
  - `openalgo-vm` (`140.245.2.130`): runs `openalgo-bhavcopy-sync.timer` (`19:00` & `23:55 IST`) -> uploads daily Parquets to `prnvrai/india-market-lake` -> `vm_disk_guard.py` prunes oldest HF-verified VM files at `>= 80%` disk down to `< 70%`.
  - Local PC: Windows Task Scheduler `\OpenAlgo HF Lake Sync` (`AtLogOn` + daily `00:15 IST`) runs `F:\openalgo-trial\track-a\sync_from_hf.py` into `F:\OuroborosData\lake\`.

## Safety

- Never place, simulate, or test a live trade/order/payment without explicit written confirmation.
- Never print, commit, or copy secret values (API keys, passwords, TOTP seeds, tokens, `API_KEY_PEPPER`).

## Local GitBook Archive & Release Notes (`2026-12-19`)

- Full offline copy saved at `F:\openalgo-trial\docs-archive\openalgo-gitbook\`:
  - `llms-full.txt` (`951 KB`, `11,511` lines of Markdown)
  - `llms.txt` (`56 KB`, index of all `549` `.md` pages)
  - `sitemap-pages.xml` (`96 KB`)
  - `pages\` (`version-2.0.4.3-released.md`, `version-2.0.4.2-released.md`, `gthread-migration.md`, `upgrade.md`, `maintaining-a-custom-repository.md`, `windows-with-caddy.md`, `30-upgrade-procedure.md`, `shoonya.md`, `fyers.md`)
- Online docs MCP server (if available): `https://docs.openalgo.in/~gitbook/mcp`.
- **Latest release checked:** `Version 2.0.4.3` (`2026-12-18`) — adds **OpenCode (1.x/2.x)** and **Google Antigravity** as Agent engines (with Claude Code & Codex), unified model menu, per-bot skills/automations/alerts/chat links, header update badge, agent export/import, CoinDCX, RMoney one-click login, and Nubra NIFTY/SENSEX streaming fix.
