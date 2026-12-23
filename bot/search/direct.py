"""Read-only discovery through public ATS job board APIs.

Only configured and curated public employer boards are requested. No login, CAPTCHA, scraping of
private pages, application POST, cookies or CV transmission takes place here.
"""
from __future__ import annotations

import html
import json
import logging
import re
import time
from html.parser import HTMLParser
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler

from bot.search.base import BaseSearcher, RawJob
from core.careerpilot_boards import active_boards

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


def fetch_json(url, params=None):
    if params:
        url += "?" + urlencode(params)
    request = Request(url, headers={
        "User-Agent": "CareerPilot-AU/1.0 (public job board reader)",
        "Accept": "application/json",
    })
    with build_opener(_NoRedirect).open(request, timeout=25) as response:
        if response.status != 200:
            raise RuntimeError(f"Board returned HTTP {response.status}")
        payload = response.read(12_000_001)
    if len(payload) > 12_000_000:
        raise ValueError("Board response too large")
    return json.loads(payload)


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
            if not TOKEN.fullmatch(board.token):
                error = "Invalid board token"
            else:
                try:
                    jobs.extend(self._board(board))
                except (OSError, RuntimeError, ValueError, TypeError, KeyError, AttributeError) as exc:
                    error = str(exc)
            return board, jobs, error

        with ThreadPoolExecutor(max_workers=min(3, len(boards))) as executor:
            futures = [executor.submit(read, board) for board in boards]
            for future in as_completed(futures):
                board, jobs, error = future.result()
                self.board_stats.append({
                    "company": board.company, "platform": board.platform,
                    "jobs": len(jobs), "status": ("partial" if jobs else "error") if error else "ok",
                    "error": error,
                })
                if error:
                    log.warning("Could not fully read %s board: %s", board.company, error)
                yield from jobs

    def _board(self, board):
        token = quote(board.token, safe="")
        company = board.company
        if board.platform == "greenhouse":
            data = fetch_json(f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs", {"content": "true"})
            if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
                raise ValueError("Unexpected public job board response")
            for job in data["jobs"]:
                url = job.get("absolute_url")
                if not safe_url(url, "greenhouse.io") or not job.get("id") or not job.get("title"):
                    continue
                yield RawJob(
                    title=job["title"], company=company,
                    location=(job.get("location") or {}).get("name", ""),
                    salary=None, description=plain(job.get("content")),
                    apply_url=url, platform="greenhouse",
                    external_id=f"{board.token}:{job['id']}", posted_at=job.get("updated_at"),
                )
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
            data = fetch_json(f"https://api.ashbyhq.com/posting-api/job-board/{token}", {"includeCompensation": "true"})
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

