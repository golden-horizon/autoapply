from types import SimpleNamespace
from unittest.mock import patch

from bot.search.base import RawJob
from bot.search.direct import DirectSearcher, safe_url, plain
from config.settings import DirectBoard, BotConfig, SearchCriteria
from core.au_rules import rejection_reason, choose_resume, previously_applied
from core.filter import score_job


def job(title="Junior Cybersecurity Analyst", location="Sydney, Australia", description="AWS Python cybersecurity SIEM security"):
    return RawJob(title, "Example", location, None, description,
                  "https://job-boards.greenhouse.io/example/jobs/123", "greenhouse", "example:123", None)


def test_greenhouse_public_api_normalisation():
    b = DirectBoard(platform="greenhouse", token="example", company="Example")
    data = {"jobs": [
        {"id": 123, "title": "Cybersecurity Analyst", "absolute_url": "https://job-boards.greenhouse.io/example/jobs/123",
         "location": {"name": "Sydney, Australia"}, "content": "&lt;p&gt;Python &amp; AWS&lt;/p&gt;"},
        {"id": 124, "title": "Suspicious", "absolute_url": "https://greenhouse.io.attacker.invalid/124"},
    ]}
    with patch("bot.search.direct.fetch_json", return_value=data) as fetch:
        results = list(DirectSearcher().search(SearchCriteria(job_titles=[], locations=[], direct_boards=[b])))
    assert len(results) == 1
    assert results[0].external_id == "example:123"
    assert results[0].description == "Python & AWS"
    assert fetch.call_args.args[0] == "https://boards-api.greenhouse.io/v1/boards/example/jobs"


def test_lever_public_api_normalisation():
    b = DirectBoard(platform="lever", token="example", company="Example")
    data = [{"id": "x", "text": "Cloud Engineer", "applyUrl": "https://jobs.lever.co/example/x/apply",
             "categories": {"location": "Australia"}, "workplaceType": "remote",
             "descriptionPlain": "Cloud", "lists": [{"text": "Requirements", "content": "<li>Python</li>"}]}]
    with patch("bot.search.direct.fetch_json", return_value=data):
        results = list(DirectSearcher()._board(b))
    assert results[0].location == "Remote — Australia"
    assert "Python" in results[0].description


def test_ashby_only_listed_jobs():
    b = DirectBoard(platform="ashby", token="example", company="Example")
    base = {"title": "AI Security Intern", "jobUrl": "https://jobs.ashbyhq.com/example/123",
            "applyUrl": "https://jobs.ashbyhq.com/example/123/application", "location": "Sydney"}
    with patch("bot.search.direct.fetch_json", return_value={"jobs": [{**base, "isListed": True},
                                                                    {**base, "isListed": False}]}):
        assert len(list(DirectSearcher()._board(b))) == 1


def test_unsafe_urls_and_html_removed():
    assert not safe_url("https://ashbyhq.com.evil.invalid/job", "ashbyhq.com")
    assert not safe_url("https://user:pass@jobs.ashbyhq.com/x", "ashbyhq.com")
    assert not safe_url("http://jobs.ashbyhq.com/x", "ashbyhq.com")
    assert not safe_url("https://jobs.ashbyhq.com:444/x", "ashbyhq.com")
    assert plain("<p>Good<script>alert(1)</script></p>") == "Good"


def test_eligibility_and_remote_geography():
    assert rejection_reason(job(), 2) is None
    assert rejection_reason(job(title="Senior Cybersecurity Analyst"), 2)
    assert rejection_reason(job(location="Remote (United States)"), 2)
    assert rejection_reason(job(location="Remote — Australia"), 2) is None
    assert rejection_reason(job(location="Melbourne, Australia"), 2)
    assert rejection_reason(job(description="Minimum 5 years experience"), 2)
    assert rejection_reason(job(description="Preferred: 5+ years of experience"), 2) is None
    assert rejection_reason(job(description="Must currently hold NV1 clearance"), 2)
    assert rejection_reason(job(description="Unpaid position"), 2)


def test_local_cv_selection(tmp_path):
    first = tmp_path / "security.pdf"
    second = tmp_path / "research.pdf"
    first.write_bytes(b"%PDF")
    second.write_bytes(b"%PDF")
    paths = {"cybersecurity": str(first), "ai_safety": str(second)}
    assert choose_resume("Cybersecurity Analyst", paths) == first
    assert choose_resume("AI Safety Research Fellow", paths) == second
    assert choose_resume("IT Support Officer", paths) is None
    assert choose_resume("Cloud Engineer", {"software_cloud": str(tmp_path / "missing.pdf")}) is None


def test_history_and_scoring():
    cfg = SimpleNamespace(
        search_criteria=SearchCriteria(job_titles=["Junior Cybersecurity Analyst"], locations=["Sydney", "Remote"],
                                       keywords_include=["AWS", "Python", "cybersecurity", "SIEM", "security"],
                                       strict_au_filter=True, max_required_years=2,
                                       previous_applications=[{"company": "Example", "title": "Junior Cybersecurity Analyst"}]),
        bot=BotConfig(min_match_score=70), company_blacklist=[],
    )
    assert previously_applied(job(), cfg.search_criteria.previous_applications)
    assert not score_job(job(), cfg).pass_filter
    cfg.search_criteria.previous_applications = []
    assert score_job(job(), cfg).pass_filter
    assert not score_job(job(location="Remote (USA)"), cfg).pass_filter
    assert BotConfig().apply_mode == "review"
