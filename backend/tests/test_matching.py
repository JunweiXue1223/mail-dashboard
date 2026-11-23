import uuid

from app.domain.jobs import JobKey, company_key, find_matching_job, position_key


def job(company: str, title: str) -> JobKey:
    return JobKey(uuid.uuid4(), company_key(company), position_key(title))


def match(cands, company, title):
    return find_matching_job(cands, company_key(company), position_key(title))


def test_abbreviations_normalize():
    assert position_key("Sr. SWE II") == "senior software engineer 2"
    assert position_key("Software Engineer - Backend") == "software engineer backend"


def test_exact_and_reordered_titles_match():
    a = job("Acme, Inc.", "Backend Engineer")
    assert match([a], "ACME Corp", "Backend Engineer") == a.id
    b = job("Acme", "Software Engineer, Backend")
    assert match([b], "Acme", "Backend Software Engineer") == b.id


def test_near_identical_titles_match():
    a = job("Acme", "Software Engineer New Grad 2027")
    assert match([a], "Acme", "Software Engineer - New Grad 2027") == a.id


def test_level_words_keep_jobs_apart():
    a = job("Acme", "Software Engineer")
    assert match([a], "Acme", "Senior Software Engineer") is None
    b = job("Acme", "Software Engineer II")
    assert match([b], "Acme", "Software Engineer III") is None


def test_different_company_or_role_does_not_match():
    a = job("Acme", "Backend Engineer")
    assert match([a], "Acme Robotics", "Backend Engineer") is None
    assert match([a], "Acme", "Product Designer") is None


def test_unknown_title_attaches_to_only_job_at_company():
    a = job("Acme", "Backend Engineer")
    assert match([a], "Acme", "Unknown") == a.id


def test_unknown_title_with_several_jobs_does_not_guess():
    a, b = job("Acme", "Backend Engineer"), job("Acme", "Data Engineer")
    assert match([a, b], "Acme", "Unknown") is None
    u = job("Acme", "Unknown")
    assert match([a, b, u], "Acme", "Unknown") == u.id


def test_named_role_claims_lone_unknown_job():
    u = job("Acme", "Unknown")
    assert match([u], "Acme", "Backend Engineer") == u.id
