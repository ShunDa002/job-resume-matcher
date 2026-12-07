"""Scraper: browser-scrape brief, record validation, import, CLI wiring.

The scrape itself runs in Muse's cloud browser (driven by the agent);
these tests cover everything the tool owns: the brief, validation of
the records the browser returns, writing them out, and ingesting them.
No test needs a browser.
"""
import json
from pathlib import Path

import pytest

import jobmatcher.scraper as scraper_mod
from jobmatcher.db import get_jobs, init_db, upsert_job
from jobmatcher.normalize import normalize_job


def _record(**overrides):
    rec = {
        "page": 1, "page_job_index": 1, "total_job_index": 1,
        "title": "AI Engineer", "company": "Acme Pte Ltd",
        "location": "Singapore", "salary": "Not Disclosed",
        "work_type": "Full time",
        "role_classification": "Engineering - Software (Information & Communication Technology)",
        "job_url": "https://sg.jobstreet.com/job/95952409?jobId=95952409&type=standard",
        "description": "Build LLM features with Python.",
    }
    rec.update(overrides)
    return rec


def _maukerja_record(**overrides):
    rec = {
        "page": 1, "page_job_index": 1, "total_job_index": 1,
        "title": "AI-ML Engineer", "company": "OPERVA AI PTE. LTD.",
        "location": "Islandwide (Singapore) Singapore",
        "salary": "SGD3,300 - SGD3,300 Per Month",
        "work_type": "Full Time",
        "role_classification": None,
        "job_url": "https://www.maukerja.my/en/job/k5zZKZSsy4-ai-ml-engineer",
        "description": "Train, test and improve computer vision models.",
    }
    rec.update(overrides)
    return rec


def _indeed_record(**overrides):
    rec = {
        "page": 1, "page_job_index": 1, "total_job_index": 1,
        "title": "AI/ML Engineer", "company": "OPERVA AI PTE. LTD.",
        "location": "Singapore",
        "salary": "$3,300 - $3,800 a month",
        "work_type": "Full-time",
        "role_classification": None,
        "job_url": "https://sg.indeed.com/viewjob?jk=bf150ad2a8e4a655",
        "description": "Train, test and improve computer vision models on AWS.",
    }
    rec.update(overrides)
    return rec


# --- convert_jsonl_to_json ------------------------------------------------

def test_convert_jsonl_to_json(tmp_path):
    src = tmp_path / "jobs.jsonl"
    src.write_text('{"a": 1}\n\n{"a": 2}\n', encoding="utf-8")
    out = scraper_mod.convert_jsonl_to_json(str(src))
    assert out == str(tmp_path / "jobs.json")
    assert json.loads(Path(out).read_text(encoding="utf-8")) == [{"a": 1}, {"a": 2}]


def test_convert_jsonl_to_json_bad_line_names_the_line(tmp_path):
    src = tmp_path / "jobs.jsonl"
    src.write_text('{"a": 1}\nnot json\n', encoding="utf-8")
    try:
        scraper_mod.convert_jsonl_to_json(str(src))
    except ValueError as e:
        assert "line 2" in str(e)
    else:  # pragma: no cover
        raise AssertionError("expected ValueError")


def test_convert_jsonl_to_json_empty_file(tmp_path):
    src = tmp_path / "jobs.jsonl"
    src.write_text("", encoding="utf-8")
    out = scraper_mod.convert_jsonl_to_json(str(src))
    assert json.loads(Path(out).read_text(encoding="utf-8")) == []


# --- build_scrape_brief ---------------------------------------------------

def test_build_scrape_brief_default():
    brief = scraper_mod.build_scrape_brief()
    assert scraper_mod.DEFAULT_URL in brief
    assert "1 page(s)" in brief
    assert "Do not sign in" in brief
    for field in scraper_mod.RECORD_FIELDS:
        assert field in brief
    # Deterministic: same inputs, same brief.
    assert scraper_mod.build_scrape_brief() == brief


def test_build_scrape_brief_custom_url_and_unlimited_pages():
    brief = scraper_mod.build_scrape_brief(
        target_url="https://sg.jobstreet.com/data-analyst-jobs",
        max_pages=0,
    )
    assert "https://sg.jobstreet.com/data-analyst-jobs" in brief
    assert "all pages, until the Next button disappears" in brief


