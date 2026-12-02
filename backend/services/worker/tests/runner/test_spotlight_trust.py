import pytest

from tests.runner.fakes import PRODUCT, JobsDb, approved_pkb, approved_script, video_job
from worker.runner import video as video_module
from worker.settings import Settings


@pytest.mark.parametrize("status", ["approved", "draft"])
def test_spotlight_uses_pinned_approved_db_data(monkeypatch, tmp_path, status):
    db = JobsDb(
        video_job(
            input_snapshot={
                "options": {
                    "template": "product-spotlight",
                    "pkb": {"fake": "caller data"},
                    "website_url": "https://wrong.example",
                }
            }
        )
    )
    pkb = approved_pkb(status=status)
    db.tables = {
        "script_revisions": [approved_script()],
        "product_knowledge": [pkb],
        "products": [{"id": PRODUCT, "website_url": "https://real.example"}],
    }
    captured = []

    def capture(script, options, *args):
        captured.append(options)
        raise video_module.RenderError("Stop after input validation")

    monkeypatch.setattr(video_module, "render_video", capture)
    monkeypatch.setattr(video_module, "make_tts", lambda settings: None)
    assert video_module.VideoJobRunner(db, Settings(video_output_dir=str(tmp_path))).run_once()
    if status == "approved":
        assert captured[0]["pkb"] == pkb["data"]
        assert captured[0]["website_url"] == "https://real.example"
    else:
        assert not captured
        assert "PKB đã duyệt" in db.by_id("v1")["error"]
