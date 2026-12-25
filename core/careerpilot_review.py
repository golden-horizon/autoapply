"""Local evidence matching, repeat checks and outcome history."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
import re
import tempfile

from core import careerpilot_tracker as tracker
from core.careerpilot_coverletter import read_cv
from core.careerpilot_market import role_key

TERMS = """aws|azure|google workspace|active directory|entra id|microsoft 365|windows|linux|powershell|python|sql|postgresql|javascript|react|git|docker|kubernetes|terraform|iam|mfa|dns|dhcp|vpn|tcp/ip|incident response|siem|splunk|nist|iso 27001|essential eight|risk assessment|vulnerability assessment|itil|itsm|servicenow|jira|troubleshooting|llm|ai safety|guardrail|pytest|owasp|api|machine learning|security operations|log analysis|network troubleshooting|cloud security|access control|penetration testing|threat intelligence|incident triage|ticket documentation|identity and access|application support""".split("|")


def skills(text):
    text = re.sub(r'[-\s]+', ' ', text.casefold())
    text = re.sub(r'\b(?:office 365|m365|o365)\b', 'microsoft 365', text)
    return {t for t in TERMS if re.search(r'\b' + re.escape(t) + r's?\b', text)}


@lru_cache(maxsize=12)
def cv_terms(path, modified):
    return skills(read_cv(path))


def assess(job, resume):
    wanted = skills(job.title + ' ' + job.description)
    try:
        have = cv_terms(resume, resume.stat().st_mtime_ns) if resume else None
    except Exception:
        have = None
    if have is None or not wanted:
        return dict(adjustment=0, evidence="CV unavailable or no recognised terms")
    overlap = have & wanted
    # Weak signals only change ordering within the existing eligible set.
    weight = min(8, 2 * len(wanted))
    return dict(adjustment=round(weight * (2 * len(overlap) / len(wanted) - 1)),
                cv_matches=sorted(overlap), check_manually=sorted(wanted - have))


def identity(company, title):
    return role_key(dict(company=company, title=title, location="unknown"))


def submitted(config):
    return {identity(r["company"], r["title"]): r["url"]
            for r in tracker.records(config) if r["status"] == "submitted"}


def family(title):
    for name, pattern in [
        ("AI research", r"ai safety|ai security|research|machine learning|llm"),
        ("Cybersecurity", r"cyber\w*|security|soc|grc|devsecops|risk"),
        ("Support", r"support|service desk|help ?desk|ict|it officer|technician"),
        ("Cloud", r"cloud|devops|platform|infrastructure"),
    ]:
        if re.search(r"\b(?:" + pattern + r")\b", title, re.I):
            return name
    return "Other"


OUTCOMES = ("interview", "rejected", "offer", "withdrawn", "no-response")
REASONS = ("experience", "qualification", "location", "clearance", "skills", "other", "unknown")


def history(config, url=None, outcome=None, reason="unknown"):
    with tracker.db(config) as c:
        c.execute("BEGIN IMMEDIATE")
        c.execute("""CREATE TABLE IF NOT EXISTS review_events
                  (id INTEGER PRIMARY KEY, application TEXT, outcome TEXT, reason TEXT, recorded TEXT)""")
        if outcome:
            if outcome not in OUTCOMES or reason not in REASONS or (reason != "unknown" and outcome != "rejected"):
                raise ValueError("Check outcome and rejection reason.")
            matches = c.execute("SELECT key FROM applications WHERE url=? AND status='submitted'", (url,)).fetchall()
            if len(matches) != 1:
                raise ValueError("Use the exact URL of one confirmed submission from --list-applications.")
            key = matches[0][0]
            last = c.execute("SELECT outcome,reason FROM review_events WHERE application=? ORDER BY id DESC LIMIT 1", (key,)).fetchone()
            if not last or tuple(last) != (outcome, reason):
                c.execute("INSERT INTO review_events(application,outcome,reason,recorded) VALUES (?,?,?,?)",
                          (key, outcome, reason, datetime.now(timezone.utc).isoformat()))
        events = defaultdict(list)
        for event in c.execute("SELECT * FROM review_events ORDER BY id"):
            events[event["application"]].append(event)
        groups = defaultdict(Counter)
        reasons = Counter()
        applications = []
        for row in c.execute("SELECT * FROM applications WHERE status='submitted'"):
            group = groups[family(row["title"])]
            entries = events[row["key"]]
            applications.append(dict(company=row["company"], title=row["title"], url=row["url"],
                                     events=[dict(outcome=e["outcome"], reason=e["reason"], recorded=e["recorded"]) for e in entries]))
            group["submitted"] += 1
            group["ever_interviewed"] += int(any(e["outcome"] == "interview" for e in entries))
            group[entries[-1]["outcome"] if entries else "unrecorded"] += 1
            if entries and entries[-1]["outcome"] == "rejected":
                reasons[entries[-1]["reason"]] += 1
        tips = []
        for name, counts in groups.items():
            counts["interviews_per_100_submissions"] = round(100 * counts["ever_interviewed"] / counts["submitted"], 1)
            if counts["rejected"] >= 5 and not counts["ever_interviewed"]:
                tips.append(f"{name} has at least five rejections without a recorded interview. Review essential criteria and the first page of the CV.")
        if reasons["experience"] >= 2:
            tips.append("Check the minimum experience filter against recent employer feedback.")
        return dict(by_role=dict(groups), stated_rejection_reasons=reasons, suggestions=tips, applications=applications)


def tailor(job, source, root):
    """Reorder intact skill paragraphs in recognised two-page CV layouts."""
    import pymupdf as pdf
    read_cv(source)
    with pdf.open(source) as doc:
        if len(doc) != 2:
            raise ValueError("Expected a two-page CV.")
        page = doc[0]
        rows = []
        active = False
        end = None
        for block in page.get_text("blocks", sort=True):
            label = block[4].strip()
            if not active:
                active = label in {"TECHNICAL SKILLS", "CORE SKILLS", "TECHNICAL / RESEARCH CAPABILITIES"}
            elif label in {"RELEVANT EXPERIENCE", "SELECTED AI SECURITY / RESEARCH PROJECTS",
                          "SELECTED SOFTWARE AND CLOUD PROJECTS"}:
                end = block[1]
                break
            elif "|" in label:
                rows.append([block[1], block[3], label])
            elif rows:
                rows[-1][1] = block[3]
                rows[-1][2] += " " + label
            else:
                break
        if not end or not 3 <= len(rows) <= 8:
            raise ValueError("Unrecognised skills layout. Keep the approved PDF.")
        wanted = skills(job.title + " " + job.description)
        ranked = sorted(rows, key=lambda r: -len(skills(r[2]) & wanted))
        if ranked == rows:
            return source
        before = Counter(page.get_text().split())
        rect = pdf.Rect(32, rows[0][0]-2, page.rect.width-32, rows[-1][1]+2)
        if rect.y1 >= end:
            raise ValueError("Skills area overlaps another section.")
        page.add_redact_annot(rect, fill=False)
        page.apply_redactions(images=0, graphics=0)
        for size in (11.3, 11, 10.5, 10, 9.5):
            shape = page.new_shape()
            y = rect.y0
            for _, _, text in ranked:
                heading, body = " ".join(text.split()).split("|", 1)
                pieces = [(heading.strip(), "hebo")] + [(w, "helv") for w in ("| " + body).split()]
                x = 41
                for word, font in pieces:
                    width = pdf.get_text_length(word, fontname=font, fontsize=size)
                    if width > rect.width-18:
                        raise ValueError("Unexpected skill line width.")
                    if x + width > rect.x1-9:
                        y += size * 1.24
                        x = 41
                    shape.insert_text((x, y+size), word, fontname=font, fontsize=size, color=(.12,.18,.23))
                    x += width + size * .28
                y += size * 1.24 + 5
            if y-5 <= rect.y1:
                shape.commit()
                break
        else:
            raise ValueError("Skills do not fit safely.")
        data = doc.tobytes(garbage=4, deflate=True)
        with pdf.open(stream=data, filetype="pdf") as check:
            if Counter(check[0].get_text().split()) != before:
                raise ValueError("Text verification failed. Keep the original CV.")
        root = Path(root)
        root.mkdir(parents=True, exist_ok=True)
        dest = Path(tempfile.mkdtemp(dir=root, prefix="review-")) / source.name
        dest.write_bytes(data)
        return dest