def test_build_scrape_brief_rejects_negative_max_pages():
    with pytest.raises(ValueError, match="max_pages"):
        scraper_mod.build_scrape_brief(max_pages=-1)


def test_build_scrape_brief_derives_fields_from_model():
    brief = scraper_mod.build_scrape_brief()
    assert scraper_mod.RECORD_FIELDS == tuple(scraper_mod.ScrapedJobRecord.model_fields)
    for name, info in scraper_mod.ScrapedJobRecord.model_fields.items():
        assert f"- {name}: {info.description}" in brief


def test_build_scrape_brief_maukerja_default_and_unlimited():
    brief = scraper_mod.build_scrape_brief(
        target_url=scraper_mod.MAUKERJA_DEFAULT_URL,
        max_pages=0,
    )
    assert "Scrape Maukerja search results" in brief
    assert scraper_mod.MAUKERJA_DEFAULT_URL in brief
    assert '"Go to next page" button is disabled' in brief
    assert "mkrb-job-card" in brief
    assert "curentJobId" in brief
    assert 'Do NOT click "Read More"' in brief
    assert 'aria-hidden="true"' in brief
    assert "innerText" in brief
    for name, info in scraper_mod.ScrapedJobRecord.model_fields.items():
        assert f"- {name}: {info.description}" in brief
    assert scraper_mod.build_scrape_brief(
        target_url=scraper_mod.MAUKERJA_DEFAULT_URL,
        max_pages=0,
    ) == brief


def test_build_scrape_brief_non_sg_jobstreet_header():
    brief = scraper_mod.build_scrape_brief(
        target_url="https://my.jobstreet.com/ai-jobs",
        max_pages=2,
    )
    assert brief.startswith("Scrape JobStreet search results in the cloud browser.")
    assert "2 page(s)" in brief


def test_build_scrape_brief_indeed_single_page_multipage_and_offset():
    single = scraper_mod.build_scrape_brief(
        target_url=scraper_mod.INDEED_DEFAULT_URL,
        max_pages=1,
    )
    assert single.startswith(
        "Scrape Indeed Singapore search results in a persistent browser profile."
    )
    assert scraper_mod.INDEED_DEFAULT_URL in single
    assert "1 page(s)" in single
    assert "Do not sign in (page 1 does not require authentication)" in single
    assert "a.jcs-JobTitle[data-jk]" in single
    assert "https://<host>/viewjob?jk=<jk>" in single
    assert 'data-testid="vj-job-title"' in single
    assert 'data-testid="company-info-metadata"' in single
    assert 'data-testid="structured-job-summary"' in single
    assert 'data-testid="vj-job-description-heading"' in single
    assert 'data-testid="pagination-page-next"' in single
    assert "Pay information not provided" in single
    for name, info in scraper_mod.ScrapedJobRecord.model_fields.items():
        assert f"- {name}: {info.description}" in single
    assert scraper_mod.build_scrape_brief(
        target_url=scraper_mod.INDEED_DEFAULT_URL,
        max_pages=1,
    ) == single

    multi = scraper_mod.build_scrape_brief(
        target_url=scraper_mod.INDEED_DEFAULT_URL,
        max_pages=3,
    )
    assert "3 page(s)" in multi
    assert "Do not sign in" not in multi
    assert "secure.indeed.com/auth" in multi
    assert "page-two-signin" in multi
    assert "pause and ask the user to sign in" in multi

    unlimited = scraper_mod.build_scrape_brief(
        target_url=scraper_mod.INDEED_DEFAULT_URL,
        max_pages=0,
    )
    assert 'all pages, until the "Next page" link disappears' in unlimited
    assert "Do not sign in" not in unlimited
    assert "page-two-signin" in unlimited

    offset_single = scraper_mod.build_scrape_brief(
        target_url="https://sg.indeed.com/jobs?q=AI&l=Singapore&fromage=1&start=10",
        max_pages=1,
    )
    assert "1 page(s)" in offset_single
    assert "Do not sign in" not in offset_single
    assert "page-two-signin" in offset_single

    non_sg = scraper_mod.build_scrape_brief(
        target_url="https://malaysia.indeed.com/jobs?q=AI",
        max_pages=2,
    )
    assert non_sg.startswith(
        "Scrape Indeed search results in a persistent browser profile."
    )


