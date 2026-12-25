"""Prepare a local application folder from an opted-in SEEK or Indeed alert."""
from __future__ import annotations
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import webbrowser

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config.settings import AppConfig
from core import careerpilot_review as review_tools
from core import careerpilot_market as market, careerpilot_tracker as tracker
from core.au_rules import choose_resume
from core.careerpilot_coverletter import read_cv, draft_letter, write_draft
from core.careerpilot_screening import load_screening

def select_rows(rows, term):
    term = term.strip().casefold()
    return [r for r in rows if r.get("portal") in ("SEEK","Indeed") and r.get("details_complete")
            and term in (r["company"]+" "+r["title"]+" "+r["application_url"]).casefold()]

def job_from_row(row):
    link = market.canonical(row["application_url"])
    if not link or link[0] not in ("SEEK","Indeed") or link[0]!=row["portal"] or not row["details_complete"]:
        raise ValueError("Unrecognised or incomplete alert.")
    portal,url = link
    identifier = url.rsplit("/" if portal=="SEEK" else "=",1)[1]
    return SimpleNamespace(title=row["title"],company=row["company"],location=row["location"],
                           description=row.get("excerpt",""),apply_url=url,
                           platform=portal.lower(),external_id=identifier)

def prepare(config,profile,job):
    if tracker.status(config, job) in ("submitted","skipped"):
        raise ValueError("Already submitted or skipped in the local tracker.")
    if review_tools.identity(job.company, job.title) in review_tools.submitted(config):
        raise ValueError("Possible repeat of a submitted role. Compare the vacancy IDs manually.")
    cv = choose_resume(job.title,profile.resume_paths)
    if not cv:
        raise ValueError("No approved CV for this job.")
    letter = draft_letter(job,read_cv(cv),profile)
    # A numeric ID or hex key from canonical(), never a title or email-derived path.
    root = config.parent / "applications" / (job.platform+"-"+job.external_id)
    root.mkdir(parents=True,exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="draft-",dir=root))
    try:
        resume = folder / cv.name
        shutil.copyfile(cv,resume)
        txt,pdf = write_draft(folder,profile,letter)
    except Exception:
        shutil.rmtree(folder,ignore_errors=True)
        raise
    return resume,txt,pdf

def copy_text(text):
    if sys.platform != "win32":
        print("Clipboard commands require Windows.")
        return
    # No interpolated command strings or shell evaluation.
    subprocess.run([str(Path(os.environ["SystemRoot"])/"System32"/"clip.exe")],
                   input=text.encode("utf-16le"),check=True,timeout=5)
    print("Copied to the Windows clipboard.")

