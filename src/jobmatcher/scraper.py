"""Scrape job listings from JobStreet, Maukerja, and Indeed via an agent-driven browser.

Architecture
-----------
The scraper used to drive a local Chromium with Playwright. That path is
gone: this machine's egress proxy denies sg.jobstreet.com (HTTP 403), so a
local browser can never load JobStreet here, while an agent-driven browser
(e.g. Muse's cloud browser for JobStreet, or Playwright MCP / cloud browser
for Maukerja and Indeed) reaches it fine. Multi-page Indeed scrapes run in
a persistent browser profile where the user signs into their own Indeed
account directly in the visible browser window when Indeed shows its
page-2 sign-in wall. There is no library or CLI the tool uses to drive the
browser — it is driven by the agent through the browser task — so this
module is the *contract* between the tool and that browser task:

1. :func:`build_scrape_brief` produces the exact task text the browser runs:
   search URL, page count, site-specific per-listing instructions (JobStreet,
   Maukerja, or Indeed), and the record schema. The brief is the reproducible
   scrape definition.
2. The browser returns the records as a JSON array.
3. :func:`import_browser_records` validates those records
   (:func:`validate_records`), writes them as JSONL + JSON in the format
   ``jobmatch ingest-jobs`` accepts, and the CLI can ingest them with
   ``--ingest``.

Nothing in this module touches matching, scoring, eligibility, or
extraction, and it imports no browser automation library at all — the
tool's core works on a plain install with no optional dependencies.

The record shape is the one ``normalize_job`` already ingests: ``page``,
``page_job_index``, ``total_job_index``, ``title``, ``company``,
``location``, ``salary``, ``work_type``, ``role_classification``,
``job_url``, ``description``. ``normalize_job`` derives the source and
job id from ``job_url`` and ignores the page/index bookkeeping fields,
so imported files feed ``ingest-jobs`` directly.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Literal, TypedDict
from urllib.parse import parse_qs, urlparse

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .util import SG_INDEED_HOSTS, SupportedJobSite, detect_job_site, extract_job_id

logger = logging.getLogger(__name__)

DEFAULT_URL = "https://sg.jobstreet.com/AI-jobs/full-time?pos=1&source=RECENT"
MAUKERJA_DEFAULT_URL = (
    "https://www.maukerja.my/en/jobsearch/ai-jobs-in-singapore?created=now-1d"
)
INDEED_DEFAULT_URL = "https://sg.indeed.com/jobs?q=AI&l=Singapore&fromage=1"
SITE_DEFAULT_URLS: dict[SupportedJobSite, str] = {
    "jobstreet": DEFAULT_URL,
    "maukerja": MAUKERJA_DEFAULT_URL,
    "indeed": INDEED_DEFAULT_URL,
}

_MAUKERJA_BRIEF_NOTES = (
    "Maukerja-specific instructions:\n"
    '- Each listing card is <mkrb-job-card id="website_search-<id>"> with an '
    'open Shadow DOM (a[slot="title"], [slot="company"], [slot="job-types"], '
    '[slot="locations"]).\n'
    '- Record job_url from the card\'s a[slot="title"] href '
    "(https://www.maukerja.my/en/job/<id>-<slug>), NOT the search-page "
    "address bar URL containing ?curentJobId=...\n"
    "- Clicking a card updates ?curentJobId=<id> immediately while the "
    "right-hand detail pane reloads asynchronously "
    "(GET .../v3/jobs/job/read/...). Wait until the detail pane's title and "
    "company update to match the clicked card (or the read request finishes) "
    "before reading it.\n"
    '- Do NOT click "Read More", "View Salary", or "Show Salary" — they open '
    "a sign-in modal. The full job description is already in the detail pane "
    'DOM above "Read More". Read salary from the card\'s Shadow DOM '
    '[aria-hidden="true"] text (e.g. "SGD3,300 - SGD3,800 Per Month" or '
    '"Undisclosed").\n'
    "- Extract the description container's full innerText (excluding the "
    '"Job Description" heading and "Read More" button) rather than only '
    "<p>/<li> elements, because some postings render inside plain <div> "
    "blocks.\n"
    '- Prefer the detail pane\'s "Working Location" entry for location (it '
    'includes the country), falling back to the card\'s [slot="locations"].\n'
    "- If a card shows multiple work-type links (e.g. "
    '"Full Time, Work from Home"), record them comma-separated or record the '
    "primary employment type.\n"
    "- Set role_classification to null when the detail pane does not display "
    "a category/classification (do not omit the field).\n"
    '- Paginate with the "Go to next page" button and stop when it becomes '
    "disabled (it remains in the DOM on the final page). If a new page "
    "auto-opens its first listing in the detail pane, still record every "
    "card in order.\n"
)

_INDEED_MULTIPAGE_AUTH_NOTE = (
    "- Authentication (persistent browser profile): Page 1 (~15-16 listings) "
    "is accessible without signing in, but clicking Next page redirects "
    "unauthenticated sessions to secure.indeed.com/auth "
    '(branding=page-two-signin: "To see more than one page of jobs, create an '
    'account or sign in"). Run in a persistent browser profile so sign-in '
    "persists across runs. If the profile is not signed in yet and you hit "
    "the sign-in wall, pause and ask the user to sign in to their own Indeed "
    "account directly in the visible browser window, then resume once the "
    "search results page loads. Never enter credentials autonomously, never "
    "attempt to bypass the sign-in wall, and never attempt to solve or bypass "
    "any CAPTCHA or anti-bot challenge.\n"
)

_INDEED_SINGLE_PAGE_AUTH_NOTE = (
    "- Authentication: Page 1 (~15-16 listings) loads without signing in "
    "(an already signed-in persistent browser profile also works). If an "
    "unexpected sign-in wall or CAPTCHA/anti-bot challenge appears, pause and "
    "report it to the user rather than attempting to bypass or solve it.\n"
)

_INDEED_COMMON_BRIEF_NOTES = (
    '- The OneTrust cookie dialog (dialog "Privacy") does not block card '
    "clicks; leave it as-is or reject optional cookies.\n"
    "- Each listing card exposes its title link as a.jcs-JobTitle[data-jk] "
    '(in accessibility snapshots, button "full details of <Title>").\n'
    "- Build job_url from the card's data-jk attribute on the same host: "
    "https://<host>/viewjob?jk=<jk> (e.g. "
    "https://sg.indeed.com/viewjob?jk=bf150ad2a8e4a655). Do NOT record the "
    "/rc/clk?... or /pagead/clk?... tracking redirect href, and do NOT "
    "record the search-page address bar URL containing ?vjk=...\n"
    "- Clicking a card updates ?vjk=<jk> and reloads the right-hand detail "
    "pane (#jobsearch-ViewjobPaneWrapper) asynchronously using Indeed's React "
    'Native Web layout ([data-testid="rnvj-content-layer"], not legacy '
    '#jobDescriptionText). Wait until [data-testid="vj-job-title"] updates to '
    "match the clicked card before reading it.\n"
    '- Read title from [data-testid="vj-job-title"]. Read company from the '
    'employer name inside [data-testid="company-info-metadata"] (excluding '
    'any appended star rating such as "· 3.5"), falling back to the card\'s '
    '[data-testid="company-name"].\n'
    '- Read location from [data-testid="company-info-metadata"] or '
    '[data-testid="structured-job-summary"], falling back to the card\'s '
    '[data-testid="text-location"].\n'
    '- Read salary from [data-testid="structured-job-summary"] (e.g. '
    '"$3,300 - $3,800 a month", excluding trailing tags like "Performance '
    'evaluation"), or record "Pay information not provided" / "Not Disclosed" '
    "when none is shown.\n"
    "- Read work_type from the employment type chip inside "
    '[data-testid="structured-job-summary"] (e.g. "Full-time", "Contract"), '
    "comma-separated if multiple, or null when omitted.\n"
    "- Set role_classification to null (Indeed does not display a "
    "classification field; do not omit the field).\n"
    "- Extract description as the full innerText of the description section "
    'container holding [data-testid="vj-job-description-heading"] (excluding '
    'the "Full job description" heading itself); there is no "Read More" '
    "gate.\n"
    '- Do NOT click "Apply on company site" or "Save job" — they trigger '
    "sign-in or external application redirects.\n"
    "- Each page auto-opens its first listing in the detail pane; still "
    "record every card in order.\n"
    '- Paginate with the "Next page" link '
    '([data-testid="pagination-page-next"]) and stop when it disappears (or '
    "when the requested page count is reached). Indeed may advance with "
    "start=10 while displaying ~15-16 cards per page, so adjacent pages can "
    "overlap; record every card in order and let import/ingest deduplicate "
    "by jk.\n"
)


def _build_indeed_brief_notes(needs_auth_for_pagination: bool) -> str:
    auth_note = (
        _INDEED_MULTIPAGE_AUTH_NOTE
        if needs_auth_for_pagination
        else _INDEED_SINGLE_PAGE_AUTH_NOTE
    )
    return f"Indeed-specific instructions:\n{auth_note}{_INDEED_COMMON_BRIEF_NOTES}"


class ValidationIssue(TypedDict):
    index: int
    severity: Literal["error", "warning"]
    message: str


def detect_site(url: Any) -> SupportedJobSite | None:
    """Return the supported job site for an https URL, or ``None``."""
    if not isinstance(url, str):
        return None
    return detect_job_site(url)


def _parse_job_url(job_url: Any) -> tuple[SupportedJobSite, str] | None:
    if not isinstance(job_url, str):
        return None
    raw = job_url.strip()
    site = detect_job_site(raw)
    if site is None:
        return None
    job_id = extract_job_id(raw, anchored=True)
    if job_id is None:
        return None
    return site, job_id


def _job_id(job_url: Any) -> str | None:
    parsed = _parse_job_url(job_url)
    return parsed[1] if parsed is not None else None


class ScrapedJobRecord(BaseModel):
    """Single job record returned by the browser scrape task."""

    model_config = ConfigDict(strict=True, extra="ignore")

    page: int = Field(ge=1, description="the search page number (1-based)")
    page_job_index: int = Field(
        ge=1, description="the listing's position on its page (1-based)"
    )
    total_job_index: int = Field(
        ge=1, description="running count across all pages (1-based)"
    )
    title: str = Field(description="the job title from the detail pane")
    company: str = Field(description="the employer name from the detail pane")
    location: str | None = Field(description="the location from the detail pane")
    salary: str | None = Field(
        description=(
            'the salary shown for the listing, or "Not Disclosed" / '
            '"Undisclosed" / "Pay information not provided" if none is shown'
        )
    )
    work_type: str | None = Field(description='e.g. "Full time"')
    role_classification: str | None = Field(
        description="the classification from the detail pane, or null if not shown"
    )
    job_url: str = Field(
        description=(
            "the listing's full canonical link "
            "(e.g. https://sg.jobstreet.com/job/<id>..., "
            "https://www.maukerja.my/en/job/<id>-<slug>, or "
            "https://sg.indeed.com/viewjob?jk=<jk>)"
        )
    )
    description: str | None = Field(
        description=(
            "the full job description text from the detail pane. "
            "If the detail pane shows a security check or an external "
            "application page instead of a description, record exactly what the "
            "pane shows."
        )
    )

    @field_validator("title", "company", "job_url")
    @classmethod
    def _non_empty_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must be a non-empty string")
        return value

    @field_validator("job_url")
    @classmethod
    def _valid_job_url(cls, value: str) -> str:
        if _parse_job_url(value) is None:
            raise ValueError(
                "is not a supported JobStreet, Maukerja, or Indeed job link: "
                f"{value!r}"
            )
        return value


RECORD_FIELDS: tuple[str, ...] = tuple(ScrapedJobRecord.model_fields)


def build_scrape_brief(
    target_url: str = DEFAULT_URL,
    max_pages: int | None = 1,
) -> str:
    """Build the exact task text the browser runs for a scrape.

    Supports JobStreet, Maukerja, and Indeed search URLs (auto-detected from
    ``target_url``). ``max_pages`` of 0 or None means "all pages, until
    pagination ends". For multi-page Indeed scrapes, the brief instructs the
    browser task to run in a persistent browser profile so the user can sign
    in directly when Indeed presents its page-2 authentication wall. The brief
    is deterministic for a given URL and page count, so a scrape is
    reproducible from the brief alone.
    """
    if max_pages is not None and max_pages < 0:
        raise ValueError(f"max_pages must be >= 0 or None, got {max_pages}")
    site = detect_site(target_url)
    if site is None:
        raise ValueError(
            "Unsupported search URL (expected an https JobStreet, Maukerja, "
            f"or Indeed URL): {target_url!r}"
        )

    clean_url = target_url.strip()
    auth_rule = (
        "Do not sign in, do not apply to anything, do not go beyond the "
        "requested pages."
    )
    if site == "maukerja":
        header = "Scrape Maukerja search results in the browser."
        unlimited_pages = (
            'all pages, until the "Go to next page" button is disabled or disappears'
        )
        site_notes = f"\n{_MAUKERJA_BRIEF_NOTES}"
    elif site == "indeed":
        parsed_url = urlparse(clean_url)
        host = parsed_url.netloc.lower()
        header = (
            "Scrape Indeed Singapore search results in a persistent browser profile."
            if host in SG_INDEED_HOSTS
            else "Scrape Indeed search results in a persistent browser profile."
        )
        unlimited_pages = 'all pages, until the "Next page" link disappears'
        starts_after_first_page = any(
            val.isdigit() and int(val) > 0
            for val in parse_qs(parsed_url.query).get("start", ())
        )
        needs_auth_for_pagination = max_pages != 1 or starts_after_first_page
        if needs_auth_for_pagination:
            auth_rule = (
                "Use an authenticated Indeed session (persistent browser "
                "profile) when accessing pages past page 1 — if redirected to "
                "sign in, pause for the user to sign in directly in the "
                "visible browser window. Do not apply to anything, do not go "
                "beyond the requested pages."
            )
        else:
            auth_rule = (
                "Do not sign in (page 1 does not require authentication), do "
                "not apply to anything, do not go beyond the requested pages."
            )
        site_notes = f"\n{_build_indeed_brief_notes(needs_auth_for_pagination)}"
    else:
        host = urlparse(clean_url).netloc.lower()
        header = (
            "Scrape JobStreet Singapore search results in the cloud browser."
            if host == "sg.jobstreet.com"
            else "Scrape JobStreet search results in the cloud browser."
        )
        unlimited_pages = "all pages, until the Next button disappears"
        site_notes = ""

    pages = unlimited_pages if not max_pages else f"{max_pages} page(s)"
    field_lines = "\n".join(
        f"- {name}: {info.description}"
        for name, info in ScrapedJobRecord.model_fields.items()
    )
    return (
        f"{header}\n"
        "\n"
        f"Search URL: {clean_url}\n"
        f"Pages to scrape: {pages}\n"
        "\n"
        "For each search-results page, open every job listing card one by "
        f"one, wait for the detail pane to load, and record the job. {auth_rule}\n"
        f"{site_notes}"
        "\n"
        "For each job record exactly these fields:\n"
        f"{field_lines}\n"
        "\n"
        "If the same job appears twice on a page, record both cards as "
        "separate records.\n"
        "If a listing fails to open, note which one and keep going with the "
        "rest.\n"
        "\n"
        "When done, return the complete list as a JSON array of these "
        "records, with nothing omitted — the full description text for "
        "every job matters."
    )


def _format_validation_error(exc: ValidationError) -> str:
    missing = [
        str(err["loc"][0])
        for err in exc.errors()
        if err["type"] == "missing" and err["loc"]
    ]
    if missing:
        return f"missing fields {missing}; dropped"
    parts = [
        f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}"
        if err["loc"]
        else err["msg"]
        for err in exc.errors()
    ]
    return "; ".join(parts) + "; dropped"


def validate_records(
    records: Any,
) -> tuple[list[dict[str, Any]], list[ValidationIssue]]:
    """Validate browser-returned records against the ingest schema.

    Returns ``(kept, issues)``. ``kept`` holds the records that are safe
    to import, in order. ``issues`` holds one entry per problem,
    ``{"index": <position in the input>, "severity": "error"|"warning",
    "message": ...}``. Records with an error are dropped; records with
    only warnings are kept (the matcher dedups by job id on ingest, and
    a missing description normalizes to an empty string).
    """
    if not isinstance(records, list):
        raise ValueError("Scraped records must be a JSON array (a list of jobs).")

    kept: list[dict[str, Any]] = []
    issues: list[ValidationIssue] = []
    seen_ids: dict[tuple[SupportedJobSite, str], int] = {}

    for idx, rec in enumerate(records):
        if not isinstance(rec, dict):
            issues.append(
                {
                    "index": idx,
                    "severity": "error",
                    "message": "record is not an object; dropped",
                }
            )
            continue

        try:
            validated = ScrapedJobRecord.model_validate(rec)
        except ValidationError as exc:
            issues.append(
                {
                    "index": idx,
                    "severity": "error",
                    "message": _format_validation_error(exc),
                }
            )
            continue

        parsed_url = _parse_job_url(validated.job_url)
        assert parsed_url is not None
        _, job_id = parsed_url
        if parsed_url in seen_ids:
            issues.append(
                {
                    "index": idx,
                    "severity": "warning",
                    "message": (
                        f"duplicate of record {seen_ids[parsed_url]} "
                        f"(job id {job_id}); kept, ingest dedups it"
                    ),
                }
            )
        else:
            seen_ids[parsed_url] = idx
        if validated.description is None:
            issues.append(
                {
                    "index": idx,
                    "severity": "warning",
                    "message": "description is null; ingests as empty",
                }
            )
        kept.append(rec)

    return kept, issues


def _write_json_array(records: list[Any], output_path: Path) -> None:
    with output_path.open("w", encoding="utf-8") as out_f:
        json.dump(records, out_f, ensure_ascii=False, indent=2)
        out_f.write("\n")


def convert_jsonl_to_json(
    jsonl_file: str, json_file: str | None = None
) -> str:
    input_path = Path(jsonl_file).expanduser().resolve()
    output_path = (
        Path(json_file).expanduser().resolve()
        if json_file
        else input_path.with_suffix(".json")
    )

    records: list[Any] = []
    with input_path.open("r", encoding="utf-8") as in_f:
        for line_number, line in enumerate(in_f, start=1):
            stripped_line = line.strip()
            if not stripped_line:
                continue
            try:
                records.append(json.loads(stripped_line))
            except json.JSONDecodeError as exc:
                raise ValueError(
                    f"Invalid JSON in {jsonl_file} at line {line_number}: {exc.msg}"
                ) from exc

    _write_json_array(records, output_path)
    logger.info(
        "Converted %d records from %s to %s.", len(records), jsonl_file, output_path
    )
    return str(output_path)


def write_records(
    records: list[dict[str, Any]], output_file: str
) -> tuple[str, str]:
    """Write validated records directly as JSONL and JSON from memory.

    Returns ``(jsonl_path, json_path)``.
    """
    jsonl_path = Path(output_file).expanduser().resolve()
    if jsonl_path.suffix.lower() == ".json":
        raise ValueError(
            f"output_file must not end with '.json' (would collide with JSON copy): {output_file}"
        )
    json_path = jsonl_path.with_suffix(".json")
    jsonl_path.parent.mkdir(parents=True, exist_ok=True)
    with jsonl_path.open("w", encoding="utf-8") as out_f:
        for job in records:
            out_f.write(json.dumps(job, ensure_ascii=False) + "\n")
    _write_json_array(records, json_path)
    return str(jsonl_path), str(json_path)


def _import_with_records(
    source_file: str, output_file: str
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    with Path(source_file).open("r", encoding="utf-8") as in_f:
        try:
            raw = json.load(in_f)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON in {source_file}: {exc.msg}") from exc
    kept, issues = validate_records(raw)
    dropped = len(raw) - len(kept)
    jsonl_path, json_path = write_records(kept, output_file)
    for issue in issues:
        level = logger.error if issue["severity"] == "error" else logger.warning
        level("Record %d: %s", issue["index"], issue["message"])
    logger.info(
        "Imported %d of %d records (%d dropped) to %s.",
        len(kept),
        len(raw),
        dropped,
        json_path,
    )
    summary: dict[str, Any] = {
        "total": len(raw),
        "kept": len(kept),
        "dropped": dropped,
        "issues": issues,
        "jsonl": jsonl_path,
        "json": json_path,
    }
    return summary, kept


def import_browser_records(source_file: str, output_file: str) -> dict[str, Any]:
    """Validate records from a browser-returned JSON file and write them out.

    ``source_file`` holds the JSON array the cloud browser returned.
    Returns a summary dict: total/kept/dropped counts, the issue list,
    and the written ``jsonl``/``json`` paths. Raises ValueError on an
    unreadable file or a non-array payload.
    """
    summary, _ = _import_with_records(source_file, output_file)
    return summary
