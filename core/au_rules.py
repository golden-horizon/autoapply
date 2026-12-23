"""Conservative Australian job eligibility and local CV selection."""
from __future__ import annotations

import re
from pathlib import Path

SYDNEY = re.compile(r"\b(sydney|parramatta|macquarie park|chatswood|hornsby|north ryde|ryde|pymble|turramurra|north sydney|st leonards|lane cove|barangaroo|artarmon|northern beaches|surry hills|ultimo|redfern|epping|waitara|asquith)\b", re.I)
REMOTE = re.compile(r"\b(remote|work from home|wfh)\b", re.I)
REMOTE_REGION = re.compile(r"\b(australia|australian|anz|apac|worldwide|global|anywhere)\b", re.I)
SENIOR = re.compile(r"\b(senior|sr\.?|principal|staff|director|head of|lead|manager|architect|chief|vp|vice president)\b", re.I)
RECRUITER = re.compile(r"\b(recruitment agency|staffing agency|recruitment consultant|talent acquisition|recruiter)\b", re.I)
UNPAID = re.compile(r"\b(unpaid|volunteer(?:ing)? position|volunteer role)\b", re.I)
# Deliberately use clear mandatory language; optional/preferred qualifications
# are not treated as proven hard exclusions.
YEARS = re.compile(r"\b(?:minimum(?: of)?|at least|required(?: to have)?)\s*(\d{1,2})\s*\+?\s*years?\b|\b(\d{1,2})\s*\+\s*years?\s+(?:of\s+)?(?:professional\s+|relevant\s+|commercial\s+)?experience\b", re.I)
PREFERRED = re.compile(r"\b(preferred|desirable|nice to have|bonus|ideally)\b", re.I)
CLEARANCE = re.compile(r"\b(?:must (?:currently )?hold|currently hold|active|current|existing)\s+(?:an?\s+)?(?:agsva\s+)?(?:baseline|nv1|nv2|pv|positive vetting|security clearance)\b", re.I)
DEGREE = re.compile(r"\b(?:must have|requires?|minimum of)\s+(?:a\s+)?(?:completed\s+)?(?:ph\.?d\.?|doctorate|master'?s degree|completed bachelor'?s degree)\b", re.I)


def rejection_reason(job, max_years=None):
    if SENIOR.search(job.title):
        return "Senior or managerial title"
    if RECRUITER.search(job.title) or RECRUITER.search(job.company):
        return "Recruitment role or agency"
    location = job.location or ""
    if not (SYDNEY.search(location) or (REMOTE.search(location) and REMOTE_REGION.search(location))):
        return "Location not confirmed as Sydney or Australia-compatible remote"
    if UNPAID.search(job.title) or UNPAID.search(job.description):
        return "Unpaid or volunteer opportunity"
    for line in job.description.splitlines():
        if PREFERRED.search(line):
            continue
        if CLEARANCE.search(line):
            return "Existing security clearance required (not confirmed)"
        if DEGREE.search(line):
            return "Completed advanced degree required (not confirmed)"
        if max_years is not None:
            for match in YEARS.finditer(line):
                years = int(match.group(1) or match.group(2))
                if years > max_years:
                    return f"Explicit experience requirement: {years}+ years"
    return None


def choose_resume(title, paths, fallback=None):
    t = title.casefold()
    if re.search(r"\b(ai safety|ai security|alignment|interpretability|6g|ai research|research fellow)\b", t):
        key = "ai_safety"
    elif re.search(r"\b(cyber(?:security| security)?|soc|grc|security|risk|compliance)\b", t):
        key = "cybersecurity"
    elif re.search(r"\b(it support|service desk|desktop support|application support|help desk)\b", t):
        key = "it_support"
    else:
        key = "software_cloud"
    candidate = paths.get(key) or fallback
    if not candidate:
        return None
    path = Path(candidate).expanduser()
    # Only approved existing PDFs, never arbitrary files from job descriptions.
    return path if path.is_file() and path.suffix.lower() == ".pdf" else None



def _key(value):
    return " ".join(re.findall(r"[a-z0-9]+", str(value).casefold()))


def previously_applied(job, history):
    company, title = _key(job.company), _key(job.title)
    return any(_key(item.company) == company and _key(item.title) == title for item in history)
