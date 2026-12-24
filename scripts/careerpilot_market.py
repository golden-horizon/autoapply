"""Import wider-market email alerts as review-only candidates."""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import careerpilot_market as market, careerpilot_tracker as tracker
from config.settings import AppConfig

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--config",type=Path,default=Path.home()/".autoapply/careerpilot-test.json")
    action=p.add_mutually_exclusive_group()
    action.add_argument("--setup",action="store_true")
    action.add_argument("--disable",action="store_true")
    p.add_argument("--days",type=int,default=14)
    p.add_argument("--max-messages",type=int,default=50)
    p.add_argument("--limit",type=int,default=30)
    p.add_argument("--include-unverified",action="store_true",help="Also show links without matching title, employer or location")
    args=p.parse_args()
    path=args.config.expanduser().resolve()
    if not path.is_file(): p.error("Configuration not found.")
    try:
        if args.setup: market.setup(path); return
        if args.disable:
            tracker.setting(path,market.ENABLED,"no")
            print("Job-alert import disabled. Existing application history retained."); return
        cfg=AppConfig.model_validate_json(path.read_text(encoding="utf-8-sig"))
        result=market.scan(path,cfg,args.days,args.max_messages)
        result["candidates"]=result["candidates"][:max(0,args.limit)]
        unverified = result.pop("unverified_links",[])
        if args.include_unverified: result["unverified_links"] = unverified[:max(0,args.limit)]
        print(json.dumps(result,indent=2,ensure_ascii=True))
        print("Email discovery only; no applications submitted. Listing availability and eligibility are unverified.",file=sys.stderr)
    except Exception as e:
        # Avoid dumping secrets or message contents in error responses.
        print(f"Market import failed ({type(e).__name__}). Check Gmail setup, network and configuration. No applications submitted.",file=sys.stderr)
        sys.exit(1)

if __name__=="__main__": main()
