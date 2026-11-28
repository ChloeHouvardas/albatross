"""Matching rules for company career pages (PRD: 'What counts as a match')."""
import re

from jobs import Job

INTERN = re.compile(r"\bintern(ship)?s?\b|\bco[- ]?op\b|\bsummer (analyst|engineer|developer|internship)\b|\bstagiaire\b|"
    # French "stage" = internship; English "Third Stage" / "Growth Stage" is not
    r"(^|[-–—(/,:|]\s*)stage\b|\bstage\s+(en|de|d['’]|informatique|été)", re.I)
STUDENT = re.compile(r"\bstudent\b|\bétudiant|\bplacement\b", re.I)  # counts as an internship only with a SOFTWARE title
# Unmistakably a software job: team words in the same title ("Quality and Infrastructure", "Marketing Platform") don't reject it.
SOFTWARE = re.compile(
    r"software (developer|development|engineer)|\bswe\b|\bsde\b|forward deployed|(?<!business )\bdeveloper (intern|co[- ]?op|student)|"
    r"(web|full[- ]?stack|back[- ]?end|front[- ]?end|mobile|ios|android|ai|java|python|applications?) (developer|software)|"
    r"d[ée]veloppeu|d[ée]veloppement (de |en )?(logiciel|web)", re.I)
TECH = re.compile(
    r"software|\bswe\b|\bsde\b|developer|\bdev\b|back-?\s?end|front-?\s?end|full[- ]?stack|mobile|\bios\b|android|"
    r"infrastructure|platform|devops|\bsre\b|reliability|security|cyber|quant|trad(ing|er)|technology|"
    r"machine learning|\bml\b|\bai\b|tools engineer|data engineer|systems|cloud|compiler|programm|computer science|"
    r"production engineer|forward deployed|research engineer|engineering intern|\bintern(ship)?,? engineering|"
    r"\bengineer(ing)? (intern|co-?op)|technical (intern|program)|technology (analyst|intern|program)|\bit\b|"
    r"d[ée]veloppeu|d[ée]veloppement (de |en )?(logiciel|web)|logiciel|informatique|cybers[ée]curit|intelligence artificielle", re.I)
# Never wanted, whatever else the title says: level, degree, and non-software jobs (including QA and test).
EXCLUDE = re.compile(
    r"\bph\.?d\b|doctoral|high school|\bmba\b|new grad|full[- ]time|senior|staff|principal|\bmanager\b|\blead\b|\bdirector\b|"
    r"recruit|product manag|program manag|\bdesign(er)?\b(?! engineer)|product design|"
    r"\bqa\b|quality assurance|\btest engineer|\btester\b|verification|validation", re.I)
# Wrong field or discipline, unless the title is plainly a SOFTWARE one.
OFF_TOPIC = re.compile(
    r"mechanical|electrical|civil|chemical|manufactur|hardware|industrial|mechatronic|"
    r"mining|geolog|metallurg|petroleum|municipal|maintenance|packaging|power systems|"
    r"marketing|\bsales\b|human resources|\bhr\b|talent|people|account(ing|ant)|legal|counsel|"
    r"business (analyst|develop)|communications|\bfinance\b(?! tech)|audit|tax\b|supply chain|procurement|"
    r"operations intern|clinical|nurs|pharma|facilities|construction|environmental|aerospace|propulsion|avionics|"
    r"structural|materials|flight (test|operations|sciences)|quality|\bart\b|asic|\brtl\b|silicon|analog|\brf\b|"
    r"power (integrity|electronics|management)|physical design|photonic|optical|"
    r"business operations engineer|operations engineering|investment banking|\bm&a\b|wealth|insurance|actuar", re.I)

OTHER_TERM = re.compile(
    r"\b(fall|autumn|winter|spring)\b|\b(automne|hiver|printemps)\b|\b(january|janvier|jan\.?)\s*2027\b|"
    # a term written as months that starts in December or January ("January to June 2027")
    r"\b(dec(ember)?|jan(uary)?|décembre|janvier)\b[\s,]*(20\d\d)?\s*(to\b|-|–|—|à\b)", re.I)
