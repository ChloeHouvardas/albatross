"""Community internship lists -> #repo-feed (unfiltered except for Summer 2027 + still open)."""
import html
import re

from jobs import Job, norm_url
from sources.http import get_json, get_text

SIMPLIFY = "https://raw.githubusercontent.com/SimplifyJobs/Summer2027-Internships/dev/.github/scripts/listings.json"
VANSH = "https://raw.githubusercontent.com/vanshb03/Summer2027-Internships/dev/.github/scripts/listings.json"
NEGAR = "https://raw.githubusercontent.com/negarprh/Canadian-Tech-Internships-2027/main/README.md"


def _listings(source, url, keep):
    out = []
    for x in get_json(url):
        if not (x.get("active") and x.get("is_visible", True) and keep(x)):
            continue
        out.append(Job(source, x["company_name"], x["id"], x["title"], x["url"], x.get("locations") or [],
                       x.get("date_posted"), extra=" ".join(x.get("terms") or []) or x.get("season", "")))
    return out


def simplify():
    return _listings("simplify", SIMPLIFY, lambda x: "Summer 2027" in (x.get("terms") or []))


def vansh():
    return _listings("vansh", VANSH, lambda x: "Summer" in (x.get("season") or ""))


_LINK = re.compile(r"\]\((https?://[^)\s]+)\)\s*$")


def parse_negar(md):
    out, company = [], ""
    for line in md.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 5 or set(cells[0]) <= set("-: ") or cells[0] == "Company":
            continue
        name, role, loc, apply = cells[0], cells[1], cells[2], cells[3]
        if name != "↳":
            company = re.sub(r"\*|\[([^\]]*)\]\([^)]*\)", r"\1", name).strip()
        m = _LINK.search(apply)
        if not m or "🔒" in apply:
            continue
        url = m.group(1)
        out.append(Job("negar", company, norm_url(url), role, url, [l.strip() for l in loc.split("/")]))
    return out


def negar():
    return parse_negar(get_text(NEGAR))


LISTS = {"simplify": simplify, "vansh": vansh, "negar": negar}


# --- Canada-only lists: feed #albatross-toronto only, never #repo-feed / #company-roles ---
COAWP = "https://raw.githubusercontent.com/coawp-com/Canadian-Tech-Internships-2027/main/listings.json"
ZAPPLY = "https://raw.githubusercontent.com/zapplyjobs/Canada-Internships-2027/main/README.md"
MTL = "https://raw.githubusercontent.com/Jeffrey-dai17/montreal-internships/main/README.md"


def coawp():
    return [Job("coawp", x["company"], x["id"], x["title"], x["apply_url"], x.get("locations") or [],
                extra=" ".join(x.get("terms") or []))
            for x in get_json(COAWP) if x.get("type", "internship") == "internship"]


def _table_rows(md, ncols):
    for line in md.splitlines():
        if not line.startswith("| "):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split(" | ")]
        if len(cells) != ncols or set(cells[0]) <= set("-: ") or cells[0] in ("Company", "Employer"):
            continue
        m = _LINK.search(cells[-1])
        if m:
            yield cells, m.group(1)


def parse_zapply(md):
    # | **Company** | Role | Location | Posted | Visa | [<img ...>](url) |  — also lists new-grad roles
    return [Job("zapply", c[0].strip("* "), norm_url(url), c[1].replace("\\", ""), url, [c[2]])
            for c, url in _table_rows(md, 6)]


def parse_mtl(md):
    # | Employer | Role | Start term | Category | Locations | Posted | [Apply](url) |
    return [Job("mtl", c[0], norm_url(url), c[1], url, [c[4]], extra=c[2]) for c, url in _table_rows(md, 7)]


COMMUNITY = "https://raw.githubusercontent.com/eavalos00/canada-internships/HEAD/jobs.json"  # includes new grad
BOB = "https://raw.githubusercontent.com/Bobwillrule/Canadian-Internship-List/HEAD/docs/data/jobs.json"
WHOS = "https://raw.githubusercontent.com/whoshiringtech/Canada-Tech-Internships-2027/HEAD/README.md"


def eavalos():
    return [Job("eavalos", x["company"], norm_url(x["url"]), x["title"], x["url"], [x.get("location") or ""])
            for x in get_json(COMMUNITY)["jobs"]]


def bobwillrule():
    return [Job("bobwillrule", x["company"], norm_url(x["applyUrl"]), html.unescape(x["title"]), x["applyUrl"],
                [x.get("locationText") or ""])
            for x in get_json(BOB)["jobs"] if not x.get("hidden")]


def parse_whos(md):
    # | [Company](url) | Role | Location | Posted | [Apply](url) |  — internships come before the new-grad section
    out = []
    for c, url in _table_rows(md.split("## New grad")[0], 5):
        out.append(Job("whos", re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", c[0]), norm_url(url),
                       c[1].replace("\\", ""), url, [c[2]]))
    return out


def whos():
    return parse_whos(get_text(WHOS))


def zapply():
    return parse_zapply(get_text(ZAPPLY))


def mtl():
    return parse_mtl(get_text(MTL))


CA_LISTS = {"coawp": coawp, "zapply": zapply, "mtl": mtl, "eavalos": eavalos, "bobwillrule": bobwillrule,
            "whos": whos}
INTERN_ONLY = {"simplify", "vansh", "negar", "coawp", "mtl", "bobwillrule", "whos"}  # every row is an internship, even if the title doesn't say so
