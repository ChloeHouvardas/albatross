from jobs import Job
from main import canada_pass, company_pass


def job(n, title="Software Engineer Intern", source="greenhouse", company="Co"):
    return Job(source, company, str(n), title, f"https://x/{source}/{n}", ["Toronto, ON"])


def fresh():
    return {"company": {}, "repo": {}}


def run(results, seen, seeded, catchup=False):
    return company_pass(results, seen, seeded, set(), 1, {}, catchup)


def test_first_run_is_silent_then_new_roles_alert():
    seen, seeded = fresh(), set()
    assert run({"greenhouse:co": [job(1)]}, seen, seeded)[:2] == ([], [])
    new, digest, _ = run({"greenhouse:co": [job(1), job(2)]}, seen, seeded)
    assert [j.native_id for j, _ in new] == ["2"] and not digest


def test_large_batch_is_digested_not_dropped():
    seen, seeded = fresh(), {"greenhouse:co"}
    new, digest, _ = run({"greenhouse:co": [job(n, f"Software Intern {n}") for n in range(40)]}, seen, seeded)
    assert not new and len(digest) == 40


def test_catchup_sends_unsent_roles_even_from_new_sources():
    seen, seeded = fresh(), set()
    seen["company"]["greenhouse:Co:1"] = 1
    new, digest, _ = run({"greenhouse:co": [job(1), job(2)]}, seen, seeded, catchup=True)
    assert not new and [j.native_id for j, _ in digest] == ["2"]


def test_copies_across_sources_collapse_but_reposts_alert():
    seen, seeded = fresh(), {"channel:toronto", "list:a", "list:b"}
    a, b = job(1, source="a"), job(1, source="b")
    new, _ = canada_pass({"list:a": [a], "list:b": [b]}, seen, seeded, set(), 1)
    assert len(new) == 1
    # next run: both copies are still there -> silent
    assert canada_pass({"list:a": [a], "list:b": [b]}, seen, seeded, set(), 2) == ([], [])
    # the same source posts the same title again under a new link -> alert once
    new, _ = canada_pass({"list:a": [a, job(2, source="a")], "list:b": [b]}, seen, seeded, set(), 3)
    assert [j.native_id for j, _ in new] == ["2"]


def test_old_state_without_source_marks_does_not_flood():
    seen = {"toronto": {"https://x/a/1": 1, "t:co|softwareengineerintern": 1}}
    out = canada_pass({"list:a": [job(1, source="a")], "list:b": [job(9, source="b")]}, seen,
                      {"channel:toronto", "list:a", "list:b"}, set(), 2)
    assert out == ([], [])