OLD_YEAR = re.compile(r"\b20(2[0-68-9])\b")
SUMMER = re.compile(r"\bsummer\b|\bété\b", re.I)


def is_target_role(title: str) -> bool:
    software = SOFTWARE.search(title)
    if not (INTERN.search(title) or (software and STUDENT.search(title))):
        return False
    if not TECH.search(title) or EXCLUDE.search(title):
        return False
    return bool(software) or not OFF_TOPIC.search(title)


def is_summer_2027(job: Job) -> bool:
    text = f"{job.title} {job.extra}"
    if "2027" in text:
        if OTHER_TERM.search(text) and not SUMMER.search(text):
            return False
        return True
    if OLD_YEAR.search(text):
        return False
    if OTHER_TERM.search(text) and not SUMMER.search(text):
        return False
    return True  # no term stated -> assume it could be summer 2027


HOT = {"TOR": ["toronto"], "VAN": ["vancouver"], "MTL": ["montreal", "montréal"]}
CANADA = re.compile(
    r"canada|\bontario\b|british columbia|qu[eé]bec|alberta|manitoba|saskatchewan|nova scotia|new brunswick|"
    r"newfoundland|prince edward island|toronto|vancouver|montr[eé]al|"
    r"waterloo|ottawa|kanata|nepean|calgary|edmonton|kitchener|cambridge, on|mississauga|brampton|markham|north york|"
    r"scarborough|etobicoke|burnaby|coquitlam|kelowna|halifax|dartmouth|winnipeg|victoria, bc|richmond hill|vaughan|"
    r"oakville|guelph|kingston, on|st\.? catharines|sudbury|sault ste|thunder bay|hamilton, on|london, on|regina|"
    r"saskatoon|laval|longueuil|gatineau|dorval|brossard|sherbrooke|moncton|fredericton|st\.? john'?s|"
    r",\s*(on|bc|qc|ab|mb|sk|ns|nb|nl|pe)\b|\bca-(on|bc|qc|ab|mb|sk|ns|nb|nl|pe)\b|\bcan\b", re.I)
# "Waterloo, IA" and "Vancouver, WA" are American ("CA" is left out: it also means Canada)
US_STATE = re.compile(
    r",\s*(al|ak|az|ar|co|ct|dc|de|fl|ga|hi|ia|id|il|in|ks|ky|la|ma|md|me|mi|mn|mo|ms|mt|nc|nd|ne|nh|nj|nm|nv|ny|oh|ok|"
    r"or|pa|ri|sc|sd|tn|tx|ut|va|vt|wa|wi|wv|wy)\b", re.I)
US = re.compile(
    r"new york|\bnyc\b|\bny\b|brooklyn|manhattan|jersey city|"
    r"california|\bca\b|san francisco|\bsf\b|bay area|palo alto|mountain view|menlo park|sunnyvale|san jose|"
    r"santa clara|cupertino|redwood city|san mateo|foster city|south san francisco|oakland|berkeley|emeryville|"
    r"san bruno|fremont|milpitas|los angeles|santa monica|culver city|playa vista|irvine|san diego|hawthorne|el segundo|"
    r"seattle|bellevue|redmond|kirkland|\bwa\b|washington state|washington, (us\b|united states)|"
    r"boston|cambridge, ma|\bma\b|massachusetts|somerville|waltham", re.I)
FOREIGN = re.compile(
    r"costa rica|mexico|brazil|argentina|colombia|chile|peru|india|china|japan|korea|taiwan|singapore|"
    r"hong kong|vietnam|philippines|malaysia|indonesia|thailand|australia|new zealand|israel|"
    r"united kingdom|\buk\b|england|london(?!,?\s*(on\b|ontario|canada))|ireland|dublin|germany|france|paris|spain|italy|netherlands|"
    r"amsterdam|poland|switzerland|zurich|sweden|denmark|norway|finland|belgium|austria|portugal|czech|"
    r"romania|hungary|greece|turkey|uae|dubai|saudi|egypt|south africa|nigeria|kenya|"
    r"\bbra\b|\bind\b|\bchn\b|\bjpn\b|\bgbr\b|\bdeu\b|\bfra\b|\bisr\b|\birl\b|\bsgp\b|\bmex\b|\bpol\b|\bcri\b", re.I)
