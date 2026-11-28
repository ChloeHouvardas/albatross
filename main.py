"""Intern Radar: fetch -> filter -> dedupe -> notify -> save."""
import argparse
import json
import random
import re
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import yaml

import notify
from filters import matches, matches_canada
from jobs import Job, norm_url
from sources import custom
from sources.ats import FETCHERS
from sources.github_lists import CA_LISTS, INTERN_ONLY, LISTS
from sources.http import pacer

ROOT = Path(__file__).parent
SEEN = ROOT / "data" / "seen.json"
HEALTH = ROOT / "data" / "health.json"
ROLES = ROOT / "data" / "roles.json"   # tracker feed for the Google Sheet (scripts/tracker.gs)
PRUNE_DAYS = 180
FLOOD_CAP = 30       # more new matches than this from one source in one run -> posted as a digest, no phone pushes
RULES = 2            # bump when matching or reading changes widely: the next run digests every role not sent yet
PUSH_CAP = 8         # individual phone pushes per run before collapsing into one summary push
FAIL_ALERT_AT = 3    # consecutive failures before #bot-health hears about it
BLOCK_ALERT_AT = 13  # same, for Workday blocking us: it depends on the runner, so only a full day of it matters
GIVE_UP_AFTER = 5    # boards in a row blocked on one Workday server -> leave that server alone for now
WORKDAY_MINUTES = 40  # Workday boards not reached by then wait for the next run


def load(path, default):
    return json.loads(path.read_text()) if path.exists() else default


def norm_name(s):
    return re.sub(r"[^a-z0-9]", "", s.lower().replace("&", "and"))


def build_tasks(companies, only=None, lists=LISTS, prefix=""):
    """-> list of (key, display_name, callable). prefix="ca:" marks #albatross-toronto-only sources."""
    tasks = []
    for name, fn in lists.items():
        tasks.append((f"{prefix}list:{name}", name, fn))
    for c in companies:
        ats, slug, name = c.get("ats"), c.get("slug"), c["name"]
        if ats in FETCHERS and slug:
            tasks.append((f"{prefix}{ats}:{slug}", name, lambda f=FETCHERS[ats], n=name, s=slug: f(n, s)))
        elif ats == "custom" and slug in custom.READERS:
            tasks.append((f"{prefix}custom:{slug}", name, lambda f=custom.READERS[slug], n=name: f(n)))
    if only:
        tasks = [t for t in tasks if only.lower() in t[0].lower() or only.lower() in t[1].lower()]
    return tasks


def lane(key):
    """Workday boards share a rate limit per server, so each server's boards are read one at a time."""
    return key.split("|")[1] if "workday:" in key else None


def blocked(error):
    return "429" in error or error.startswith("Blocked")


def run_all(tasks, retries=1, behind=None):
    """behind: {key: failed runs in a row}; those Workday boards are read first."""
    results, errors, behind = {}, {}, behind or {}
    deadline = time.monotonic() + WORKDAY_MINUTES * 60

    def one(t):
        key, _, fn = t
        try:
            results[key] = fn()
            errors.pop(key, None)
        except Exception as e:  # one broken source must never stop the run
            errors[key] = f"{type(e).__name__}: {str(e)[:200]}"

    def read_lane(queue):
        in_a_row = 0
        for t in queue:
            if in_a_row >= GIVE_UP_AFTER:
                errors[t[0]] = "Blocked: skipped after repeated 429s from this Workday server"
            elif time.monotonic() > deadline:
                errors[t[0]] = "Blocked: out of time this run"
            else:
                one(t)
                in_a_row = in_a_row + 1 if blocked(errors.get(t[0], "")) else 0

    todo = list(tasks)
    for _ in range(retries + 1):
        lanes = {}
        for t in todo:
            lanes.setdefault(lane(t[0]), []).append(t)
        free = lanes.pop(None, [])
        for queue in lanes.values():
            random.shuffle(queue)  # so the same boards don't always go last
            queue.sort(key=lambda t: -behind.get(t[0], 0))
        with ThreadPoolExecutor(max_workers=24) as pool, ThreadPoolExecutor(max_workers=len(lanes) or 1) as slow:
            waiting = [slow.submit(read_lane, q) for q in lanes.values()]
            list(pool.map(one, free))
            for w in waiting:
                w.result()
        todo = [t for t in todo if t[0] in errors]
        if not todo:
            break
    return results, errors


