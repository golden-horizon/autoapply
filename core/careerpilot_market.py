"""Read-only discovery from job alert email. No portal scraping or link traversal."""
from __future__ import annotations
import imaplib
import re
import ssl
from collections import Counter
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr
from html.parser import HTMLParser
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit, urlencode
from core import careerpilot_tracker as tracker
from core.au_rules import (SENIOR, RECRUITER, OFF_TRACK, SYDNEY, REMOTE, REMOTE_REGION,
                           title_match_score, rejection_reason, choose_resume, previously_applied, is_recruiter_company)

# Optional CareerPilot-Jobs label allows the user to explicitly include other
# university, defence, government and research/fellowship alerts.
DOMAINS = ("seek.com.au", "seek.com", "indeed.com", "indeed.com.au",
           "linkedin.com", "apsjobs.gov.au", "iworkfor.nsw.gov.au",
           "jobs.nsw.gov.au", "defence.gov.au", "asd.gov.au",
           "sparai.org", "bluedot.org", "bluedotimpact.org")
ALERT_SUBJECT = '{subject:"job alert" subject:"new jobs" subject:"jobs for you" subject:"job recommendations" subject:"vacancy alert" subject:"career opportunities" subject:"fellowship"}'
QUERY = ('-in:spam -in:trash -in:sent -in:drafts {label:CareerPilot-Jobs '
         + '({' + ' '.join('from:' + x for x in DOMAINS) + '} ' + ALERT_SUBJECT + ')}')
ENABLED = "market_alert_import_enabled"
MAX_BYTES = 2_000_000
URL_RE = re.compile(r'https://[^\s<>\[\]"\x00-\x20]+', re.I)
# Email card boundaries are the actual listing links, not logos (which are
# absent from some SEEK cards). Do not infer title/location from arbitrary prose.
SEEK_LINE = re.compile(r"(?im)^\s*\[?(https://(?:au\.seek\.com|www\.seek\.com\.au|seek\.com\.au)/job/[^\s\]\n]+)\]?\s*$")
INDEED_LINE = re.compile(r"(?im)^\s*(https://(?:au\.indeed\.com|www\.indeed\.com|indeed\.com|indeed\.com\.au|www\.indeed\.com\.au)/(?:rc/clk(?:/dl)?|pagead/clk(?:/dl)?|viewjob)\?[^\s]+)\s*$")
LOCATION_HINT = re.compile(r"\b(?:NSW|VIC|QLD|ACT|SA|WA|TAS|NT|Sydney|Melbourne|Brisbane|Canberra|Perth|Adelaide|Hobart|Darwin|Australia|remote|New South Wales|Victoria|Queensland|Tasmania|Western Australia|South Australia)\b",re.I)

def cards(body, source):
    pattern = SEEK_LINE if source == "SEEK" else INDEED_LINE
    previous = 0
    for m in pattern.finditer(body):
        link = m[1]
        block = body[previous:m.start()].strip()
        first = previous == 0
        previous = m.end()
        if source == "SEEK":
            # The first card may be preceded by the recommendations header.
            # Select the last actual logo boundary if present, else the last
            # paragraph break before an unambiguous title/company/location.
            logos = list(re.finditer(r"(?im)^logo\s*\n\[https://[^\n\]]+\]\s*\n",block))
            if logos: block = block[logos[-1].end():].strip()
            lines = [line.strip() for line in block.splitlines() if line.strip()]
            # Without the logo, the first block can include a preamble. Find
            # consecutive lines followed by a location, but only when unique.
            if first and not logos:
                locations = [i for i,x in enumerate(lines) if i>=2 and LOCATION_HINT.search(x) and len(x)<160
                             and not x.startswith(("*","[","https://"))]
                if len(locations)!=1: continue
                lines = lines[locations[0]-2:]
            if len(lines)<3: continue
            title,company,location = lines[:3]
            summary = "\n".join(lines[3:])
        else:
            # Each Indeed card is a paragraph; the first is preceded by a
            # header and a search-results URL separated by blank lines.
            if first:
                block = re.split(r"\n\s*\n",block)[-1].strip()
            lines = [line.strip() for line in block.splitlines() if line.strip()]
            if len(lines)<2 or " - " not in lines[1]: continue
            title = lines[0]
            company,location = lines[1].rsplit(" - ",1)
            summary = "\n".join(lines[2:])
        if (not LOCATION_HINT.search(location) and not SYDNEY.search(location)) or len(location)>180:
            continue
        if not title or not company or any(v.startswith(("[","https://","*")) or len(v)>180 for v in (title,company)):
            continue
        yield link,title,company,location,summary