GENERIC_US = re.compile(r"^(remote|united states|usa|us|u\.s\.|north america|remote[ ,-]+(us|usa|united states|north america|canada)?|anywhere|hybrid|multiple locations)$", re.I)


def is_canada(location: str) -> bool:
    if FOREIGN.search(location) or not CANADA.search(location):
        return False
    # "Vancouver, Washington, United States of America" and "Waterloo, IA" are not Canadian
    return "canada" in location.lower() or not (US_STATE.search(location) or AMERICAN.search(location))


def is_recognised(location: str) -> bool:
    """Do we know which country/area this location text refers to?"""
    return any(p.search(location) for p in (CANADA, US, US_STATE, FOREIGN, AMERICAN))


FRANCE_TITLE = re.compile(r"\b(F/H|H/F)\b")  # how postings in France are marked; "Laval" is a city there too
EXPLICIT_CANADA = re.compile(r"canada|qu[eé]bec|,\s*qc\b", re.I)


def _posted_in_france(job: Job) -> bool:
    return bool(FRANCE_TITLE.search(job.title)) and not EXPLICIT_CANADA.search(job.location_text)


def location_label(job: Job) -> str | None:
    """Return a display label, or None if the role is outside target locations."""
    if _posted_in_france(job):
        return None
    raw = [l.strip() for l in job.locations if l and l.strip()]
    if not raw:
        return "❔"
    locs = [l for l in raw if not FOREIGN.search(l)]
    if not locs:
        return None
    canadian = [l for l in locs if is_canada(l)]
    hot = [k for k, names in HOT.items() if any(n in l.lower() for l in canadian for n in names)]
    if hot:
        return "🔥 " + "/".join(hot)
    if canadian:
        return "🍁 Canada"
    if US.search(" / ".join(locs)):
        return "🇺🇸 US"
    if all(GENERIC_US.match(l) for l in locs):
        return "🌐 " + locs[0]
    return None


# #albatross-toronto covers all of Canada; the three big metros (incl. suburbs) get their own label.
METRO = {
    "TOR": re.compile(r"toronto|mississauga|markham|north york|scarborough|etobicoke|vaughan|richmond hill|brampton", re.I),
    "VAN": re.compile(r"vancouver|burnaby|richmond,? bc|surrey,? bc|coquitlam", re.I),
    "MTL": re.compile(r"montr[eé]al|laval|longueuil|saint-laurent", re.I),
}
AMERICAN = re.compile(r"united states|\busa?\b|u\.s\.", re.I)


def canada_label(job: Job, canadian_source: bool = False) -> str | None:
    """canadian_source: a Canada-only list, so a place we don't recognise is still taken to be in Canada."""
    if _posted_in_france(job):
        return None
    raw = [l.strip() for l in job.locations if l and l.strip()]
    canadian = [l for l in raw if is_canada(l)]
    hit = [k for k, pat in METRO.items() if any(pat.search(l) for l in canadian)]
    if hit:
        return "📍 " + "/".join(hit)
    if not canadian and canadian_source:
        canadian = [l for l in raw if not (FOREIGN.search(l) or US_STATE.search(l) or AMERICAN.search(l)
                                           or US.search(l))]
        if not raw:
            return "🍁 Canada"
    return "🍁 Canada" if canadian else None


def matches_canada(job: Job, intern_only: bool = False, canadian_source: bool = False) -> str | None:
    """Label if this job belongs in #albatross-toronto. intern_only: source lists only internships."""
    title = job.title if not intern_only or INTERN.search(job.title) else job.title + " intern"
    if not is_target_role(title) or not is_summer_2027(job):
        return None
    return canada_label(job, canadian_source)


def matches(job: Job) -> str | None:
    """Label if this company-page job should alert, else None."""
    if not is_target_role(job.title) or not is_summer_2027(job):
        return None
    return location_label(job)
