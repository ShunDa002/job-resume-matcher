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


def test_indeed_salary_variants():
    assert parse_salary("Pay information not provided").disclosed is False
    assert parse_salary("Not provided").disclosed is False

    sgd_monthly = parse_salary("$3,300 - $3,800 a month")
    assert (sgd_monthly.disclosed, sgd_monthly.currency, sgd_monthly.minimum, sgd_monthly.maximum, sgd_monthly.period) == (
        True, "SGD", 3300.0, 3800.0, "month"
    )

    aria_monthly = parse_salary("$7,000 to $9,500 a month")
    assert (aria_monthly.disclosed, aria_monthly.currency, aria_monthly.minimum, aria_monthly.maximum, aria_monthly.period) == (
        True, "SGD", 7000.0, 9500.0, "month"
    )

    yearly = parse_salary("$120,000 a year")
    assert (yearly.disclosed, yearly.currency, yearly.minimum, yearly.maximum, yearly.period) == (
        True, "SGD", 120000.0, 120000.0, "year"
    )

    hourly = parse_salary("$25 an hour")
    assert (hourly.disclosed, hourly.currency, hourly.minimum, hourly.maximum, hourly.period) == (
        True, "SGD", 25.0, 25.0, "hour"
    )

    myr_monthly = parse_salary("RM 4,000 - RM 6,000 a month")
    assert (myr_monthly.disclosed, myr_monthly.currency, myr_monthly.minimum, myr_monthly.maximum, myr_monthly.period) == (
        True, "MYR", 4000.0, 6000.0, "month"
    )


def test_indeed_normalization_source_url_and_country():
    sg_job = normalize_job({
        "title": "AI Full-Stack Engineer",
        "company": "GK CONSULTING PTE. LTD.",
        "location": "River Valley",
        "job_url": "https://sg.indeed.com/viewjob?jk=022c5bfb80edb53b&from=serp&vjs=3#top",
        "work_type": "Full-time",
        "salary": "$7,000 - $9,500 a month",
        "description": "Build LLM applications.",
    })
    assert sg_job.job_id == "indeed_sg-022c5bfb80edb53b"
    assert sg_job.source == "indeed_sg"
    assert sg_job.source_job_id == "022c5bfb80edb53b"
    assert sg_job.source_url == "https://sg.indeed.com/viewjob?jk=022c5bfb80edb53b"
    assert sg_job.location_country_code == "SG"
    assert sg_job.employment_type == "full_time"
    assert sg_job.salary.disclosed is True

    anchor_job = normalize_job({
        "title": "AI/ML Engineer",
        "company": "OPERVA AI PTE. LTD.",
        "location": "Singapore",
        "joburl": '<a href="https://sg.indeed.com/viewjob?jk=bf150ad2a8e4a655&amp;from=share">open</a>',
        "work_type": None,
        "salary": "Pay information not provided",
        "description": "Computer vision and LLMs.",
    })
    assert anchor_job.job_id == "indeed_sg-bf150ad2a8e4a655"
    assert anchor_job.source_url == "https://sg.indeed.com/viewjob?jk=bf150ad2a8e4a655"
    assert anchor_job.employment_type == "full_time"
    assert anchor_job.salary.disclosed is False

    sg_cctld = normalize_job({
        "title": "Research Engineer",
        "company": "SIT",
        "location": "Singapore 828608",
        "job_url": "https://www.indeed.com.sg/viewjob?jk=3e4fef1aa71c4b3d",
        "work_type": "Contract",
        "salary": "Pay information not provided",
        "description": "Maintain research software.",
    })
    assert sg_cctld.job_id == "indeed_sg-3e4fef1aa71c4b3d"
    assert sg_cctld.source == "indeed_sg"
    assert sg_cctld.employment_type == "contract"

    my_job = normalize_job({
        "title": "Senior AI Engineer",
        "company": "KL Labs",
        "location": "Petaling Jaya",
        "job_url": "https://malaysia.indeed.com/viewjob?jk=0c7b07842a9d8d67&tk=abc",
        "work_type": "Full-time, Permanent",
        "salary": "RM 8,000 - RM 12,000 a month",
        "description": "Design applied AI systems.",
    })
    assert my_job.job_id == "indeed-0c7b07842a9d8d67"
    assert my_job.source == "indeed"
    assert my_job.source_url == "https://malaysia.indeed.com/viewjob?jk=0c7b07842a9d8d67"
    assert my_job.location_country_code == "MY"
    assert my_job.employment_type == "full_time"

    search_url_job = normalize_job({
        "title": "Unparsed",
        "company": "Acme",
        "location": "Singapore",
        "job_url": "https://sg.indeed.com/jobs?q=AI&vjk=bf150ad2a8e4a655",
        "description": "x",
    })
    assert search_url_job.source_job_id is None
    assert search_url_job.source_url == "https://sg.indeed.com/jobs"
    assert search_url_job.job_id.startswith("job-")

    spoofed_indeed = normalize_job({
        "title": "Fake",
        "company": "Evil",
        "location": "Singapore",
        "job_url": "https://sg.indeed.com.evil.com/viewjob?jk=bf150ad2a8e4a655",
        "description": "x",
    })
    assert spoofed_indeed.source == "unknown"
    assert spoofed_indeed.source_url == "https://sg.indeed.com.evil.com/viewjob"

    auth_indeed = normalize_job({
        "title": "Sign In",
        "company": "Indeed",
        "location": "Singapore",
        "job_url": "https://secure.indeed.com/auth?jk=bf150ad2a8e4a655",
        "description": "x",
    })
    assert auth_indeed.source == "unknown"
    assert auth_indeed.source_url == "https://secure.indeed.com/auth"

