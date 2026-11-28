"""Public job-board feeds. Each fetcher: (company_name, slug) -> list[Job]."""
from datetime import datetime

import html as htmllib
import re

from filters import is_recognised, is_summer_2027, is_target_role
from jobs import Job
from sources.http import client, get_json, get_text, post_json


def _clean(s):
    return re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def _ts(s):
    if not s:
        return None
    if isinstance(s, (int, float)):
        return int(s / 1000 if s > 1e11 else s)
    try:
        return int(datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None


def greenhouse(company, slug):
    data = get_json(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs")
    return [
        Job("greenhouse", company, str(j["id"]), j["title"], j["absolute_url"],
            [(j.get("location") or {}).get("name", "")], _ts(j.get("first_published") or j.get("updated_at")))
        for j in data.get("jobs", [])
    ]


def lever(company, slug):
    data = get_json(f"https://api.lever.co/v0/postings/{slug}?mode=json")
    out = []
    for j in data:
        cat = j.get("categories") or {}
        locs = cat.get("allLocations") or [cat.get("location", "")]
        out.append(Job("lever", company, j["id"], j["text"], j["hostedUrl"], locs, _ts(j.get("createdAt")),
                       extra=cat.get("commitment", "") or ""))
    return out


def ashby(company, slug):
    data = get_json(f"https://api.ashbyhq.com/posting-api/job-board/{slug}")
    out = []
    for j in data.get("jobs", []):
        if j.get("isListed") is False:
            continue
        locs = [j.get("location", "")] + [s.get("location", "") for s in j.get("secondaryLocations") or []]
        out.append(Job("ashby", company, j["id"], j["title"], j["jobUrl"], locs, _ts(j.get("publishedAt"))))
    return out


_STUDENT_FACET = re.compile(r"\bintern(s|ship|ships)?\b|\bco-?ops?\b|student|stagiaire|\bstages?\b|étudiant|apprentic", re.I)
WD_TERMS = ("intern", "internship", "co-op", "stagiaire", "student")
WD_READ_ALL = 300   # boards this small are read completely
# extra searches on filtered boards, for internships the company didn't tag: (keyword, pages)
WD_UNTAGGED = (("intern", 2), ("internship", 5), ("2027", 5))
WD_READ_ALL_UNFILTERED = 1500  # without an intern/student filter, reading everything beats guessing keywords
WD_PAGES = 10       # keyword search depth for the few huge boards without a filter


def _student_facets(facets):
    """{facetParameter: [ids]} for values like 'Intern (Fixed Term)' or 'Co-op Student'. Facets can be nested."""
    out = {}
    for f in facets or []:
        for v in f.get("values") or []:
            if "facetParameter" in v:
                out.update(_student_facets([v]))
            elif (not f.get("facetParameter", "location").lower().startswith("location")
                  and _STUDENT_FACET.search(v.get("descriptor") or "")):
                out.setdefault(f["facetParameter"], []).append(v["id"])
    return out


def workday(company, slug):
    """slug = 'tenant|wdN|site' e.g. 'nvidia|wd5|NVIDIAExternalCareerSite'.

    Workday's keyword search is loose ('intern' also finds 'internal') and ranked by relevance, so read the
    board's own intern/student filter completely where it has one."""
    tenant, wd, site = slug.split("|")
    base = f"https://{tenant}.{wd}.myworkdayjobs.com"
    api = f"{base}/wday/cxs/{tenant}/{site}"
    headers = {"Origin": base, "Referer": f"{base}/{site}", "Accept-Language": "en-US",
               "Accept": "application/json", "Content-Type": "application/json"}
    posts = {}

    def page(search, facets, offset):
        data = post_json(f"{api}/jobs", {"appliedFacets": facets, "limit": 20, "offset": offset, "searchText": search},
                         headers=headers)
        for j in data.get("jobPostings", []):
            if j.get("externalPath"):
                posts.setdefault(j["externalPath"], j)
        return data

    def read(search="", facets=None, pages=100, first=None):
        first = first or page(search, facets or {}, 0)
        total = first.get("total", 0)  # only page 1 reports it; later pages say 0
        for offset in range(20, min(total, pages * 20), 20):
            if not page(search, facets or {}, offset).get("jobPostings"):
                break

    first = page("", {}, 0)
    if first.get("total", 0) <= WD_READ_ALL:
        read(first=first)
    elif filters := _student_facets(first.get("facets")):
        for param, ids in filters.items():
            read(facets={param: ids})
        for term, pages in WD_UNTAGGED:
            read(term, pages=pages)
    elif first["total"] <= WD_READ_ALL_UNFILTERED:
        read(first=first)
    else:
        for term in WD_TERMS:
            read(term, pages=WD_PAGES)

    out, details_work = [], True
    for path, j in posts.items():
        loc = j.get("locationsText") or ""
        if re.match(r"\d+ Locations?$", loc):
            loc = ""
        job = Job("workday", company, path.rsplit("_", 1)[-1], j.get("title", ""), f"{base}/{site}{path}", [loc],
                  extra=" ".join(j.get("bulletFields") or []))
        if is_target_role(job.title) and is_summer_2027(job) and not is_recognised(loc):
            found = _workday_locations(api + path) if details_work else []
            details_work = bool(found)  # once one is refused, stop asking this board
            # fallback: the link itself names the main location, e.g. /job/US-CA-Santa-Clara/...
            job.locations = found or [loc if loc else path.split("/")[-2].replace("-", " ")]
        out.append(job)
    return out


def _workday_locations(url):
    """The list only says '3 Locations' (or a building name); the posting itself has the real places."""
    try:
        info = get_json(url, tries=1)["jobPostingInfo"]
    except Exception:  # a missing detail shouldn't fail the whole board
        return []
    country = (info.get("country") or {}).get("descriptor", "")
    first = ", ".join(x for x in (info.get("location"), country) if x)
    return [x for x in [first, *(info.get("additionalLocations") or [])] if x]


def smartrecruiters(company, slug):
    """Reads the whole board: a keyword search misses co-ops and French titles."""
    out, offset = [], 0
    while offset < 10000:
        data = get_json(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings",
                        params={"limit": 100, "offset": offset})
        for j in data.get("content", []):
            loc = j.get("location") or {}
            locs = [loc.get("fullLocation") or ", ".join(x for x in (loc.get("city"), loc.get("region"), loc.get("country")) if x)]
            out.append(Job("smartrecruiters", company, str(j["id"]), j["name"],
                           f"https://jobs.smartrecruiters.com/{slug}/{j['id']}", locs, _ts(j.get("releasedDate"))))
        offset += 100
        if offset >= data.get("totalFound", 0):
            break
    return out


def workable(company, slug):
    data = get_json(f"https://apply.workable.com/api/v1/widget/accounts/{slug}")
    out = []
    for j in data.get("jobs", []):
        locs = [", ".join(x for x in (l.get("city"), l.get("region"), l.get("country")) if x) for l in j.get("locations") or []]
        locs = locs or [", ".join(x for x in (j.get("city"), j.get("state"), j.get("country")) if x)]
        out.append(Job("workable", company, j["shortcode"], j["title"],
                       j.get("url") or f"https://apply.workable.com/{slug}/j/{j['shortcode']}", locs, _ts(j.get("published_on"))))
    return out


def bamboohr(company, slug):
    data = get_json(f"https://{slug}.bamboohr.com/careers/list")
    out = []
    for j in data.get("result", []):
        loc = j.get("location") or {}
        ats = j.get("atsLocation") or {}
        locs = [", ".join(x for x in (loc.get("city"), loc.get("state"), ats.get("country")) if x)]
        out.append(Job("bamboohr", company, str(j["id"]), j["jobOpeningName"],
                       f"https://{slug}.bamboohr.com/careers/{j['id']}", locs))
    return out


def recruitee(company, slug):
    data = get_json(f"https://{slug}.recruitee.com/api/offers/")
    out = []
    for j in data.get("offers", []):
        locs = [l.get("name") or ", ".join(x for x in (l.get("city"), l.get("state"), l.get("country")) if x)
                for l in j.get("locations") or []] or [j.get("location", "")]
        out.append(Job("recruitee", company, str(j["id"]), j["title"], j["careers_url"], locs, _ts(j.get("published_at"))))
    return out


def oracle(company, slug):
    """Oracle HCM Candidate Experience. slug = 'host|siteNumber' e.g. 'jpmc.fa.oraclecloud.com|CX_1001'.
    Reads the whole board (200 per page): keyword search is loose and misses co-ops."""
    host, site = slug.split("|")
    out, seen, offset = [], set(), 0
    while offset < 20000:
        url = (f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions"
               f"?onlyData=true&expand=requisitionList.secondaryLocations"
               f"&finder=findReqs;siteNumber={site},limit=200,offset={offset},sortBy=POSTING_DATES_DESC")
        item = (get_json(url).get("items") or [{}])[0]
        rows = item.get("requisitionList") or []
        for j in rows:
            if j["Id"] in seen:
                continue
            seen.add(j["Id"])
            locs = [j.get("PrimaryLocation", "")] + [s.get("Name", "") for s in j.get("secondaryLocations") or []]
            out.append(Job("oracle", company, str(j["Id"]), j["Title"],
                           f"https://{host}/hcmUI/CandidateExperience/en/sites/{site}/job/{j['Id']}",
                           locs, _ts(j.get("PostedDate"))))
        offset += 200
        if not rows or offset >= item.get("TotalJobsCount", 0):
            break
    return out


def jibe(company, slug):
    """Jibe/iCIMS Attract career sites. slug = host, e.g. 'careers.amd.com' or 'kinaxis.jibeapply.com'."""
    out, seen = [], set()
    for kw in ("intern", "co-op"):
        for page in range(1, 6):
            data = get_json(f"https://{slug}/api/jobs", params={"keywords": kw, "limit": 100, "page": page})
            rows = data.get("jobs", [])
            for r in rows:
                j = r["data"]
                if j["req_id"] in seen:
                    continue
                seen.add(j["req_id"])
                locs = [j.get("full_location") or ", ".join(x for x in (j.get("city"), j.get("state"), j.get("country")) if x)]
                out.append(Job("jibe", company, j["req_id"], j["title"],
                               j.get("canonical_url") or f"https://{slug}/jobs/{j['req_id']}", locs, _ts(j.get("posted_date"))))
            if len(rows) < 100:
                break
    return out


def gem(company, slug):
    data = get_json(f"https://api.gem.com/job_board/v0/{slug}/job_posts/")
    out = []
    for j in data:
        locs = [(o.get("location") or {}).get("name", "") for o in j.get("offices") or []] or [(j.get("location") or {}).get("name", "")]
        out.append(Job("gem", company, j["id"], j["title"], j["absolute_url"], locs,
                       _ts(j.get("first_published_at")), extra=j.get("employment_type", "")))
    return out


def rippling(company, slug):
    data = get_json(f"https://api.rippling.com/platform/api/ats/v1/board/{slug}/jobs")
    return [Job("rippling", company, j["uuid"], j["name"], j["url"], [(j.get("workLocation") or {}).get("label", "")])
            for j in data]


def eightfold(company, slug):
    """Eightfold sites that expose the public v2 API. slug = 'host|domain' e.g. 'career.mlp.com|mlp.com'."""
    host, domain = slug.split("|")
    out = []
    for start in range(0, 500, 100):
        d = get_json(f"https://{host}/api/apply/v2/jobs",
                     params={"domain": domain, "query": "intern", "start": start, "num": 100, "sort_by": "timestamp"})
        rows = d.get("positions") or []
        for j in rows:
            out.append(Job("eightfold", company, str(j["id"]), j["name"],
                           j.get("canonicalPositionUrl") or f"https://{host}/careers/job/{j['id']}",
                           j.get("locations") or [j.get("location", "")], j.get("t_create")))
        if len(rows) < 100:
            break
    return out


def eightfold_pcsx(company, slug):
    """Newer Eightfold sites (Microsoft, Qualcomm, PayPal) where /api/apply/v2 is blocked. slug = 'host|domain'."""
    host, domain = slug.split("|")
    out, seen = [], set()
    for start in range(0, 400, 10):  # pcsx pages are fixed at 10
        d = get_json(f"https://{host}/api/pcsx/search",
                     params={"domain": domain, "query": "intern", "start": start, "sort_by": "timestamp"})["data"]
        rows = d.get("positions") or []
        for j in rows:
            if j["id"] in seen:
                continue
            seen.add(j["id"])
            out.append(Job("eightfold", company, str(j["id"]), j["name"], f"https://{host}{j['positionUrl']}",
                           j.get("standardizedLocations") or j.get("locations") or [], j.get("postedTs")))
        if len(rows) < 10 or start + 10 >= (d.get("count") or 0):
            break
    return out


def icims(company, slug):
    """iCIMS career portal search pages. slug = host, e.g. 'careers-sig.icims.com'."""
    out, seen = [], set()
    for term, page in ((t, p) for t in ("intern", "co-op") for p in range(10)):
        if page and not new:  # this keyword has no more pages
            continue
        h = get_text(f"https://{slug}/jobs/search",
                     params={"ss": 1, "searchKeyword": term, "in_iframe": 1, "pr": page})
        links = list(re.finditer(rf'href="(https://{re.escape(slug)}/jobs/(\d+)/[^"]+)"', h))
        new = 0
        for i, m in enumerate(links):
            url, jid = m.group(1).split("?")[0], m.group(2)
            if jid in seen:
                continue
            chunk = h[m.start(): links[i + 1].start() if i + 1 < len(links) else m.start() + 6000]
            title = re.search(r"<h3[^>]*>(.*?)</h3>", chunk, re.S)
            if not title:
                continue
            seen.add(jid)
            new += 1
            text = _clean(chunk)
            loc = re.search(r"Location\s*:?\s*((?:[A-Z]{2}-[\w .-]+(?:\s*\|\s*)?)+|[^|]{3,60}?)(?=\s{2}|$| [A-Z][a-z]+ [A-Z][a-z]+\b)", text)
            out.append(Job("icims", company, jid, _clean(title.group(1)), url, [loc.group(1).strip() if loc else ""]))
    return out


def avature(company, slug):
    """Avature career sites. slug = search page URL without scheme, e.g. 'bloomberg.avature.net/careers/SearchJobs'."""
    out, seen, offset = [], set(), 0
    for _ in range(40):
        h = get_text(f"https://{slug}", params={"search": "intern", "jobRecordsPerPage": 50, "jobOffset": offset})
        arts = re.findall(r"<article[^>]*>.*?</article>", h, re.S)
        offset += max(len(arts), 1)
        new = 0
        for a in arts:
            m = re.search(r'href="([^"]+/JobDetail/[^"]+?/(\d+))"[^>]*>(.*?)</a>', a, re.S)
            if not m or m.group(2) in seen:
                continue
            seen.add(m.group(2))
            new += 1
            parts = [p for p in (_clean(x) for x in re.split(r"<[^>]+>", a)) if p]
            title = _clean(m.group(3))
            after = parts[parts.index(title) + 1:] if title in parts else parts
            loc = next((p for p in after if p.lower() not in ("apply", "save", "view role")), "")
            out.append(Job("avature", company, m.group(2), title, m.group(1), [loc]))
        if new == 0:
            break
    return out


def successfactors(company, slug):
    """SAP SuccessFactors RMK career sites via their RSS feed. slug = host, e.g. 'jobs.scotiabank.com'."""
    out = []
    for kw in ("intern", "co-op"):
        x = get_text(f"https://{slug}/services/rss/job/", params={"locale": "en_US", "keywords": kw})
        for item in re.findall(r"<item>(.*?)</item>", x, re.S):
            title = _clean(re.sub(r"<!\[CDATA\[|\]\]>", "", re.search(r"<title>(.*?)</title>", item, re.S).group(1)))
            link = _clean(re.search(r"<link>(.*?)</link>", item, re.S).group(1))
            m = re.match(r"(.*?)\s*\(([^()]*)\)\s*$", title)  # "Title (City, ST, CA, POSTAL)"
            title, loc = (m.group(1), m.group(2)) if m else (title, "")
            jid = re.search(r"/(\d+)/?$", link)
            out.append(Job("successfactors", company, jid.group(1) if jid else link, title, link, [loc]))
    return list({j.native_id: j for j in out}.values())


def radancy(company, slug):
    """Radancy (TMP) career sites, e.g. jobs.intuit.com. slug = host."""
    out, seen = [], set()
    for page in range(1, 11):
        d = get_json(f"https://{slug}/search-jobs/results", headers={"X-Requested-With": "XMLHttpRequest"},
                     params={"ActiveFacetID": 0, "CurrentPage": page, "RecordsPerPage": 100, "Keywords": "intern",
                             "SearchResultsModuleName": "Search Results", "SearchFiltersModuleName": "Search Filters",
                             "SortCriteria": 0, "SortDirection": 0, "SearchType": 5})
        new = 0
        for li in re.findall(r"<li.*?</li>", d.get("results") or "", re.S):
            m = re.search(r'href="(/job/[^"]+/(\d+))"', li)
            if not m or m.group(2) in seen:
                continue
            seen.add(m.group(2))
            new += 1
            title = re.search(r"<h2[^>]*>(.*?)</h2>", li, re.S)
            loc = re.search(r'class="job-location[^"]*"[^>]*>(.*?)</span>', li, re.S)
            parts = [p for p in (_clean(x) for x in re.split(r"<[^>]+>", li)) if p and p != "Save"]
            out.append(Job("radancy", company, m.group(2), _clean(title.group(1)) if title else parts[0],
                           f"https://{slug}{m.group(1)}", [_clean(loc.group(1)) if loc else (parts[1] if len(parts) > 1 else "")]))
        if new == 0:
            break
    return out


def atlassian(company, slug):
    data = get_json("https://www.atlassian.com/endpoint/careers/listings")
    return [Job("atlassian", company, str(j["id"]), j["title"], (j.get("portalJobPost") or {}).get("portalUrl") or j.get("applyUrl", ""),
                j.get("locations") or []) for j in data]


def ukg(company, slug):
    """UKG / UltiPro Canada boards. slug = 'tenant|board-guid' from recruiting.ultipro.ca/<tenant>/JobBoard/<guid>/."""
    tenant, board = slug.split("|")
    base = f"https://recruiting.ultipro.ca/{tenant}/JobBoard/{board}"
    out, skip = [], 0
    while skip < 1000:
        d = post_json(f"{base}/JobBoardView/LoadSearchResults", {"opportunitySearch": {
            "Top": 100, "Skip": skip, "QueryString": "", "OrderBy": [], "Filters": []}})
        for j in d.get("opportunities") or []:
            locs = []
            for place in j.get("Locations") or []:
                a = place.get("Address") or {}
                locs.append(", ".join(x for x in (a.get("City"), (a.get("State") or {}).get("Code"),
                                                  (a.get("Country") or {}).get("Name")) if x)
                            or place.get("LocalizedName") or "")
            out.append(Job("ukg", company, j["Id"], j["Title"], f"{base}/OpportunityDetail?opportunityId={j['Id']}",
                           locs, _ts(j.get("PostedDate"))))
        skip += 100
        if skip >= d.get("totalCount", 0):
            break
    return out


FETCHERS = {
    "greenhouse": greenhouse,
    "lever": lever,
    "ashby": ashby,
    "workday": workday,
    "smartrecruiters": smartrecruiters,
    "workable": workable,
    "bamboohr": bamboohr,
    "recruitee": recruitee,
    "oracle": oracle,
    "jibe": jibe,
    "gem": gem,
    "rippling": rippling,
    "eightfold": eightfold,
    "eightfold_pcsx": eightfold_pcsx,
    "icims": icims,
    "avature": avature,
    "successfactors": successfactors,
    "radancy": radancy,
    "atlassian": atlassian,
    "ukg": ukg,
}
