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
