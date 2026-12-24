"""Conservative Australian job eligibility and local CV selection."""
from __future__ import annotations

import re
from pathlib import Path

SYDNEY = re.compile(r"\b(sydney|parramatta|macquarie park|chatswood|hornsby|north ryde|ryde|pymble|turramurra|north sydney|st leonards|lane cove|barangaroo|artarmon|northern beaches|surry hills|ultimo|redfern|epping|waitara|asquith|north strathfield|strathfield|homebush|rhodes|olympic park|lindfield|gordon|killara|pennant hills|thornleigh|wahroonga|baulkham hills|bella vista|norwest|castle hill|brookvale|frenchs forest|dee why|manly|lane cove west|st ives|crows nest|neutral bay|northbridge|kingsgrove|mascot|alexandria|botany|randwick|kensington|kings cross|darlinghurst|pyrmont|chippendale|northmead|westmead|blacktown|liverpool|bankstown|burwood|bankstown airport)\b", re.I)
REMOTE = re.compile(r"\b(remote|work from home|wfh)\b", re.I)
REMOTE_REGION = re.compile(r"\b(australia|australian|aus|anz|apac|worldwide|global|anywhere)\b", re.I)
SENIOR = re.compile(r"\b(senior|sr\.?|principal|staff(?:[ /-]+[\w]+){0,6}[ /-]+(?:engineer|scientist|researcher|architect|analyst|developer|specialist)|director|head of|lead|manager|architect|(?:engineer|analyst|developer|specialist) (?:iii|iv|v|[3-5])|chief|vp|svp|evp|vice president|cto|cio|ciso|ceo|cfo|coo|cso|cdo|executive director)\b", re.I)
OFF_TRACK = re.compile(r"\b(economist|economics|accountant|accounting|bookkeeper|salesperson|sales representative|attorney|legal counsel|medical officer|nurse)\b", re.I)
RECRUITER = re.compile(r"\b(recruitment agency|staffing agency|recruitment consultant|talent acquisition|recruiter)\b", re.I)
# Known third-party hiring providers from Australian job alerts. Match names
# rather than generic "talent", "people" or "HR" in an employer's name.
AGENCY = re.compile(r"^(?:bluefin resources|peoplebank|hays|sustainrecruit|next\s*gen\s*hr|ethan talent|clicks it recruitment)\b", re.I)

def is_recruiter_company(company):
    name = (company or "").strip()
    return bool(RECRUITER.search(name) or AGENCY.search(name)
                or re.search(r"\b(?:recruitment|staffing|labour hire)\b", name, re.I))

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

    (r"\b(?:it support|desktop support|service desk|application support|cloud support)\b",
     r"\b(?:support officer it|it (?:and cloud )?support|it operations (?:analyst|engineer|officer|specialist)|it systems (?:support|administrator)|it technician|it officer|ict officer|ict technician|desktop technician|end user (?:computing|support)|service desk|support analyst|customer support engineer|technical customer support|cloud support|systems support|systems administrator|system administrator|application support|support associate)\b"),
    (r"\b(?:cybersecurity|cyber security|security engineer|cloud security|security analyst|soc analyst|grc analyst|risk analyst|security consultant)\b",
     r"\b(?:cyber security|cybersecurity|cyber support|security operations (?:centre|center|analyst|engineer|specialist)|secops|cyber risk|cyber assurance|information security|security compliance|security assurance|security governance|cyber defence|cyber defense|grc (?:analyst|officer|specialist|consultant)|vulnerability (?:analyst|engineer|management)|threat (?:analyst|intelligence analyst))\b"),
    (r"\b(?:cloud engineer|cloud support|software engineering intern|cloud intern|ai engineer)\b",
     r"\b(?:(?:junior|graduate|associate|entry level) (?:software|full stack|backend|back end|frontend|front end|application|network|platform|site reliability|devops|data|systems) (?:engineer|developer|analyst)|(?:software|full stack|backend|frontend|platform|cloud|network|machine learning|data|forward deployed) (?:engineer|engineering|developer) intern(?:ship)?|graduate (?:developer|technology analyst|site reliability engineer)|cloud operations|cloud infrastructure engineer)\b"),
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
    location = job.location or ""
    if not (SYDNEY.search(location) or (REMOTE.search(location) and REMOTE_REGION.search(location))):
        return "Location not confirmed as Sydney or Australia-compatible remote"
    if SENIOR.search(job.title):
        return "Senior or managerial title"
    if OFF_TRACK.search(job.title) or re.search(r"\b(?:physical security|security guard|loss prevention|facility security|aviation security)\b", job.title, re.I) and not re.search(r"\b(?:cyber|information security|software)\b", job.title, re.I):
        return "Outside target technical fields"
    if RECRUITER.search(job.title) or is_recruiter_company(job.company):
        return "Recruitment role or agency"
    if UNPAID.search(job.title) or re.search(r"\b(?:this (?:is|will be) (?:an? )?unpaid (?:role|position|internship)|unpaid (?:role|position|internship)|volunteer(?:ing)? position)\b", job.description, re.I):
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
        if max_years is not None and re.search(r"\b(?:experience|working|professional background|in (?:cyber|security|it|software|cloud|engineering|technical|data|network|devops))\b", line, re.I):
            for match in YEARS.finditer(line):
                years = int(match.group(1) or match.group(2))
                if years > max_years:
                    return f"Explicit experience requirement: {years} or more years"
    return None


def choose_resume(title, paths, fallback=None):
    t = _key(title)
    if re.search(r"\b(ai safety|ai security|alignment|interpretability|6g|ai research|research fellow)\b", t):
        key = "ai_safety"
    elif re.search(r"\b(cyber(?:security| security)?|soc|grc|security|risk|compliance|devsecops|secops|vulnerability|threat intelligence)\b", t):
        key = "cybersecurity"
    elif re.search(r"\b(it support|service desk|desktop support|application support|help desk|helpdesk|technical support|technical customer support|customer support engineer|product support|ict support|it operations|support officer it|it and cloud support|it technician|it officer|ict officer|ict technician|support analyst|end user computing|systems support|systems administrator|system administrator|support associate)\b", t):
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



def matched_keywords(job, keywords):
    combined = " " + _key(f"{job.title} {job.description}") + " "
    matched = []
    seen = set()
    for keyword in keywords:
        word = _key(keyword)
        if word and word not in seen and f" {word} " in combined:
            seen.add(word)
            matched.append(keyword)
    # One synonym group earns credit only once.
    cyber = {"cybersecurity", "cyber security", "security"}
    if sum(_key(k) in cyber for k in matched) > 1:
        first = next(k for k in matched if _key(k) in cyber)
        matched = [k for k in matched if _key(k) not in cyber or k == first]
    return matched
