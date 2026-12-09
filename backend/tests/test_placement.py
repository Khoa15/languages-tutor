from lt_shared.cefr import placement_bank
from tutor.services.placement import final_level, heuristic_writing_level, score_test


def _key(level: str, slot: str) -> int:
    return placement_bank()["items"][level][slot]["answer"]


async def test_adaptive_flow_all_correct(make_user):
    u = await make_user(level=None)
    t = (await u.post("/api/v1/me/placement-tests", json={"self_level": "A2"})).json()
    levels = ["A2", "B1", "B2", "C1"]
    slots = ["grammar", "vocabulary", "reading", "reading2"]
    for i, (lv, slot) in enumerate(zip(levels, slots, strict=True)):
        q = t["current_question"]
        assert q["index"] == i and "answer_key" not in q and "answer" not in q
        t = (
            await u.post(
                f"/api/v1/me/placement-tests/{t['id']}/answers", json={"index": i, "answer": _key(lv, slot)}
            )
        ).json()
    essay = (
        "Although many people believe efficiency matters most, I would argue that creativity requires "
        "time, which modern workplaces rarely provide. Consequently, employees optimise processes instead of "
        "imagining alternatives; nevertheless, organisations that deliberately protect unstructured "
        "exploration often discover innovative solutions. Therefore, leaders should balance measurable "
        "productivity with opportunities for experimentation, since sustainable competitiveness depends on both."
    )
    t = (
        await u.post(f"/api/v1/me/placement-tests/{t['id']}/answers", json={"index": 4, "answer": essay})
    ).json()
    assert t["status"] == "completed"
    assert t["result_level"] in ("C1", "C2")
    # self A2 vs test C1+: more than one level apart -> take the lower one
    assert t["final_level"] == "A2"
    prof = (await u.get("/api/v1/me/profile")).json()
    assert prof["languages"][0]["test_level"] == t["result_level"]
    assert prof["languages"][0]["level"] == "A2"
    # retake blocked for 30 days
    r = await u.post("/api/v1/me/placement-tests", json={"self_level": "B1"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "retake_too_soon"


async def test_wrong_answers_move_down(make_user):
    u = await make_user(level=None)
    t = (await u.post("/api/v1/me/placement-tests", json={"self_level": "B1"})).json()
    wrong = (_key("B1", "grammar") + 1) % 4
    t = (
        await u.post(f"/api/v1/me/placement-tests/{t['id']}/answers", json={"index": 0, "answer": wrong})
    ).json()
    assert t["current_question"]["prompt"] == placement_bank()["items"]["A2"]["vocabulary"]["prompt"]


async def test_rejects_out_of_order_answers(make_user):
    u = await make_user(level=None)
    t = (await u.post("/api/v1/me/placement-tests", json={"self_level": "B1"})).json()
    r = await u.post(f"/api/v1/me/placement-tests/{t['id']}/answers", json={"index": 3, "answer": 0})
    assert r.status_code == 409


def test_scoring_rules():
    items = [{"level": "B1", "correct": True}] * 3 + [{"level": "B2", "correct": False}] * 2
    assert score_test(items) == "B1"
    assert final_level("B1", "B2") == "B2"
    assert final_level("A1", "C1") == "A1"
    assert final_level("C2", "A2") == "A2"
    assert heuristic_writing_level("I am Tom.") == "A1"


async def test_onboarding_requires_level_then_completes(make_user):
    u = await make_user(level=None)
    r = await u.post("/api/v1/me/onboarding/complete")
    assert r.status_code == 409
    await u.put("/api/v1/me/languages/en", json={"self_level": "B2"})
    await u.patch("/api/v1/me/profile", json={"interests": ["tech", " travel "], "sessions_per_week": 4})
    r = await u.post("/api/v1/me/onboarding/complete")
    assert r.status_code == 200
    body = r.json()
    assert body["onboarding_completed"] and body["interests"] == ["tech", "travel"]
    assert body["languages"][0]["level"] == "B2"
