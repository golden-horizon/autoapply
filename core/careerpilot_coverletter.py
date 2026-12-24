"""Local, evidence-based review drafts from an approved PDF. No network calls."""
from __future__ import annotations

import re
import os
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

BULLET = re.compile(r"^\s*[•●▪◦]\s*(.+)")
VERBS = re.compile(r"^(?:built|developed|designed|implemented|supported|support|maintain(?:ed)?|reviewed|resolved?|investigated|configured|troubleshot|applied|explored|remediated|documented|produced|collaborat(?:ed|e)|tested|created|managed|maintain|help(?:ed)?|completed|analysed|analyzed|conducted)\b", re.I)
STOP = set("the and for with from that this your you our will have has are be been role work team working help support skills experience technology technical application applications systems product using use across including relevant development engineer engineering".split())
FOCUS = (
    (r"\b(?:cyber|cybersecurity|security|soc|grc|secops|risk|assurance)\b", "security operations, risk management and secure technology"),
    (r"\b(?:support|service desk|helpdesk|it officer|it operations|technician)\b", "solving technical problems and helping people use technology effectively"),
    (r"\b(?:ai|machine learning|ml|research|data)\b", "building and evaluating reliable software and AI systems"),
    (r"\b(?:cloud|site reliability|devops|platform|network)\b", "reliable cloud services, troubleshooting and software engineering"),
)


def clean(value):
    return " ".join(str(value).split())


def read_cv(path):
    from pypdf import PdfReader
    path = Path(path)
    if path.suffix.lower() != ".pdf" or not path.is_file() or path.stat().st_size > 10 * 1024 * 1024:
        raise ValueError("An approved, readable PDF CV under 10 MiB is required.")
    reader = PdfReader(path)
    if reader.is_encrypted or not 1 <= len(reader.pages) <= 8:
        raise ValueError("Use an unencrypted, text-based CV of up to eight pages.")
    text = "\n".join(page.extract_text() or "" for page in reader.pages)
    if len(text.strip()) < 100:
        raise ValueError("No readable CV text. Use a text-based approved PDF.")
    return text


def evidence(text):
    """Extract action statements with their work/project headings, not skills claims."""
    rows = []
    section = False
    heading = ""
    current = None
    def flush():
        if current and heading:
            sentence = clean(" ".join(current))
            if VERBS.match(sentence) and 25 <= len(sentence) <= 450:
                rows.append((heading, sentence.rstrip(".") + "."))
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            flush()
            current = None
            continue
        if line.isupper() and len(line) > 8 and "|" not in line and not BULLET.match(line):
            flush()
            current = None
            section = bool(re.search(r"\b(EXPERIENCE|PROJECTS|EMPLOYMENT|WORK HISTORY)\b", line))
            heading = ""
            continue
        if re.search(r"\|\s*\d{1,2}\s*$", line):  # page footer
            flush()
            current = None
            continue
        if not section:
            continue
        if "|" in line and not BULLET.match(line):
            flush()
            current = None
            heading = clean(line.split("|")[0])
            continue
        match = BULLET.match(line)
        if match:
            flush()
            current = [match.group(1)]
        elif current:
            current.append(line)
    flush()
    return rows


def tokens(value):
    return {w for w in re.findall(r"[a-z0-9]+(?:[+#][a-z0-9+]*)?", value.casefold()) if len(w) > 2 and w not in STOP}


def select_evidence(text, job):
    title_words = tokens(job.title)
    requirements = tokens(job.description)
    ranked = []
    for idx, (heading, statement) in enumerate(evidence(text)):
        words = tokens(heading + " " + statement)
        rank = 4 * len(words & title_words) + len(words & requirements)
        ranked.append((rank, -idx, heading, statement))
    ranked.sort(reverse=True)
    chosen = []
    for _, _, heading, statement in ranked:
        if heading not in {h for h, _ in chosen}:
            chosen.append((heading, statement))
        if len(chosen) == 2:
            break
    return chosen