def test_build_scrape_brief_rejects_unsupported_url():
    for bad_url in (
        "https://example.com/jobs",
        "http://www.maukerja.my/en/jobsearch/ai-jobs-in-singapore",
        "https://www.maukerja.my.evil.com/en/jobsearch/ai",
        "http://sg.jobstreet.com/AI-jobs",
        "http://sg.indeed.com/jobs?q=AI&l=Singapore",
        "https://sg.indeed.com.evil.com/jobs?q=AI",
        "https://evil.indeed.com/jobs?q=AI",
        "https://secure.indeed.com/auth?co=SG",
    ):
        with pytest.raises(ValueError, match="Unsupported search URL"):
            scraper_mod.build_scrape_brief(target_url=bad_url)


# --- validate_records -----------------------------------------------------

def test_validate_records_accepts_valid_record():
    kept, issues = scraper_mod.validate_records([_record()])
    assert len(kept) == 1 and issues == []


def test_validate_records_rejects_non_list():
    with pytest.raises(ValueError, match="JSON array"):
        scraper_mod.validate_records({"page": 1})


def test_validate_records_drops_bad_records_and_keeps_good_ones():
    records = [
        _record(),
        _record(page_job_index=2, total_job_index=2,
                job_url="https://sg.jobstreet.com/job/95952410"),
        {"not": "a record"},
        _record(page_job_index=3, total_job_index=3, title="  "),
        _record(page_job_index=4, total_job_index=4,
                job_url="https://example.com/job/1"),
        _record(page_job_index=5, total_job_index=5, page=0),
        _record(page_job_index=6, total_job_index=6, description=None,
                job_url="https://sg.jobstreet.com/job/95952411"),
    ]
    kept, issues = scraper_mod.validate_records(records)
    assert [k["page_job_index"] for k in kept] == [1, 2, 6]
    errors = [i for i in issues if i["severity"] == "error"]
    warnings = [i for i in issues if i["severity"] == "warning"]
    assert len(errors) == 4  # non-dict, empty title, bad url, page 0
    assert len(warnings) == 1  # null description on record 6
    assert all(i["index"] in (2, 3, 4, 5) for i in errors)


def test_validate_records_flags_duplicate_job_ids_but_keeps_both():
    records = [_record(), _record(page_job_index=2, total_job_index=2)]
    kept, issues = scraper_mod.validate_records(records)
    assert len(kept) == 2
    assert len(issues) == 1
    assert issues[0]["severity"] == "warning"
    assert "duplicate" in issues[0]["message"]


def test_validate_records_missing_field_is_an_error():
    rec = _record()
    del rec["company"]
    kept, issues = scraper_mod.validate_records([rec])
    assert kept == []
    assert issues[0]["severity"] == "error"
    assert "company" in issues[0]["message"]


def test_validate_records_strict_types_and_extra_fields():
    extra = _record(scraped_at="2026-12-07T00:00:00Z")
    records = [
        extra,
        _record(page=True),
        _record(page="1"),
        _record(location=123),
        "not-a-dict",
    ]
    kept, issues = scraper_mod.validate_records(records)
    assert kept == [extra]
    assert [i["index"] for i in issues] == [1, 2, 3, 4]
    assert all(i["severity"] == "error" for i in issues)


def test_validate_records_jobstreet_url_validation():
    records = [
        _record(job_url="https://my.jobstreet.com/job/111"),
        _record(job_url="https://www.jobstreet.com.sg/job/222"),
        _record(job_url="http://sg.jobstreet.com/job/333"),
        _record(job_url="https://sg.jobstreet.com.evil.com/job/444"),
        _record(job_url="https://user@sg.jobstreet.com/job/555"),
        _record(job_url="https://sg.jobstreet.com/job/abc/job/666"),
    ]
    kept, issues = scraper_mod.validate_records(records)
    assert [r["job_url"] for r in kept] == [
        "https://my.jobstreet.com/job/111",
        "https://www.jobstreet.com.sg/job/222",
    ]
    assert [i["index"] for i in issues] == [2, 3, 4, 5]