def fmt_company(job: Job, label: str) -> str:
    loc = job.location_text or "location n/a"
    return f"{label} **{job.company}** — [{job.title}](<{job.url}>) · {loc}"


def fmt_repo(job: Job) -> str:
    loc = job.location_text or "n/a"
    return f"**{job.company}** — [{job.title}](<{job.url}>) · {loc}"


def flood(companies, tasks, results):
    """Dump everything open right now to #dump: company matches first, then all GitHub-list listings."""
    direct = {norm_name(n) for k, n, _ in tasks if not k.startswith("list:")}
    indirect = {norm_name(a) for c in companies if norm_name(c["name"]) not in direct for a in [c["name"], *c.get("aliases", [])]}
    company, listings, seen_urls, seen_keys = [], [], set(), set()
    for key, jobs in results.items():
        for j in jobs:
            if key.startswith("list:"):
                k = (norm_url(j.url), norm_name(j.company) + "|" + norm_name(j.title))
                if k[0] not in seen_keys and k[1] not in seen_keys:
                    seen_keys.update(k)
                    listings.append(j)
                if norm_name(j.company) not in indirect or j.source == "negar":
                    continue
            label = matches(j)
            if label and norm_url(j.url) not in seen_urls:
                seen_urls.add(norm_url(j.url))
                company.append((j, label))
    company.sort(key=lambda x: (not x[1].startswith("🔥"), not x[1].startswith("🍁"), x[0].company.lower()))
    listings.sort(key=lambda j: -(j.posted or 0))
    lines = [f"# 🏢 Company roles open right now ({len(company)})"] + [fmt_company(j, l) for j, l in company]
    lines += [f"# 📋 GitHub-list listings, newest first ({len(listings)})"] + [fmt_repo(j) for j in listings]
    print(f"flood: {len(company)} company roles, {len(listings)} list listings")
    notify.discord("dump", lines)
    notify.push("Intern Radar flood-fill done", f"{len(company)} company roles + {len(listings)} listings posted to #dump", priority=3)


def is_repeat(store, before, live, now, url_key, title_key, source):
    """Has this role been handled? Same link, or same title from a *different* source (lists copy each other).
    A new link with a repeated title from a source that already had it is a new posting.
    before: the store's keys at the start of the run, so copies within one run still collapse."""
    mark = f"s:{source}|{title_key}"
    repeat = url_key in store or (title_key in store and mark not in before)
    for k in (url_key, title_key, mark):
        store.setdefault(k, now)
        live.add(k)
    return repeat


def company_pass(results, seen, seeded, live, now, indirect, catchup=False):
    """#company-roles and #repo-feed. Adds to `seeded`.
    -> (new, digest, repo_new). digest = roles posted in bulk without a push each (catch-up or a very large batch)."""
    new, digest, repo_new, digested = [], [], [], set()
    repo_before = set(seen["repo"])
    for key, jobs in results.items():
        is_list = key.startswith("list:")
        first = key not in seeded
        src_new = []

        if is_list:
            for j in jobs:
                # vansh uses short links, so also dedupe on company+title across lists
                title_key = "t:" + norm_name(j.company) + "|" + norm_name(j.title)
                if not is_repeat(seen["repo"], repo_before, live, now, norm_url(j.url), title_key, key) and not first:
                    repo_new.append(j)
            # fallback: listed roles at target companies that have no direct reader
            jobs_for_company = [(j, l) for j in jobs
                                if norm_name(j.company) in indirect and j.source != "negar" and (l := matches(j))]
        else:
            jobs_for_company = [(j, l) for j in jobs if (l := matches(j))]

        for j, label in jobs_for_company:
            k = norm_url(j.url) if is_list else j.id
            live.add(k)
            if k in seen["company"]:
                continue
            seen["company"][k] = now
            if catchup or not first:
                src_new.append((j, label))

        if catchup or len(src_new) > FLOOD_CAP:
            for j, label in src_new:
                same = (norm_name(j.company), norm_name(j.title))
                if same not in digested:
                    digested.add(same)
                    digest.append((j, label))
        else:
            new.extend(src_new)
        seeded.add(key)
        if first:
            print(f"seeded {key}: {len(jobs)} jobs ({len(jobs_for_company)} matching)")
    return new, digest, repo_new


