from types import SimpleNamespace
from unittest.mock import patch

from bot.search.base import RawJob
from bot.search.direct import DirectSearcher, safe_url, plain
from config.settings import DirectBoard, BotConfig, SearchCriteria
from core.au_rules import rejection_reason, choose_resume, previously_applied, title_match_score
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

def test_live_scan_false_positives_are_rejected():
    cfg = SimpleNamespace(
        search_criteria=SearchCriteria(
            job_titles=["IT Support", "Cybersecurity Analyst", "AI Research Assistant", "AI Engineer", "Cloud Engineer"],
            locations=["Sydney", "Remote"], keywords_include=["AWS", "Python", "security", "cybersecurity", "AI", "research"],
            strict_au_filter=True, max_required_years=2,
        ),
        bot=BotConfig(min_match_score=70), company_blacklist=[],
    )
    assert not score_job(job(title="CTO - Security and Infrastructure"), cfg).pass_filter
    assert not score_job(job(title="Regional Research Economist, Economic Research"), cfg).pass_filter
    assert not score_job(job(title="Mechanical Engineer"), cfg).pass_filter
    assert score_job(job(title="Technical Support Engineer"), cfg).pass_filter
    assert score_job(job(title="Product Support Specialist"), cfg).pass_filter
    assert score_job(job(title="DevSecOps Engineer"), cfg).pass_filter
    assert title_match_score("Regional Research Economist", cfg.search_criteria.job_titles) == 0
    assert title_match_score("Cloud Engineer", cfg.search_criteria.job_titles) == 35


def test_real_world_experience_and_graduate_patterns():
    assert rejection_reason(job(description="Have 5-7+ years of hands-on IT support experience, ideally in a fast-paced environment"), 2)
    assert rejection_reason(job(description="5+ years in software engineering, DevOps or platform engineering"), 2)
    assert rejection_reason(job(description="Typically 3–5 years’ experience in cyber security operations"), 2)
    assert rejection_reason(job(description="3 years of professional experience"), 2)
    assert rejection_reason(job(description="2 years of experience"), 2) is None
    assert rejection_reason(job(description="Preferred: 5+ years of experience"), 2) is None
    assert rejection_reason(job(description="Preferred qualifications:\n5+ years of experience"), 2) is None
    assert rejection_reason(job(title="2026 Cloud Networking and Cyber Graduate Program", description="You are a final year university student or recent graduate"), 2)
    assert rejection_reason(job(title="Cybersecurity Intern", description="Currently pursuing a degree"), 2) is None


def test_cv_selection_for_support_and_devsecops(tmp_path):
    support = tmp_path / "support.pdf"
    cyber = tmp_path / "cyber.pdf"
    support.write_bytes(b"%PDF")
    cyber.write_bytes(b"%PDF")
    paths = {"it_support": str(support), "cybersecurity": str(cyber)}
    assert choose_resume("Technical Support Engineer", paths) == support
    assert choose_resume("Product Support Specialist", paths) == support
    assert choose_resume("DevSecOps Engineer", paths) == cyber



def test_curated_boards_preserve_config_and_legacy():
    from core.careerpilot_boards import active_boards, AU_EXPANSION
    configured = DirectBoard(platform="ashby", token="SUPABASE", company="Configured name")
    cfg = SearchCriteria(job_titles=[], locations=[], direct_boards=[configured], strict_au_filter=True)
    result = active_boards(cfg)
    assert len(result) == len(AU_EXPANSION)
    assert result[0] == configured
    assert len(cfg.direct_boards) == 1
    assert active_boards(cfg, configured_only=True) == [configured]
    cfg.strict_au_filter = False
    assert active_boards(cfg) == [configured]


