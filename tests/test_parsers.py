from sources import ats, github_lists
from jobs import norm_url


def test_greenhouse(monkeypatch):
    monkeypatch.setattr(ats, "get_json", lambda url, **kw: {"jobs": [
        {"id": 1, "title": "SWE Intern", "absolute_url": "https://b/1", "location": {"name": "Toronto"},
         "first_published": "2026-11-01T00:00:00Z"}]})
    [j] = ats.greenhouse("Stripe", "stripe")
    assert (j.id, j.locations, j.posted) == ("greenhouse:Stripe:1", ["Toronto"], 1793491200)


def test_lever(monkeypatch):
    monkeypatch.setattr(ats, "get_json", lambda url, **kw: [
        {"id": "a", "text": "SWE Intern", "hostedUrl": "https://l/a", "createdAt": 1793491200000,
         "categories": {"location": "NYC", "allLocations": ["NYC", "SF"], "commitment": "Intern"}}])
    [j] = ats.lever("Palantir", "palantir")
    assert j.locations == ["NYC", "SF"] and j.posted == 1793491200


def test_ashby_skips_unlisted(monkeypatch):
    monkeypatch.setattr(ats, "get_json", lambda url, **kw: {"jobs": [
        {"id": "x", "title": "A", "jobUrl": "u", "location": "SF", "isListed": False},
        {"id": "y", "title": "B", "jobUrl": "u2", "location": "SF", "secondaryLocations": [{"location": "NYC"}]}]})
    [j] = ats.ashby("Ramp", "ramp")
    assert j.native_id == "y" and j.locations == ["SF", "NYC"]


def fake_workday(monkeypatch, total, facets=(), detail=None):
    """A board where only page 1 reports the total, like the real API."""
    calls = []

    def post(url, body, **kw):
        calls.append((body["searchText"], body["appliedFacets"], body["offset"]))
        rows = [{"title": "Analyst", "externalPath": f"/job/x/{body['searchText']}{body['appliedFacets']}{i}_R{i}",
                 "locationsText": "Toronto, ON"} for i in range(body["offset"], min(total, body["offset"] + 20))]
        return {"total": total if body["offset"] == 0 else 0, "jobPostings": rows, "facets": list(facets)}

    monkeypatch.setattr(ats, "post_json", post)
    monkeypatch.setattr(ats, "get_json", lambda url, **kw: detail)
    return calls


def test_workday_pages_past_40(monkeypatch):
    calls = fake_workday(monkeypatch, total=90)
    assert len(ats.workday("RBC", "rbc|wd3|Site")) == 90
    assert [c[2] for c in calls] == [0, 20, 40, 60, 80]


def test_workday_uses_intern_filter(monkeypatch):
    facets = [{"facetParameter": "jobFamily", "values": [{"descriptor": "Internal Audit", "id": "no"}]},
              {"facetParameter": "workerSubType", "values": [{"descriptor": "Intern (Fixed Term)", "id": "yes"}]},
              {"facetParameter": "locationMainGroup", "values": [
                  {"facetParameter": "locations", "values": [{"descriptor": "Student Centre", "id": "no"}]}]}]
    calls = fake_workday(monkeypatch, total=350, facets=facets)
    ats.workday("TD", "td|wd3|Site")
    assert [c[2] for c in calls if c[1] == {"workerSubType": ["yes"]}] == list(range(0, 350, 20))
    assert [c[1] for c in calls if c[1]] == [{"workerSubType": ["yes"]}] * 18
    searches = [c[0] for c in calls if c[0]]  # a few keyword pages for untagged roles
    assert [searches.count(t) for t in ("intern", "internship", "2027")] == [2, 5, 5]


def test_workday_huge_board_without_filter_searches(monkeypatch):
    calls = fake_workday(monkeypatch, total=1600)
    ats.workday("X", "x|wd1|Site")
    assert {c[0] for c in calls} == {"", *ats.WD_TERMS}
    assert max(c[2] for c in calls) == 180  # 10 pages per keyword


def test_workday_multi_location_reads_the_posting(monkeypatch):
    monkeypatch.setattr(ats, "post_json", lambda url, body, **kw: {"total": 1, "jobPostings": [
        {"title": "Software Engineer Intern", "externalPath": "/job/Toronto/SWE-Intern_R123", "locationsText": "3 Locations"}]})
    monkeypatch.setattr(ats, "get_json", lambda url, **kw: {"jobPostingInfo": {
        "location": "Toronto, Ontario", "country": {"descriptor": "Canada"}, "additionalLocations": ["Montréal, Québec"]}})
    [j] = ats.workday("RBC", "rbc|wd3|Site")
    assert j.url == "https://rbc.wd3.myworkdayjobs.com/Site/job/Toronto/SWE-Intern_R123" and j.native_id == "R123"
    assert j.locations == ["Toronto, Ontario, Canada", "Montréal, Québec"]


