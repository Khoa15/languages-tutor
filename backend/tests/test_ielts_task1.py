"""IELTS Writing Task 1: chart specs, IELTS prompt format, assessment rules, the Tutor tools and isolation."""

import random

import pytest
from pydantic import ValidationError

from tests.sse import chat
from tests.test_isolation import _as_app_user
from tutor.services.ielts import bank, grading
from tutor.services.ielts.charts import CHART_TYPES, ChartSpec, key_features, prompt_text

LINE = ChartSpec(
    chart_type="line",
    title="Households with internet access",
    description="the percentage of households with internet access in Canada and Kenya between 2000 and 2020",
    unit="%",
    categories=["2000", "2005", "2010", "2015", "2020"],
    series=[
        {"name": "Canada", "values": [42, 60, 78, 88, 93]},
        {"name": "Kenya", "values": [3, 9, 25, 60, 52]},
    ],
)

GOOD = """The line graph compares the proportion of households that had internet access in Canada and Kenya over a twenty-year period from 2000 to 2020.

Overall, both countries saw a significant rise in internet access, although Canada remained ahead throughout the period, while Kenya grew far more dramatically from a very low base.

In 2000, 42% of Canadian homes were connected, compared with only 3% in Kenya. Over the following decade, the figure for Canada rose steadily to 78%, whereas Kenya reached just 25% by 2010.

After that, Kenya surged to a peak of 60% in 2015 before dropping slightly to 52% in 2020. Meanwhile, Canada continued to increase gradually, finishing the period at 93%, which was the highest figure on the graph. As a result, the gap between the two countries narrowed considerably, which suggests that access in Kenya expanded much faster than in Canada over the final years of the period shown."""

POOR = (
    "Internet is very important. Canada has internet 70. Kenya has internet 31. Many people use the internet."
)


def test_every_chart_type_generates_valid_ielts_tasks():
    starts = {
        "line": "The graph below shows",
        "bar": "The bar chart below shows",
        "pie": "The pie charts below show",
        "table": "The table below shows",
        "mixed": "The chart below shows",
        "process": "The diagram below shows",
        "map": "The maps below show",
    }
    for t in CHART_TYPES:
        for f in bank.TEMPLATES[t]:
            for seed in range(25):
                spec = ChartSpec.model_validate(f(random.Random(seed)))
                assert spec.chart_type == t
                assert key_features(spec), (t, f.__name__)
        spec = bank.generate(t, None, 7)
        p = prompt_text(spec)
        assert p.startswith(starts[t]), p
        assert "Summarise the information by selecting and reporting the main features" in p
        assert p.endswith("Write at least 150 words.")
    assert bank.generate("bar", None, 1, stacked=True).stacked is True
    assert bank.generate("bar", None, 1, stacked=False).stacked is False


def test_pie_shares_add_up_to_100():
    for seed in range(50):
        for s in bank.generate("pie", None, seed).series:
            assert sum(s.values) == 100


@pytest.mark.parametrize(
    "bad",
    [
        {"chart_type": "line", "categories": ["a", "b"], "series": [{"name": "x", "values": [1]}]},
        {
            "chart_type": "pie",
            "unit": "%",
            "categories": ["a", "b"],
            "series": [{"name": "x", "values": [10, 20]}],
        },
        {
            "chart_type": "mixed",
            "categories": ["a", "b"],
            "series": [{"name": "x", "values": [1, 2], "mark": "bar"}],
        },
        {"chart_type": "bar", "categories": ["a", "b"], "series": [{"name": "x", "values": [-1, 2]}]},
        {"chart_type": "process", "stages": [{"label": "one"}]},
        {"chart_type": "map", "maps": []},
        {"chart_type": "table"},
    ],
)
def test_invalid_specs_are_rejected(bad):
    with pytest.raises(ValidationError):
        ChartSpec.model_validate(
            {"title": "Some chart", "description": "the something of something else"} | bad
        )


def test_key_features_come_from_the_data():
    texts = [f["text"] for f in key_features(LINE)]
    assert "Canada rose from 42% in 2000 to 93% in 2020" in texts
    assert "Kenya peaked at 60% in 2015" in texts
    assert "Canada had the highest figure in 2020 (93%)" in texts


def test_heuristic_assessment_rewards_overview_accuracy_and_length():
    p = prompt_text(LINE)
    good = grading.heuristic_assess(LINE, p, GOOD)
    poor = grading.heuristic_assess(LINE, p, POOR)
    assert set(good["scores"]) == set(grading.CRITERIA)
    assert good["overview_present"] and not poor["overview_present"]
    assert good["overall"] > poor["overall"]
    assert good["scores"]["task_achievement"] >= 6
    assert poor["scores"]["task_achievement"] <= 2  # under 50 words
    assert "70" in poor["figures"]["unmatched"] and "31" in poor["figures"]["unmatched"]
    assert not good["figures"]["unmatched"]
    assert max(good["scores"].values()) <= 8  # rules never claim band 9
    assert good["overall"] * 2 == int(good["overall"] * 2)


def test_ai_assessment_is_validated_and_word_rule_enforced():
    p = prompt_text(LINE)
    gen = {c: {"band": 8, "feedback": "Tốt."} for c in grading.CRITERIA} | {"overview_present": True}
    short = " ".join(GOOD.split()[:120])
    out = grading.merge_llm(LINE, p, short, gen)
    assert out["method"] == "llm" and out["scores"]["task_achievement"] == 5  # < 150 words caps TA
    assert out["scores"]["lexical_resource"] == 8 and out["overall"] == 7.5
    broken = {"task_achievement": {"band": 12}}
    assert grading.merge_llm(LINE, p, GOOD, broken)["method"] == "heuristic"
    system, user = grading.grading_prompt(LINE, p, GOOD)
    assert "Canada: 2000=42%" in user and "<essay>" in user and "Task Achievement" in system