def test_extended_title_matching():
    targets = ["IT Support", "Security Analyst", "Cloud Engineer", "Software Engineering Intern", "GRC Analyst"]
    for title in ("IT Operations Analyst", "Support Officer, IT", "IT Officer", "SecOps Engineer", "Graduate Software Engineer",
                  "GRC Specialist", "Forward Deployed Engineer Intern", "Cloud Support Engineer"):
        assert title_match_score(title, targets) > 0, title
    for title in ("Marketing Operations Analyst", "Mechanical Engineer", "Sales Associate"):
        assert title_match_score(title, targets) == 0, title
    assert rejection_reason(job(title="Physical Security Analyst"), 2)
    assert rejection_reason(job(title="Staff Engineer, Cyber Security"), 2)


def test_precise_keywords_and_new_score():
    from core.au_rules import matched_keywords
    assert matched_keywords(job(title="Technical Support Engineer", description="Maintain social connections."), ["AI", "SOC"]) == []
    assert len(matched_keywords(job(), ["security", "cybersecurity", "AWS"])) == 2
    cfg = SimpleNamespace(search_criteria=SearchCriteria(job_titles=["IT Support"], locations=["Sydney"],
                strict_au_filter=True, keywords_include=["AWS", "Python", "Linux", "networking"]),
                bot=BotConfig(min_match_score=70), company_blacklist=[])
    weak = score_job(job(title="Technical Support Engineer", description="Maintain records."), cfg)
    strong = score_job(job(title="Technical Support Engineer", description="AWS Python Linux networking, 1 year of experience"), cfg)
    assert 0 < weak.score < 70
    assert strong.score > weak.score and strong.pass_filter


def test_board_failures_report_partial_coverage():
    a = DirectBoard(platform="greenhouse", token="alpha", company="Alpha")
    b = DirectBoard(platform="greenhouse", token="beta", company="Beta")
    def read(board):
        if board.token == "alpha":
            yield job()
            raise TimeoutError("Mock timeout after partial results")
        raise TimeoutError("Mock timeout")
    searcher = DirectSearcher()
    with patch.object(searcher, "_board", side_effect=read):
        results = list(searcher.search(SearchCriteria(job_titles=[], locations=[], direct_boards=[a,b])))
    assert len(results) == 1
    stats = {row["company"]: row for row in searcher.board_stats}
    assert stats["Alpha"]["status"] == "partial" and stats["Alpha"]["jobs"] == 1
    assert stats["Beta"]["status"] == "error" and stats["Beta"]["jobs"] == 0


def test_bad_board_payload_not_reported_as_success():
    b = DirectBoard(platform="greenhouse", token="example", company="Example")
    s = DirectSearcher()
    with patch("bot.search.direct.fetch_json", return_value={"error": "unexpected response"}):
        assert list(s.search(SearchCriteria(job_titles=[], locations=[], direct_boards=[b]))) == []
    assert s.board_stats[0]["status"] == "error"


def test_staff_ml_and_level_three_titles_excluded():
    assert rejection_reason(job(title="Staff Machine Learning Engineer (Platform)"), 2) == "Senior or managerial title"
    assert rejection_reason(job(title="Staff Applied AI Research Scientist"), 2) == "Senior or managerial title"
    assert rejection_reason(job(title="Security Engineer III"), 2) == "Senior or managerial title"
    assert rejection_reason(job(title="Graduate Site Reliability Engineer"), 2) is None
    assert rejection_reason(job(title="Support Analyst I - Level 3 Support"), 2) is None


