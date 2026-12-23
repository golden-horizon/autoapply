"""Prepare one selected Greenhouse or Lever application in a visible browser.

Never clicks Submit or guesses screening answers. CVs stay on the computer
until the operator explicitly confirms preparation for the selected employer.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bot.search.direct import DirectSearcher, TOKEN, safe_url
from config.settings import AppConfig
from core.au_rules import choose_resume
from core.filter import score_job
from bot.browser import BrowserManager


PLATFORMS = {
    "greenhouse": "greenhouse.io",
    "lever": "lever.co",
}

FIELDS = {
    "greenhouse": {
        "First name": ("#first_name, input[name='first_name'], input[autocomplete='given-name']", "first_name"),
        "Last name": ("#last_name, input[name='last_name'], input[autocomplete='family-name']", "last_name"),
        "Email": ("#email, input[name='email'], input[autocomplete='email']", "email"),
        "Phone": ("#phone, input[name='phone'], input[autocomplete='tel']", "phone"),
        "LinkedIn": ("input[name='linkedin'], input[id*='linkedin' i]", "linkedin"),
    },
    "lever": {
        "Full name": ("input[name='name'], input[autocomplete='name']", "full_name"),
        "Email": ("input[name='email'], input[autocomplete='email']", "email"),
        "Phone": ("input[name='phone'], input[autocomplete='tel']", "phone"),
        "LinkedIn": ("input[name='urls[LinkedIn]']", "linkedin"),
        "Portfolio": ("input[name='urls[Portfolio]']", "portfolio"),
    },
}

def route(url, platform):
    """Accept only ordinary public ATS application routes, without query data."""
    if platform not in PLATFORMS or not safe_url(url, PLATFORMS[platform]):
        return None
    u = urlsplit(url)
    parts = u.path.strip("/").split("/")
    if platform == "greenhouse":
        if u.hostname not in ("job-boards.greenhouse.io", "boards.greenhouse.io"):
            return None
        if len(parts) != 3 or parts[1] != "jobs" or not parts[2].isdigit():
            return None
        board, job_id = parts[0], parts[2]
    else:
        if u.hostname != "jobs.lever.co" or len(parts) not in (2, 3):
            return None
        if len(parts) == 3 and parts[2] != "apply":
            return None
        board, job_id = parts[:2]
    if not TOKEN.fullmatch(board) or not TOKEN.fullmatch(job_id):
        return None
    return platform, board.casefold(), job_id


def resolve_job(cfg, url):
    for board in cfg.search_criteria.direct_boards:
        requested = route(url, board.platform)
        if not requested or requested[1] != board.token.casefold():
            continue
        for job in DirectSearcher()._board(board):
            if route(job.apply_url, board.platform) == requested:
                scored = score_job(job, cfg)
                if not scored.pass_filter:
                    raise ValueError("The job is no longer eligible under the current search rules.")
                return job, scored
        raise ValueError("The selected job was not found on the current public employer board.")
    raise ValueError("URL is not a recognised configured Greenhouse or Lever employer job.")


def profile_value(label, existing, required=True):
    if existing and existing.strip():
        return existing.strip()
    if required:
        return input(f"{label} (type locally, not in chat): ").strip()
    return ""


def safe_fill(page, selector, value):
    if not value:
        return False
    matches = page.locator(selector)
    # Never guess which of multiple visible fields is the right one.
    visible = [matches.nth(i) for i in range(matches.count()) if matches.nth(i).is_visible()]
    if len(visible) != 1:
        return False
    loc = visible[0]
    if not loc.is_enabled() or not loc.is_editable():
        return False
    existing = loc.input_value()
    if existing:
        return existing.strip() == value.strip()
    loc.fill(value, timeout=5000)
    return loc.input_value().strip() == value.strip()


def attach_cv(page, path):
    # Do not target generic file inputs, which might be cover letters or other files.
    matches = page.locator("input[type='file'][name='resume'], input[type='file'][name*='resume' i], input[type='file'][id*='resume' i]")
    if matches.count() != 1:
        return False
    loc = matches.first
    if not loc.is_enabled():
        return False
    existing = loc.evaluate("(el) => Array.from(el.files || [], f => f.name)")
    if existing:
        return existing == [path.name]
    loc.set_input_files(str(path), timeout=5000)
    return loc.evaluate("(el) => Array.from(el.files || [], f => f.name)") == [path.name]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path.home()/".autoapply"/"careerpilot-test.json")
    parser.add_argument("--url", required=True, help="URL from a matching CareerPilot scan result")
    args = parser.parse_args()
    cfg = AppConfig.model_validate_json(args.config.expanduser().read_text(encoding="utf-8-sig"))
    if cfg.bot.apply_mode != "review" or cfg.bot.allow_live_direct_submit or not cfg.profile.use_existing_resume_only:
        parser.error("Use the review-only CareerPilot preset with approved local CVs.")
    print("Checking the selected public employer job...")
    try:
        job, scored = resolve_job(cfg, args.url)
    except Exception as exc:
        parser.exit(1, f"Preparation stopped: {exc}\n")
    resume = choose_resume(job.title, cfg.profile.resume_paths)
    if not resume:
        parser.error("No approved CV for this role.")
    with resume.open("rb") as f:
        if f.read(5) != b"%PDF-":
            parser.error("The selected file is not a PDF.")
    print(f"\n{job.title.strip()} | {job.company} | {job.location}\n"
          f"Match score: {scored.score} (heuristic, not ATS or eligibility guarantee)\n"
          f"CV: {resume.name}\n"
          f"URL: {job.apply_url}\n"
          "Review the job requirements and confirm you have not already applied.")
    browser = BrowserManager(cfg)
    try:
        page = browser.get_page()
        url = job.apply_url
        if job.platform == "lever":
            parts = urlsplit(url)
            url = f"https://jobs.lever.co/{route(url, job.platform)[1]}/{route(url, job.platform)[2]}/apply"
        page.goto(url, wait_until="domcontentloaded", timeout=45000)
        print("\nRead the job in the browser. If necessary, click its Apply button yourself.")
        print("When the application form is visible, type PREPARE to fill standard contact fields and attach the selected CV. This may send your data to the employer's ATS.")
        if input("Type PREPARE (or Enter to cancel): ").strip() != "PREPARE":
            print("Cancelled; no CV or contact details entered by CareerPilot.")
            return
        if route(page.url, job.platform) != route(job.apply_url, job.platform):
            raise ValueError("Application page redirected away from the verified job. No data entered.")
        profile = cfg.profile
        first = profile_value("First name", profile.first_name)
        last = profile_value("Last name", profile.last_name)
        email = profile_value("Email", profile.email)
        phone = profile_value("Phone including country code", profile.phone_full if profile.phone else "")
        if not (first and last and email and phone):
            raise ValueError("Contact details incomplete. No data entered.")
        values = {"first_name": first, "last_name": last, "full_name": first+" "+last,
                  "email": email, "phone": phone, "linkedin": profile.linkedin_url or "",
                  "portfolio": profile.portfolio_url or ""}
        for label, (selector, key) in FIELDS[job.platform].items():
            if route(page.url, job.platform) != route(job.apply_url, job.platform):
                raise ValueError("The browser navigated away from the selected job.")
            if not values[key]:
                continue
            try:
                ok = safe_fill(page, selector, values[key])
            except Exception:
                ok = False
            print(f"{label}: {'filled' if ok else 'review manually'}")
        if route(page.url, job.platform) != route(job.apply_url, job.platform):
            raise ValueError("The browser navigated away from the selected job.")
        try:
            ok = attach_cv(page, resume)
        except Exception:
            ok = False
        print(f"CV: {'file selected (check upload status in browser)' if ok else 'attach or verify manually'}")
        print("\nNo Submit action was performed. Complete screening questions and review the application in the browser.")
        print("Submit yourself only when satisfied. CareerPilot will not submit or claim an application was sent.")
        input("Press Enter here once you have finished reviewing or submitting, to close the browser: ")
    except (KeyboardInterrupt, EOFError):
        print("\nPreparation stopped. Check the browser for any partially completed fields.")
    except Exception as exc:
        print(f"Preparation stopped: {exc}. Check the browser before retrying.")
        try:
            input("Press Enter to close the browser: ")
        except (EOFError, KeyboardInterrupt):
            pass
    finally:
        browser.close()

if __name__ == "__main__":
    main()
