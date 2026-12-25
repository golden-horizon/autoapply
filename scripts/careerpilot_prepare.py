"""Prepare one selected Greenhouse or Lever application in a visible browser.

Never clicks Submit or guesses screening answers. Confirmed local screening facts may be filled on matching questions. CVs stay on the computer
until the operator explicitly confirms preparation for the selected employer.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bot.search.direct import DirectSearcher, TOKEN, safe_url, greenhouse_job
from config.settings import AppConfig
from core import careerpilot_review as review_tools
from core.au_rules import choose_resume
from core.careerpilot_boards import active_boards
from core.careerpilot_coverletter import draft_letter, read_cv, write_draft
from core.careerpilot_screening import setup_screening, autofill_screening
from core import careerpilot_tracker as tracker
from core.filter import score_job


PLATFORMS = {
    "greenhouse": "greenhouse.io",
    "lever": "lever.co",
    "ashby": "ashbyhq.com",
}

FIELDS = {
    "greenhouse": {
        "First name": ("#first_name, input[name='first_name'], input[autocomplete='given-name']", "first_name"),
        "Last name": ("#last_name, input[name='last_name'], input[autocomplete='family-name']", "last_name"),
        "Email": ("#email, input[name='email'], input[autocomplete='email']", "email"),
        "Phone": ("#phone, input[name='phone'], input[autocomplete='tel']", "phone"),
        "LinkedIn": ("input[name='linkedin'], input[id*='linkedin' i]", "linkedin"),
        "Website": ("input[name='website'], input[id='website']", "website"),
        "Location": ("input#candidate-location, input#location, input[name='location']", "location"),
    },
    "lever": {
        "Full name": ("input[name='name'], input[autocomplete='name']", "full_name"),
        "Email": ("input[name='email'], input[autocomplete='email']", "email"),
        "Phone": ("input[name='phone'], input[autocomplete='tel']", "phone"),
        "LinkedIn": ("input[name='urls[LinkedIn]']", "linkedin"),
        "Portfolio": ("input[name='urls[Portfolio]']", "portfolio"),
    },
}

for fields in FIELDS.values():
    fields.update({
        "City": ("input[autocomplete='address-level2'], input[name='city']", "city"),
        "Postcode": ("input[autocomplete='postal-code'], input[name='postcode'], input[name='zip_code']", "postcode"),
    })


def route(url, platform):
    """Accept only ordinary public ATS application routes, without query data."""
    if platform not in PLATFORMS or not safe_url(url, PLATFORMS[platform]):
        return None
    u = urlsplit(url)
    parts = u.path.strip("/").split("/")
    if platform == "greenhouse":
        if u.hostname not in ("job-boards.greenhouse.io", "boards.greenhouse.io", "job-boards.anz.greenhouse.io", "job-boards.eu.greenhouse.io"):
            return None
        if len(parts) != 3 or parts[1] != "jobs" or not parts[2].isdigit():
            return None
        board, job_id = parts[0], parts[2]
    elif platform == "lever":
        if u.hostname != "jobs.lever.co" or len(parts) not in (2, 3):
            return None
        if len(parts) == 3 and parts[2] != "apply":
            return None
        board, job_id = parts[:2]
    else:
        if u.hostname != "jobs.ashbyhq.com" or len(parts) not in (2, 3):
            return None
        if len(parts) == 3 and parts[2] != "application":
            return None
        board, job_id = parts[:2]
    if not TOKEN.fullmatch(board) or not TOKEN.fullmatch(job_id):
        return None
    return platform, board.casefold(), job_id


def resolve_job(cfg, url, *, require_match=True):
    for board in active_boards(cfg.search_criteria):
        requested = route(url, board.platform)
        if not requested or requested[1] != board.token.casefold():
            continue
        jobs = [greenhouse_job(board, requested[2])] if board.platform == "greenhouse" else DirectSearcher()._board(board, criteria=cfg.search_criteria)
        for job in jobs:
            if route(job.apply_url, board.platform) == requested:
                scored = score_job(job, cfg)
                if require_match and not scored.pass_filter:
                    raise ValueError("The job is no longer eligible under the current search rules.")
                return job, scored
        raise ValueError("The selected job was not found on the current public employer board.")
    raise ValueError("URL is not a recognised public employer job.")


def profile_value(label, existing, required=True):
    if existing and existing.strip():
        return existing.strip()
    if required:
        return input(f"{label} (type locally, not in chat): ").strip()
    return ""


LABELS = {
    "first_name": r"First Name",
    "last_name": r"Last Name",
    "full_name": r"Full Name|Name",
    "email": r"Email(?: Address)?",
    "phone": r"Phone(?: Number)?",
    "linkedin": r"LinkedIn(?: Profile| URL| Profile URL)?",
    "portfolio": r"Portfolio(?: URL)?",
    "website": r"Website(?: URL)?",
    "location": r"Location",
    "city": r"City|Suburb|Location \(City\)",
    "postcode": r"Postal Code|Postcode|ZIP Code",
}


def equivalent(actual, expected, key):
    if key == "phone":
        # International phone inputs often add display spaces or parentheses.
        norm = lambda v: re.sub(r"[^0-9]", "", v)
        return bool(norm(expected)) and norm(actual) == norm(expected)
    return actual.strip() == expected.strip()


def visible_fields(matches):
    return [matches.nth(i) for i in range(matches.count()) if matches.nth(i).is_visible()]


def safe_fill(page, selector, value, key=""):
    if not value:
        return False
    visible = visible_fields(page.locator(selector))
    if not visible and key in LABELS:
        # Greenhouse custom questions can have numeric IDs. Only match an
        # exact standard contact label, never arbitrary screening questions.
        visible = visible_fields(page.get_by_label(
            re.compile(r"^\s*(?:" + LABELS[key] + r")\s*\*?\s*$", re.I)))
    if len(visible) != 1:
        return False
    loc = visible[0]
    if key in ("city", "postcode") and not loc.evaluate(
        """el => el.tagName === 'INPUT' && ['text','search','tel','number'].includes(el.type)
            && !/preferred|desired|work location|birth|relocation|previous/i.test(
                [el.name, el.id, el.placeholder, el.getAttribute('aria-label'),
                 ...Array.from(el.labels || [], l => l.textContent)].join(' '))"""):
        return False
    if not loc.is_enabled() or not loc.is_editable():
        return False
    existing = loc.input_value()
    if existing:
        return equivalent(existing, value, key)
    loc.fill(value, timeout=5000)
    return equivalent(loc.input_value(), value, key)


def attach_document(page, path, selector, *, accept_existing=True):
    # A modern upload control may reset/remove the native file input after
    # accepting a file. Check the exact filename rendered by the widget.
    # This is not proof that the server finished receiving the upload.
    shown = page.get_by_text(path.name, exact=True)
    if any(x.is_visible() for x in (shown.nth(i) for i in range(shown.count()))):
        return accept_existing
    matches = page.locator(selector)
    if matches.count() != 1:
        return False
    loc = matches.first
    if not loc.is_enabled():
        return False
    existing = loc.evaluate("(el) => Array.from(el.files || [], f => f.name)")
    if existing:
        return accept_existing and existing == [path.name]
    loc.set_input_files(str(path), timeout=5000)
    try:
        if loc.evaluate("(el) => Array.from(el.files || [], f => f.name)", timeout=1000) == [path.name]:
            return True
    except Exception:
        pass
    try:
        shown.first.wait_for(state="visible", timeout=6000)
        return True
    except Exception:
        return False


CV_SELECTOR = "input[type='file'][name='resume'], input[type='file'][name*='resume' i], input[type='file'][id*='resume' i]"
COVER_SELECTOR = "input[type='file'][name='cover_letter'], input[type='file'][name='coverLetter'], input[type='file'][name='coverletter'], input[type='file'][id='cover_letter']"
COVER_LABEL = re.compile(r"^\s*Cover[ -]?Letter\s*\*?\s*$", re.I)


def attach_cv(page, path):
    return attach_document(page, path, CV_SELECTOR)


def offer_cover_letter(page, cfg, job, resume):
    """Only enter a locally generated letter after separate review and approval."""
    if not cfg.bot.cover_letter_enabled:
        return
    files = page.locator(COVER_SELECTOR)
    fields = visible_fields(page.get_by_label(COVER_LABEL))
    text_fields = [f for f in fields if f.evaluate("(el) => el.tagName === 'TEXTAREA'")]
    if files.count() != 1 and len(text_fields) != 1:
        print("Cover letter: no unambiguous standard field detected (manual draft available with --cover-letter).")
        return
    try:
        body = draft_letter(job, read_cv(resume), cfg.profile)
        print("\nCOVER LETTER DRAFT — review all claims before approving:\n" + body)
        if input("\nType ATTACH to use this cover letter, or Enter to skip: ").strip() != "ATTACH":
            print("Cover letter skipped.")
            return
        if route(page.url, job.platform) != route(job.apply_url, job.platform):
            raise ValueError("Application page changed. No letter entered.")
        if files.count() == 1:
            with tempfile.TemporaryDirectory(prefix="careerpilot-letter-") as folder:
                _, pdf = write_draft(folder, cfg.profile, body)
                ok = attach_document(page, pdf, COVER_SELECTOR, accept_existing=False)
        else:
            field = text_fields[0]
            ok = field.is_enabled() and field.is_editable() and not field.input_value()
            if ok:
                field.fill(body, timeout=5000)
                ok = field.input_value() == body
        print("Cover letter: " + ("entered; check in browser" if ok else "review or attach manually"))
    except Exception as exc:
        print(f"Cover letter unavailable: {exc}. Application remains open for manual review.")


def configure_profile(path, cfg):
    """One-time local setup; preserve unrelated config and keep a backup."""
    p = cfg.profile
    print("Set your contact details locally. Press Enter to keep an existing value.")
    def prompt(label, old):
        return input(f"{label}" + (f" [{old}]" if old else "") + ": ").strip() or old
    values = {
        "first_name": prompt("First name", p.first_name),
        "last_name": prompt("Last name", p.last_name),
        "email": prompt("Email", p.email),
        "phone": prompt("Phone including country code", p.phone_full if p.phone else ""),
        "city": prompt("City", p.city),
        "zip_code": prompt("Postcode (optional)", p.zip_code),
        "state": prompt("State", p.state),
        "country": prompt("Country", p.country),
        "linkedin_url": prompt("LinkedIn URL", p.linkedin_url or ""),
        "portfolio_url": prompt("Portfolio URL (optional)", p.portfolio_url or ""),
    }
    if not all(values[k] for k in ("first_name", "last_name", "email", "phone", "city", "state", "country")):
        raise ValueError("Required contact details are missing.")
    if not re.fullmatch(r"\+?[0-9 ()-]+", values["phone"]) or not values["phone"].startswith("+"):
        raise ValueError("Use an international phone number starting with +.")
    if "@" not in values["email"]:
        raise ValueError("Email address is invalid.")
    print("These details will be stored only in your local config file. No network request is made.")
    if input("Type SAVE to confirm: ").strip() != "SAVE":
        print("Cancelled; no configuration changed.")
        return
    # Record the international phone in full to avoid duplicate country codes.
    original = path.read_bytes()
    data = json.loads(original.decode("utf-8-sig"))
    data["profile"].update(values)
    AppConfig.model_validate(data)
    backup = path.with_name(path.name + ".profile-backup-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    with backup.open("xb") as f:
        f.write(original)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
            temp = Path(f.name)
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
        if path.read_bytes() != original:
            raise ValueError("Config changed during setup. No replacement made.")
        os.replace(temp, path)
    finally:
        if temp and temp.exists():
            temp.unlink()
    print("Contact profile saved locally. Review-only mode and CV paths retained.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path.home()/".autoapply"/"careerpilot-test.json")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--url", help="URL from a matching CareerPilot scan result")
    mode.add_argument("--cover-letter", metavar="URL", help="Create a local cover letter draft and PDF for a selected employer posting (no browser or upload)")
    mode.add_argument("--setup-profile", action="store_true", help="Save contact details locally, without browser or network")
    mode.add_argument("--setup-screening", action="store_true", help="Confirm reusable screening facts locally, without employer access")
    mode.add_argument("--setup-alerts", action="store_true", help="Enable personal Gmail alerts using Windows Credential Manager")
    mode.add_argument("--test-alerts", action="store_true", help="Test configured Windows and Gmail notifications")
    mode.add_argument("--list-applications", action="store_true", help="Show local application statuses")
    mode.add_argument("--mark-submitted", metavar="URL", help="Record an application you already submitted")
    mode.add_argument("--report", action="store_true", help="Local interview and rejection statistics")
    mode.add_argument("--outcome", choices=review_tools.OUTCOMES)
    mode.add_argument("--tailor", metavar="URL", help="Draft a reordered CV locally without opening a form")
    parser.add_argument("--listing", help="Exact submitted URL for --outcome")
    parser.add_argument("--reason", choices=review_tools.REASONS, default="unknown")
    parser.add_argument("--review-cv", action="store_true", help="Offer a tailored PDF for approval before --url")
    args = parser.parse_args()
    if args.review_cv and not args.url:
        parser.error("--review-cv requires --url")
    if bool(args.listing) != bool(args.outcome):
        parser.error("Use --listing and --outcome together")
    config_path = args.config.expanduser().resolve()
    cfg = AppConfig.model_validate_json(config_path.read_text(encoding="utf-8-sig"))
    if cfg.bot.apply_mode != "review" or cfg.bot.allow_live_direct_submit or not cfg.profile.use_existing_resume_only:
        parser.error("Use the review-only CareerPilot preset with approved local CVs.")
    if args.report or args.outcome:
        try:
            print(json.dumps(review_tools.history(config_path, args.listing, args.outcome, args.reason), indent=2))
        except ValueError as exc:
            parser.error(str(exc))
        return
    if args.setup_screening:
        try:
            setup_screening(config_path)
        except (ValueError, OSError) as exc:
            parser.exit(1, f"Screening setup stopped: {exc}\n")
        return
    if args.setup_profile:
        try:
            configure_profile(config_path, cfg)
        except (ValueError, OSError) as exc:
            parser.exit(1, f"Setup stopped: {exc}\n")
        return
    if args.setup_alerts:
        try:
            tracker.setup(config_path, cfg.profile.email)
        except Exception:
            print("Email setup failed or was cancelled. Check 2-Step Verification, the app password and keyring installation.")
        try:
            tracker.desktop()
            print("Windows test notification requested.")
        except Exception:
            print("Windows test notification unavailable; check winotify and notification settings.")
        return
    if args.test_alerts:
        tracker.test(config_path)
        return
    if args.list_applications:
        rows = tracker.records(config_path)
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        print(f"{sum(row['status'] == 'incomplete' for row in rows)} incomplete; {sum(row['status'] == 'submitted' for row in rows)} confirmed submitted.")
        return
    print("Checking the selected public employer job...")
    try:
        job, scored = resolve_job(cfg, args.url or args.mark_submitted or args.cover_letter or args.tailor, require_match=bool(args.url))
    except Exception as exc:
        parser.exit(1, f"Preparation stopped: {exc}\n")
    if args.mark_submitted:
        print(f"{job.company} | {job.title}")
        if input("If you already received submission confirmation, type SUBMITTED: ").strip() == "SUBMITTED":
            tracker.record(config_path, job, "submitted")
            print("Recorded as submitted (your confirmation).")
        else:
            print("No submitted status recorded.")
        return
    if args.cover_letter:
        if tracker.status(config_path, job) == "submitted":
            parser.error("This job is already marked submitted.")
        resume = choose_resume(job.title, cfg.profile.resume_paths)
        if not resume:
            parser.error("No approved CV for this role.")
        print(f"{job.company} | {job.title} | {job.location}")
        if not scored.pass_filter:
            print(f"Review required: {scored.skip_reason}")
        try:
            body = draft_letter(job, read_cv(resume), cfg.profile)
            print("\n" + body)
            print("\nThe same draft filenames will be reused locally. No document will be sent.")
            if input("Type SAVE to save the draft PDF and editable text, or Enter to cancel: ").strip() != "SAVE":
                print("Draft not saved.")
                return
            txt, pdf = write_draft(config_path.parent / "cover-letter", cfg.profile, body)
            print(f"Draft text: {txt}\nDraft PDF: {pdf}\nReview before uploading manually.")
        except (ImportError, ValueError, OSError) as exc:
            parser.exit(1, f"Cover letter unavailable: {exc}. Install pypdf and reportlab if needed.\n")
        return
    if args.tailor:
        resume = choose_resume(job.title, cfg.profile.resume_paths)
        if not resume:
            parser.error("No approved CV for this role.")
        try:
            draft = review_tools.tailor(job, resume, config_path.parent / "cv-drafts")
        except Exception as exc:
            parser.error(f"CV unavailable: {exc}")
        print("Existing order is already optimal for the matched terms." if draft == resume else f"Review draft: {draft}")
        return
    if job.platform not in FIELDS:
        parser.error("Ashby jobs currently require manual application using the scan URL. Use --cover-letter for a local draft and --mark-submitted to record confirmation.")
    if tracker.status(config_path, job) == "submitted":
        print("Already marked submitted in your local tracker. Skipping to avoid a duplicate.")
        return
    previous = review_tools.submitted(config_path).get(review_tools.identity(job.company, job.title))
    if previous:
        print("Possible repeat of a confirmed application:", previous)
        print("New listing:", job.apply_url)
        if input("Type DISTINCT only after checking this is a different vacancy: ").strip() != "DISTINCT":
            return
    tracker.record(config_path, job, "new")
    resume = choose_resume(job.title, cfg.profile.resume_paths)
    if not resume:
        parser.error("No approved CV for this role.")
    if args.review_cv:
        try:
            draft = review_tools.tailor(job, resume, config_path.parent / "cv-drafts")
        except Exception as exc:
            parser.error(f"CV unavailable: {exc}")
        if draft != resume:
            print(f"Review the PDF for {job.company} / {job.title}: {draft}")
            if input("Type APPROVE to use this draft or Enter to cancel: ").strip() != "APPROVE":
                return
            resume = draft
        else:
            print("Keeping the approved CV. No change in skill order.")
    with resume.open("rb") as f:
        if f.read(5) != b"%PDF-":
            parser.error("The selected file is not a PDF.")
    print(f"\n{job.title.strip()} | {job.company} | {job.location}\n"
          f"Match score: {scored.score} (heuristic, not ATS or eligibility guarantee)\n"
          f"CV: {resume.name}\n"
          f"URL: {job.apply_url}\n"
          "Review the job requirements and confirm you have not already applied.")
    from bot.browser import BrowserManager
    browser = BrowserManager(cfg)
    preparing = False
    try:
        page = browser.get_page()
        url = job.apply_url
        if job.platform == "lever":
            parts = urlsplit(url)
            url = f"https://jobs.lever.co/{route(url, job.platform)[1]}/{route(url, job.platform)[2]}/apply"
        page.goto(url, wait_until="domcontentloaded", timeout=45000)
        print("\nRead the job in the browser. If necessary, click its Apply button yourself.")
        print("When the application form is visible, type PREPARE to fill standard contact fields, confirmed screening answers and attach the selected CV. This may send your data to the employer's ATS.")
        if input("Type PREPARE (or Enter to cancel): ").strip() != "PREPARE":
            print("Cancelled; no CV or contact details entered by CareerPilot.")
            return
        if route(page.url, job.platform) != route(job.apply_url, job.platform):
            raise ValueError("Application page redirected away from the verified job. No data entered.")
        tracker.record(config_path, job, "incomplete")
        preparing = True
        profile = cfg.profile
        first = profile_value("First name", profile.first_name)
        last = profile_value("Last name", profile.last_name)
        email = profile_value("Email", profile.email)
        phone = profile_value("Phone including country code", profile.phone_full if profile.phone else "")
        if not (first and last and email and phone):
            raise ValueError("Contact details incomplete. No data entered.")
        values = {"first_name": first, "last_name": last, "full_name": first+" "+last,
                  "email": email, "phone": phone, "linkedin": profile.linkedin_url or "",
                  "portfolio": profile.portfolio_url or "", "website": profile.portfolio_url or "", "location": profile.location}
        values.update(city=profile.city, postcode=profile.zip_code)
        for label, (selector, key) in FIELDS[job.platform].items():
            if route(page.url, job.platform) != route(job.apply_url, job.platform):
                raise ValueError("The browser navigated away from the selected job.")
            if not values[key]:
                continue
            try:
                ok = safe_fill(page, selector, values[key], key)
            except Exception:
                ok = False
            if label == "Location" and ok:
                print("Location: entered (select the correct suggestion if required)")
            else:
                print(f"{label}: {'filled' if ok else 'review manually'}")
        if route(page.url, job.platform) != route(job.apply_url, job.platform):
            raise ValueError("The browser navigated away from the selected job.")
        try:
            ok = attach_document(page, resume, CV_SELECTOR, accept_existing=not args.review_cv)
        except Exception:
            ok = False
        print(f"CV: {'file selected (check upload status in browser)' if ok else 'attach or verify manually'}")
        autofill_screening(page, config_path, lambda: route(page.url, job.platform) == route(job.apply_url, job.platform))
        offer_cover_letter(page, cfg, job, resume)
        print("\nNo Submit action was performed. Complete screening questions and review the application in the browser.")
        print("Submit yourself only when satisfied. CareerPilot will not submit or claim an application was sent.")
        tracker.notify(config_path, job)
        print("After reviewing: type SUBMITTED only if the employer confirmed receipt; SKIP if you no longer want this role; or Enter to keep it incomplete.")
        outcome = input("Application status: ").strip().upper()
        if outcome == "SUBMITTED":
            tracker.record(config_path, job, "submitted")
            print("Recorded as submitted (your confirmation).")
        elif outcome == "SKIP":
            tracker.record(config_path, job, "skipped")
            print("Recorded as skipped.")
        else:
            print("Application remains incomplete in your local tracker.")
    except (KeyboardInterrupt, EOFError):
        print("\nPreparation stopped. Check the browser for any partially completed fields.")
        if preparing:
            tracker.notify(config_path, job)
    except Exception as exc:
        print(f"Preparation stopped: {exc}. Check the browser before retrying.")
        if preparing:
            tracker.notify(config_path, job)
        elif tracker.status(config_path, job) != "incomplete":
            tracker.record(config_path, job, "failed")
        try:
            input("Press Enter to close the browser: ")
        except (EOFError, KeyboardInterrupt):
            pass
    finally:
        browser.close()

if __name__ == "__main__":
    main()

