from email.message import EmailMessage
from types import SimpleNamespace
from core import careerpilot_market as market

def test_canonical_listing_links():
    assert market.canonical("https://au.seek.com/job/12345678?tracking=abc")==("SEEK","https://www.seek.com.au/job/12345678")
    assert market.canonical("https://www.linkedin.com/comm/jobs/view/cyber-security-123456/?trk=email")==("LinkedIn","https://www.linkedin.com/jobs/view/123456/")
    assert market.canonical("https://au.indeed.com/rc/clk?jk=0123456789abcdef&from=email")==("Indeed","https://au.indeed.com/viewjob?jk=0123456789abcdef")
    assert market.canonical("https://www.apsjobs.gov.au/s/job-details?Id=a05OY00000SFIm5YAH&title=example")==("APS Jobs","https://www.apsjobs.gov.au/s/job-details?Id=a05OY00000SFIm5YAH")
    assert market.canonical("https://iworkfor.nsw.gov.au/job/cyber-analyst-12345")[0]=="I Work for NSW"
    assert market.canonical("https://job-boards.anz.greenhouse.io/sqc/jobs/123")[0]=="Employer ATS"
    assert market.canonical("https://www.sparai.org/projects/f26/rec123")[0]=="AI safety fellowship"

def test_reject_opaque_and_untrusted_links():
    for link in ("https://email.s.seek.com.au/uni/ss/c/opaque",
                 "https://www.seek.com.au.evil.example/job/123",
                 "https://www.seek.com.au@evil.example/job/123",
                 "https://www.seek.com.au:444/job/123",
                 "https://www.seek.com.au/job/123/redirect",
                 "https://www.seek.com.au/redirect?url=https://www.seek.com.au/job/123",
                 "http://www.seek.com.au/job/123"):
        assert market.canonical(link) is None

def fixture():
    msg=EmailMessage()
    msg["From"]="SEEK Recommendations <noreply@s.seek.com.au>"
    msg["Subject"]="New jobs"
    msg.set_content("""Your recommendations

logo
[https://images.example/logo.png]

Cyber Security Analyst
Example Company

Macquarie Park, Sydney NSW (Hybrid)
 * Security operations

[https://au.seek.com/job/12345678?tracking=example]

logo
[https://images.example/logo.png]

IT Support Officer
Example Two

Melbourne VIC
 * Help desk

[https://au.seek.com/job/87654321?tracking=example]
""")
    msg.add_alternative('<a href="https://www.seek.com.au/job/12345678">View job</a><a href="https://email.s.seek.com.au/uni/ss/c/opaque">Tracked</a>',subtype="html")
    return msg

def test_seek_cards_and_duplicates():
    rows,source,_=market.parse_message(fixture().as_bytes())
    assert source=="SEEK" and len(rows)==2
    assert rows[0]["title"]=="Cyber Security Analyst"
    assert rows[0]["company"]=="Example Company"
    assert rows[0]["location"]=="Macquarie Park, Sydney NSW (Hybrid)"

def test_shortlist_excludes_wrong_location_and_submitted(tmp_path):
    rows,_,_=market.parse_message(fixture().as_bytes())
    cv=tmp_path/"cv.pdf";cv.write_bytes(b"approved")
    cfg=SimpleNamespace(search_criteria=SimpleNamespace(job_titles=["cyber security analyst","it support"],previous_applications=[],max_required_years=2),
                        profile=SimpleNamespace(resume_paths={"cybersecurity":str(cv)}))
    results,excluded=market.shortlist(rows,cfg,[])
    assert len(results)==1 and results[0]["selected_cv"]=="cv.pdf"
    assert excluded["Location outside target area"]==1
    results,excluded=market.shortlist(rows,cfg,[{"status":"submitted","url":"https://au.seek.com/job/12345678","company":"Example Company","title":"Cyber Security Analyst"}])
    assert not results and excluded["Already submitted or skipped"]==1

def test_unverified_html_links_are_never_claimed_eligible():
    msg=EmailMessage()
    msg["From"]="Job alert <jobalerts@linkedin.com>"
    msg["Subject"]="Jobs for you"
    msg.set_content("See jobs.")
    msg.add_alternative('<a href="https://www.linkedin.com/jobs/view/123456/">Technical Support Engineer</a>',subtype="html")
    rows,source,_=market.parse_message(msg.as_bytes())
    cfg=SimpleNamespace(search_criteria=SimpleNamespace(job_titles=["it support"],previous_applications=[],max_required_years=2),
                        profile=SimpleNamespace(resume_paths={}))
    result,_=market.shortlist(rows,cfg,[])
    assert source=="LinkedIn" and result[0]["company"] is None and result[0]["location"] is None
    assert result[0]["application_mode"]=="manual review"

