from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch
from core import careerpilot_review as review, careerpilot_tracker as tracker
from scripts import careerpilot_prepare as form


def example():
    return NS(company="Example Pty Ltd", title="IT Support", platform="lever",
              external_id="1", apply_url="https://jobs.lever.co/example/1",
              description="Azure, M365, DNS")


def test_history(tmp_path):
    config = tmp_path / "test.json"
    job = example()
    tracker.record(config, job, "submitted")
    for event in ["interview", "interview", "rejected"]:
        report = review.history(config, job.apply_url, event)
    assert len(report["applications"][0]["events"]) == 2
    assert report["by_role"]["Support"]["ever_interviewed"] == 1
    assert report["by_role"]["Support"]["submitted"] == 1
    assert report["stated_rejection_reasons"] == {"unknown": 1}
    assert tracker.record(config, job, "new")["status"] == "submitted"
    assert review.submitted(config)[review.identity("Example", "IT-Support")] == job.apply_url


def test_unconfirmed(tmp_path):
    config = tmp_path / "test.json"
    job = example()
    tracker.record(config, job, "incomplete")
    try:
        review.history(config, job.apply_url, "offer")
    except ValueError:
        return
    raise AssertionError("Incomplete application counted")


def test_cv_matching(tmp_path):
    path = tmp_path / "cv.pdf"
    path.touch()
    with patch.object(review, "read_cv", return_value="DNS and Microsoft 365, NoSQL"):
        fit = review.assess(example(), path)
        assert fit["cv_matches"] == ["dns", "microsoft 365"]
        assert fit["check_manually"] == ["azure"]
        assert fit["adjustment"] > 0
    assert "sql" not in review.skills("NoSQL")
    assert review.assess(example(), None)["adjustment"] == 0


def test_contact_controls():
    page = MagicMock()
    field = page.locator.return_value.nth.return_value
    for platform in ["greenhouse", "lever"]:
        for label, value in [("City", "Sydney"), ("Postcode", "2000")]:
            selector, key = form.FIELDS[platform][label]
            field.input_value.side_effect = ["", value, "existing"]
            field.evaluate.return_value = True
            assert form.safe_fill(page, selector, value, key)
            assert not form.safe_fill(page, selector, value, key)
            field.fill.assert_called_once_with(value, timeout=5000)
            field.fill.reset_mock()
            field.evaluate.return_value = False
            assert not form.safe_fill(page, selector, value, key)
            field.fill.assert_not_called()
    page.locator.return_value.count.return_value = 2
    assert not form.safe_fill(page, selector, value, key)
    field.fill.assert_not_called()
