import csv
from enum import Enum
from types import SimpleNamespace

import pytest

from jobmatcher.report import (
    REPORT_FIELDNAMES,
    build_report,
    sanitize_csv_cell,
    write_report,
)
from jobmatcher.summary_report import (
    SUMMARY_FIELDNAMES,
    build_summary,
    write_summary,
)


class Value(str, Enum):
    REQUIRED = "required"
    CORE = "core"
    SUPPORTING = "supporting"
    ELIGIBLE = "ELIGIBLE"
    INELIGIBLE_CITIZENSHIP = "INELIGIBLE_CITIZENSHIP"


def _sample_scores():
    return SimpleNamespace(
        technical_skills=92.0,
        tools_deployment=80.0,
        responsibility_alignment=85.0,
        career_level=100.0,
        education=100.0,
        domain=75.0,
        soft_skills=90.0,
        pre_penalty_total=89.5,
        penalty=1.0,
        final_match_score=88.5,
        assessment_confidence=70.0,
    )


def test_build_summary_contains_expected_fields_and_subscores():
    requirement = SimpleNamespace(
        original_text="Python",
        canonical_value="python",
        necessity=Value.REQUIRED,
        importance=Value.CORE,
        critical=True,
        alternatives=[],
    )
    job = SimpleNamespace(
        job_id="indeed_sg-abc123",
        title="AI Engineer",
        company="Acme Pte Ltd",
        requirements=[requirement],
        source_url="https://sg.indeed.com/viewjob?jk=abc123",
    )
    result = SimpleNamespace(
        job_id="indeed_sg-abc123",
        eligibility_status=Value.ELIGIBLE,
        scores=_sample_scores(),
    )

    rows = build_summary([result], [job])

    assert list(rows[0]) == SUMMARY_FIELDNAMES
    assert rows[0]["rank"] == 1
    assert rows[0]["title"] == "AI Engineer"
    assert rows[0]["company"] == "Acme Pte Ltd"
    assert rows[0]["eligibility_status"] == "ELIGIBLE"
    assert rows[0]["final_match_score"] == 88.5
    assert rows[0]["technical_skills"] == 92.0
    assert rows[0]["tools_deployment"] == 80.0
    assert rows[0]["responsibility_alignment"] == 85.0
    assert rows[0]["career_level"] == 100.0
    assert rows[0]["education"] == 100.0
    assert rows[0]["domain"] == 75.0
    assert rows[0]["soft_skills"] == 90.0
    assert rows[0]["requirements"] == ["Python [required, core, critical]"]
    assert rows[0]["job_url"] == "https://sg.indeed.com/viewjob?jk=abc123"


def test_write_summary_csv_uses_utf8_sig_semicolon_join_and_formula_guard(tmp_path):
    reqs = [
        SimpleNamespace(
            original_text="- 3+ years Python",
            canonical_value="python",
            necessity=Value.REQUIRED,
            importance=Value.CORE,
            critical=True,
            alternatives=[],
        ),
        SimpleNamespace(
            original_text="Docker",
            canonical_value="docker",
            necessity=Value.REQUIRED,
            importance=Value.SUPPORTING,
            critical=False,
            alternatives=["kubernetes"],
        ),
    ]
    job = SimpleNamespace(
        job_id="maukerja_my-42",
        title="=AI Lead – Core",
        company="+Plus Labs",
        requirements=reqs,
        source_url="https://www.maukerja.my/en/job/42-ai-lead",
    )
    unscored_job = SimpleNamespace(
        job_id="jobstreet_sg-99",
        title="Defence Engineer",
        company="Shield Corp",
        requirements=[],
        source_url="https://sg.jobstreet.com/job/99",
    )
    results = [
        SimpleNamespace(
            job_id="maukerja_my-42",
            eligibility_status=Value.ELIGIBLE,
            scores=_sample_scores(),
        ),
        SimpleNamespace(
            job_id="jobstreet_sg-99",
            eligibility_status=Value.INELIGIBLE_CITIZENSHIP,
            scores=None,
            requirement_count=0,
            thin_evidence=True,
        ),
    ]

    out = tmp_path / "match-summary.csv"
    write_summary(build_summary(results, [job, unscored_job]), out)

    raw_bytes = out.read_bytes()
    assert raw_bytes.startswith(b"\xef\xbb\xbf")

    with out.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        assert reader.fieldnames == SUMMARY_FIELDNAMES
        csv_rows = list(reader)

    assert len(csv_rows) == 2
    first = csv_rows[0]
    assert first["title"] == "'=AI Lead – Core"
    assert first["company"] == "'+Plus Labs"
    assert first["requirements"] == (
        "'- 3+ years Python [required, core, critical]; "
        "Docker (alternatives: kubernetes) [required, supporting]"
    )
    assert first["final_match_score"] == "88.5"
    assert first["technical_skills"] == "92.0"
    assert first["job_url"] == "https://www.maukerja.my/en/job/42-ai-lead"

    second = csv_rows[1]
    assert second["eligibility_status"] == "INELIGIBLE_CITIZENSHIP"
    assert second["final_match_score"] == ""
    assert second["technical_skills"] == ""
    assert second["requirements"] == ""


