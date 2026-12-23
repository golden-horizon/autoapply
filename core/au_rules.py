"""Conservative Australian job eligibility and local CV selection."""
from __future__ import annotations

import re
from pathlib import Path

SYDNEY = re.compile(r"\b(sydney|parramatta|macquarie park|chatswood|hornsby|north ryde|ryde|pymble|turramurra|north sydney|st leonards|lane cove|barangaroo|artarmon|northern beaches|surry hills|ultimo|redfern|epping|waitara|asquith)\b", re.I)
REMOTE = re.compile(r"\b(remote|work from home|wfh)\b", re.I)
REMOTE_REGION = re.compile(r"\b(australia|australian|anz|apac|worldwide|global|anywhere)\b", re.I)
SENIOR = re.compile(r"\b(senior|sr\.?|principal|staff|director|head of|lead|manager|architect|chief|vp|svp|evp|vice president|cto|cio|ciso|ceo|cfo|coo|cso|cdo|executive director)\b", re.I)
OFF_TRACK = re.compile(r"\b(economist|economics|accountant|accounting|bookkeeper|salesperson|sales representative|attorney|legal counsel|medical officer|nurse)\b", re.I)
RECRUITER = re.compile(r"\b(recruitment agency|staffing agency|recruitment consultant|talent acquisition|recruiter)\b", re.I)
UNPAID = re.compile(r"\b(unpaid|volunteer(?:ing)? position|volunteer role)\b", re.I)
# Deliberately use clear mandatory language; optional/preferred qualifications
# are not treated as proven hard exclusions.
YEARS = re.compile(
    r"\b(?:minimum(?: of)?|at least|required(?: to have)?)\s*(\d{1,2})"
    r"(?:\s*[-–—]\s*\d{1,2})?\s*\+?\s*years?\b"
    r"|\b(\d{1,2})(?:\s*(?:[-–—]|to)\s*\d{1,2})?\s*\+?\s*years?(?:['’])?\s+"
    r"(?:of\s+)?(?:[\w-]+\s+){0,5}(?:experience|working|in)\b",
    re.I,
)

PREFERRED = re.compile(r"\b(preferred|desirable|nice to have|bonus|ideally)\b", re.I)
CLEARANCE = re.compile(r"\b(?:must (?:currently )?hold|currently hold|active|current|existing)\s+(?:an?\s+)?(?:agsva\s+)?(?:baseline|nv1|nv2|pv|positive vetting|security clearance)\b", re.I)
DEGREE = re.compile(r"\b(?:must have|requires?|minimum of)\s+(?:a\s+)?(?:completed\s+)?(?:ph\.?d\.?|doctorate|master'?s degree|completed bachelor'?s degree)\b", re.I)


# A graduate programme that explicitly requires final-year study, a recent
# university graduation or a completed degree is not assumed to be eligible
# for an applicant whose completed qualifications may not meet the condition.
GRADUATE_REQUIREMENT = re.compile(
    r"\b(?:final[- ]year (?:university )?student|final[- ]year of (?:your )?(?:university|degree|study)"
    r"|recent (?:university )?graduate|recently graduated|graduated within"
    r"|(?:completed|have completed|hold) (?:a |your )?(?:bachelor'?s?|university degree|undergraduate degree)"
    r"|(?:must|need to|required to) (?:have )?graduate(?:d)? by)\b", re.I,
)

# Related title phrases may match the configured career categories, but
# generic words such as "research", "engineer" and "security" alone are
# never sufficient for a strict Australian match.
TITLE_ALIASES = (
    (r"\b(?:it support|desktop support|service desk|application support|cloud support)\b",
     r"\b(?:technical support (?:engineer|analyst|specialist|officer)|product support (?:specialist|engineer|analyst)|help desk|helpdesk|it service desk|ict support)\b"),
    (r"\b(?:cybersecurity|cyber security|security engineer|cloud security|security analyst|soc analyst)\b",
     r"\b(?:devsecops|security operations|cyber defence|cyber defense|security assurance|information security analyst|security engineer)\b"),
    (r"\b(?:cloud engineer|cloud support|cybersecurity intern|cloud intern)\b",
     r"\b(?:cloud computing|cloud operations|cloud networking|cloud and cyber)\b"),
    (r"\b(?:ai engineer|machine learning engineer|ai research assistant)\b",
     r"\b(?:ai data engineer|artificial intelligence engineer|ml engineer|ai research engineer|machine learning intern|ai intern)\b"),
    (r"\b(?:ai safety|ai security|6g research|research fellow)\b",
     r"\b(?:ai alignment|ai assurance|model evaluation|llm security|mechanistic interpretability|6g research|ai safety|ai security)\b"),
)


def title_match_score(title, desired_titles):
    title_key = _key(title)
    targets = [_key(target) for target in desired_titles if target.strip()]
    padded = f" {title_key} "
    if any(f" {target} " in padded for target in targets):
        return 35
    for target_pattern, title_pattern in TITLE_ALIASES:
        if any(re.search(target_pattern, target) for target in targets) and re.search(title_pattern, title_key):
            return 30
    return 0


def rejection_reason(job, max_years=None):
    if SENIOR.search(job.title):
        return "Senior or managerial title"
    if OFF_TRACK.search(job.title):
        return "Outside target technical fields"
    if RECRUITER.search(job.title) or RECRUITER.search(job.company):
        return "Recruitment role or agency"
    location = job.location or ""
    if not (SYDNEY.search(location) or (REMOTE.search(location) and REMOTE_REGION.search(location))):
        return "Location not confirmed as Sydney or Australia-compatible remote"
    if UNPAID.search(job.title) or UNPAID.search(job.description):
        return "Unpaid or volunteer opportunity"
    if re.search(r"\bgraduate\b", job.title, re.I) and GRADUATE_REQUIREMENT.search(job.description):
        return "Graduate programme requires final-year study or completed university degree (not confirmed)"
    optional = False
    for line in job.description.splitlines():
        heading = line.strip().casefold().rstrip(":")
        if heading in ("preferred qualifications", "preferred skills", "desirable", "nice to have", "bonus points"):
            optional = True
            continue
        if heading in ("requirements", "minimum qualifications", "essential criteria", "required qualifications", "qualifications", "what you will need"):
            optional = False
            continue
        if optional:
            continue
        # A preference about the environment (e.g. "... ideally in SaaS")
        # does not waive a stated experience range at the start of a line.
        if PREFERRED.match(line.strip(" -•*")) or re.search(r"\bexperience\s+(?:is\s+)?preferred\b", line, re.I):
            continue
        if CLEARANCE.search(line):
            return "Existing security clearance required (not confirmed)"
        if DEGREE.search(line):
            return "Completed advanced degree required (not confirmed)"
        if max_years is not None:
            for match in YEARS.finditer(line):
                years = int(match.group(1) or match.group(2))
                if years > max_years:
                    return f"Explicit experience requirement: {years} or more years"
    return None


def choose_resume(title, paths, fallback=None):
    t = title.casefold()
    if re.search(r"\b(ai safety|ai security|alignment|interpretability|6g|ai research|research fellow)\b", t):
        key = "ai_safety"
    elif re.search(r"\b(cyber(?:security| security)?|soc|grc|security|risk|compliance|devsecops)\b", t):
        key = "cybersecurity"
    elif re.search(r"\b(it support|service desk|desktop support|application support|help desk|helpdesk|technical support|product support|ict support)\b", t):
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