async def _session(u) -> str:
    return (await u.post("/api/v1/chat/sessions", json={})).json()["id"]


async def test_tutor_creates_chart_task_and_grades_card_submission(make_user, owner_sql):
    u = await make_user("C1")
    await u.post("/api/v1/me/goals", json={"title": "IELTS 9.0", "target_level": "C2"})
    sid = await _session(u)
    events = await chat(u, sid, "I want to practise IELTS Writing Task 1 with a bar chart")
    assert ("tool_start", {"name": "createIeltsTask1", "label": "Đang vẽ biểu đồ IELTS Task 1…"}) in events
    card = next(d for e, d in events if e == "card")
    assert card["kind"] == "ielts_task1" and card["chart_type"] == "bar" and card["level"] == "C1"
    assert card["prompt"].startswith("The bar chart below shows") and card["min_words"] == 150
    assert card["spec"]["series"] and card["spec"]["note"] == "Fictional data for practice"
    assert card["submission"] is None
    row = owner_sql(
        "SELECT session_id, user_id, source FROM ielts_task1_tasks WHERE id = %(id)s", {"id": card["id"]}
    )
    assert str(row[0][0]) == sid and str(row[0][1]) == u.id and row[0][2] == "bank"

    r = await u.post(f"/api/v1/ielts/task1/{card['id']}/submissions", json={"essay": GOOD})
    assert r.status_code == 200, r.text
    sub = r.json()["submission"]
    assert set(sub["scores"]) == set(grading.CRITERIA) and 1 <= sub["overall"] <= 9
    assert sub["word_count"] > 150 and sub["essay"] == GOOD and r.json()["attempts"] == 1
    got = (await u.get(f"/api/v1/ielts/task1/{card['id']}")).json()
    assert got["submission"]["id"] == sub["id"]
    msgs = (await u.get(f"/api/v1/chat/sessions/{sid}")).json()["messages"]
    assert msgs[-1]["role"] == "event" and "IELTS Task 1" in msgs[-1]["content"]
    ev = owner_sql(
        "SELECT payload FROM planner_outbox WHERE user_id = %(u)s AND event_type = 'progress' "
        "AND payload->>'type' = 'writing_assessed'",
        {"u": u.id},
    )
    assert ev and ev[0][0]["data"]["task_id"] == card["id"]


@pytest.mark.parametrize(
    ("ask", "chart"),
    [
        ("Give me a task 1 pie chart", "pie"),
        ("IELTS task 1 with a table please", "table"),
        ("task 1 mixed chart", "mixed"),
        ("task 1 process diagram", "process"),
        ("task 1 maps", "map"),
        ("task 1 line graph", "line"),
    ],
)
async def test_tool_supports_each_chart_type(make_user, ask, chart):
    u = await make_user("B2")
    sid = await _session(u)
    card = next(d for e, d in await chat(u, sid, ask) if e == "card")
    assert card["chart_type"] == chart and card["spec"]["chart_type"] == chart


async def test_essay_pasted_in_chat_is_graded_on_the_session_chart(make_user):
    u = await make_user("B2")
    sid = await _session(u)
    first = next(d for e, d in await chat(u, sid, "task 1 line graph") if e == "card")
    events = await chat(u, sid, "Please grade my answer:\n" + GOOD)
    assert ("tool_start", {"name": "assessIeltsTask1", "label": "Đang chấm bài Task 1…"}) in events
    card = next(d for e, d in events if e == "card")
    assert card["id"] == first["id"] and card["submission"]["overall"] > 0
    text = "".join(d["text"] for e, d in events if e == "token")
    assert "Estimated band" in text


async def test_grading_without_a_chart_asks_for_one(make_user):
    u = await make_user("B2")
    sid = await _session(u)
    events = await chat(u, sid, "Please grade my answer:\n" + GOOD)
    assert not [d for e, d in events if e == "card"]
    assert "chart first" in "".join(d["text"] for e, d in events if e == "token")


async def test_task1_isolation(make_user):
    a, b = await make_user(), await make_user()
    sid = await _session(b)
    card = next(d for e, d in await chat(b, sid, "task 1 bar chart") if e == "card")
    assert (await a.get(f"/api/v1/ielts/task1/{card['id']}")).status_code == 404
    r = await a.post(f"/api/v1/ielts/task1/{card['id']}/submissions", json={"essay": GOOD})
    assert r.status_code == 404
    assert (
        _as_app_user(a.id, "SELECT count(*) FROM ielts_task1_tasks WHERE id = %(i)s", {"i": card["id"]})[0][0]
        == 0
    )
    assert (
        _as_app_user(b.id, "SELECT count(*) FROM ielts_task1_tasks WHERE id = %(i)s", {"i": card["id"]})[0][0]
        == 1
    )
    # A's chat session cannot grade against B's chart even with B's task id
    sid_a = await _session(a)
    events = await chat(a, sid_a, f"grade my task 1 answer for task {card['id']}:\n" + GOOD)
    assert not [d for e, d in events if e == "card"]


async def test_short_essay_rejected(make_user):
    u = await make_user()
    sid = await _session(u)
    card = next(d for e, d in await chat(u, sid, "task 1 table") if e == "card")
    r = await u.post(f"/api/v1/ielts/task1/{card['id']}/submissions", json={"essay": "Too short."})
    assert r.status_code == 422 and r.json()["error"]["code"] == "essay_too_short"
