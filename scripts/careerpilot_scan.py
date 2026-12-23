"""List matching public employer jobs without opening a browser or sending data."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bot.search.direct import DirectSearcher
from config.settings import AppConfig
from core.filter import score_job
from core.au_rules import choose_resume


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path.home() / ".autoapply/config.json")
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()
    cfg = AppConfig.model_validate_json(args.config.expanduser().read_text(encoding="utf-8"))
    matches = []
    seen = set()
    for job in DirectSearcher().search(cfg.search_criteria):
        result = score_job(job, cfg)
        key = (job.company.casefold(), job.title.casefold(), job.location.casefold())
        if result.pass_filter and key not in seen:
            seen.add(key)
            resume = choose_resume(job.title, cfg.profile.resume_paths)
            matches.append({
                "company": job.company, "title": job.title, "location": job.location,
                "score": result.score, "application_url": job.apply_url,
                "approved_cv_available": bool(resume),
            })
    matches.sort(key=lambda item: item["score"], reverse=True)
    print(json.dumps(matches[:max(0, args.limit)], indent=2, ensure_ascii=False))
    print(f"{len(matches)} matches; no applications submitted.", file=sys.stderr)


if __name__ == "__main__":
    main()