def canada_pass(results, seen, seeded_before, live, now, catchup=False):
    """#albatross-toronto: matching roles anywhere in Canada from every source, own dedupe.
    -> (new, backlog). backlog = digest: the channel's first run, a catch-up, or a very large batch."""
    store = seen.setdefault("toronto", {})
    before = set(store)
    first_run = "channel:toronto" not in seeded_before
    new, backlog = [], []
    # company pages first so their posting link wins over a list's copy of the same role
    for key in sorted(results, key=lambda k: ("list:" in k, k)):
        base = key.removeprefix("ca:")
        src = base.removeprefix("list:") if base.startswith("list:") else None
        src_new = []
        for j in results[key]:
            label = matches_canada(j, intern_only=src in INTERN_ONLY, canadian_source=src in CA_LISTS)
            if not label:
                continue
            # lists spell companies differently ("Arlo" / "Arlo Technologies"), so dedupe on the first word
            first_word = norm_name((j.company.split() or [""])[0])
            title_key = "t:" + first_word + "|" + norm_name(j.title)
            if is_repeat(store, before, live, now, norm_url(j.url), title_key, key):
                continue
            if first_run or catchup or key in seeded_before:
                src_new.append((j, label))
        if first_run or catchup or len(src_new) > FLOOD_CAP:
            backlog.extend(src_new)
        else:
            new.extend(src_new)
    return new, backlog