def test_validate_records_maukerja_url_validation():
    valid_urls = [
        "https://www.maukerja.my/en/job/k5zZKZSsy4-ai-ml-engineer",
        "https://www.maukerja.my/ms/job/U7io8D4HNQ-jurutera-ai",
        "https://www.maukerja.my/zh/job/qEMo34a8Bn-%E5%B7%A5%E7%A8%8B%E5%B8%88",
        "https://maukerja.my/job/7JBTiF6Ne0-senior-ai-governance-manager",
        "https://www.maukerja.my/en/job/YXh6VMRKbu",
        "https://www.maukerja.my/en/job/XxqDJeG9p6/",
        "https://www.maukerja.my/en/job/46JHcSqQGl-packer?utm_source=test#top",
    ]
    invalid_urls = [
        "http://www.maukerja.my/en/job/k5zZKZSsy4-ai",
        "https://www.maukerja.my.evil.com/en/job/k5zZKZSsy4-ai",
        "https://evil.maukerja.my/en/job/k5zZKZSsy4-ai",
        "https://user@www.maukerja.my/en/job/k5zZKZSsy4-ai",
        "https://www.maukerja.my/en/jobsearch/ai-jobs-in-singapore?created=now-1d&curentJobId=k5zZKZSsy4",
        "https://www.maukerja.my/en/job/",
        "https://www.maukerja.my/en/job/-missing-id",
        "https://www.maukerja.my/en/job/k5zZKZSsy4-",
        "https://www.maukerja.my/en/job/abc/job/666",
        "https://www.maukerja.my/en/job/k5zZKZSsy4-ai/apply",
        "https://www.maukerja.my/english/job/k5zZKZSsy4-ai",
    ]
    records = [_maukerja_record(job_url=u) for u in valid_urls + invalid_urls]
    kept, issues = scraper_mod.validate_records(records)
    assert [r["job_url"] for r in kept] == valid_urls
    assert [i["index"] for i in issues] == list(range(len(valid_urls), len(records)))
    assert all(i["severity"] == "error" for i in issues)


def test_validate_records_indeed_url_validation():
    valid_urls = [
        "https://sg.indeed.com/viewjob?jk=bf150ad2a8e4a655",
        "https://sg.indeed.com/viewjob/?jk=022c5bfb80edb53b",
        "https://sg.indeed.com/viewjob?jk=0c7b07842a9d8d67&from=serp&vjs=3#top",
        "https://www.indeed.com/viewjob?jk=3e4fef1aa71c4b3d",
        "https://indeed.com/viewjob?jk=1ddd9f11801122ed",
        "https://malaysia.indeed.com/viewjob?jk=bf6246d6791d8df1",
        "https://www.indeed.com.sg/viewjob?jk=a1b2c3d4e5f60708",
    ]
    invalid_urls = [
        "http://sg.indeed.com/viewjob?jk=bf150ad2a8e4a655",
        "https://sg.indeed.com.evil.com/viewjob?jk=bf150ad2a8e4a655",
        "https://evil.indeed.com/viewjob?jk=bf150ad2a8e4a655",
        "https://secure.indeed.com/viewjob?jk=bf150ad2a8e4a655",
        "https://user@sg.indeed.com/viewjob?jk=bf150ad2a8e4a655",
        "https://sg.indeed.com/jobs?q=AI&l=Singapore&fromage=1&vjk=bf150ad2a8e4a655",
        "https://sg.indeed.com/rc/clk?jk=bf150ad2a8e4a655&vjs=3",
        "https://sg.indeed.com/viewjob",
        "https://sg.indeed.com/viewjob?jk=",
        "https://sg.indeed.com/viewjob?jk=aaa&jk=bbb",
        "https://sg.indeed.com/viewjob?jk=bad-id",
        "https://sg.indeed.com/viewjob?jk=bf150ad2a8e4a655%0A",
        "https://sg.indeed.com/viewjob/apply?jk=bf150ad2a8e4a655",
        "https://sg.indeed.com/viewjob;foo=1?jk=bf150ad2a8e4a655",
        "https://sg.indeed.com/job/12345",
    ]
    records = [_indeed_record(job_url=u) for u in valid_urls + invalid_urls]
    kept, issues = scraper_mod.validate_records(records)
    assert [r["job_url"] for r in kept] == valid_urls
    assert [i["index"] for i in issues] == list(range(len(valid_urls), len(records)))
    assert all(i["severity"] == "error" for i in issues)