def test_greenhouse_compact_scan_and_detail_validation():
    from bot.search.direct import greenhouse_job
    board = DirectBoard(platform="greenhouse", token="example", company="Example")
    criteria = SearchCriteria(job_titles=["IT Support"], locations=["Sydney"], direct_boards=[board], strict_au_filter=True, max_required_years=2)
    def listed(id, title, location):
        return {"id": id, "title": title, "absolute_url": f"https://job-boards.greenhouse.io/example/jobs/{id}", "location": {"name": location}}
    target = listed(10, "Technical Support Engineer", "Sydney")
    overseas = listed(11, "Technical Support Engineer", "New York")
    senior = listed(12, "Staff IT Support Engineer", "Sydney")
    no_match = listed(13, "Marketing Assistant", "Sydney")
    with patch("bot.search.direct.fetch_json", side_effect=[{"jobs": [target, overseas, senior, no_match]}, {**target, "content": "<p>Python and AWS</p>"}]) as fetch, patch("bot.search.direct.time.sleep"):
        results = list(DirectSearcher().search(criteria, configured_only=True))
    assert len(results) == 4
    assert results[0].description == "Python and AWS"
    assert fetch.call_count == 2
    assert fetch.call_args_list[0].args[1] == {"content": "false"}
    assert fetch.call_args_list[1].args[0].endswith("/jobs/10")
    with patch("bot.search.direct.fetch_json", return_value={**target, "id": 20}):
        try:
            greenhouse_job(board, 10)
            assert False, "Mismatched ID was accepted"
        except ValueError:
            pass


def test_failed_greenhouse_detail_is_not_a_match():
    board = DirectBoard(platform="greenhouse", token="example", company="Example")
    criteria = SearchCriteria(job_titles=["IT Support"], locations=["Sydney"], direct_boards=[board], strict_au_filter=True)
    def listed(id, title):
        return {"id": id, "title": title, "absolute_url": f"https://job-boards.greenhouse.io/example/jobs/{id}", "location": {"name": "Sydney"}}
    target, other = listed(1,"Technical Support Engineer"), listed(2,"Marketing Assistant")
    scanner = DirectSearcher()
    with patch("bot.search.direct.fetch_json", side_effect=[{"jobs": [target,other]}, TimeoutError("detail timeout")]), patch("bot.search.direct.time.sleep"):
        results = list(scanner.search(criteria, configured_only=True))
    assert len(results) == 1 and results[0].title == "Marketing Assistant"
    assert scanner.board_stats[0]["status"] == "partial"
    assert scanner.board_stats[0]["details_failed"] == 1


def test_fetch_retries_timeout_and_decodes_gzip():
    import gzip
    import json
    from unittest.mock import MagicMock
    from bot.search.direct import fetch_json
    response = MagicMock()
    response.__enter__.return_value = response
    response.status = 200
    response.headers = {"Content-Encoding": "gzip"}
    response.read.return_value = gzip.compress(json.dumps({"jobs": []}).encode())
    opener = MagicMock()
    opener.open.side_effect = [TimeoutError("timeout"), response]
    with patch("bot.search.direct.build_opener", return_value=opener), patch("bot.search.direct.time.sleep") as sleep:
        assert fetch_json("https://api.example.invalid/jobs") == {"jobs": []}
    assert opener.open.call_count == 2 and sleep.call_count == 1
    assert opener.open.call_args.kwargs["timeout"] == 45


def test_no_retry_rate_limit_or_oversize_decoded():
    import gzip
    from urllib.error import HTTPError
    from unittest.mock import MagicMock
    from bot.search.direct import fetch_json
    url = "https://api.example.invalid/jobs"
    opener = MagicMock()
    opener.open.side_effect = HTTPError(url, 429, "rate limit", None, None)
    with patch("bot.search.direct.build_opener", return_value=opener), patch("bot.search.direct.time.sleep") as sleep:
        try:
            fetch_json(url)
            assert False, "rate limit ignored"
        except HTTPError:
            pass
    assert opener.open.call_count == 1 and sleep.call_count == 0
    response = MagicMock()
    response.__enter__.return_value = response
    response.status = 200
    response.headers = {"Content-Encoding": "gzip"}
    response.read.return_value = gzip.compress(b"a" * 2048)
    opener = MagicMock()
    opener.open.return_value = response
    with patch("bot.search.direct.build_opener", return_value=opener), patch("bot.search.direct.MAX_RESPONSE_BYTES", 1024):
        try:
            fetch_json(url)
            assert False, "oversized decompressed response accepted"
        except ValueError as e:
            assert "Decoded" in str(e)
    assert opener.open.call_count == 1