def test_scan_peeks_only_and_reports_incomplete(tmp_path):
    from unittest.mock import patch
    raw=fixture().as_bytes()
    class FakeMail:
        def __init__(self): self.calls=[]
        def uid(self, cmd, *args):
            self.calls.append((cmd,args))
            if cmd=="SEARCH": return "OK",[b"1 2"]
            if args[1]=="(RFC822.SIZE)":
                return "OK",[b"1 (RFC822.SIZE "+str(len(raw)).encode()+b")"]
            if args[1]=="(BODY.PEEK[])": return "OK",[(b"body",raw)]
            raise AssertionError("Unexpected IMAP action")
        def logout(self): pass
    config=tmp_path/"config.json"
    cfg=SimpleNamespace(search_criteria=SimpleNamespace(job_titles=["cyber security analyst"],previous_applications=[],max_required_years=2),
                        profile=SimpleNamespace(resume_paths={}))
    market.tracker.setting(config,market.ENABLED,"yes")
    fake=FakeMail()
    with patch.object(market,"connection",return_value=fake):
        result=market.scan(config,cfg,max_messages=1)
    assert result["messages_matched"]==2 and result["messages_read"]==1
    assert result["messages_outside_limit"]==1 and result["candidate_count"]==1
    assert fake.calls[0][0]=="SEARCH" and "X-GM-RAW" in fake.calls[0][1]
    assert fake.calls[2][1][1]=="(BODY.PEEK[])"

def test_disabled_never_connects(tmp_path):
    from unittest.mock import patch
    config=tmp_path/"config.json"
    with patch.object(market,"connection") as connect:
        try: market.scan(config,None)
        except RuntimeError: pass
        else: raise AssertionError("Should require explicit opt-in")
    connect.assert_not_called()

def test_indeed_plain_cards_and_link_normalisation():
    msg=EmailMessage()
    msg["From"]="Indeed <donotreply@jobalert.indeed.com>"
    msg["Subject"]="New jobs"
    msg.set_content("""Indeed Job Alert
3 new jobs in Sydney

Jobs 1-3
See matching results on Indeed: https://au.indeed.com/jobs?q=test


Security Analyst
Example Employer - Sydney NSW
3+ years of experience in cybersecurity operations
6 days ago
https://au.indeed.com/rc/clk/dl?jk=0123456789abcdef&tracking=private

IT Support Engineer
Another Employer - Macquarie Park NSW
Work with Microsoft 365.
Just posted
https://au.indeed.com/pagead/clk/dl?jk=abcdef0123456789&tracking=private

IT Support Engineer
Hays | Technology - Sydney NSW
Technical support.
Just posted
https://au.indeed.com/rc/clk/dl?jk=1234567890abcdef
""")
    rows,source,_=market.parse_message(msg.as_bytes())
    assert source=="Indeed" and len(rows)==3
    assert [(x["title"],x["company"],x["location"]) for x in rows]==[
        ("Security Analyst","Example Employer","Sydney NSW"),
        ("IT Support Engineer","Another Employer","Macquarie Park NSW"),
        ("IT Support Engineer","Hays | Technology","Sydney NSW")]
    assert all(x["application_url"].startswith("https://au.indeed.com/viewjob?jk=") and "tracking" not in x["application_url"] for x in rows)
    cfg=SimpleNamespace(search_criteria=SimpleNamespace(job_titles=["security analyst","it support"],previous_applications=[],max_required_years=2),
                        profile=SimpleNamespace(resume_paths={}))
    results,excluded=market.shortlist(rows,cfg,[])
    assert len(results)==1 and results[0]["company"]=="Another Employer"
    assert excluded["Explicit experience requirement: 3 or more years"]==1
    assert excluded["Senior, off-track or recruitment title"]==1

