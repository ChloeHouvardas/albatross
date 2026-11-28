import pytest

from filters import canada_label, is_summer_2027, is_target_role, location_label, matches, matches_canada
from jobs import Job


def job(title, locs=(), extra=""):
    return Job("t", "Co", "1", title, "https://x", list(locs), extra=extra)


@pytest.mark.parametrize("title", [
    "Software Engineer Intern (Summer 2027)",
    "Software Engineer, Internship - Infrastructure",
    "Quantitative Trader Intern",
    "Campus Quantitative Researcher, UG/MS (Intern)",
    "iOS Engineer Intern",
    "Site Reliability Engineering Co-op",
    "2027 Summer Analyst - Technology",
    "Security Engineering Intern - 2027",
    "2027 Flight Software Engineer Intern",
    "Stagiaire en développement de logiciels (été 2027) / Software Developer Intern",
    "Machine Learning Engineer Intern - Summer 2027",
])
def test_target_roles(title):
    assert is_target_role(title), title


@pytest.mark.parametrize("title", [
    "Mechanical Engineering Intern",
    "Marketing Intern",
    "Software Engineer Intern, PhD",
    "MBA Summer Associate",
    "Senior Software Engineer",
    "Software Engineer",  # not an internship
    "Recruiting Coordinator Intern",
    "2027 Flight Test Engineer Intern",
    "ASIC Engineer Intern",
    "Product Design Intern",
    "High School Internship, Software Engineering (Summer 2027)",
])
def test_non_target_roles(title):
    assert not is_target_role(title), title


@pytest.mark.parametrize("title,ok", [
    ("Software Engineer Intern (Summer 2027)", True),
    ("Software Engineer Intern", True),
    ("Software Engineer Intern (Fall 2026)", False),
    ("Software Engineer Co-op (Winter 2027)", False),
    ("Spring/Summer 2027 Software Co-Op", True),
    ("Software Engineer Intern 2026", False),
    ("2028 Summer Analyst - Technology", False),
])
def test_term(title, ok):
    assert is_summer_2027(job(title)) is ok


@pytest.mark.parametrize("locs,label", [
    (["Toronto, ON"], "🔥 TOR"),
    (["Montréal, Quebec, Canada"], "🔥 MTL"),
    (["Waterloo, ON"], "🍁 Canada"),
    (["New York, NY"], "🇺🇸 US"),
    (["Mountain View, CA, USA"], "🇺🇸 US"),
    (["Seattle, Washington, USA"], "🇺🇸 US"),
    (["Boston, MA"], "🇺🇸 US"),
    (["Austin, TX"], None),
    (["London, United Kingdom"], None),
    (["Costa Rica, San Jose"], None),
    (["Austin, TX", "Toronto, Canada"], "🔥 TOR"),
    ([], "❔"),
    (["Remote"], "🌐 Remote"),
])
def test_location(locs, label):
    assert location_label(job("x", locs)) == label


def test_matches_end_to_end():
    assert matches(job("Software Engineer Intern (Summer 2027)", ["Toronto"])) == "🔥 TOR"
    assert matches(job("Software Engineer Intern (Summer 2027)", ["Austin, TX"])) is None
    assert matches(job("Marketing Intern", ["Toronto"])) is None


@pytest.mark.parametrize("locs,label", [
    (["Toronto, ON"], "📍 TOR"),
    (["Mississauga, Canada"], "📍 TOR"),
    (["Burnaby, BC", "Montréal, QC"], "📍 VAN/MTL"),
    (["Waterloo, ON"], "🍁 Canada"),
    (["Ottawa, ON", "Remote"], "🍁 Canada"),
    (["Kanata"], "🍁 Canada"),
    (["London, ON"], "🍁 Canada"),
    (["Remote, Canada"], "🍁 Canada"),
    (["London, UK", "Toronto, ON"], "📍 TOR"),
    (["London, UK"], None),
    (["Waterloo, IA"], None),
    (["Vancouver, WA"], None),
    (["Mountain View, CA"], None),
    (["Remote"], None),
])
def test_canada_label(locs, label):
    assert matches_canada(job("Software Engineer Intern", locs)) == label


