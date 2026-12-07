from jobmatcher.normalize import parse_salary, normalize_job


def test_salary():
    s = parse_salary("$4,400 - $6,000 per month")
    assert (s.currency, s.minimum, s.maximum, s.period) == ("SGD", 4400, 6000, "month")


def test_url_and_id():
    job = normalize_job({
        "source": "JobStreet SG",
        "joburl": '<a href="https://sg.jobstreet.com/job/123?x=1#y">x</a>',
        "title": " Test  Job ",
        "company": "Acme",
        "location_country_code": "SG",
        "description": "hello",
    })
    assert job.job_id == "jobstreet_sg-123"
    assert job.source_url == "https://sg.jobstreet.com/job/123"


def test_scraped_job_normalization():
    job = normalize_job({
        "title": "AI Engineer",
        "company": "Tech Corp",
        "location": "Tuas, West Region",
        "job_url": "https://sg.jobstreet.com/job/95455412?type=standard#sol=123",
        "work_type": "Full time",
        "salary": "$3,000 – $4,500 per month",
        "description": "Develop models.",
    })
    assert job.job_id == "jobstreet_sg-95455412"
    assert job.source == "jobstreet_sg"
    assert job.source_url == "https://sg.jobstreet.com/job/95455412"
    assert job.location_country_code == "SG"
    assert job.location_text == "Tuas, West Region"
    assert job.employment_type == "full_time"
    assert job.salary.disclosed is True
    assert job.salary.minimum == 3000.0
    assert job.salary.maximum == 4500.0


def test_input_jobs_json_normalization():
    import json
    from pathlib import Path
    p = Path("data/input/jobs.json")
    if p.exists():
        raw = json.loads(p.read_text(encoding="utf-8"))
        items = raw if isinstance(raw, list) else raw["jobs"]
        assert len(items) == 30
        for item in items:
            j = normalize_job(item)
            assert j.location_country_code == "SG"
            assert j.source == "jobstreet_sg"
            assert j.job_id.startswith("jobstreet_sg-")


def test_maukerja_salary_variants():
    assert parse_salary("Undisclosed").disclosed is False

    sgd_monthly = parse_salary("SGD3,300 - SGD3,800 Per Month")
    assert (sgd_monthly.disclosed, sgd_monthly.currency, sgd_monthly.minimum, sgd_monthly.maximum, sgd_monthly.period) == (
        True, "SGD", 3300.0, 3800.0, "month"
    )

    sgd_hourly = parse_salary("SGD24 - SGD24 Per Hour")
    assert (sgd_hourly.disclosed, sgd_hourly.currency, sgd_hourly.minimum, sgd_hourly.maximum, sgd_hourly.period) == (
        True, "SGD", 24.0, 24.0, "hour"
    )

    rm_monthly = parse_salary("RM3,500 - RM5,000 Per Month")
    assert (rm_monthly.disclosed, rm_monthly.currency, rm_monthly.minimum, rm_monthly.maximum, rm_monthly.period) == (
        True, "MYR", 3500.0, 5000.0, "month"
    )

    assert parse_salary("firm 3,000 per month").currency is None


def test_maukerja_normalization_country_and_employment_type():
    sg_district = normalize_job({
        "title": "Senior AI Governance Manager",
        "company": "Prudential Plc",
        "location": "Outram",
        "job_url": "https://www.maukerja.my/en/job/7JBTiF6Ne0-senior-ai-governance-manager?ref=1",
        "work_type": "Full Time, Work from Home",
        "salary": "SGD9,000 - SGD14,000 Per Month",
        "description": "Lead AI governance.",
    })
    assert sg_district.job_id == "maukerja-7JBTiF6Ne0"
    assert sg_district.source == "maukerja"
    assert sg_district.source_url == "https://www.maukerja.my/en/job/7JBTiF6Ne0-senior-ai-governance-manager"
    assert sg_district.location_country_code == "SG"
    assert sg_district.employment_type == "full_time"

    my_job = normalize_job({
        "title": "AI Engineer",
        "company": "KL Tech",
        "location": "Kuala Lumpur",
        "job_url": "https://www.maukerja.my/en/job/abc123XYZ0-ai-engineer",
        "work_type": "Work from Home, Part Time",
        "salary": "Undisclosed",
        "description": "Build models.",
    })
    assert my_job.location_country_code == "MY"
    assert my_job.employment_type == "part_time"
    assert my_job.salary.disclosed is False

    spoofed = normalize_job({
        "title": "Fake",
        "company": "Evil",
        "location": "Singapore",
        "job_url": "https://sg.jobstreet.com.evil.com/job/123",
        "description": "x",
    })
    assert spoofed.source == "unknown"

