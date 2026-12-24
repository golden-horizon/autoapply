from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from bot.search.base import RawJob
from core.careerpilot_coverletter import draft_letter, evidence, select_evidence, write_draft
from scripts.careerpilot_prepare import route, offer_cover_letter

CV = """PROFESSIONAL SUMMARY
Diploma of IT (Cyber Security), Bachelor of Information Technology student.
AWS Certified Solutions Architect – Associate.
RELEVANT EXPERIENCE
Volunteer IT Administrator | School P&C | 2026
• Support Google Workspace and account permissions.
Freelance IT Projects | Sydney
• Investigated Windows and DNS connectivity and documented solutions.
SELECTED PROJECTS
AI Evaluation Prototype | Independent project
• Developed reproducible Python evaluation tests for language model outputs.
EDUCATION
Diploma of IT.
"""
PROFILE = SimpleNamespace(full_name="Example Applicant")
JOB = RawJob("Technical Support Engineer", "Example Company", "Sydney", None,
             "Windows DNS Google Workspace. Required Kubernetes and German fluency.",
             "https://job-boards.anz.greenhouse.io/example/jobs/123", "greenhouse", "example:123", None)


def test_coverage_is_grounded_in_cv_not_job_claims():
    body = draft_letter(JOB, CV, PROFILE)
    assert "Example Company" in body and "Technical Support Engineer" in body
    assert "Diploma of IT (Cyber Security)" in body
    assert "AWS Solutions Architect Associate" in body
    assert "Windows and DNS" in body and "Google Workspace" in body
    assert "German" not in body and "Kubernetes" not in body
    assert "hands-on" not in body
    assert len(evidence(CV)) == 3
    assert {h for h,_ in select_evidence(CV, JOB)} == {"Freelance IT Projects", "Volunteer IT Administrator"}


def test_no_evidence_no_draft():
    try:
        draft_letter(JOB, "An incomplete CV.", PROFILE)
    except ValueError as exc:
        assert "No suitable" in str(exc)
    else:
        raise AssertionError("Draft accepted without evidence")


def test_reuses_local_pdf_and_text_filename(tmp_path):
    from pypdf import PdfReader
    first = draft_letter(JOB, CV, PROFILE)
    txt, pdf = write_draft(tmp_path, PROFILE, first)
    assert txt.name == "Example_Applicant_Cover_Letter.txt"
    assert pdf.read_bytes().startswith(b"%PDF")
    assert len(PdfReader(pdf).pages) == 1
    assert "Example Company" in PdfReader(pdf).pages[0].extract_text()
    other = first.replace("Example Company", "Another Employer")
    assert write_draft(tmp_path, PROFILE, other) == (txt, pdf)
    assert "Another Employer" in txt.read_text(encoding="utf-8")
    assert len(list(tmp_path.iterdir())) == 2


def test_regional_greenhouse_route():
    expected = ("greenhouse", "example", "123")
    assert route(JOB.apply_url, "greenhouse") == expected
    assert route("https://job-boards.greenhouse.io/example/jobs/123", "greenhouse") == expected
    assert route("https://job-boards.anz.greenhouse.io.attacker.invalid/example/jobs/123", "greenhouse") is None


def test_no_cover_letter_upload_without_explicit_approval():
    page = MagicMock()
    page.locator.return_value.count.return_value = 1
    page.get_by_label.return_value.count.return_value = 0
    page.url = JOB.apply_url
    cfg = SimpleNamespace(bot=SimpleNamespace(cover_letter_enabled=True),profile=PROFILE)
    with patch("scripts.careerpilot_prepare.read_cv", return_value=CV), \
         patch("builtins.input", return_value=""), \
         patch("scripts.careerpilot_prepare.attach_document") as attach:
        offer_cover_letter(page,cfg,JOB,"example.pdf")
    attach.assert_not_called()

def test_full_description_prioritises_project():
    job=SimpleNamespace(title="Technical Support Engineer",description="Python evaluation tests for language model outputs")
    assert select_evidence(CV,job)[0][0]=="AI Evaluation Prototype"

def test_cross_cv_ai_review_uses_evidence_only():
    extra="""SELECTED PROJECTS
AI Guardrail Project | Independent
• Designed 100 cases with expected behaviour and failure conditions.
RELEVANT EXPERIENCE
AI Trainer | Outlier
• Reviewed technical AI outputs and documented corrections."""
    job=SimpleNamespace(title="AI Security Coordinator",company="Example",description="Technical reviews and Lead Auditor certification required.")
    profile=SimpleNamespace(full_name="Test Applicant",resume_paths={"ai_safety":"example.pdf"})
    with patch("core.careerpilot_coverletter.read_cv",return_value=extra):
        body=draft_letter(job,CV,profile)
        assert "consultant" not in body.lower()
        assert "100 test cases" in body and "Outlier" in body and "Lead Auditor" not in body
    assert "100 test cases" not in draft_letter(job,CV,PROFILE)

def test_pdf_contact_header(tmp_path):
    from pypdf import PdfReader
    profile=SimpleNamespace(full_name="Example Applicant",city="Sydney",state="NSW",email="applicant@example.org",phone_full="0400000000")
    _,pdf=write_draft(tmp_path,profile,draft_letter(JOB,CV,profile))
    content=PdfReader(pdf).pages[0].extract_text()
    assert "EXAMPLE APPLICANT" in content and "applicant@example.org" in content and "Sydney, NSW" in content


def test_slash_style_preserves_original_title():
    job = SimpleNamespace(title="IT & Cloud Support",company="Example",description="Google Workspace")
    body = draft_letter(job,CV,PROFILE)
    assert "IT / Cloud Support" in body and "&" not in body
    assert job.title == "IT & Cloud Support"
