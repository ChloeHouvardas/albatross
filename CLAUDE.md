# Intern Radar

Personal project. Spec: `docs/PRD.md`. Goal over structure: catch every Summer 2027 SWE intern role fast.

## How it works
GitHub Actions (`.github/workflows/radar.yml`) runs `main.py` hourly 9am–9pm Eastern via a self-dispatching loop (`-f chain=true`; GitHub cron is unreliable here, kept as backup; manual runs ignore the window): fetch sources concurrently (Workday paced per server, `sources/http.py`) → filter → dedupe against `data/seen.json` → Discord + ntfy → commit `data/` back.
- `sources/ats.py` — greenhouse, lever, ashby, workday, smartrecruiters, workable, bamboohr, recruitee, oracle, jibe, ukg. `fn(company, slug) -> list[Job]`. Workday reads each board's intern/student filter (keyword search alone misses roles); Oracle and SmartRecruiters read whole boards.
- `sources/custom.py` — amazon, google, apple, ibm, deshaw (citadel readers exist but Citadel 403s GitHub Actions IPs → lists). Microsoft/Qualcomm/PayPal use `eightfold_pcsx` in ats.py. Meta/Tesla/Shopify/SAP/Coveo etc. are JS-only with private APIs → covered via GitHub lists.
- `sources/github_lists.py` — Simplify, vanshb03, negarprh → `#repo-feed` (unfiltered). Matching list roles for companies with **no direct reader** are also forwarded to `#company-roles`.
- `filters.py` — role/term/location rules. Tune here when noise or misses show up; add a test case in `tests/test_filters.py`.
- `#albatross-toronto` (secret `ALBATROSS_TORONTO` → env `DISCORD_TORONTO`) — matching roles anywhere in Canada from **every** source plus Canada-only extras (`companies_canada.yaml`, `CA_LISTS` in `github_lists.py`; task keys prefixed `ca:`). Own dedupe (`seen.json["toronto"]`); `ca:` sources never reach other channels, flood or tracker. First run posts the open backlog. Off until the secret exists.
- `companies.yaml` — built by `scripts/discover.py` (mines ATS slugs from Simplify URLs + probes APIs). Mark hand-edited entries `manual: true`.
- `companies_more.yaml` — 340+ extra employers mined from the lists (matching Summer 2027 role in a target city + readable board). Same treatment as companies.yaml; discover.py doesn't touch it.

## Rules
- A source's first successful run seeds silently (key in `seen.json["seeded"]`) — no alert floods.
- Bump `RULES` in `main.py` after widening filters or readers: the next run sends every unsent matching role as one digest.
- Software roles only (incl. forward deployed, AI developer); no QA/test or data-analytics roles. Summer 2027 or unstated term.
- One source failing never stops the run; 3 consecutive failures → `#bot-health`.
- Workday sits behind Cloudflare, which refuses some GitHub runners (429). A blocked server is skipped after 5 boards in a row and those boards go first next run; `#bot-health` only hears about a board blocked for 13 runs.
- >30 "new" matches from one source in one run are posted as a digest without individual phone pushes.
- Never commit `.env` (holds real webhooks). Secrets live in repo secrets.

## Commands
- `.venv/bin/pytest -q`
- `.venv/bin/python scripts/audit.py full <dir>` then `check <dir>` — find roles the readers miss (full read takes over an hour)
- `gh workflow run radar --ref <branch> -f dry_run=true` — full run on Actions, nothing posted or saved
- `.venv/bin/python main.py --no-seed [--only stripe]` — print everything that matches now (no posting, no saving)
- `.venv/bin/python main.py --dry-run` — print what's new vs seen.json
- `.venv/bin/python scripts/discover.py` — rebuild companies.yaml
- `gh workflow run radar -f test_alert=true` — test message to every channel + phone
