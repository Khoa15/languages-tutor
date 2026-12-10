"""Plan drafting (deterministic generator used by the mock provider and as a skeleton) and the
code-only constraint check run after every draft."""

import math
import re
from datetime import date, timedelta
from typing import Any

from pydantic import BaseModel, Field

from lt_shared.cefr import LEVELS, framework, level_index, shift_level

ACTIVITIES = {"lesson", "conversation", "quiz", "reading"}
SCENARIOS = {"interview", "meeting", "pitch", "free"}
SKILL_FOR = {"lesson": ["grammar", "vocabulary", "speaking"], "conversation": ["speaking"],
             "quiz": ["grammar", "vocabulary"], "reading": ["reading"]}  # fmt: skip


class StepDraft(BaseModel):
    skill: str
    topic: str
    level: str
    activity: str
    scenario: str | None = None
    objectives: list[str] = Field(default_factory=list)
    status: str = "todo"
    carried_from: str | None = None


class MilestoneDraft(BaseModel):
    title: str
    target_level: str
    due_date: date | None = None
    criteria: str | None = None
    steps: list[StepDraft]


class PlanDraft(BaseModel):
    reason: str
    rationale: str
    milestones: list[MilestoneDraft]


def template_for(snapshot: dict) -> str:
    text = " ".join(g.get("title", "") for g in snapshot.get("goals", [])).lower()
    if re.search(r"interview|job|work|career|meeting|pitch|phỏng vấn|công việc|họp", text):
        return "career"
    if re.search(r"ielts|toeic|toefl|exam|thi", text):
        return "exam"
    return "general"


def target_level(snapshot: dict) -> str:
    level = snapshot["level"]
    targets = [g["target_level"] for g in snapshot.get("goals", []) if g.get("target_level")]
    best = max(targets, key=level_index) if targets else None
    if best and level_index(best) > level_index(level):
        return best
    return shift_level(level, 1)


def deadline(snapshot: dict, today: date) -> date | None:
    dates = [date.fromisoformat(str(g["deadline"])) for g in snapshot.get("goals", []) if g.get("deadline")]
    future = [d for d in dates if d > today]
    return min(future) if future else None


def _activity_sequence(template: str, n: int) -> list[str]:
    mix = next(t["activity_mix"] for t in framework()["roadmap_templates"] if t["name"] == template)
    seq: list[str] = []
    credit = dict.fromkeys(mix, 0.0)
    for _ in range(n):  # smooth weighted round-robin
        for k, w in mix.items():
            credit[k] += w
        best = max(credit, key=credit.get)  # type: ignore[arg-type]
        credit[best] -= 1
        seq.append(best)
    return seq