def host_is(host, domain):
    return host == domain or host.endswith("." + domain)

def canonical(raw):
    """Only recognised listing routes; never resolve opaque redirects."""
    try:
        u = urlsplit(raw.strip().rstrip(".,;)"))
        h, p = (u.hostname or "").lower(), u.path
        if (u.scheme != "https" or u.username or u.password or u.port not in (None, 443)
                or not h or len(raw) > 4096 or "\\" in raw
                or any(ord(c) < 32 for c in raw)):
            return None
        q = parse_qs(u.query)
        if h in {"au.seek.com", "www.seek.com.au", "seek.com.au"}:
            m = re.fullmatch(r"/job/(\d+)/?", p)
            if m: return "SEEK", "https://www.seek.com.au/job/" + m[1]
        if host_is(h, "linkedin.com"):
            m = re.fullmatch(r"/(?:comm/)?jobs/view/(?:[\w-]+-)?(\d+)/?", p)
            if m: return "LinkedIn", "https://www.linkedin.com/jobs/view/" + m[1] + "/"
        if host_is(h, "indeed.com") or host_is(h, "indeed.com.au"):
            jk = (q.get("jk") or [""])[0]
            if p in ("/viewjob", "/rc/clk", "/pagead/clk", "/rc/clk/dl", "/pagead/clk/dl") and len(q.get("jk", [])) == 1 and re.fullmatch(r"[a-fA-F0-9]{16}", jk):
                return "Indeed", "https://au.indeed.com/viewjob?jk=" + jk.lower()
        if host_is(h, "apsjobs.gov.au") and p.rstrip("/") == "/s/job-details":
            ident = (q.get("Id") or q.get("id") or [""])[0]
            if re.fullmatch(r"[A-Za-z0-9]{15,18}", ident):
                return "APS Jobs", "https://www.apsjobs.gov.au/s/job-details?" + urlencode({"Id":ident})
        if host_is(h, "iworkfor.nsw.gov.au") and re.fullmatch(r"/job/[\w-]+-\d+/?", p):
            return "I Work for NSW", "https://iworkfor.nsw.gov.au" + p.rstrip("/")
        if h in {"job-boards.greenhouse.io", "job-boards.anz.greenhouse.io", "boards.greenhouse.io"} and re.fullmatch(r"/[\w-]+/jobs/\d+/?", p):
            return "Employer ATS", "https://" + h + p.rstrip("/")
        if h == "jobs.lever.co" and re.fullmatch(r"/[\w.-]+/[0-9a-fA-F-]{36}(?:/apply)?/?", p):
            return "Employer ATS", "https://" + h + p.removesuffix("/").removesuffix("/apply") + "/apply"
        if h == "jobs.ashbyhq.com" and re.fullmatch(r"/[\w.-]+/[0-9a-fA-F-]{36}(?:/application)?/?", p):
            return "Employer ATS", "https://" + h + p.removesuffix("/").removesuffix("/application") + "/application"
        if host_is(h, "myworkdayjobs.com") and re.search(r"/job/[^?#]+", p) and ".." not in p:
            return "Employer ATS (Workday)", "https://" + h + p.rstrip("/")
        if host_is(h, "taleo.net") and p.endswith("/jobdetail.ftl"):
            ident = (q.get("job") or [""])[0]
            if re.fullmatch(r"[\w-]{1,60}", ident):
                return "Employer ATS (Taleo)", "https://" + h + p + "?" + urlencode({"job":ident})
        if h in {"www.sparai.org", "sparai.org"} and re.fullmatch(r"/projects/[\w-]+/[\w-]+/?",p):
            return "AI safety fellowship", "https://www.sparai.org" + p.rstrip("/")
    except (ValueError, UnicodeError):
        return None
    return None

