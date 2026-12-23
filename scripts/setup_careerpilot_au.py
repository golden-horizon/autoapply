"""Apply a private Australian career preset to an existing AutoApply config.

No account credentials, CV contents or personal information are collected.
Run after the normal AutoApply onboarding. With no --write, this is a dry run.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config.settings import AppConfig

# Board tokens observed in employer job-board links. Not a claim that any
# company has a suitable vacancy today. Update these with other employers.
BOARDS = [
    {"platform": "greenhouse", "token": "anthropic", "company": "Anthropic"},
    {"platform": "greenhouse", "token": "firmus", "company": "Firmus Technologies"},
    {"platform": "greenhouse", "token": "zipcolimited", "company": "Zip Co Limited"},
    {"platform": "greenhouse", "token": "karbon", "company": "Karbon"},
    {"platform": "greenhouse", "token": "veeamsoftware", "company": "Veeam Software"},
    {"platform": "greenhouse", "token": "verkada", "company": "Verkada"},
    {"platform": "lever", "token": "macquarietechnologygroup", "company": "Macquarie Technology Group"},
]
TITLES = [
    "Cybersecurity Analyst", "Cyber Security Analyst", "SOC Analyst", "Security Analyst",
    "GRC Analyst", "Risk Analyst", "Security Operations Analyst", "Junior Security Engineer",
    "Cloud Security Engineer", "Cloud Engineer", "Cloud Support", "IT Support",
    "Desktop Support", "Service Desk Analyst", "Application Support", "AI Safety",
    "AI Security", "AI Research Assistant", "Research Fellow", "AI Engineer",
    "Machine Learning Engineer", "6G Research", "Software Engineering Intern",
    "Cybersecurity Intern", "Cloud Intern", "Technology Intern",
]
KEYWORDS = [
    "cybersecurity", "cyber security", "security", "cloud", "AWS", "Azure", "Python",
    "SIEM", "SOC", "GRC", "AI safety", "AI security", "machine learning",
    "networking", "Linux", "research", "6G", "technical support", "IT support",
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path.home() / ".autoapply/config.json")
    for name in ("ai-safety", "cybersecurity", "software-cloud", "it-support"):
        parser.add_argument("--" + name, type=Path, help="Existing approved PDF CV")
    parser.add_argument("--history-csv", type=Path, help="CSV with company,title columns")
    parser.add_argument("--write", action="store_true", help="Actually save a backup and update config")
    args = parser.parse_args()
    path = args.config.expanduser()
    if not path.is_file():
        parser.error("No AutoApply config found. Complete local onboarding first.")
    with path.open(encoding="utf-8") as stream:
        data = json.load(stream)
    profile = data["profile"]
    cv = dict(profile.get("resume_paths", {}))
    for key in ("ai_safety", "cybersecurity", "software_cloud", "it_support"):
        value = getattr(args, key)
        if value is not None:
            value = value.expanduser().resolve()
            if value.suffix.lower() != ".pdf" or not value.is_file():
                parser.error(f"Missing approved PDF for {key}")
            with value.open("rb") as f:
                if f.read(5) != b"%PDF-":
                    parser.error(f"Invalid PDF for {key}")
            cv[key] = str(value)
    profile.update({"resume_paths": cv, "use_existing_resume_only": True})
    criteria = data.setdefault("search_criteria", {})
    criteria.update({
        "job_titles": TITLES,
        "locations": ["Sydney", "Australia", "Remote"],
        "remote_only": False,
        "salary_min": None,
        "keywords_include": KEYWORDS,
        "keywords_exclude": [],
        "experience_levels": ["entry", "associate", "internship"],
        "strict_au_filter": True,
        "max_required_years": 2,
        "direct_boards": BOARDS,
    })
    if args.history_csv:
        with args.history_csv.open(encoding="utf-8-sig", newline="") as f:
            rows = csv.DictReader(f)
            if not rows.fieldnames or not {"company", "title"} <= set(rows.fieldnames):
                parser.error("CSV must contain company,title columns")
            existing = criteria.get("previous_applications", [])
            for row in rows:
                if row["company"].strip() and row["title"].strip():
                    existing.append({"company": row["company"].strip(), "title": row["title"].strip()})
            criteria["previous_applications"] = existing
    bot = data.setdefault("bot", {})
    bot.update({
        "enabled_platforms": ["direct"],
        "apply_mode": "review",
        "min_match_score": 70,
        "max_applications_per_day": 5,
        "delay_between_applications_seconds": 60,
        "cover_letter_enabled": True,
        "allow_live_direct_submit": False,
        "cover_letter_template": "",
        "schedule": {"enabled": False},
    })
    # Validate before any writes. Do not print the private profile or API key.
    AppConfig.model_validate(data)
    print(f"Prepared review-only preset: {len(BOARDS)} employer boards, {len(cv)} CV categories, "
          f"{len(criteria.get('previous_applications', []))} imported history entries.")
    if not args.write:
        print("Dry run: no config changed. Rerun with --write to save.")
        return
    backup = path.with_name(path.name + ".careerpilot-backup")
    if backup.exists():
        parser.error("Backup already exists. Rename it privately before another update.")
    # Private backup, atomic config replacement. Refuse to overwrite any backup.
    fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(path.read_bytes())
    temp = path.with_name(path.name + ".careerpilot-new")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    os.replace(temp, path)
    print("Saved locally. Start in discovery/review mode; do not enable unattended submission.")


if __name__ == "__main__":
    main()