def update_tracker(results, now, companies):
    """Every open matching role from any source, merged by company+title, with first-seen / open-closed status."""
    roles = load(ROLES, {})
    listed = {norm_name(a) for c in companies for a in [c["name"], *c.get("aliases", [])]}
    current = {}
    for key, jobs in results.items():
        for j in jobs:
            label = matches(j)
            if not label:
                continue
            rid = norm_name(j.company) + "|" + norm_name(j.title)
            r = current.setdefault(rid, {"company": j.company, "title": j.title, "url": j.url, "label": label,
                                         "locations": [], "posted": j.posted, "srcs": []})
            if not key.startswith("list:") and r["srcs"] and all(s.startswith("list:") for s in r["srcs"]):
                r["url"], r["company"] = j.url, j.company  # prefer the company's own posting link
            r["srcs"] = sorted(set(r["srcs"]) | {key})
            for loc in j.locations:
                if loc and loc not in r["locations"]:
                    r["locations"].append(loc)
            if label.startswith("🔥") or (label.startswith("🍁") and not r["label"].startswith("🔥")):
                r["label"] = label
            if j.posted and (not r["posted"] or j.posted < r["posted"]):
                r["posted"] = j.posted
    for rid, r in current.items():
        old = roles.get(rid, {})
        locs = r.pop("locations")
        roles[rid] = {**r, "location": " / ".join(locs)[:200], "listed": norm_name(r["company"]) in listed,
                      "first_seen": old.get("first_seen", now), "last_seen": now, "status": "open"}
    ok = set(results)
    for rid, r in roles.items():
        # only close a role if its sources were fetched fine this run (a broken feed != a closed role)
        if rid not in current and r["status"] == "open" and set(r.get("srcs", [])) <= ok:
            r["status"], r["closed"] = "closed", now
    cutoff = now - 45 * 86400
    roles = {k: v for k, v in roles.items() if v["status"] == "open" or v.get("closed", now) >= cutoff}
    ROLES.write_text(json.dumps(roles, indent=0, sort_keys=True, ensure_ascii=False))
    print(f"tracker: {sum(r['status'] == 'open' for r in roles.values())} open, {len(roles)} total")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="print alerts, don't post or save")
    ap.add_argument("--no-seed", action="store_true", help="treat everything as new (implies --dry-run)")
    ap.add_argument("--only", help="only run sources whose key/name contains this")
    ap.add_argument("--test-alert", action="store_true", help="send one test message to every channel + phone")
    ap.add_argument("--flood", action="store_true", help="post EVERY currently open match + list listing to #dump; doesn't touch seen.json")
    args = ap.parse_args()
    if args.no_seed:
        args.dry_run = True
    notify.DRY_RUN = args.dry_run

    if args.test_alert:
        for ch in ("company", "repo", "health", "toronto"):
            notify.discord(ch, [f"✅ Intern Radar test message for this channel ({ch})"])
        notify.push("Intern Radar test", "If you see this, phone pushes work ✅")
        return

    companies = [c for f in ("companies.yaml", "companies_more.yaml") for c in yaml.safe_load((ROOT / f).read_text()) or []]
    seen = load(SEEN, {"seeded": [], "company": {}, "repo": {}})
    health = load(HEALTH, {"fails": {}, "last_summary": ""})
    seeded = set() if args.no_seed else set(seen["seeded"])
    seeded_before = set(seeded)
    now = int(time.time())
    # #albatross-toronto is only live once its webhook secret exists (otherwise its backlog would be "used up" silently)
    metro_on = bool(notify.WEBHOOKS["toronto"]) or args.dry_run

    tasks = build_tasks(companies, args.only)
    ca_companies = yaml.safe_load((ROOT / "companies_canada.yaml").read_text()) or [] if metro_on else []
    ca_tasks = build_tasks(ca_companies, args.only, CA_LISTS, "ca:") if metro_on else []
    names = {k: n for k, n, _ in tasks + ca_tasks}
    t0 = time.time()
    all_results, errors = run_all(tasks + ca_tasks, behind=health["fails"])
    results = {k: v for k, v in all_results.items() if not k.startswith("ca:")}  # everything except the toronto channel
    print(f"fetched {len(all_results)}/{len(tasks) + len(ca_tasks)} sources in {time.time() - t0:.0f}s, {len(errors)} errors")
    for line in pacer.summary():
        print(line)
    if args.flood:
        for key, err in sorted(errors.items()):
            print(f"ERROR {key}: {err}")
        return flood(companies, tasks, results)

    # Companies with no direct reader still get #company-roles alerts via the GitHub lists.
    direct = {norm_name(n) for k, n, _ in tasks if not k.startswith("list:")}
    indirect = {norm_name(c["name"]): c["name"] for c in companies if norm_name(c["name"]) not in direct}
    for c in companies:
        for alias in c.get("aliases", []):
            if norm_name(c["name"]) in indirect:
                indirect[norm_name(alias)] = c["name"]

    live = set()  # every id seen this run; live ids are never pruned
    catchup = not args.no_seed and seen.get("rules", 1) < RULES
    if args.no_seed:
        seen.update(company={}, repo={}, toronto={})
        seeded = set(all_results)
    company_new, digest, repo_new = company_pass(results, seen, seeded, live, now, indirect, catchup or args.no_seed)

    # alerts
    order = lambda x: (not x[1].startswith("🔥"), x[0].company.lower())
    company_new.sort(key=order)
    digest.sort(key=order)
    lines = [fmt_company(j, l) for j, l in company_new]
    if digest:
        lines += [f"# 📦 Open roles you haven't been sent ({len(digest)})"] + [fmt_company(j, l) for j, l in digest]
    notify.discord("company", lines)
    notify.discord("repo", [fmt_repo(j) for j in repo_new])
    for j, l in company_new[:PUSH_CAP]:
        notify.push(f"{j.company} · {l}", f"{j.title}\n{j.location_text}", j.url)
    if len(company_new) > PUSH_CAP:
        notify.push(f"+{len(company_new) - PUSH_CAP} more intern roles", "See #company-roles on Discord")
    if digest:
        notify.push(f"{len(digest)} intern roles in one batch", "See #company-roles on Discord")
    print(f"new: {len(company_new)} company-roles (+{len(digest)} in digest), {len(repo_new)} repo-feed")

    if metro_on:
        metro_new, backlog = canada_pass(all_results, seen, seeded_before, live, now, catchup or args.no_seed)
        metro_new.sort(key=lambda x: (x[1], x[0].company.lower()))
        backlog.sort(key=lambda x: (x[1], x[0].company.lower()))
        lines = [fmt_company(j, l) for j, l in metro_new]
        if backlog:
            lines += [f"# 📍 Open in Canada, not sent before ({len(backlog)})"]
            lines += [fmt_company(j, l) for j, l in backlog]
        notify.discord("toronto", lines)
        seeded.update(k for k in all_results if k.startswith("ca:"))
        seeded.add("channel:toronto")
        print(f"toronto: {len(metro_new)} new" + (f", {len(backlog)} backlog" if backlog else ""))
    if not args.only:
        seen["rules"] = RULES

    for key, err in sorted(errors.items()):
        print(f"ERROR {key}: {err}")
    if args.dry_run:
        return

    # health
    fails = health["fails"]
    broken = []
    for key in all_results:
        fails.pop(key, None)
    for key, err in errors.items():
        fails[key] = fails.get(key, 0) + 1
        limit = BLOCK_ALERT_AT if blocked(err) else FAIL_ALERT_AT
        if fails[key] >= limit and (fails[key] - limit) % 13 == 0:
            broken.append(f"🔴 `{key}` ({names.get(key, '')}) failed {fails[key]} runs in a row: {err}")
    # heartbeat every run so silence means "broken", not "nothing new"
    took = time.time() - now
    n_blocked = sum(blocked(e) for e in errors.values())
    notify.discord("health", [
        f"💓 {datetime.now(timezone.utc).strftime('%H:%M')} UTC — {len(all_results)}/{len(names)} sources OK in {took:.0f}s, "
        f"new: {len(company_new)} company / {len(repo_new)} repo-feed"
        + (f", {n_blocked} boards blocked by Workday (retried next run)" if n_blocked else "")
        + (f", {len(errors) - n_blocked} errors" if len(errors) > n_blocked else "")
    ] + broken)

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if datetime.now(timezone.utc).hour >= 13 and health.get("last_summary") != today:
        day_ago = now - 86400
        n_company = sum(1 for t in seen["company"].values() if t >= day_ago)
        n_repo = sum(1 for k, t in seen["repo"].items() if t >= day_ago and not k.startswith(("t:", "s:")))
        failing = sorted(k for k, n in fails.items()
                         if n >= (BLOCK_ALERT_AT if blocked(errors.get(k, "")) else FAIL_ALERT_AT))
        notify.discord("health", [
            f"📊 **Daily summary** — {len(all_results)}/{len(names)} sources OK. "
            f"Roles first seen in last 24h: {n_company} company / {n_repo} repo-feed (incl. seeding).",
            f"Failing: {', '.join(f'`{k}`' for k in failing) if failing else 'none'}",
        ])
        health["last_summary"] = today

    update_tracker(results, now, companies)

    # save (prune old ids so the file doesn't grow forever)
    cutoff = now - PRUNE_DAYS * 86400
    for ch in ("company", "repo", "toronto"):
        if ch not in seen:
            continue
        seen[ch] = {k: t for k, t in seen[ch].items() if t >= cutoff or k in live}
    seen["seeded"] = sorted(seeded)
    SEEN.parent.mkdir(exist_ok=True)
    SEEN.write_text(json.dumps(seen, indent=0, sort_keys=True))
    HEALTH.write_text(json.dumps(health, indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