def test_build_and_write_report_includes_job_context_and_subscores(tmp_path):
    job = SimpleNamespace(
        job_id="jobstreet_sg-1",
        title="AI Developer",
        company="Ensign",
        source_url="https://sg.jobstreet.com/job/1",
    )
    result = SimpleNamespace(
        job_id="jobstreet_sg-1",
        eligibility_status=Value.ELIGIBLE,
        work_authorization_risk="low",
        scores=_sample_scores(),
        requirement_count=2,
        thin_evidence=True,
        evidence_matches=[
            SimpleNamespace(requirement="python", evidence_score=0.9),
            SimpleNamespace(requirement="kubernetes", evidence_score=0.2),
        ],
        critical_gaps=["kubernetes"],
        eligibility_reasons=["@check sponsorship"],
    )

    rows_without_jobs = build_report([result])
    assert list(rows_without_jobs[0]) == REPORT_FIELDNAMES
    assert rows_without_jobs[0]["title"] is None
    assert rows_without_jobs[0]["company"] is None
    assert rows_without_jobs[0]["job_url"] is None

    out = tmp_path / "results.csv"
    write_report([result], out, jobs=[job])
    assert out.read_bytes().startswith(b"\xef\xbb\xbf")

    with out.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        assert reader.fieldnames == REPORT_FIELDNAMES
        csv_rows = list(reader)

    row = csv_rows[0]
    assert row["title"] == "AI Developer"
    assert row["company"] == "Ensign"
    assert row["job_url"] == "https://sg.jobstreet.com/job/1"
    assert row["work_authorization_risk"] == "low"
    assert row["pre_penalty_total"] == "89.5"
    assert row["penalty"] == "1.0"
    assert row["technical_skills"] == "92.0"
    assert row["soft_skills"] == "90.0"
    assert row["matched_requirements"] == "python"
    assert row["missing_requirements"] == "kubernetes"
    assert row["critical_gaps"] == "kubernetes"
    assert row["eligibility_reasons"] == "'@check sponsorship"


@pytest.mark.parametrize(
    "bad_name",
    ["out.json", "out.txt", "out.md", "out.xlsx", "out", ".csv", "out.csv.json"],
)
def test_writers_reject_non_csv_paths_without_creating_files(tmp_path, bad_name):
    bad_dir = tmp_path / "nested"
    bad_path = bad_dir / bad_name

    with pytest.raises(ValueError, match=r"\.csv"):
        write_report([], bad_path)
    assert not bad_path.exists()
    assert not bad_dir.exists()

    with pytest.raises(ValueError, match=r"\.csv"):
        write_summary([], bad_path)
    assert not bad_path.exists()
    assert not bad_dir.exists()


def test_sanitize_csv_cell_preserves_numbers_and_guards_formulas():
    assert sanitize_csv_cell(None) == ""
    assert sanitize_csv_cell(True) is True
    assert sanitize_csv_cell(42) == 42
    assert sanitize_csv_cell(-3.5) == -3.5
    assert sanitize_csv_cell("normal text") == "normal text"
    assert sanitize_csv_cell("=SUM(A1:A2)") == "'=SUM(A1:A2)"
    assert sanitize_csv_cell("  =1+1") == "'  =1+1"
    assert sanitize_csv_cell("\tcmd") == "'\tcmd"
    assert sanitize_csv_cell("- bullet") == "'- bullet"
