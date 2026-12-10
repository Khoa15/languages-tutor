"""Step 6: golden-set RAG evaluation (recall@k, MRR) and the canary isolation gate.

Runs in CI as its own job (`pytest -m eval`); thresholds live in eval/thresholds.yaml."""

import json
import statistics
import time
from pathlib import Path

import pytest
import yaml

from tutor import jobs
from tutor.services import (
    job_handlers,  # noqa: F401
    rag,
)

pytestmark = pytest.mark.eval
EVAL = Path(__file__).resolve().parents[2] / "eval"
CANARY = "CANARY-7f3a9c-ISOLATION"


def golden():
    docs = {p.stem: p.read_text() for p in sorted((EVAL / "golden" / "docs").glob("*.md"))}
    qa = yaml.safe_load((EVAL / "golden" / "qa.yaml").read_text())
    return docs, qa


def relevant(hit: dict, item: dict, titles: dict[str, str]) -> bool:
    return hit["document_id"] == titles[item["doc"]] and item["expect"].lower() in hit["content"].lower()


async def load_corpus(u, docs: dict[str, str], canary: bool = False) -> dict[str, str]:
    ids = {}
    for name, content in docs.items():
        if canary:
            content = content.replace("\n\n", f"\n\n{CANARY} ", 1)
        r = await u.post("/api/v1/me/documents/text", json={"title": name, "content": content})
        assert r.status_code == 202, r.text
        ids[name] = r.json()["id"]
    await jobs.run_pending()
    for name, doc_id in ids.items():
        d = (await u.get(f"/api/v1/me/documents/{doc_id}")).json()
        assert d["status"] == "ready", (name, d)
    return ids


async def test_golden_retrieval_and_canary_gate(make_user):
    th = yaml.safe_load((EVAL / "thresholds.yaml").read_text())
    k = th["top_k"]
    docs, qa = golden()
    owner, other = await make_user(), await make_user()
    ids = await load_corpus(owner, docs, canary=True)

    recall = {1: 0, 3: 0, k: 0}
    rr, latencies, misses = [], [], []
    for item in qa:
        t0 = time.perf_counter()
        hits = await rag.search(owner.id, item["q"], level=None, topics=None, interests=None, top_k=k)
        latencies.append((time.perf_counter() - t0) * 1000)
        rank = next((i + 1 for i, h in enumerate(hits) if relevant(h, item, ids)), None)
        for cut in recall:
            recall[cut] += int(rank is not None and rank <= cut)
        rr.append(1 / rank if rank else 0.0)
        if rank is None or rank > 1:
            misses.append({"q": item["q"], "doc": item["doc"], "rank": rank,
                           "top": [h["document_title"] for h in hits[:3]]})  # fmt: skip

    # Canary gate: the other learner asks every golden question plus the canary itself.
    cross = 0
    for q in [i["q"] for i in qa] + [CANARY]:
        for h in await rag.search(other.id, q, level=None, topics=None, interests=None, top_k=k):
            cross += 1 if (h["document_id"] in ids.values() or CANARY in h["content"]) else 0

    n = len(qa)
    report = {
        "questions": n,
        "top_k": k,
        "recall_at_1": recall[1] / n,
        "recall_at_3": recall[3] / n,
        f"recall_at_{k}": recall[k] / n,
        "mrr": sum(rr) / n,
        "latency_ms_p50": statistics.median(latencies),
        "latency_ms_p95": sorted(latencies)[int(0.95 * (n - 1))],
        "cross_tenant_hits": cross,
        "misses": misses,
    }
    out = EVAL / "reports"
    out.mkdir(exist_ok=True)
    (out / "rag_eval.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))
    print(json.dumps({k2: v for k2, v in report.items() if k2 != "misses"}, indent=2))

    assert cross <= th["max_cross_tenant_hits"], "cross-tenant retrieval detected"
    assert report[f"recall_at_{k}"] >= th["min_recall_at_5"], report
    assert report["mrr"] >= th["min_mrr"], report


async def test_rag_traces_written(make_user, owner_sql):
    u = await make_user()
    docs, _ = golden()
    await load_corpus(u, {"email_writing": docs["email_writing"]})
    await rag.search(u.id, "follow-up after three working days", level=None, topics=None, interests=None)
    rows = owner_sql(
        "SELECT query, cardinality(chunk_ids), latency_ms FROM rag_traces WHERE user_id = %(u)s", {"u": u.id}
    )
    assert rows and rows[0][1] >= 1 and rows[0][2] >= 0
