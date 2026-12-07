from __future__ import annotations
import hashlib, html, json, re
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal
from urllib.parse import parse_qs, urlparse, urlunparse

SupportedJobSite = Literal["jobstreet", "maukerja", "indeed"]

JOBSTREET_HOST_RE = re.compile(
    r"^(?:(?:[a-z]{2}|www)\.)?jobstreet\.com(?:\.[a-z]{2})?$"
)
MAUKERJA_HOST_RE = re.compile(r"^(?:www\.)?maukerja\.my$")
INDEED_HOST_RE = re.compile(
    r"^(?:(?:[a-z]{2}|www|malaysia)\.)?indeed\.com(?:\.[a-z]{2})?$"
)
SG_INDEED_HOSTS = frozenset({"sg.indeed.com", "indeed.com.sg", "www.indeed.com.sg"})

_JOB_ID_RE = re.compile(r"/job/(\d+)")
_MAUKERJA_JOB_ID_RE = re.compile(r"^(?:/[a-z]{2})?/job/([A-Za-z0-9]+)(?:-[^/]+)?/?$")
_INDEED_VIEWJOB_PATH_RE = re.compile(r"/viewjob/?")
_INDEED_JOB_ID_RE = re.compile(r"[A-Za-z0-9]+")

def _extract_indeed_job_id(path:str,query:str,params:str="")->str|None:
    if params or not _INDEED_VIEWJOB_PATH_RE.fullmatch(path):
        return None
    jks=parse_qs(query,keep_blank_values=True).get("jk")
    if not jks or len(jks)!=1:
        return None
    jk=jks[0]
    return jk if _INDEED_JOB_ID_RE.fullmatch(jk) else None

def canonical_json(data)->str:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",",":"), default=str)

def sha256_data(data)->str:
    return "sha256:"+hashlib.sha256(canonical_json(data).encode("utf-8")).hexdigest()

def normalize_text(value:str)->str:
    value=html.unescape(value or "")
    value=re.sub(r"<[^>]+>"," ",value)
    return re.sub(r"\s+"," ",value).strip()

def extract_url(value:str|None)->str|None:
    if not value: return None
    m=re.search(r'href=["\']([^"\']+)',value)
    raw=m.group(1) if m else value.strip()
    p=urlparse(html.unescape(raw))
    if not p.scheme or not p.netloc: return None
    query=""
    if INDEED_HOST_RE.match(p.netloc.lower()):
        jk=_extract_indeed_job_id(p.path,p.query,p.params)
        if jk:
            query=f"jk={jk}"
    return urlunparse((p.scheme,p.netloc,p.path,"",query,""))

def detect_job_site(url:str|None)->SupportedJobSite|None:
    if not url: return None
    parsed=urlparse(url.strip())
    if parsed.scheme != "https": return None
    host=parsed.netloc.lower()
    if JOBSTREET_HOST_RE.match(host): return "jobstreet"
    if MAUKERJA_HOST_RE.match(host): return "maukerja"
    if INDEED_HOST_RE.match(host): return "indeed"
    return None

def extract_job_id(url:str|None,*,anchored:bool=False)->str|None:
    if not url: return None
    parsed=urlparse(url.strip())
    host=parsed.netloc.lower()
    path=parsed.path
    if MAUKERJA_HOST_RE.match(host):
        m=_MAUKERJA_JOB_ID_RE.match(path)
        return m.group(1) if m else None
    if INDEED_HOST_RE.match(host):
        return _extract_indeed_job_id(path,parsed.query,parsed.params)
    m=_JOB_ID_RE.match(path) if anchored else _JOB_ID_RE.search(path)
    return m.group(1) if m else None

def decimal_round(value)->float:
    return float(Decimal(str(value)).quantize(Decimal("0.01"),rounding=ROUND_HALF_UP))

def normalize_key(value:str)->str:
    return re.sub(r"[^a-z0-9]+","_",normalize_text(value).lower()).strip("_")