def test_validate_records_mixed_sites_and_duplicate_scoping():
    records = [
        _record(job_url="https://sg.jobstreet.com/job/12345"),
        _maukerja_record(
            page_job_index=2,
            total_job_index=2,
            job_url="https://www.maukerja.my/en/job/12345-ai-engineer",
        ),
        _maukerja_record(
            page_job_index=3,
            total_job_index=3,
            job_url="https://www.maukerja.my/en/job/k5zZKZSsy4-ai-ml-engineer",
        ),
        _maukerja_record(
            page_job_index=4,
            total_job_index=4,
            job_url="https://www.maukerja.my/en/job/k5zZKZSsy4-ai?ref=share",
        ),
        _maukerja_record(
            page_job_index=5,
            total_job_index=5,
            job_url="https://www.maukerja.my/en/job/K5ZZKZSSY4-ai-ml-engineer",
        ),
        _indeed_record(
            page_job_index=6,
            total_job_index=6,
            job_url="https://sg.indeed.com/viewjob?jk=12345",
        ),
        _indeed_record(
            page_job_index=7,
            total_job_index=7,
            job_url="https://sg.indeed.com/viewjob?jk=bf150ad2a8e4a655",
        ),
        _indeed_record(
            page_job_index=8,
            total_job_index=8,
            job_url="https://sg.indeed.com/viewjob/?jk=bf150ad2a8e4a655&from=share",
        ),
    ]
    kept, issues = scraper_mod.validate_records(records)
    assert len(kept) == 8
    # Only record 3 duplicates 2 and record 7 duplicates 6; cross-site 12345 and different-case IDs do not collide.
    assert len(issues) == 2
    assert issues[0]["index"] == 3
    assert issues[0]["severity"] == "warning"
    assert "k5zZKZSsy4" in issues[0]["message"]
    assert issues[1]["index"] == 7
    assert issues[1]["severity"] == "warning"
    assert "bf150ad2a8e4a655" in issues[1]["message"]


# --- import_browser_records -----------------------------------------------

def test_import_browser_records_writes_jsonl_and_json(tmp_path):
    src = tmp_path / "browser.json"
    src.write_text(json.dumps([
        _record(),
        _record(page_job_index=2, total_job_index=2,
                job_url="https://sg.jobstreet.com/job/95952410"),
        _record(page_job_index=3, total_job_index=3, title=""),
    ]), encoding="utf-8")
    out = tmp_path / "jobs.jsonl"
    summary = scraper_mod.import_browser_records(str(src), str(out))
    assert summary["total"] == 3
    assert summary["kept"] == 2
    assert summary["dropped"] == 1
    assert json.loads(Path(summary["json"]).read_text(encoding="utf-8")) == [
        _record(),
        _record(page_job_index=2, total_job_index=2,
                job_url="https://sg.jobstreet.com/job/95952410"),
    ]
    assert Path(summary["jsonl"]).read_text(encoding="utf-8").count("\n") == 2


