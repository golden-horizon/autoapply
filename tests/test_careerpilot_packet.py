from types import SimpleNamespace as NS
from unittest.mock import patch
from scripts import careerpilot_packet as packet

def example():
    return dict(title="IT Support Engineer",company="Example",location="Sydney",portal="SEEK",
                application_url="https://au.seek.com/job/123?tracking=test",details_complete=True,
                excerpt="Windows support")

def test_packet_selection_and_url():
    row=example()
    assert packet.select_rows([row,dict(row,details_complete=False)],"EXAMPLE")==[row]
    assert packet.job_from_row(row).apply_url=="https://www.seek.com.au/job/123"
    other=packet.job_from_row(dict(row,portal="Indeed",application_url="https://au.indeed.com/viewjob?jk=0123456789abcdef"))
    assert other.external_id=="0123456789abcdef" and other.platform=="indeed"
    for url in ("https://bad.example/job/123","https://au.seek.com/job/../dir"):
        try: packet.job_from_row(dict(row,application_url=url))
        except ValueError: continue
        raise AssertionError("Unexpected URL accepted")

def test_packet_preserves_edits_and_status(tmp_path):
    cv=tmp_path/"approved.pdf"
    cv.write_bytes(b"example")
    profile=NS(full_name="Test Applicant",resume_paths={"it_support":str(cv)})
    config=tmp_path/"local.json"
    job=packet.job_from_row(example())
    with patch.object(packet,"read_cv",return_value="WORK EXPERIENCE\nVolunteer IT | Example\n• Supported Windows access and documented common issues."):
        files=packet.prepare(config,profile,job)
        assert files[0].read_bytes()==cv.read_bytes()
        assert files[2].read_bytes().startswith(b"%PDF")
        assert "IT Support Engineer" in files[1].read_text()
        files[1].write_text("My edit")
        packet.prepare(config,profile,job)
        assert files[1].read_text()=="My edit"
    assert packet.tracker.status(config,job) is None
    with patch("builtins.input",return_value="submitted"),patch("builtins.print"):
        packet.review(config,profile,job,files)
    assert packet.tracker.status(config,job)=="submitted"
    try: packet.prepare(config,profile,job)
    except ValueError: return
    raise AssertionError("Repeated application")

def test_packet_confirmed_answer_only(tmp_path):
    job=packet.job_from_row(example())
    with patch("builtins.input",side_effect=["RIGHTS","BIRTH","LATER"]),patch("builtins.print"),patch.object(packet,"load_screening",return_value={"au_work_rights":"Example answer"}),patch.object(packet,"copy_text") as copy,patch.object(packet.tracker,"notify") as notify:
        txt=tmp_path/"test.txt"
        txt.write_text("Sample")
        packet.review(tmp_path/"test.json",NS(),job,(txt,txt,txt))
        copy.assert_called_once_with("Example answer")
        notify.assert_called_once()
