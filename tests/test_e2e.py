import csv
import json
from pathlib import Path

from typer.testing import CliRunner

from jobmatcher.cli import app
from jobmatcher.report import REPORT_FIELDNAMES
from jobmatcher.summary_report import SUMMARY_FIELDNAMES

ROOT = Path(__file__).resolve().parents[1]
JOBS_EXAMPLE = str(ROOT / "examples" / "jobs.json")
CANDIDATE_EXAMPLE = str(ROOT / "examples" / "candidate.json")

runner = CliRunner()


def _seed_db(db: Path) -> None:
    assert runner.invoke(app, ["init-db", "--db", str(db)]).exit_code == 0
    assert runner.invoke(app, ["ingest-jobs", "--input", JOBS_EXAMPLE, "--db", str(db)]).exit_code == 0
    assert runner.invoke(app, ["ingest-candidate", "--input", CANDIDATE_EXAMPLE, "--db", str(db)]).exit_code == 0


def test_end_to_end_csv_report_and_summary(tmp_path):
    db = tmp_path / "x.db"
    report_csv = tmp_path / "results.csv"
    summary_csv = tmp_path / "match-summary.csv"
    _seed_db(db)

    r_rep = runner.invoke(
        app,
        ["report", "--candidate-id", "candidate-001", "--db", str(db), "--output", str(report_csv)],
    )
    assert r_rep.exit_code == 0, r_rep.output
    assert report_csv.exists()
    with report_csv.open("r", encoding="utf-8-sig", newline="") as handle:
        rep_reader = csv.DictReader(handle)
        assert rep_reader.fieldnames == REPORT_FIELDNAMES
        rep_rows = list(rep_reader)
    assert len(rep_rows) == 3
    assert any(row["eligibility_status"] == "INELIGIBLE_CITIZENSHIP" for row in rep_rows)
    top_rep = rep_rows[0]
    assert top_rep["title"] == "AI LLM Developer"
    assert top_rep["company"] == "Ensign"
    assert top_rep["job_url"] == "https://sg.jobstreet.com/job/95408528"
    assert top_rep["technical_skills"] != ""

    r_sum = runner.invoke(
        app,
        ["summarize", "--candidate-id", "candidate-001", "--db", str(db), "--output", str(summary_csv)],
    )
    assert r_sum.exit_code == 0, r_sum.output
    assert summary_csv.exists()
    with summary_csv.open("r", encoding="utf-8-sig", newline="") as handle:
        sum_reader = csv.DictReader(handle)
        assert sum_reader.fieldnames == SUMMARY_FIELDNAMES
        sum_rows = list(sum_reader)
    assert len(sum_rows) == 3
    top_sum = sum_rows[0]
    assert top_sum["title"] == "AI LLM Developer"
    assert top_sum["company"] == "Ensign"
    assert top_sum["job_url"] == "https://sg.jobstreet.com/job/95408528"
    assert top_sum["technical_skills"] == top_rep["technical_skills"]
    assert not top_sum["requirements"].startswith("[")
    assert "; " in top_sum["requirements"]


def test_match_exports_both_csvs_by_default_and_honors_no_export(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    db = tmp_path / "x.db"
    _seed_db(db)

    r_skip = runner.invoke(
        app,
        ["match", "--candidate-id", "candidate-001", "--db", str(db), "--no-export"],
    )
    assert r_skip.exit_code == 0, r_skip.output
    skip_payload = json.loads(r_skip.stdout)
    assert skip_payload["report_csv"] is None
    assert skip_payload["summary_csv"] is None
    assert not (tmp_path / "data" / "output" / "results.csv").exists()
    assert not (tmp_path / "data" / "output" / "match-summary.csv").exists()

    r_match = runner.invoke(app, ["match", "--candidate-id", "candidate-001", "--db", str(db)])
    assert r_match.exit_code == 0, r_match.output
    payload = json.loads(r_match.stdout)
    assert payload["report_csv"] == "data/output/results.csv"
    assert payload["summary_csv"] == "data/output/match-summary.csv"
    assert (tmp_path / "data" / "output" / "results.csv").exists()
    assert (tmp_path / "data" / "output" / "match-summary.csv").exists()


def test_report_and_summarize_use_default_csv_paths(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    db = tmp_path / "x.db"
    _seed_db(db)

    assert runner.invoke(app, ["report", "--candidate-id", "candidate-001", "--db", str(db)]).exit_code == 0
    assert runner.invoke(app, ["summarize", "--candidate-id", "candidate-001", "--db", str(db)]).exit_code == 0
    assert (tmp_path / "data" / "output" / "results.csv").exists()
    assert (tmp_path / "data" / "output" / "match-summary.csv").exists()


def test_cli_rejects_non_csv_outputs(tmp_path):
    db = tmp_path / "x.db"
    _seed_db(db)

    bad_report = tmp_path / "r.json"
    r1 = runner.invoke(
        app,
        ["report", "--candidate-id", "candidate-001", "--db", str(db), "--output", str(bad_report)],
    )
    assert r1.exit_code != 0
    assert ".csv" in r1.output
    assert not bad_report.exists()

    bad_summary = tmp_path / "s.json"
    r2 = runner.invoke(
        app,
        ["summarize", "--candidate-id", "candidate-001", "--db", str(db), "--output", str(bad_summary)],
    )
    assert r2.exit_code != 0
    assert ".csv" in r2.output
    assert not bad_summary.exists()

    r3 = runner.invoke(
        app,
        [
            "match",
            "--candidate-id",
            "candidate-001",
            "--db",
            str(db),
            "--report-output",
            str(bad_report),
        ],
    )
    assert r3.exit_code != 0
    assert ".csv" in r3.output
    assert not bad_report.exists()

    r4 = runner.invoke(
        app,
        [
            "match",
            "--candidate-id",
            "candidate-001",
            "--db",
            str(db),
            "--summary-output",
            str(tmp_path / "summary"),
        ],
    )
    assert r4.exit_code != 0
    assert ".csv" in r4.output