def test_import_browser_records_rejects_bad_json(tmp_path):
    src = tmp_path / "browser.json"
    src.write_text("{nope", encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid JSON"):
        scraper_mod.import_browser_records(str(src), str(tmp_path / "jobs.jsonl"))


def test_import_browser_records_rejects_non_array(tmp_path):
    src = tmp_path / "browser.json"
    src.write_text(json.dumps({"page": 1}), encoding="utf-8")
    with pytest.raises(ValueError, match="JSON array"):
        scraper_mod.import_browser_records(str(src), str(tmp_path / "jobs.jsonl"))


def test_write_records_writes_without_rereading_jsonl(tmp_path, monkeypatch):
    def _boom(*args, **kwargs):
        raise AssertionError("convert_jsonl_to_json should not be called")

    monkeypatch.setattr(scraper_mod, "convert_jsonl_to_json", _boom)
    jsonl_path, json_path = scraper_mod.write_records([_record()], str(tmp_path / "jobs.jsonl"))
    assert json.loads(Path(json_path).read_text(encoding="utf-8")) == [_record()]
    assert json.loads(Path(jsonl_path).read_text(encoding="utf-8").strip()) == _record()


def test_write_records_rejects_json_suffix_collision(tmp_path):
    with pytest.raises(ValueError, match="output_file must not end with '.json'"):
        scraper_mod.write_records([_record()], str(tmp_path / "jobs.json"))
    with pytest.raises(ValueError, match="output_file must not end with '.json'"):
        scraper_mod.write_records([_record()], str(tmp_path / "jobs.JSON"))


# --- CLI wiring -----------------------------------------------------------

def test_scrape_jobs_command_prints_brief(tmp_path):
    from typer.testing import CliRunner
    from jobmatcher.cli import app

    brief_file = tmp_path / "brief.txt"
    r = CliRunner().invoke(app, ["scrape-jobs", "--max-pages", "2",
                                 "--brief-file", str(brief_file)])
    assert r.exit_code == 0, r.output
    assert "Scrape JobStreet" in r.output
    assert "2 page(s)" in r.output
    assert brief_file.read_text(encoding="utf-8").strip() in r.output


def test_scrape_jobs_import_ingests_and_dedups(tmp_path):
    from typer.testing import CliRunner
    from jobmatcher.cli import app

    src = tmp_path / "browser.json"
    src.write_text(json.dumps([
        _record(),
        _record(page_job_index=2, total_job_index=2),  # same job id
        _record(page_job_index=3, total_job_index=3,
                job_url="https://sg.jobstreet.com/job/95952410"),
    ]), encoding="utf-8")
    out = tmp_path / "jobs.jsonl"
    db = tmp_path / "x.db"
    r = CliRunner().invoke(app, ["scrape-jobs", "--import", str(src),
                                 "--output", str(out),
                                 "--ingest", "--db", str(db)])
    assert r.exit_code == 0, r.output
    assert '"kept": 3' in r.output
    assert "Ingested 3 jobs into" in r.output
    stored = get_jobs(str(db))
    assert {j.job_id for j in stored} == {"jobstreet_sg-95952409",
                                          "jobstreet_sg-95952410"}


def test_scrape_jobs_import_missing_file_exits_1(tmp_path):
    from typer.testing import CliRunner
    from jobmatcher.cli import app

    r = CliRunner().invoke(app, ["scrape-jobs", "--import",
                                 str(tmp_path / "nope.json")])
    assert r.exit_code == 1
    assert "Import failed" in r.output


# --- scrape -> ingest contract --------------------------------------------

def test_scraper_record_ingests(tmp_path):
    record = _record(description=None)  # browser may return a null description
    job = normalize_job(record)
    assert job.job_id == "jobstreet_sg-95952409"
    assert job.source == "jobstreet_sg"
    assert job.description == ""
    assert job.salary.disclosed is False
    assert job.employment_type == "full_time"
    assert job.location_country_code == "SG"

    db = tmp_path / "x.db"
    init_db(db)
    upsert_job(db, job)
    assert len(get_jobs(str(db))) == 1


def test_scraper_record_with_salary_parses(tmp_path):
    record = _record(salary="$5,000 - $7,000 per month",
                     job_url="https://sg.jobstreet.com/job/95952410")
    job = normalize_job(record)
    assert job.salary.disclosed is True
    assert job.salary.minimum == 5000
    assert job.salary.maximum == 7000
    assert job.salary.period == "month"


def test_scrape_jobs_command_maukerja_brief_and_invalid_url(tmp_path):
    from typer.testing import CliRunner
    from jobmatcher.cli import app

    r = CliRunner().invoke(
        app,
        ["scrape-jobs", "--url", scraper_mod.MAUKERJA_DEFAULT_URL, "--max-pages", "3"],
    )
    assert r.exit_code == 0, r.output
    assert "Scrape Maukerja search results" in r.output
    assert "3 page(s)" in r.output

    bad = CliRunner().invoke(app, ["scrape-jobs", "--url", "https://example.com/jobs"])
    assert bad.exit_code == 1
    assert "Invalid scrape options" in bad.output


def test_scrape_jobs_import_ingests_mixed_jobstreet_and_maukerja(tmp_path):
    from typer.testing import CliRunner
    from jobmatcher.cli import app

    src = tmp_path / "mixed.json"
    src.write_text(
        json.dumps([
            _record(),
            _maukerja_record(page_job_index=2, total_job_index=2),
            _maukerja_record(
                page_job_index=3,
                total_job_index=3,
                job_url="https://www.maukerja.my/en/job/k5zZKZSsy4-short-slug?utm=1",
            ),
            _maukerja_record(
                page_job_index=4,
                total_job_index=4,
                title="AI Engineer",
                company="NEXadept",
                location="Singapore",
                salary="Undisclosed",
                job_url="https://www.maukerja.my/en/job/qEMo34a8Bn-ai-engineer",
            ),
        ]),
        encoding="utf-8",
    )
    out = tmp_path / "jobs.jsonl"
    db = tmp_path / "x.db"
    r = CliRunner().invoke(
        app,
        ["scrape-jobs", "--import", str(src), "--output", str(out), "--ingest", "--db", str(db)],
    )
    assert r.exit_code == 0, r.output
    assert '"kept": 4' in r.output
    stored = get_jobs(str(db))
    assert {j.job_id for j in stored} == {
        "jobstreet_sg-95952409",
        "maukerja-k5zZKZSsy4",
        "maukerja-qEMo34a8Bn",
    }


def test_maukerja_scraper_record_ingests(tmp_path):
    record = _maukerja_record()
    job = normalize_job(record)
    assert job.job_id == "maukerja-k5zZKZSsy4"
    assert job.source == "maukerja"
    assert job.source_job_id == "k5zZKZSsy4"
    assert job.source_url == "https://www.maukerja.my/en/job/k5zZKZSsy4-ai-ml-engineer"
    assert job.salary.disclosed is True
    assert job.salary.currency == "SGD"
    assert job.salary.minimum == 3300.0
    assert job.salary.maximum == 3300.0
    assert job.salary.period == "month"
    assert job.employment_type == "full_time"
    assert job.location_country_code == "SG"

    db = tmp_path / "x.db"
    init_db(db)
    upsert_job(db, job)
    assert len(get_jobs(str(db))) == 1


def test_scrape_jobs_command_indeed_brief():
    from typer.testing import CliRunner
    from jobmatcher.cli import app

    r = CliRunner().invoke(
        app,
        ["scrape-jobs", "--url", scraper_mod.INDEED_DEFAULT_URL, "--max-pages", "3"],
    )
    assert r.exit_code == 0, r.output
    assert "Scrape Indeed Singapore search results in a persistent browser profile." in r.output
    assert "3 page(s)" in r.output
    assert "page-two-signin" in r.output


def test_scrape_jobs_import_ingests_mixed_sites_including_indeed(tmp_path):
    from typer.testing import CliRunner
    from jobmatcher.cli import app

    src = tmp_path / "mixed_all.json"
    src.write_text(
        json.dumps([
            _record(),
            _maukerja_record(page_job_index=2, total_job_index=2),
            _indeed_record(page_job_index=3, total_job_index=3),
            _indeed_record(
                page=2,
                page_job_index=1,
                total_job_index=4,
                job_url="https://sg.indeed.com/viewjob?jk=bf150ad2a8e4a655&from=serp",
            ),
            _indeed_record(
                page=2,
                page_job_index=2,
                total_job_index=5,
                title="Senior AI Engineer",
                company="Zurich Insurance",
                location="Singapore",
                salary="Pay information not provided",
                work_type=None,
                job_url="https://sg.indeed.com/viewjob?jk=0c7b07842a9d8d67",
            ),
        ]),
        encoding="utf-8",
    )
    out = tmp_path / "jobs.jsonl"
    db = tmp_path / "x.db"
    r = CliRunner().invoke(
        app,
        ["scrape-jobs", "--import", str(src), "--output", str(out), "--ingest", "--db", str(db)],
    )
    assert r.exit_code == 0, r.output
    assert '"kept": 5' in r.output
    stored = get_jobs(str(db))
    assert {j.job_id for j in stored} == {
        "jobstreet_sg-95952409",
        "maukerja-k5zZKZSsy4",
        "indeed_sg-bf150ad2a8e4a655",
        "indeed_sg-0c7b07842a9d8d67",
    }


def test_indeed_scraper_record_ingests(tmp_path):
    record = _indeed_record(
        job_url="https://sg.indeed.com/viewjob?jk=bf150ad2a8e4a655&from=share"
    )
    job = normalize_job(record)
    assert job.job_id == "indeed_sg-bf150ad2a8e4a655"
    assert job.source == "indeed_sg"
    assert job.source_job_id == "bf150ad2a8e4a655"
    assert job.source_url == "https://sg.indeed.com/viewjob?jk=bf150ad2a8e4a655"
    assert job.salary.disclosed is True
    assert job.salary.currency == "SGD"
    assert job.salary.minimum == 3300.0
    assert job.salary.maximum == 3800.0
    assert job.salary.period == "month"
    assert job.employment_type == "full_time"
    assert job.location_country_code == "SG"

    db = tmp_path / "x.db"
    init_db(db)
    upsert_job(db, job)
    assert len(get_jobs(str(db))) == 1