def test_negar_readme():
    md = """| Company | Role | Location | Apply | Date Posted |
|--------|------|----------|:-----:|--------------|
| Shopify | Software Engineer Intern (Summer 2027) | Montreal, QC / Toronto, ON | [![Apply](https://img)](https://www.shopify.com/careers/x) | Nov 16, 2026 |
 | ↳ | Data Intern | Toronto, ON | [![Apply](https://img)](https://www.shopify.com/careers/y) | Nov 16, 2026 |
| Zurich | Data Intern | Toronto, ON | Closed🔒 | Nov 16, 2026 |
"""
    jobs = github_lists.parse_negar(md)
    assert [(j.company, j.title) for j in jobs] == [("Shopify", "Software Engineer Intern (Summer 2027)"), ("Shopify", "Data Intern")]
    assert jobs[0].locations == ["Montreal, QC", "Toronto, ON"]


def test_norm_url():
    assert norm_url("https://X.com/a/?utm_source=Simplify&ref=Simplify") == "https://x.com/a"
    assert norm_url("https://x.com/a?gh_jid=5&utm_source=y") == "https://x.com/a?gh_jid=5"


def test_successfactors_rss(monkeypatch):
    rss = """<rss><channel><item><title><![CDATA[Software Developer Co-op - Summer 2027 (Toronto, ON, CA, M5H 1H1)]]></title>
<link>https://jobs.scotiabank.com/job/Toronto-Software-Developer/1234567/</link></item></channel></rss>"""
    monkeypatch.setattr(ats, "get_text", lambda url, **kw: rss)
    [j] = ats.successfactors("Scotiabank", "jobs.scotiabank.com")
    assert (j.title, j.locations, j.native_id) == ("Software Developer Co-op - Summer 2027", ["Toronto, ON, CA, M5H 1H1"], "1234567")


def test_avature(monkeypatch):
    page = """<article class="article article--result"><h3><a class="link" href="https://x.avature.net/careers/JobDetail/SWE-Intern/42">
    Software Engineering Internship (Summer 2027) </a></h3><div class="subtitle"><span>United States - NY New York</span></div>
    <a href="#">Apply</a></article>"""
    pages = iter([page, ""])
    monkeypatch.setattr(ats, "get_text", lambda url, **kw: next(pages))
    [j] = ats.avature("Two Sigma", "x.avature.net/careers/SearchJobs")
    assert (j.native_id, j.title, j.locations) == ("42", "Software Engineering Internship (Summer 2027)", ["United States - NY New York"])


def test_zapply_readme():
    md = """| Company | Role | Location | Posted | Visa | **Apply** |
|---------|------|----------|--------|------|----------|
| **Roblox** | \\[Summer 2027 Canada\\] Software Engineer Intern, Engine | Vancouver, BC | 5d |  | [<img src="images/apply.png" width="100" alt="Apply">](https://zapply.jobs/l/d/greenhouse-roblox-1?s=gh) |
"""
    [j] = github_lists.parse_zapply(md)
    assert (j.company, j.title, j.locations) == ("Roblox", "[Summer 2027 Canada] Software Engineer Intern, Engine", ["Vancouver, BC"])


def test_mtl_readme():
    md = """| Employer | Role | Start term | Category | Locations | Posted | Application |
| --- | --- | --- | --- | --- | --- | --- |
| GIRO | Software Developer Intern | Winter 2027 | Software | Montreal, QC, Canada | 2026-08-31 | [Apply](https://giro.example/job/1) |
"""
    [j] = github_lists.parse_mtl(md)
    assert (j.company, j.extra, j.locations, j.url) == ("GIRO", "Winter 2027", ["Montreal, QC, Canada"], "https://giro.example/job/1")


def test_eightfold_pcsx(monkeypatch):
    monkeypatch.setattr(ats, "get_json", lambda url, **kw: {"data": {"count": 1, "positions": [
        {"id": 7, "name": "Software Engineer Intern", "standardizedLocations": ["Redmond, WA, US"],
         "postedTs": 1794960000, "positionUrl": "/careers/job/7"}]}})
    [j] = ats.eightfold_pcsx("Microsoft", "apply.careers.microsoft.com|microsoft.com")
    assert (j.url, j.locations) == ("https://apply.careers.microsoft.com/careers/job/7", ["Redmond, WA, US"])