def draft_letter(job, cv_text, profile):
    """Select concrete CV statements; never convert job requirements into claims."""
    title, company = clean(job.title), clean(job.company)
    if not title or not company or max(len(title), len(company)) > 200:
        raise ValueError("Unexpected employer or role title.")
    name = clean(profile.full_name)
    if not name:
        raise ValueError("Set your name in the local profile.")
    focus = next((v for pattern, v in FOCUS if re.search(pattern, title, re.I)),
                 "building dependable technology and developing my technical skills")
    qualifications = []
    if re.search(r"\bdiploma of (?:it|information technology)\s*\(cyber security\)", cv_text, re.I):
        qualifications.append("a Diploma of IT (Cyber Security)")
    if re.search(r"\b(?:bachelor of (?:it|information technology) student|current bachelor of it\s+studies)", cv_text, re.I):
        qualifications.append("ongoing Bachelor of Information Technology studies")
    if re.search(r"\bAWS Certified Solutions Architect\s*[-–—]\s*Associate\b", cv_text, re.I):
        qualifications.append("AWS Solutions Architect Associate certification")
    credential = ""
    if qualifications:
        credential = "My background includes " + ", ".join(qualifications[:-1]) + (" and " if len(qualifications)>1 else "") + qualifications[-1] + ". "
    chosen = select_evidence(cv_text, job)
    if not chosen:
        raise ValueError("No suitable experience or project statements could be extracted from the approved CV. Draft manually.")
    examples = []
    for context, statement in chosen:
        action = statement[0].lower() + statement[1:]
        action = re.sub(r"\bhands[- ]on\s+", "", action, flags=re.I)
        low = context.casefold()
        if low.startswith("freelance"):
            opening = f"Through my {context[0].lower() + context[1:]},"
        elif low.startswith("volunteer"):
            opening = "In my volunteer IT role,"
        elif re.search(r"\b(?:consultant|trainer|administrator|driver|analyst|officer|specialist)\b", context, re.I):
            opening = f"In my role as {context},"
        elif re.search(r"\b(?:lab|practice)\b", context, re.I):
            opening = f"During my {context} work,"
        else:
            opening = f"Through my {context} project,"
        examples.append(f"{opening} I {action}")
    paragraphs = [
        "Dear Hiring Team,",
        f"I am writing to apply for the {title} position at {company}. I am particularly interested in {focus}, and I would welcome the chance to bring my technical background to your team.",
        credential + examples[0],
    ]
    if len(examples) > 1:
        paragraphs.append(examples[1])
    paragraphs.extend([
        "I value careful investigation, clear communication and continued learning. I would appreciate the opportunity to discuss how my experience and projects could contribute to your team.",
        "Thank you for considering my application.",
        f"Kind regards,\n{name}",
    ])
    return "\n\n".join(paragraphs)


def filename(profile):
    return re.sub(r"[^A-Za-z0-9_-]+", "_", clean(profile.full_name)).strip("_") + "_Cover_Letter"


def write_draft(folder, profile, body):
    """Reuse one filename per applicant; atomic replacements; no employer uploads."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    stem = filename(profile)
    txt, pdf = folder / (stem + ".txt"), folder / (stem + ".pdf")
    with tempfile.TemporaryDirectory(dir=folder) as staging:
        staging = Path(staging)
        source_txt, source_pdf = staging / txt.name, staging / pdf.name
        source_txt.write_text(body + "\n", encoding="utf-8")
        style = ParagraphStyle("Cover", fontName="Helvetica", fontSize=11, leading=16)
        contents = [Paragraph(escape(p).replace("\n", "<br/>"), style) for p in body.split("\n\n")]
        story = []
        for p in contents:
            story.extend([p, Spacer(1, 12)])
        SimpleDocTemplate(str(source_pdf), pagesize=A4, leftMargin=52, rightMargin=52,
                          topMargin=54, bottomMargin=54, title="Cover letter").build(story)
        os.replace(source_pdf, pdf)
        os.replace(source_txt, txt)
    return txt, pdf