def test_canadian_list_keeps_unknown_places():
    assert canada_label(job("x", ["Chalk River"]), canadian_source=True) == "🍁 Canada"
    assert canada_label(job("x", ["Chalk River"])) is None
    assert canada_label(job("x", ["Austin, TX"]), canadian_source=True) is None


def test_list_rows_count_as_internships():
    j = job("Software Developer", ["Toronto, ON"], extra="Summer 2027")
    assert matches_canada(j) is None
    assert matches_canada(j, intern_only=True) == "📍 TOR"
    assert matches_canada(job("Software Developer Intern", ["Montreal, QC"], extra="Winter 2027")) is None


# real titles that used to be dropped
@pytest.mark.parametrize("title", [
    "Développeur Logiciels (Stagiaire), Automatisation des tests (l'été 2027)",
    "Stagiaire - Développeur Full Stack",
    "Stagiaire spécialiste de l’intégration en cybersécurité",
    "Stagiaire  - Intelligence artificielle",
    "Stagiaire - Développeur",
    "Web Developer Co-op, Quality and Infrastructure",
    "SmartVu Developer Co-op, Quality and Infrastructure",
    "Software Engineer Intern, Marketing Platform",
    "Software Developer Student",
    "Software Developer Co op",
    "AI Developer Intern",
    "Forward Deployed Engineer Intern",
])
def test_previously_missed(title):
    assert is_target_role(title), title


@pytest.mark.parametrize("title", [
    "QA Tester Intern",
    "Intern Software Developer Quality Assurance",
    "Software Validation Engineering Intern",
    "Data Analyst Intern",
    "Data Science Intern",
    "Firmware Development Intern",
    "Student Success Coordinator",
    "PhD Software Engineer Intern",
])
def test_still_excluded(title):
    assert not is_target_role(title), title


@pytest.mark.parametrize("title", [
    "AI Intern, Applied & Agentic AI (December 2026 to April 2027)",
    "TD Internship – Global Markets Credit (January to June 2027)",
    "Software Developer Intern (Jan - Apr 2027)",
    "Hiver 2027 - Stagiaire en développement logiciel",
])
def test_january_terms_are_not_summer(title):
    assert not is_summer_2027(job(title))


def test_us_vancouver_is_not_hot():
    assert location_label(job("x", ["Vancouver, WA"])) == "🇺🇸 US"
    assert location_label(job("x", ["London, ON"])) == "🍁 Canada"


def test_laval_france_is_not_canada():
    assert matches(job("STAGE - Développement logiciel Java - F/H", ["Laval"])) is None
    assert matches_canada(job("STAGE - Développeur VBA F/H", ["Laval"])) is None
    assert matches_canada(job("Développeur Java - Stage (F/H)", ["Montréal, Quebec, Canada"])) == "📍 MTL"


@pytest.mark.parametrize("title,ok", [
    ("Stage informatique au Centre Vidéotron", True),
    ("STAGE – Développement logiciel", True),
    ("Développeur.se Java - Stage (F/H)", True),
    ("Développeur Web (stage)", True),
    ("Un stage en développement logiciel", True),
    ("Fluid Systems Engineer III – New Glenn Third Stage (GS3)", False),
    ("Software Engineer, Growth Stage Platform", False),
])
def test_french_stage(title, ok):
    assert is_target_role(title) is ok


def test_us_vancouver_spelled_out_is_not_canada():
    loc = ["Vancouver, Washington, United States of America"]
    assert matches_canada(job("Software Engineer Intern", loc)) is None
    assert location_label(job("x", loc)) == "🇺🇸 US"


@pytest.mark.parametrize("title", [
    "January 2027 Mining and Geology Systems Co-op", "May 2027 Mining Engineering Co-op",
    "Intern, Maintenance & Reliability", "Co-op or Intern, Full-Stack Developer (January 2027)",
])
def test_off_topic_and_january_roles_from_dry_run(title):
    assert matches(job(title, ["Toronto, ON"])) is None


def test_summer_role_mentioning_january_still_counts():
    assert is_summer_2027(job("Software Intern, Summer 2027 (apply by January 2027)"))