def test_seek_logo_free_card_is_not_lost_or_misattributed():
    msg=EmailMessage()
    msg["From"]="SEEK <noreply@s.seek.com.au>"
    msg.set_content("""Recommendations

logo
[https://images.example/logo.png]

Cyber Security Analyst
Employer A

Sydney NSW
 * Security operations

[https://au.seek.com/job/11111111?tracking=example]

IT Support Officer
Clicks IT Recruitment (VIC)

Sydney NSW
 * Help desk

[https://au.seek.com/job/22222222?tracking=example]

logo
[https://images.example/logo.png]

Service Desk Analyst
Employer C

Epping, Sydney NSW
 * Service desk

[https://au.seek.com/job/33333333?tracking=example]
""")
    rows,_,_=market.parse_message(msg.as_bytes())
    assert len(rows)==3 and rows[1]["company"]=="Clicks IT Recruitment (VIC)" and rows[2]["company"]=="Employer C"

def test_ambiguous_indeed_tracking_links_rejected():
    assert market.canonical("https://au.indeed.com/rc/clk/dl?jk=1234567890abcdef&jk=0123456789abcdef") is None
    assert market.canonical("https://au.indeed.com/pagead/clk/dl?jk=invalid") is None

def test_recruitment_company_names():
    from core.au_rules import is_recruiter_company
    for label in ("Peoplebank Australia NSW","Hays | Technology","SustainRecruit","NextGen HR Pty Ltd","Clicks IT Recruitment (VIC)","Ethan Talent"):
        assert is_recruiter_company(label)
    assert not is_recruiter_company("Macquarie University")
    assert not is_recruiter_company("People's Choice")
    assert not is_recruiter_company("Datacom")

def test_unverified_separated_from_candidate_count(tmp_path):
    from unittest.mock import patch
    msg=EmailMessage()
    msg["From"]="SEEK <noreply@s.seek.com.au>"
    msg.set_content("See this job: https://au.seek.com/job/12345678")
    raw=msg.as_bytes()
    class FakeMail:
        def uid(self,cmd,*args):
            if cmd=="SEARCH": return "OK",[b"1"]
            if args[1]=="(RFC822.SIZE)": return "OK",[b"1 (RFC822.SIZE "+str(len(raw)).encode()+b")"]
            return "OK",[(b"body",raw)]
        def logout(self): pass
    config=tmp_path/"config.json"
    market.tracker.setting(config,market.ENABLED,"yes")
    cfg=SimpleNamespace(search_criteria=SimpleNamespace(job_titles=["it support"],previous_applications=[],max_required_years=2),
                        profile=SimpleNamespace(resume_paths={}))
    with patch.object(market,"connection",return_value=FakeMail()):
        result=market.scan(config,cfg)
    assert result["candidate_count"]==0 and result["unverified_link_count"]==1
    assert result["unverified_links"][0]["application_url"]=="https://www.seek.com.au/job/12345678"

def test_group_cross_board_and_same_board():
    rows = [dict(company=c,title="Graduate Data Engineer",location=loc,application_url=url)
            for c,loc,url in [
                ("News Corp Australia","Surry Hills, Sydney NSW (Hybrid)","https://www.seek.com.au/job/123"),
                ("News Corp","Sydney NSW","https://au.indeed.com/viewjob?jk=1234567890abcdef"),
                ("RecordPoint Software USA LLC","Sydney NSW","https://au.indeed.com/viewjob?jk=1111111111111111"),
                ("RecordPoint","Sydney NSW","https://au.indeed.com/viewjob?jk=2222222222222222")]]
    kept = market.group_alerts(rows)
    assert len(kept)==2
    assert [r["possible_duplicates"][0]["application_url"] for r in kept]==[rows[i]["application_url"] for i in (1,3)]

def test_preserve_different_roles_and_suburbs():
    first=dict(company="Example",title="IT Support",location="Pymble NSW",application_url="https://www.seek.com.au/job/12")
    other=dict(first, location="Epping NSW",application_url="https://www.seek.com.au/job/13")
    third=dict(first, title="IT Support Weekend",application_url="https://www.seek.com.au/job/14")
    assert len(market.group_alerts([first,other,third]))==3

def test_prefer_direct_keep_alternate():
    direct=dict(company="Example",title="IT Support",location="Sydney",application_url="https://job-boards.greenhouse.io/example/jobs/12")
    other=dict(direct,application_url="https://www.seek.com.au/job/13")
    assert market.group_alerts([dict(direct),other],[direct])==[]
    assert len(direct["possible_duplicates"])==1
    assert direct["possible_duplicates"][0]["application_url"]==other["application_url"]
    assert market.is_recruiter_company("Bluefin Resources Pty Limited")
