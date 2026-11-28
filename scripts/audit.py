"""Are we missing roles? Reads boards completely (slowly) and compares with what the readers return.

python scripts/audit.py full  <dir> [match]   read every Workday/Oracle/SmartRecruiters board in full -> <dir> (resumable)
python scripts/audit.py check <dir> [match]   run the readers; list matching roles that are in the full read but not returned
"""
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from filters import is_summer_2027, is_target_role, location_label, matches_canada  # noqa: E402
from jobs import Job  # noqa: E402
from main import lane  # noqa: E402
from sources.ats import FETCHERS  # noqa: E402
from sources.http import get_json, pacer, post_json  # noqa: E402

AUDITED = ("workday", "oracle", "smartrecruiters")


def boards(match):
    out = {}
    for f in ("companies.yaml", "companies_more.yaml", "companies_canada.yaml"):
        for c in yaml.safe_load((ROOT / f).read_text()):
            key = f"{c.get('ats')}:{c.get('slug')}"
            if c.get("ats") in AUDITED and match.lower() in (key + c["name"]).lower():
                out[key] = c
    return out


def full_workday(slug):
    tenant, wd, site = slug.split("|")
    base = f"https://{tenant}.{wd}.myworkdayjobs.com"
    out, offset, total = [], 0, None
    while total is None or offset < min(total, 2000):  # Workday won't page past 2000
        d = post_json(f"{base}/wday/cxs/{tenant}/{site}/jobs",
                      {"appliedFacets": {}, "limit": 20, "offset": offset, "searchText": ""})
        total = d.get("total", 0) if total is None else total
        rows = d.get("jobPostings", [])
        out += [{"title": j.get("title", ""), "url": f"{base}/{site}{j['externalPath']}",
                 "location": j.get("locationsText", "")} for j in rows if j.get("externalPath")]
        offset += 20
        if len(rows) < 20:
            break
    return out


def full_oracle(slug):
    host, site = slug.split("|")
    out, offset = [], 0
    while True:
        item = get_json(f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions?onlyData=true"
                        f"&expand=requisitionList.secondaryLocations&finder=findReqs;siteNumber={site},limit=200,"
                        f"offset={offset},sortBy=POSTING_DATES_DESC")["items"][0]
        rows = item.get("requisitionList", [])
        out += [{"title": j["Title"], "url": f"https://{host}/hcmUI/CandidateExperience/en/sites/{site}/job/{j['Id']}",
                 "location": " / ".join([j.get("PrimaryLocation") or ""] +
                                        [s.get("Name", "") for s in j.get("secondaryLocations") or []])} for j in rows]
        offset += 200
        if not rows or offset >= item.get("TotalJobsCount", 0):
            return out


def full_smartrecruiters(slug):
    out, offset = [], 0
    while True:
        d = get_json(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings", params={"limit": 100, "offset": offset})
        for j in d.get("content", []):
            loc = j.get("location") or {}
            out.append({"title": j["name"], "url": f"https://jobs.smartrecruiters.com/{slug}/{j['id']}",
                        "location": loc.get("fullLocation") or ", ".join(
                            x for x in (loc.get("city"), loc.get("region"), loc.get("country")) if x)})
        offset += 100
        if offset >= d.get("totalFound", 0):
            return out


def run_lanes(keys, fn):
    lanes = {}
    for k in keys:
        lanes.setdefault(lane(k) or k.split(":")[0], []).append(k)
    with ThreadPoolExecutor(len(lanes) or 1) as pool:
        list(pool.map(lambda q: [fn(k) for k in q], lanes.values()))


def full(outdir, match):
    outdir.mkdir(parents=True, exist_ok=True)

    def one(key):
        path = outdir / (key.replace("/", "_") + ".json")
        if path.exists():
            return
        ats, slug = key.split(":", 1)
        try:
            rows = globals()["full_" + ats](slug)
            path.write_text(json.dumps(rows))
            print(f"{key}: {len(rows)}", flush=True)
        except Exception as e:
            print(f"{key}: FAILED {str(e)[:150]}", flush=True)

    run_lanes(boards(match), one)
    print(*pacer.summary(), sep="\n")


def wanted(job):
    job.locations = ["" if re.match(r"\d+ Locations?$", l) else l for l in job.locations]
    return is_target_role(job.title) and is_summer_2027(job) and (location_label(job) or matches_canada(job))


def check(outdir, match):
    cos, missing, failed, count = boards(match), [], [], [0, 0]

    def one(key):
        path = outdir / (key.replace("/", "_") + ".json")
        if not path.exists():
            return failed.append((key, "no full read"))
        ats, slug = key.split(":", 1)
        try:
            got = {j.url for j in FETCHERS[ats](cos[key]["name"], slug)}
        except Exception as e:
            return failed.append((key, str(e)[:150]))
        for r in json.loads(path.read_text()):
            if wanted(Job(ats, key, r["url"], r["title"], r["url"], [r["location"]])):
                count[0] += 1
                if r["url"] not in got:
                    missing.append((key, r["title"], r["location"], r["url"]))
                else:
                    count[1] += 1

    run_lanes(cos, one)
    print(*pacer.summary(), sep="\n")
    print(f"\n{count[1]}/{count[0]} matching roles from the full reads were returned by the readers")
    for k, e in failed:
        print("FAILED", k, e)
    for m in sorted(missing):
        print("MISSING", *m, sep=" | ")


if __name__ == "__main__":
    {"full": full, "check": check}[sys.argv[1]](Path(sys.argv[2]), sys.argv[3] if len(sys.argv) > 3 else "")
