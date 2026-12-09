"""Step 8: user-facing quality panel (document self-tests, RAGAS-style answer scores), isolated per user."""

from pathlib import Path

from tests.sse import chat
from tutor import jobs
from tutor.config import get_settings
from tutor.services import (
    job_handlers,  # noqa: F401
    quality,
)

DOC = (Path(__file__).resolve().parents[2] / "eval" / "golden" / "docs" / "interview_prep.md").read_text()
FALCON = """# Falcon release

## Checklist
Our team uses the Falcon release checklist before every deployment. The checklist has five steps: run the
regression suite, update the changelog, notify the support desk, tag the release and monitor the dashboards.
"""


async def add_doc(u, title, content):
    r = await u.post("/api/v1/me/documents/text", json={"title": title, "content": content})
    assert r.status_code == 202, r.text
    await jobs.run_pending()
    return r.json()["id"]


async def test_self_test_runs_after_ingest(make_user):
    u = await make_user()
    doc_id = await add_doc(u, "Interview prep", DOC)
    q = (await u.get("/api/v1/me/documents/quality")).json()
    [d] = q["documents"]
    assert d["document_id"] == doc_id and not d["self_test_pending"]
    st = d["self_test"]
    assert st["total"] >= 3 and st["found"] / st["total"] >= 0.6, st
    assert st["grade"] in ("good", "fair") and st["method"] == "heuristic"
    assert d["warnings"] == [] and d["stats"]["chunks"] >= 1
    assert q["overview"]["retrieval"]["total"] == st["total"]
    # self-tests are not learner activity: no rag traces, not counted as uses
    assert d["uses_30d"] == 0
    # re-run on demand
    assert (await u.post(f"/api/v1/me/documents/{doc_id}/evaluate")).status_code == 202
    await jobs.run_pending()


async def test_answer_evaluation_and_usage(make_user, monkeypatch):
    monkeypatch.setattr(get_settings(), "answer_eval_sample_rate", 1.0)
    u = await make_user()
    doc_id = await add_doc(u, "Falcon notes", FALCON)
    sid = (await u.post("/api/v1/chat/sessions", json={})).json()["id"]
    events = await chat(u, sid, "According to my document, what is the Falcon release checklist?")
    assert "documentLanguages" in [d["name"] for e, d in events if e == "tool_start"]
    await jobs.run_pending()
    q = (await u.get("/api/v1/me/documents/quality")).json()
    ov = q["overview"]
    assert ov["answers_evaluated"] == 1
    assert ov["faithfulness"] >= 0.8 and ov["context_precision"] is not None
    d = next(x for x in q["documents"] if x["document_id"] == doc_id)
    assert d["uses_30d"] == 1 and d["answers"]["count"] == 1


async def test_quality_is_isolated(make_user):
    a, b = await make_user(), await make_user()
    doc_id = await add_doc(a, "A secret", DOC)
    qb = (await b.get("/api/v1/me/documents/quality")).json()
    assert qb["documents"] == [] and qb["overview"]["retrieval"]["total"] == 0
    assert (await b.post(f"/api/v1/me/documents/{doc_id}/evaluate")).status_code == 404


def test_heuristic_scores_flag_unsupported_answers():
    ctx = [
        "The interview is on Thursday at ten thirty in the morning at the Maasboulevard office, fourth floor."
    ]
    good = quality.heuristic_scores(
        "When is the interview?", "The interview is on Thursday morning at the Maasboulevard office.", ctx
    )
    bad = quality.heuristic_scores(
        "When is the interview?", "Your manager scheduled a dinner with investors in Paris next month.", ctx
    )
    assert good["faithfulness"] == 1.0 and bad["faithfulness"] == 0.0
    assert good["answer_relevancy"] > bad["answer_relevancy"]


def test_extraction_warnings():
    assert "scan_suspected" in quality.extraction_warnings("pdf", {"pages": 10, "chars": 400}, 2)
    assert quality.extraction_warnings("md", {"pages": 0, "chars": 5000}, 4) == []
    assert quality.grade(9, 10, 0.8) == "good" and quality.grade(3, 10, 0.2) == "poor"