def generate_plan(snapshot: dict, today: date | None = None, *, pace: float = 1.0, level_bias: int = 0,
                  focus_topics: list[str] | None = None, keep_done: list[dict] | None = None,
                  reason: str = "Initial roadmap", trigger_note: str = "") -> PlanDraft:  # fmt: skip
    """Deterministic roadmap from the CEFR framework.

    pace < 1 spreads the same content over more time; level_bias shifts difficulty of new steps."""
    today = today or date.today()
    level, target = snapshot["level"], target_level(snapshot)
    gap = max(1, level_index(target) - level_index(level))
    n_milestones = min(6, max(2, gap * 2))
    end = deadline(snapshot, today)
    sessions = int(snapshot.get("sessions_per_week", 3))
    weeks_total = max(2, (end - today).days // 7) if end else int(6 * n_milestones / max(pace, 0.25))
    steps_per_m = max(3, min(8, math.floor(weeks_total * sessions * pace / n_milestones)))
    template = template_for(snapshot)
    interests = [i.lower() for i in snapshot.get("interests", [])]
    doc_topics = [t for d in snapshot.get("documents", []) for t in d.get("topics", [])]
    fw = framework()["levels"]

    milestones: list[MilestoneDraft] = []
    carried = list(keep_done or [])
    for mi in range(n_milestones):
        # levels rise by at most one step between consecutive milestones
        m_level = LEVELS[
            min(
                level_index(target),
                level_index(level) + (mi * gap) // n_milestones + (1 if mi == n_milestones - 1 else 0),
            )
        ]
        step_level = LEVELS[max(level_index(level), min(5, level_index(m_level) + level_bias))] if mi else LEVELS[
            max(0, min(5, level_index(level) + min(0, level_bias)))]  # fmt: skip
        lv = fw[step_level]
        topics = list(focus_topics or []) + [t for t in doc_topics if t] + [
            v for v in lv["vocabulary"] if any(i in v for i in interests)] + lv["vocabulary"]  # fmt: skip
        due = today + timedelta(weeks=round(weeks_total * (mi + 1) / n_milestones))
        if end and due > end:
            due = end
        steps: list[StepDraft] = []
        if mi == 0 and carried:  # done steps of the previous version are kept as they were
            steps += [StepDraft(**c) for c in carried]
        for si, act in enumerate(_activity_sequence(template, steps_per_m)):
            topic = topics[(mi * steps_per_m + si) % len(topics)]
            skill = SKILL_FOR[act][si % len(SKILL_FOR[act])]
            scenario = None
            if act == "conversation":
                scenario = (
                    ["interview", "meeting", "pitch"]
                    if template == "career"
                    else ["free", "meeting", "interview"]
                )[si % 3]
            objectives = [lv["functions"][si % len(lv["functions"])], lv["grammar"][si % len(lv["grammar"])]]
            steps.append(StepDraft(skill=skill, topic=topic, level=step_level, activity=act, scenario=scenario,
                                   objectives=objectives))  # fmt: skip
        milestones.append(
            MilestoneDraft(
                title=f"{'Consolidate' if m_level == level else 'Reach'} {m_level}: {topics[mi % len(topics)]}",
                target_level=m_level,
                due_date=due,
                criteria=f"Can do at {m_level}: {fw[m_level]['can_do']['speaking']}",
                steps=steps,
            )
        )
    rationale = (
        f"Current level {level}, target {target} "
        f"({'deadline ' + end.isoformat() if end else 'no deadline, ~6 weeks per milestone'}). "
        f"{sessions} sessions/week -> {steps_per_m} steps per milestone using the '{template}' activity mix."
        + (f" {trigger_note}" if trigger_note else "")
    )
    return PlanDraft(reason=reason, rationale=rationale, milestones=milestones)


def validate_plan(plan: PlanDraft, snapshot: dict, today: date | None = None) -> list[str]:
    """Hard constraints checked in code (no LLM). Returns a list of problems (empty = OK)."""
    today = today or date.today()
    problems: list[str] = []
    if not plan.milestones:
        return ["roadmap has no milestones"]
    end = deadline(snapshot, today)
    prev_level = snapshot["level"]
    prev_due: date | None = None
    total_todo = 0
    for i, m in enumerate(plan.milestones):
        if m.target_level not in LEVELS:
            problems.append(f"milestone {i}: invalid level {m.target_level}")
            continue
        if abs(level_index(m.target_level) - level_index(prev_level)) > 1:
            problems.append(f"milestone {i}: level jumps from {prev_level} to {m.target_level}")
        prev_level = m.target_level
        if m.due_date:
            if end and m.due_date > end:
                problems.append(f"milestone {i}: due {m.due_date} after deadline {end}")
            if prev_due and m.due_date < prev_due:
                problems.append(f"milestone {i}: due dates not increasing")
            prev_due = m.due_date
        if not m.steps:
            problems.append(f"milestone {i}: no steps")
        for j, st in enumerate(m.steps):
            if st.activity not in ACTIVITIES:
                problems.append(f"milestone {i} step {j}: activity {st.activity} not teachable")
            if st.activity == "conversation" and st.scenario not in SCENARIOS:
                problems.append(f"milestone {i} step {j}: conversation needs a scenario")
            if st.level not in LEVELS:
                problems.append(f"milestone {i} step {j}: invalid level {st.level}")
            total_todo += st.status != "done"
    if end:
        weeks = max(1, (end - today).days / 7)
        capacity = weeks * int(snapshot.get("sessions_per_week", 3)) * 1.25
        if total_todo > capacity:
            problems.append(
                f"{total_todo} steps do not fit {weeks:.0f} weeks at {snapshot.get('sessions_per_week')}/week"
            )
    return problems


def feedback_adjustments(feedback: list[dict]) -> dict[str, Any]:
    """Translate open feedback into generator knobs (mock planner)."""
    pace, bias, topics, notes = 1.0, 0, [], []
    for f in feedback:
        msg = f["message"].lower()
        if f["category"] == "pace" or re.search(r"fast|slow|nhanh|chậm", msg):
            if re.search(r"too fast|quá nhanh|slow down|chậm lại", msg):
                pace *= 0.75
                notes.append("slower pace (fewer steps per milestone)")
            elif re.search(r"too slow|quá chậm|faster|nhanh hơn", msg):
                pace *= 1.25
                notes.append("faster pace")
        if f["category"] == "difficulty" or re.search(r"hard|easy|khó|dễ", msg):
            if re.search(r"too hard|quá khó|difficult", msg):
                bias -= 1
                notes.append("easier steps")
            elif re.search(r"too easy|quá dễ", msg):
                bias += 1
                notes.append("harder steps")
        if f["category"] == "topic":
            words = [
                w
                for w in re.findall(r"[a-zA-Z]{4,}", msg)
                if w not in {"more", "less", "want", "about", "please"}
            ]
            topics += words[:3]
            notes.append(f"focus topics {', '.join(words[:3])}")
    return {"pace": pace, "level_bias": bias, "focus_topics": topics, "notes": notes}
