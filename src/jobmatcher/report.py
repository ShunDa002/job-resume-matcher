from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

DEFAULT_REPORT_OUTPUT = "data/output/results.csv"
DEFAULT_SUMMARY_OUTPUT = "data/output/match-summary.csv"

CATEGORY_SUBSCORE_FIELDS: tuple[str, ...] = (
    "technical_skills",
    "tools_deployment",
    "responsibility_alignment",
    "career_level",
    "education",
    "domain",
    "soft_skills",
)

REPORT_FIELDNAMES: list[str] = [
    "rank",
    "job_id",
    "title",
    "company",
    "eligibility_status",
    "work_authorization_risk",
    "final_match_score",
    "pre_penalty_total",
    "penalty",
    "assessment_confidence",
    *CATEGORY_SUBSCORE_FIELDS,
    "requirement_count",
    "thin_evidence",
    "matched_requirements",
    "missing_requirements",
    "critical_gaps",
    "eligibility_reasons",
    "job_url",
]

_FORMULA_CHARS = ("=", "+", "-", "@")
_FORMULA_CONTROL_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def ensure_csv_path(output: str | Path) -> Path:
    """Validate that an output path explicitly uses the .csv extension."""
    path = Path(output)
    if path.suffix.lower() != ".csv":
        raise ValueError(
            f"Output path must end with '.csv' (got '{output}'). "
            "Only CSV format is supported."
        )
    return path


def sanitize_csv_cell(value: Any) -> Any:
    """Format a CSV cell value safely for Excel/Sheets (prevents formula errors)."""
    if value is None:
        return ""
    if isinstance(value, (bool, int, float)):
        return value
    text = str(value)
    if text.startswith(_FORMULA_CONTROL_PREFIXES) or text.lstrip(" \t\r\n").startswith(_FORMULA_CHARS):
        return f"'{text}"
    return text


def extract_category_subscores(scores: Any) -> dict[str, Any]:
    """Extract deterministic category sub-scores, leaving missing values as None."""
    return {
        field: getattr(scores, field, None) if scores is not None else None
        for field in CATEGORY_SUBSCORE_FIELDS
    }


def _matched(result: Any, matched: bool) -> list[str]:
    # A requirement counts as matched when its best evidence score
    # reaches 0.4, the same cut the scorer uses for critical gaps.
    return [
        m.requirement
        for m in getattr(result, "evidence_matches", [])
        if (m.evidence_score >= 0.4) == matched
    ]


def build_report(
    results: list[Any],
    jobs: list[Any] | None = None,
) -> list[dict[str, Any]]:
    """Build flat row dicts for the detailed CSV report."""
    jobs_by_id = {job.job_id: job for job in (jobs or [])}
    rows: list[dict[str, Any]] = []

    for rank, result in enumerate(results, start=1):
        job = jobs_by_id.get(result.job_id)
        scores = getattr(result, "scores", None)
        rows.append(
            {
                "rank": rank,
                "job_id": result.job_id,
                "title": getattr(job, "title", None) if job is not None else None,
                "company": getattr(job, "company", None) if job is not None else None,
                "eligibility_status": result.eligibility_status.value,
                "work_authorization_risk": getattr(result, "work_authorization_risk", None),
                "final_match_score": (
                    getattr(scores, "final_match_score", None) if scores is not None else None
                ),
                "pre_penalty_total": (
                    getattr(scores, "pre_penalty_total", None) if scores is not None else None
                ),
                "penalty": (
                    getattr(scores, "penalty", None) if scores is not None else None
                ),
                "assessment_confidence": (
                    getattr(scores, "assessment_confidence", None) if scores is not None else None
                ),
                **extract_category_subscores(scores),
                "requirement_count": getattr(result, "requirement_count", 0),
                "thin_evidence": getattr(result, "thin_evidence", False),
                "matched_requirements": "; ".join(_matched(result, True)),
                "missing_requirements": "; ".join(_matched(result, False)),
                "critical_gaps": "; ".join(getattr(result, "critical_gaps", []) or []),
                "eligibility_reasons": "; ".join(getattr(result, "eligibility_reasons", []) or []),
                "job_url": getattr(job, "source_url", None) if job is not None else None,
            }
        )

    return rows


def write_csv_rows(
    rows: list[dict[str, Any]],
    fieldnames: list[str],
    output: str | Path,
) -> Path:
    """Write rows to a UTF-8-SIG (.csv only) file with Excel formula sanitization."""
    output_path = ensure_csv_path(output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: sanitize_csv_cell(row.get(key)) for key in fieldnames})
    return output_path


def write_report(
    results: list[Any],
    output: str | Path = DEFAULT_REPORT_OUTPUT,
    jobs: list[Any] | None = None,
) -> Path:
    """Write detailed match results to CSV (only .csv format is supported)."""
    ensure_csv_path(output)
    rows = build_report(results, jobs=jobs)
    return write_csv_rows(rows, REPORT_FIELDNAMES, output)