def review(config,profile,job,files):
    cv,txt,pdf=files
    print("Draft based on approved CV evidence and the available job text. Check the full job requirements and review before uploading.")
    print(txt.read_text(encoding="utf-8"))
    print("Application folder:",cv.parent)
    print("Listing:",job.apply_url)
    print("OPEN opens the listing and folder. No automatic uploads or submissions.")
    print("Copy commands: LETTER, CVPATH, PDFPATH, EMAIL, PHONE, LINKEDIN, WEBSITE.")
    print("Saved answers: RIGHTS, CURRENT, PAST, BIRTH. Only copy the answer to the matching question.")
    print("Clipboard history or sync may retain copied details.")
    print("Use LATER to record incomplete and request alerts, SKIP to dismiss, or SUBMITTED after employer confirmation.")
    print("Press Enter to leave without changing your application status.")
    while True:
        cmd=input("Action: ").strip().upper()
        if not cmd: return
        if cmd=="OPEN":
            if job.platform=="seek" and sys.platform=="win32":
                from core.careerpilot_seek import launch
                launch(config,job)
                print("Check your SEEK account before sharing documents.")
            elif not webbrowser.open(job.apply_url): print("Open the listing URL above.")
            if sys.platform=="win32": os.startfile(str(cv.parent))
        elif cmd=="LATER":
            tracker.notify(config,job)
            return
        elif cmd in ("SKIP","SUBMITTED"):
            tracker.record(config,job,"submitted" if cmd=="SUBMITTED" else "skipped")
            print("Recorded locally:",tracker.status(config,job))
            return
        else:
            fields={"RIGHTS":"au_work_rights","CURRENT":"current_citizenships",
                    "PAST":"past_citizenships","BIRTH":"birth_country"}
            if cmd in fields:
                value=load_screening(config).get(fields[cmd])
                if isinstance(value,list): value=", ".join(value) if value else "None"
            else:
                value={"LETTER":txt.read_text(encoding="utf-8"),"CVPATH":str(cv),"PDFPATH":str(pdf),
                       "EMAIL":profile.email,"PHONE":profile.phone_full,"LINKEDIN":profile.linkedin_url,
                       "WEBSITE":profile.portfolio_url}.get(cmd)
            if value: copy_text(value)
            else: print("Unknown command or value not configured.")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--config",type=Path,default=Path.home()/".autoapply/careerpilot-test.json")
    p.add_argument("--find",default="",help="Part of the employer name, title or listing URL")
    p.add_argument("--days",type=int,default=14)
    p.add_argument("--description",type=Path,help="UTF-8 text file with the full job description for one selected role")
    p.add_argument("--paste-description",action="store_true",help="Paste full job text locally, ending with DONE on its own line")
    p.add_argument("--seek",action="store_true",help="Use the Windows SEEK document and screening panel")
    args=p.parse_args()
    if args.seek and sys.platform!="win32": p.error("The SEEK panel requires Windows.")
    if args.description and args.paste_description: p.error("Choose one description source.")
    config=args.config.expanduser().resolve()
    try:
        cfg=AppConfig.model_validate_json(config.read_text(encoding="utf-8-sig"))
    except (OSError,ValueError):
        p.error("Check your local config path and format.")
    if cfg.bot.apply_mode!="review" or cfg.bot.allow_live_direct_submit or not cfg.profile.use_existing_resume_only:
        p.error("Use the CareerPilot review profile with approved CVs.")
    print("Checking recent job alerts...")
    try:
        result=market.scan(config,cfg,days=args.days,max_messages=100,with_excerpts=True)
    except Exception as exc:
        p.exit(1,f"Import unavailable ({type(exc).__name__}). Check Gmail setup and connection.\n")
    rows=select_rows(result["candidates"],args.find)
    if args.seek:
        rows=[r for r in rows if r["portal"]=="SEEK"]
    if not rows:
        print("No matching SEEK or Indeed alert in this scan. Try without --find or use --days 30.")
        return
    for i,row in enumerate(rows,1):
        print(f"{i}. {row['company']} | {row['title']} | {row['location']} | {row['portal']}")
    if len(rows)==1:
        row=rows[0]
    else:
        index=input("Choose a number or press Enter to cancel: ").strip()
        if not index: return
        if not index.isdecimal() or not 1<=int(index)<=len(rows): p.error("Invalid selection.")
        row=rows[int(index)-1]
    job=job_from_row(row)
    if row.get("possible_duplicates"):
        print("Related listings found. Check you have not already applied:")
        for other in row["possible_duplicates"]: print(other["application_url"])
    if args.description or args.paste_description:
        if args.description:
            if args.description.stat().st_size>300000: p.error("Description too large.")
            description=args.description.read_text(encoding="utf-8-sig")
        else:
            print("Paste the job description, then type DONE on a separate line.")
            lines=[]
            while True:
                line=input()
                if line.strip()=="DONE": break
                lines.append(line)
            description="\n".join(lines)
        if not 60<=len(description.strip())<=100000: p.error("Check the length of the supplied description.")
        job.description=description.strip()
        print("Using your supplied job description.")
    else:
        print("Using the email excerpt only. For full text use --paste-description.")
    if "lead auditor" in job.description.casefold():
        print("Check Lead Auditor training requirements before applying. No audit qualification is assumed.")
    files=prepare(config,cfg.profile,job)
    if args.seek:
        from core.careerpilot_seek import panel
        panel(config,cfg.profile,job,files)
    else:
        review(config,cfg.profile,job,files)

if __name__=="__main__":
    try: main()
    except (KeyboardInterrupt,EOFError): print("Stopped.")
    except (ValueError,OSError,RuntimeError,subprocess.SubprocessError) as exc:
        sys.exit(f"Preparation stopped: {exc}")
