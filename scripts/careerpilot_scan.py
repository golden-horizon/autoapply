"""List matching public employer jobs without opening a browser or sending data."""
from __future__ import annotations

import argparse
from collections import Counter
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bot.search.direct import DirectSearcher
from config.settings import AppConfig
from core import careerpilot_review as review_tools
from core.filter import score_job
from core.au_rules import choose_resume, matched_keywords
from core import careerpilot_tracker as tracker


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path.home() / ".autoapply/config.json")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--audit", action="store_true", help="Show board coverage and rejection reasons")
    parser.add_argument("--configured-only", action="store_true", help="Compare using only the originally configured boards")
    parser.add_argument("--include-review", action="store_true", help="Also list below-threshold roles that passed all hard filters")
    parser.add_argument("--include-market", action="store_true", help="Include opted-in Gmail job-alert candidates separately")
    args = parser.parse_args()
    config_path = args.config.expanduser().resolve()
    cfg = AppConfig.model_validate_json(config_path.read_text(encoding="utf-8-sig"))
    prior = review_tools.submitted(config_path)
    matches = []
    seen = set()
    reasons = Counter()
    discovered = 0
    searcher = DirectSearcher()
    for job in searcher.search(cfg.search_criteria, configured_only=args.configured_only):
        discovered += 1
        result = score_job(job, cfg)
        # Never treat a hard rejection as an eligible review candidate.
        borderline = not result.pass_filter and result.score > 0 and (result.skip_reason or "").startswith("Score ")
        if not result.pass_filter and not (args.include_review and borderline):
            reasons[result.skip_reason or "Not matched"] += 1
            continue
        key = (job.platform, job.external_id)
        if key in seen:
            reasons["Duplicate listing"] += 1
            continue
        seen.add(key)
        row = tracker.record(config_path, job, "new")
        if row["status"] in ("submitted", "skipped"):
            reasons["Already " + row["status"]] += 1
            continue
        resume = choose_resume(job.title, cfg.profile.resume_paths)
        evidence = review_tools.assess(job, resume)
        prior_url = prior.get(review_tools.identity(job.company, job.title))
        item = {
            "priority": max(0, min(100, result.score + evidence["adjustment"])),
            "evidence": evidence,
            "company": job.company, "title": job.title.strip(), "location": job.location,
            "score": result.score, "application_url": job.apply_url,
            "approved_cv_available": bool(resume),
            "application_status": row["status"],
            "selected_cv": resume.name if resume else None,
            "application_mode": "manual review" if borderline or job.platform == "ashby" else "prepare for review",
        }
        if prior_url:
            item["possible_repeat_of"] = prior_url
            item["application_mode"] = "manual review"
        if borderline:
            item["review_reason"] = result.skip_reason
        if args.audit:
            item["matched_keywords"] = matched_keywords(job, cfg.search_criteria.keywords_include)
        matches.append(item)
    matches.sort(key=lambda item: ("possible_repeat_of" not in item, "review_reason" not in item, item["priority"], item["score"], item["company"], item["title"]), reverse=True)
    if args.include_market:
        from core import careerpilot_market as market
        direct = matches[:max(0, args.limit)]
        try:
            market_result = market.scan(config_path, cfg, direct=matches)
            market_result["candidates"] = market_result["candidates"][:max(0, args.limit)]
            market_result.pop("unverified_links", None)
        except Exception as exc:
            market_result = {"error": type(exc).__name__,
                             "message": "Email import unavailable; check configuration or run careerpilot_market.py --setup."}
        total = len(matches) + market_result["candidate_count"] if "candidate_count" in market_result else None
        print(json.dumps({"combined_shortlist_count": total, "direct_matches": direct,
                          "market_alerts": market_result}, indent=2, ensure_ascii=True))
    else:
        print(json.dumps(matches[:max(0, args.limit)], indent=2, ensure_ascii=False))
    print(f"{len(matches)} direct matches; no applications submitted.", file=sys.stderr)
    stats = searcher.board_stats
    ok = sum(row["status"] == "ok" for row in stats)
    print(f"Board coverage: {ok}/{len(stats)} fully read; {discovered} public listings examined.", file=sys.stderr)
    if ok < len(stats):
        print("Search incomplete: one or more sources failed or returned partial results.", file=sys.stderr)
    if args.audit:
        print("Board audit:", file=sys.stderr)
        for board in sorted(stats, key=lambda row: row["company"].casefold()):
            print(f"  {board['company']} ({board['platform']}): {board['jobs']} listings; {board['status']}", file=sys.stderr)
        failed_details = sum(board.get("details_failed", 0) for board in stats)
        if failed_details:
            print(f"  {failed_details} additional candidate descriptions unavailable; not treated as matches.", file=sys.stderr)
        print("Exclusion summary:", file=sys.stderr)
        for reason, count in reasons.most_common():
            print(f"  {count}: {reason}", file=sys.stderr)
        print(f"  {sum('review_reason' in item for item in matches)} below-threshold matches shown for manual review.", file=sys.stderr)


if __name__ == "__main__":
    main()