class Anchors(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.href = None
        self.words = []
        self.links = []
    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.href = dict(attrs).get("href")
            self.words = []
    def handle_data(self, data):
        if self.href: self.words.append(data)
    def handle_endtag(self, tag):
        if tag == "a" and self.href:
            self.links.append((self.href, " ".join(" ".join(self.words).split())[:180]))
            self.href = None

def short(value):
    return " ".join(str(value or "").split())[:180]

def sender_source(sender):
    host = parseaddr(sender)[1].rsplit("@", 1)[-1].lower()
    for domain, source in (("seek.com","SEEK"),("seek.com.au","SEEK"),
                           ("indeed.com","Indeed"),("indeed.com.au","Indeed"),
                           ("linkedin.com","LinkedIn"),("apsjobs.gov.au","APS Jobs"),
                           ("iworkfor.nsw.gov.au","I Work for NSW"),("jobs.nsw.gov.au","I Work for NSW"),
                           ("defence.gov.au","Defence"),("asd.gov.au","Defence"),
                           ("sparai.org","AI safety fellowship"),("bluedot.org","AI safety fellowship"),
                           ("bluedotimpact.org","AI safety fellowship"),("edu.au","University")):
        if host_is(host, domain): return source
    return "User-labelled alert"

def parse_message(raw):
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    source = sender_source(str(msg.get("From", "")))
    jobs = {}
    subject = short(msg.get("Subject"))
    def add(link, title="", company="", location="", summary=""):
        found = canonical(link)
        if not found: return
        portal, url = found
        if re.fullmatch(r"(?:view|apply|see|learn more|read more|job|details|click here|view job|apply now|view details|view opportunity|view posting|view this job)[.!]?", title.strip(), re.I):
            title = ""
        item = {"source":source, "portal":portal, "title":short(title) or None,
                "company":short(company) or None, "location":short(location) or None,
                "application_url":url, "summary":summary[:3000]}
        old = jobs.get(url)
        if not old or sum(bool(item[k]) for k in ("title","company","location")) > sum(bool(old[k]) for k in ("title","company","location")):
            jobs[url] = item
    for part in msg.walk():
        if part.get_content_disposition() == "attachment" or part.get_content_type() not in ("text/plain","text/html"):
            continue
        try: body = part.get_content()
        except (LookupError, UnicodeError, ValueError): continue
        if not isinstance(body, str): continue
        body = body.replace("\r\n","\n")
        if part.get_content_type() == "text/plain":
            if source in ("SEEK","Indeed"):
                for card in cards(body,source):
                    add(*card)
            for m in URL_RE.finditer(body): add(m[0])
        else:
            parser = Anchors()
            try: parser.feed(body)
            except Exception: continue
            for link,title in parser.links: add(link,title)
    return list(jobs.values()), source, subject

def shortlist(items, cfg, history):
    targets = cfg.search_criteria
    already = {canonical(r["url"])[1] for r in history
               if r["status"] in ("submitted","skipped") and canonical(r["url"])}
    candidates, excluded = [], Counter()
    for item in items:
        title = item["title"] or ""
        company = item["company"] or ""
        location = item["location"] or ""
        if item["application_url"] in already:
            excluded["Already submitted or skipped"] += 1; continue
        if company and title and (previously_applied(SimpleNamespace(company=company,title=title), targets.previous_applications)
                or any(r["status"] in ("submitted","skipped") and r["company"].strip().casefold()==company.casefold()
                       and r["title"].strip().casefold()==title.casefold() for r in history)):
            excluded["Previous application"] += 1; continue
        if title and (SENIOR.search(title) or OFF_TRACK.search(title) or RECRUITER.search(title) or is_recruiter_company(company)):
            excluded["Senior, off-track or recruitment title"] += 1; continue
        if location and not (SYDNEY.search(location) or REMOTE.search(location) and REMOTE_REGION.search(location)):
            excluded["Location outside target area"] += 1; continue
        strength = title_match_score(title, targets.job_titles)
        if title and not strength:
            # Unstructured email links may have non-title anchor labels.
            if company and location:
                excluded["No specific target title"] += 1; continue
        if company and location and title:
            reason = rejection_reason(SimpleNamespace(title=title,company=company,location=location,
                                                      description=item["summary"]), targets.max_required_years)
            if reason:
                excluded[reason] += 1; continue
        if company and any(x.strip() and x.strip().casefold() in company.casefold() for x in getattr(cfg,"company_blacklist", [])):
            excluded["Blacklisted company"] += 1; continue
        cv = choose_resume(title,cfg.profile.resume_paths) if strength else None
        candidates.append({"source":item["source"],"portal":item["portal"],"title":item["title"],
                           "company":item["company"],"location":item["location"],
                           "application_url":item["application_url"],
                           "title_match":bool(strength),"details_complete":bool(title and company and location and strength),
                           "selected_cv":cv.name if cv else None,
                           "application_mode":"manual review",
                           "review_reason":"Email alert only; confirm employer, location, full requirements and vacancy is open."})
    candidates.sort(key=lambda x:(x["title_match"],bool(x["location"]),bool(x["company"])),reverse=True)
    return candidates, excluded

# Group suggestions for review only. Never update the submission ledger from
# an alias, a shared city or a title match.
ALIASES = {"news corp australia": "news corp",
           "recordpoint software usa": "recordpoint"}

def normal(value):
    return " ".join(re.findall(r"\w+", (value or "").casefold()))

def role_key(row):
    company = re.sub(r" (?:pty limited|pty ltd|limited|ltd|llc)$", "", normal(row.get("company")))
    company = ALIASES.get(company, company)
    title = normal(row.get("title"))
    location = normal(row.get("location"))
    if not company or not title or not location:
        return None
    return company, title

def compatible_locations(a, b):
    def area(text):
        return " ".join(re.sub(r"\b(?:nsw|new south wales|australia|hybrid|on site|onsite)\b", "", normal(text)).split())
    a, b = area(a), area(b)
    if not a or not b:
        return False
    return a == b or ("sydney" in (a,b) and bool(SYDNEY.search(b if a=="sydney" else a))
                      and not REMOTE.search(a+" "+b))

def group_alerts(rows, direct=()):
    """Prefer employer listings. Keep distinct URLs even for probable reposts."""
    groups = {}
    exact = {}
    kept = []
    def index(row):
        key = role_key(row)
        if key:
            groups.setdefault(key, []).append(row)
        link = canonical(row["application_url"])
        if link:
            exact[link[1]] = row
    for row in direct:
        index(row)
    for row in rows:
        link = canonical(row["application_url"])
        if link and link[1] in exact:
            continue
        options = groups.get(role_key(row), [])
        hits = [x for x in options if compatible_locations(x["location"], row["location"])]
        if len(hits) == 1:
            parent = hits[0]
            parent.setdefault("possible_duplicates", []).append(
                {k:row.get(k) for k in ("source","portal","company","title","location","application_url")})
            if link:
                exact[link[1]] = parent
        else:
            kept.append(row)
            index(row)
    return kept

def connection(config_path):
    address = tracker.setting(config_path,"email_sender")
    if not address or not tracker.GMAIL.fullmatch(address):
        raise RuntimeError("Configure Gmail alerts first with --setup-alerts.")
    password = tracker.vault().get_password(tracker.SERVICE,address)
    if not password: raise RuntimeError("Gmail credential missing.")
    mail = imaplib.IMAP4_SSL("imap.gmail.com",993,ssl_context=ssl.create_default_context(),timeout=20)
    try:
        mail.login(address,password)
        if mail.select("INBOX",readonly=True)[0] != "OK":
            raise RuntimeError("Cannot select inbox in read-only mode.")
        return mail
    except Exception:
        try: mail.logout()
        except Exception: pass
        raise

def setup(config_path):
    print("CareerPilot can reuse your saved Gmail app password to read job-alert messages in your Inbox.")
    print("It searches recognised alert senders and messages labelled CareerPilot-Jobs. It will not mark emails read, delete, forward or click links.")
    print("The app password itself grants broader Gmail access; the code limits its reads to this search.")
    if input("Type ENABLE to allow read-only job-alert import: ").strip() != "ENABLE":
        print("Cancelled; no change."); return
    mail = connection(config_path)
    try: tracker.setting(config_path,ENABLED,"yes")
    finally: mail.logout()
    print("Job-alert import enabled.")

def scan(config_path,cfg,days=14,max_messages=50,direct=(),*,with_excerpts=False):
    if tracker.setting(config_path,ENABLED) != "yes":
        raise RuntimeError("Job-alert import not enabled; run careerpilot_market.py --setup.")
    days = max(1,min(30,int(days)))
    max_messages = max(1,min(100,int(max_messages)))
    mail = connection(config_path)
    jobs, counts, unresolved = {}, Counter(), Counter()
    skipped = 0
    try:
        query = f"newer_than:{days}d " + QUERY
        # IMAP quoted-string escaping; Gmail interprets X-GM-RAW as Gmail search.
        raw_query = '"' + query.replace("\\","\\\\").replace('"','\\"') + '"'
        status,data = mail.uid("SEARCH",None,"X-GM-RAW",raw_query)
        if status != "OK": raise RuntimeError("Gmail search failed.")
        ids = data[0].split() if data and data[0] else []
        for uid in reversed(ids[-max_messages:]):
            status,meta = mail.uid("FETCH",uid,"(RFC822.SIZE)")
            size = re.search(rb"RFC822\.SIZE (\d+)",b" ".join(x for x in meta or [] if isinstance(x,bytes)))
            if status != "OK" or not size or int(size[1]) > MAX_BYTES:
                skipped += 1; continue
            status,parts = mail.uid("FETCH",uid,"(BODY.PEEK[])")
            body = next((p[1] for p in parts or [] if isinstance(p,tuple)),None)
            if status != "OK" or not body or len(body)>MAX_BYTES:
                skipped += 1; continue
            parsed,source,_ = parse_message(body)
            counts[source]+=1
            if not parsed: unresolved[source]+=1
            for item in parsed:
                url = item["application_url"]
                if url not in jobs or sum(bool(item[k]) for k in ("title","company","location"))>sum(bool(jobs[url][k]) for k in ("title","company","location")):
                    jobs[url]=item
        all_candidates,excluded = shortlist(jobs.values(),cfg,tracker.records(config_path))
        candidates = [c for c in all_candidates if c["details_complete"]]
        unresolved_links = [c for c in all_candidates if not c["details_complete"]]
        if with_excerpts:
            for row in candidates:
                row["excerpt"] = " ".join(jobs[row["application_url"]]["summary"].split())[:1500]
        before = len(candidates)
        direct_urls = {link[1] for row in direct if (link := canonical(row["application_url"]))}
        identical = sum(c["application_url"] in direct_urls for c in candidates)
        candidates = group_alerts(candidates, direct)
        return {"candidate_count":len(candidates),"unverified_link_count":len(unresolved_links),
                "duplicates_of_direct_matches":identical,
                "possible_duplicates_grouped":before-len(candidates)-identical,
                "unverified_links":unresolved_links,
                "candidates_by_source":dict(Counter(c["source"] for c in candidates)),
                "messages_matched":len(ids),"messages_read":sum(counts.values()),
                "messages_skipped":skipped,"messages_outside_limit":max(0,len(ids)-max_messages),
                "alerts_by_source":dict(counts),"alerts_without_recognised_listing_links":dict(unresolved),
                "unique_listing_links":len(jobs),"exclusions":dict(excluded),"candidates":candidates}
    finally:
        try: mail.logout()
        except Exception: pass
