from __future__ import annotations

from pathlib import Path
from typing import Any

from .report import (
    CATEGORY_SUBSCORE_FIELDS,
    DEFAULT_SUMMARY_OUTPUT,
    ensure_csv_path,
    extract_category_subscores,
    write_csv_rows,
)

SUMMARY_FIELDNAMES: list[str] = [
    "rank",
    "job_id",
    "title",
    "company",
    "eligibility_status",
    "final_match_score",
    "assessment_confidence",
    *CATEGORY_SUBSCORE_FIELDS,
    "requirement_count",
    "thin_evidence",
    "requirements",
    "job_url",
]


def _requirement_label(requirement: Any) -> str:
    """Convert a structured requirement into one concise, readable string."""
    original_text = getattr(requirement, "original_text", None)
    canonical_value = getattr(requirement, "canonical_value", None)
    label = original_text or canonical_value or "Unspecified requirement"

    tags: list[str] = []
    necessity = getattr(requirement, "necessity", None)
    importance = getattr(requirement, "importance", None)
    critical = bool(getattr(requirement, "critical", False))

    if necessity is not None:
        tags.append(getattr(necessity, "value", str(necessity)))
    if importance is not None:
        tags.append(getattr(importance, "value", str(importance)))
    if critical:
        tags.append("critical")

    alternatives = list(getattr(requirement, "alternatives", []) or [])
    if alternatives:
        label = f"{label} (alternatives: {', '.join(alternatives)})"

    if tags:
        label = f"{label} [{', '.join(tags)}]"
    return label


def build_summary(results: list[Any], jobs: list[Any]) -> list[dict[str, Any]]:
    """Join ranked match results with canonical job records."""
    jobs_by_id = {job.job_id: job for job in jobs}
    rows: list[dict[str, Any]] = []

    for rank, result in enumerate(results, start=1):
        job = jobs_by_id.get(result.job_id)
        requirements: list[str] = []
        title = None
        company = None
        job_url = None

        if job is not None:
            requirements = [_requirement_label(req) for req in job.requirements]
            title = getattr(job, "title", None)
            company = getattr(job, "company", None)
            job_url = getattr(job, "source_url", None)

        scores = getattr(result, "scores", None)
        rows.append(
            {
                "rank": rank,
                "job_id": result.job_id,
                "title": title,
                "company": company,
                "eligibility_status": result.eligibility_status.value,
                "final_match_score": (
                    getattr(scores, "final_match_score", None) if scores is not None else None
                ),
                "assessment_confidence": (
                    getattr(scores, "assessment_confidence", None) if scores is not None else None
                ),
                **extract_category_subscores(scores),
                "requirement_count": getattr(result, "requirement_count", len(requirements)),
                "thin_evidence": getattr(result, "thin_evidence", len(requirements) < 5),
                "requirements": requirements,
                "job_url": job_url,
            }
        )

    return rows


def write_summary(
    rows: list[dict[str, Any]],
    output: str | Path = DEFAULT_SUMMARY_OUTPUT,
) -> Path:
    """Write summary rows to CSV (only .csv format is supported)."""
    ensure_csv_path(output)
    csv_rows: list[dict[str, Any]] = []
    for row in rows:
        csv_row = dict(row)
        reqs = row.get("requirements")
        if isinstance(reqs, list):
            csv_row["requirements"] = "; ".join(str(item) for item in reqs)
        elif reqs is None:
            csv_row["requirements"] = ""
        csv_rows.append(csv_row)
    return write_csv_rows(csv_rows, SUMMARY_FIELDNAMES, output)