def test_citadel_embedded_json(monkeypatch):
    from sources import custom
    page = ('x,{\\"_id\\":\\"career-citadel-com-1\\",\\"experience\\":\\"Internships\\",\\"href\\":\\"/careers/details/swe-intern-us\\",'
            '\\"locations\\":[{\\"city\\":\\"New York\\",\\"country\\":\\"USA\\"}],\\"publishedAt\\":\\"2026-07-17T22:18:52Z\\",'
            '\\"title\\":\\"Software Engineer - Intern (US)\\"},')
    monkeypatch.setattr(custom, "get_text", lambda url, **kw: page)
    [j] = custom.citadel("Citadel")
    assert (j.title, j.url, j.locations) == ("Software Engineer - Intern (US)", "https://www.citadel.com/careers/details/swe-intern-us", ["New York, USA"])


def test_deshaw_html(monkeypatch):
    from sources import custom
    page = ('<a class="x" href="/careers/software-developer-intern-new-york-summer-2027-5890"><div>svg</div>'
            '<p><span class="job-display-name">Software Developer Intern (New York) – Summer 2027</span>')
    monkeypatch.setattr(custom, "get_text", lambda url, **kw: page)
    [j] = custom.deshaw("D. E. Shaw")
    assert (j.native_id, j.locations) == ("5890", ["New York"])


def test_ibm_search(monkeypatch):
    from sources import custom
    monkeypatch.setattr(custom, "post_json", lambda url, body, **kw: {"hits": {"hits": [{"_source": {
        "title": "Software Engineer Intern 2027", "url": "https://careers.ibm.com/careers/JobDetail?jobId=1",
        "field_keyword_19": "Toronto, CA", "field_keyword_18": "Internship"}}]}})
    [j] = custom.ibm("IBM")
    assert (j.native_id, j.locations) == ("1", ["Toronto, CA"])


def test_oracle_pages_past_200(monkeypatch):
    def fake(url, **kw):
        offset = int(url.split("offset=")[1].split(",")[0])
        rows = [{"Id": str(i), "Title": "x", "PrimaryLocation": "Toronto, ON, Canada"} for i in range(offset, min(450, offset + 200))]
        return {"items": [{"TotalJobsCount": 450, "requisitionList": rows}]}
    monkeypatch.setattr(ats, "get_json", fake)
    assert len(ats.oracle("JPM", "h|CX")) == 450


def test_ukg(monkeypatch):
    monkeypatch.setattr(ats, "post_json", lambda url, body, **kw: {"totalCount": 1, "opportunities": [
        {"Id": "abc", "Title": "Software Developer Intern", "PostedDate": "2026-11-23T23:23:51Z", "Locations": [
            {"Address": {"City": "Brampton", "State": {"Code": "ON"}, "Country": {"Name": "Canada"}}}]}]})
    [j] = ats.ukg("MDA", "T|G")
    assert j.locations == ["Brampton, ON, Canada"] and j.url.endswith("/T/JobBoard/G/OpportunityDetail?opportunityId=abc")


def test_whos_readme_skips_new_grad_and_closed():
    md = """| Company | Role | Location | Posted | Apply |
|---|---|---|---|---|
| [Tecsys Inc.](https://w/t) | Intern - Developer | Montreal | 3d | [Apply](https://apply.workable.com/j/D61) |
| [AON3D](https://w/a) | Software Developer Intern | Montreal | 8d | 🚧 Closed |
## New grad and entry level
| [Stripe](https://w/s) | Software Engineer, New Grad | Toronto | 1d | [Apply](https://s/1) |
"""
    [j] = github_lists.parse_whos(md)
    assert (j.company, j.title, j.locations) == ("Tecsys Inc.", "Intern - Developer", ["Montreal"])


def test_icims_searches_coop_and_stops_when_pages_run_out(monkeypatch):
    calls = []

    def fake(url, params, **kw):
        calls.append((params["searchKeyword"], params["pr"]))
        n = {"intern": "1", "co-op": "2"}[params["searchKeyword"]]
        return f'<a href="https://h.icims.com/jobs/{n}/x/job"><h3>Software {n}</h3></a>'
    monkeypatch.setattr(ats, "get_text", fake)
    assert [j.native_id for j in ats.icims("SIG", "h.icims.com")] == ["1", "2"]
    assert calls == [("intern", 0), ("intern", 1), ("co-op", 0), ("co-op", 1)]


def test_workday_falls_back_to_the_link_when_details_are_refused(monkeypatch):
    asked = []
    monkeypatch.setattr(ats, "post_json", lambda url, body, **kw: {"total": 2, "jobPostings": [
        {"title": "Software Engineer Intern", "externalPath": f"/job/US-CA-Santa-Clara/SWE_R{n}",
         "locationsText": "5 Locations"} for n in (1, 2)]})

    def refuse(url, **kw):
        asked.append(url)
        raise RuntimeError("429")
    monkeypatch.setattr(ats, "get_json", refuse)
    jobs = ats.workday("NVIDIA", "nvidia|wd5|Site")
    assert [j.locations for j in jobs] == [["US CA Santa Clara"]] * 2 and len(asked) == 1
