"""Read-only discovery through public ATS job board APIs.

Only configured and curated public employer boards are requested. No login, CAPTCHA, scraping of
private pages, application POST, cookies or CV transmission takes place here.
"""
from __future__ import annotations

import gzip
import html
import io
import json
import logging
import re
import time
from html.parser import HTMLParser
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.error import HTTPError, URLError
from http.client import IncompleteRead
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler

from bot.search.base import BaseSearcher, RawJob
from core.careerpilot_boards import active_boards
from core.au_rules import rejection_reason, title_match_score

log = logging.getLogger(__name__)
TOKEN = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}$")


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.hidden += 1
        elif tag in ("p", "li", "br", "div", "h1", "h2", "h3", "h4"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.hidden = max(0, self.hidden - 1)
        elif tag in ("p", "li", "div", "h1", "h2", "h3", "h4"):
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def plain(value):
    parser = _Text()
    parser.feed(html.unescape(str(value or "")))
    return "\n".join(line.strip() for line in "".join(parser.parts).splitlines() if line.strip())


def safe_url(value, domain):
    try:
        parsed = urlsplit(str(value or ""))
        host = parsed.hostname or ""
        return (
            parsed.scheme == "https"
            and not parsed.username
            and not parsed.password
            and (host == domain or host.endswith("." + domain))
            and parsed.port in (None, 443)
        )
    except ValueError:
        return False


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


# Bound both compressed and decoded responses. Large boards such as OpenAI
# include full descriptions; do not increase the size limit without bounds.
MAX_RESPONSE_BYTES = 48 * 1024 * 1024
READ_TIMEOUT = 45
TRANSIENT_HTTP = {408, 500, 502, 503, 504}


def fetch_json(url, params=None):
    if params:
        url += "?" + urlencode(params)
    request = Request(url, headers={
        "User-Agent": "CareerPilot-AU/1.1 (public job board reader)",
        "Accept": "application/json",
        "Accept-Encoding": "gzip",
    })
    for attempt in range(2):
        try:
            with build_opener(_NoRedirect).open(request, timeout=READ_TIMEOUT) as response:
                if response.status != 200:
                    raise RuntimeError(f"Board returned HTTP {response.status}")
                payload = response.read(MAX_RESPONSE_BYTES + 1)
                encoding = response.headers.get("Content-Encoding", "").casefold()
            if len(payload) > MAX_RESPONSE_BYTES:
                raise ValueError("Board response too large (48 MiB limit)")
            if encoding == "gzip":
                with gzip.GzipFile(fileobj=io.BytesIO(payload)) as decoded:
                    payload = decoded.read(MAX_RESPONSE_BYTES + 1)
                if len(payload) > MAX_RESPONSE_BYTES:
                    raise ValueError("Decoded board response too large (48 MiB limit)")
            elif encoding not in ("", "identity"):
                raise ValueError("Unsupported board response encoding")
            return json.loads(payload)
        except HTTPError as exc:
            # Never retry rate limiting, access denial or missing boards.
            if attempt or exc.code not in TRANSIENT_HTTP:
                raise
        except (TimeoutError, URLError, ConnectionError, IncompleteRead):
            if attempt:
                raise
        time.sleep(2.0)


def greenhouse_raw(board, job):
    url = job.get("absolute_url")
    if not safe_url(url, "greenhouse.io") or not str(job.get("id", "")).isdigit() or not job.get("title"):
        return None
    return RawJob(
        title=job["title"], company=board.company,
        location=(job.get("location") or {}).get("name", ""),
        salary=None, description=plain(job.get("content")),
        apply_url=url, platform="greenhouse",
        external_id=f"{board.token}:{job['id']}", posted_at=job.get("updated_at"),
    )


def greenhouse_job(board, job_id):
    """Read only one verified employer posting, including its description."""
    if board.platform != "greenhouse" or not TOKEN.fullmatch(board.token) or not str(job_id).isdigit():
        raise ValueError("Invalid Greenhouse board or job ID")
    token = quote(board.token, safe="")
    data = fetch_json(f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs/{job_id}")
    if not isinstance(data, dict) or str(data.get("id")) != str(job_id):
        raise ValueError("Unexpected Greenhouse job details")
    job = greenhouse_raw(board, data)
    if not job or not job.description.strip():
        raise ValueError("Missing Greenhouse job details")
    return job


class DirectSearcher(BaseSearcher):
    """Yield jobs from Greenhouse, Lever and Ashby employer boards."""

    def search(self, criteria, page=None, *, configured_only=False):
        boards = active_boards(criteria, configured_only)
        self.board_stats = []
        if not boards:
            return
        # Bound concurrent read-only requests; a failing board does not
        # block other employers or silently become an empty successful scan.
        def read(board):
            jobs = []
            error = None
            stats = {"details_failed": 0, "detail_errors": []}
            if not TOKEN.fullmatch(board.token):
                error = "Invalid board token"
            else:
                try:
                    if getattr(criteria, "strict_au_filter", False):
                        jobs.extend(self._board(board, criteria=criteria, stats=stats))
                    else:
                        jobs.extend(self._board(board))
                    if stats["details_failed"]:
                        error = f"{stats['details_failed']} job detail request(s) failed: " + "; ".join(stats["detail_errors"][:2])
                except (OSError, RuntimeError, ValueError, TypeError, KeyError, AttributeError, IncompleteRead, EOFError) as exc:
                    error = str(exc)
            return board, jobs, error, stats

        with ThreadPoolExecutor(max_workers=min(3, len(boards))) as executor:
            futures = [executor.submit(read, board) for board in boards]
            for future in as_completed(futures):
                board, jobs, error, stats = future.result()
                self.board_stats.append({
                    "company": board.company, "platform": board.platform,
                    "jobs": len(jobs), "status": ("partial" if jobs else "error") if error else "ok",
                    "error": error, "details_failed": stats["details_failed"],
                })
                if error:
                    log.warning("Could not fully read %s board: %s", board.company, error)
                yield from jobs

    def _board(self, board, *, criteria=None, stats=None):
        token = quote(board.token, safe="")
        company = board.company
        if board.platform == "greenhouse":
            # Strict AU scans only need full details for titles and locations
            # that survive the first filter. Still yield summary-only exclusions
            # so the audit counts every examined posting.
            data = fetch_json(f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs", {"content": "false" if criteria is not None else "true"})
            if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
                raise ValueError("Unexpected public job board response")
            for raw in data["jobs"]:
                job = greenhouse_raw(board, raw)
                if not job:
                    continue
                if criteria is None or rejection_reason(job, criteria.max_required_years) or not title_match_score(job.title, criteria.job_titles):
                    yield job
                    continue
                if job.description.strip():
                    yield job
                    continue
                try:
                    time.sleep(0.5)
                    yield greenhouse_job(board, raw["id"])
                except HTTPError as exc:
                    # A rate-limited board should stop, not keep requesting details.
                    if exc.code in (401, 403, 429):
                        raise
                    if stats is None:
                        raise
                    stats["details_failed"] += 1
                    if len(stats["detail_errors"]) < 2:
                        stats["detail_errors"].append(str(exc))
                except (OSError, RuntimeError, ValueError, TypeError, KeyError, AttributeError, IncompleteRead, EOFError) as exc:
                    if stats is None:
                        raise
                    stats["details_failed"] += 1
                    if len(stats["detail_errors"]) < 2:
                        stats["detail_errors"].append(str(exc))
        elif board.platform == "lever":
            # Bounded pagination, polite delay, no retries on rate limit.
            for offset in range(0, 500, 100):
                jobs = fetch_json(f"https://api.lever.co/v0/postings/{token}", {"mode": "json", "skip": offset, "limit": 100})
                if not isinstance(jobs, list):
                    raise ValueError("Unexpected Lever response")
                for job in jobs:
                    url = job.get("applyUrl") or job.get("hostedUrl")
                    if not safe_url(url, "lever.co") or not job.get("id") or not job.get("text"):
                        continue
                    cats = job.get("categories") or {}
                    location = " / ".join(dict.fromkeys(filter(None, [cats.get("location"), *(cats.get("allLocations") or [])])))
                    description = "\n".join(filter(None, [plain(job.get("descriptionPlain") or job.get("description")), *(plain(x.get("text")) + "\n" + plain(x.get("content")) for x in job.get("lists", [])), plain(job.get("additionalPlain") or job.get("additional"))]))
                    if job.get("workplaceType") == "remote":
                        location = f"Remote — {location}"
                    yield RawJob(
                        title=job["text"], company=company, location=location,
                        salary=None, description=description, apply_url=url,
                        platform="lever", external_id=f"{board.token}:{job['id']}", posted_at=None,
                    )
                if len(jobs) < 100:
                    break
                time.sleep(1.0)
            else:
                raise RuntimeError("Lever pagination cap reached; additional listings may exist")
        elif board.platform == "ashby":
            data = fetch_json(f"https://api.ashbyhq.com/posting-api/job-board/{token}", {"includeCompensation": "true" if criteria is None or criteria.salary_min is not None else "false"})
            if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
                raise ValueError("Unexpected public job board response")
            for job in data["jobs"]:
                if job.get("isListed") is not True:
                    continue
                url = job.get("applyUrl") or job.get("jobUrl")
                public_url = job.get("jobUrl")
                if not safe_url(url, "ashbyhq.com") or not safe_url(public_url, "ashbyhq.com") or not job.get("title"):
                    continue
                postal = (job.get("address") or {}).get("postalAddress") or {}
                location = " / ".join(filter(None, [job.get("location"), postal.get("addressCountry")]))
                if job.get("isRemote") or job.get("workplaceType") == "Remote":
                    location = f"Remote — {location}"
                comp = job.get("compensation") or {}
                yield RawJob(
                    title=job["title"], company=company, location=location,
                    salary=comp.get("scrapeableCompensationSalarySummary"),
                    description=plain(job.get("descriptionPlain") or job.get("descriptionHtml")),
                    apply_url=url, platform="ashby",
                    external_id=f"{board.token}:{urlsplit(public_url).path.rstrip('/')}",
                    posted_at=job.get("publishedAt"),
                )

