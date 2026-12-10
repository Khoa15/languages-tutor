"""Chart spec for IELTS Writing Task 1, its validation, the task prompt and the key features.

The spec is the single source of truth: the frontend renders it, and the assessment checks the
learner's essay against the same numbers. It is plain JSON (stored in Postgres, sent to the UI)."""

import math
import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

ChartType = Literal["line", "bar", "pie", "table", "mixed", "process", "map"]
CHART_TYPES: tuple[str, ...] = ("line", "bar", "pie", "table", "mixed", "process", "map")
DATA_CHARTS = {"line", "bar", "pie", "table", "mixed"}

Name = Field(min_length=1, max_length=60)


class Series(BaseModel):
    name: str = Name
    values: list[float] = Field(min_length=1, max_length=24)
    mark: Literal["line", "bar"] | None = None

    @field_validator("values")
    @classmethod
    def finite(cls, v: list[float]) -> list[float]:
        if any(not math.isfinite(x) or abs(x) > 1e9 for x in v):
            raise ValueError("values must be finite numbers")
        return [round(x, 2) for x in v]


class TableRow(BaseModel):
    label: str = Name
    values: list[float | None] = Field(min_length=1, max_length=8)


class Table(BaseModel):
    columns: list[str] = Field(min_length=1, max_length=8)
    rows: list[TableRow] = Field(min_length=2, max_length=12)

    @model_validator(mode="after")
    def shape(self) -> "Table":
        if any(len(r.values) != len(self.columns) for r in self.rows):
            raise ValueError("every table row needs one value per column")
        return self


class Stage(BaseModel):
    label: str = Name
    detail: str = Field(default="", max_length=200)


class MapFeature(BaseModel):
    name: str = Name
    kind: Literal["building", "housing", "road", "green", "water", "facility", "other"] = "other"
    x: float = Field(ge=0, le=100)
    y: float = Field(ge=0, le=100)
    w: float = Field(gt=0, le=100)
    h: float = Field(gt=0, le=100)


class MapPanel(BaseModel):
    label: str = Field(min_length=1, max_length=40)
    features: list[MapFeature] = Field(min_length=2, max_length=20)


class ChartSpec(BaseModel):
    version: Literal[1] = 1
    chart_type: ChartType
    title: str = Field(min_length=3, max_length=160)
    # Completes "The <chart> below shows ..." (IELTS wording), e.g. "the percentage of households ..."
    description: str = Field(min_length=10, max_length=300)
    unit: str = Field(default="", max_length=30)
    x_label: str | None = Field(default=None, max_length=60)
    y_label: str | None = Field(default=None, max_length=60)
    categories: list[str] = Field(default_factory=list, max_length=16)
    series: list[Series] = Field(default_factory=list, max_length=6)
    stacked: bool = False
    table: Table | None = None
    stages: list[Stage] = Field(default_factory=list, max_length=14)
    cyclic: bool = False
    maps: list[MapPanel] = Field(default_factory=list, max_length=3)
    note: str = Field(default="Fictional data for practice", max_length=120)

    @model_validator(mode="after")
    def check_shape(self) -> "ChartSpec":
        t = self.chart_type
        if t in ("line", "bar", "mixed"):
            if not 2 <= len(self.categories) <= 16 or not self.series:
                raise ValueError(f"{t} chart needs 2-16 categories and at least one series")
            for s in self.series:
                if len(s.values) != len(self.categories):
                    raise ValueError(f"series {s.name!r} needs one value per category")
                if t == "line":
                    s.mark = "line"
                elif t == "bar":
                    s.mark = "bar"
            if t == "mixed":
                marks = {s.mark for s in self.series}
                if marks != {"line", "bar"}:
                    raise ValueError("mixed chart needs at least one bar series and one line series")
            if t == "bar" and self.stacked and any(v < 0 for s in self.series for v in s.values):
                raise ValueError("stacked bars cannot be negative")
            if t != "line" and any(v < 0 for s in self.series for v in s.values):
                raise ValueError("bars cannot be negative")
        elif t == "pie":
            if not 2 <= len(self.categories) <= 8 or not 1 <= len(self.series) <= 3:
                raise ValueError("pie chart needs 2-8 slices and 1-3 pies")
            for s in self.series:
                if len(s.values) != len(self.categories) or any(v < 0 for v in s.values):
                    raise ValueError("each pie needs one non-negative value per slice")
                if self.unit == "%" and not 98 <= sum(s.values) <= 102:
                    raise ValueError(f"pie {s.name!r} must add up to 100%")
        elif t == "table":
            if self.table is None:
                raise ValueError("table chart needs a table")
        elif t == "process":
            if not 4 <= len(self.stages) <= 14:
                raise ValueError("process diagram needs 4-14 stages")
        elif t == "map":
            if len(self.maps) < 2:
                raise ValueError("map task needs at least two maps (before / after)")
        return self


CHART_NOUN = {
    "line": "The graph below shows",
    "bar": "The bar chart below shows",
    "pie": "The pie charts below show",
    "table": "The table below shows",
    "mixed": "The chart below shows",
    "process": "The diagram below shows",
    "map": "The maps below show",
}
INSTRUCTION = "Summarise the information by selecting and reporting the main features, and make comparisons where relevant."
MIN_WORDS = 150
TIME_MINUTES = 20


def prompt_text(spec: ChartSpec) -> str:
    noun = CHART_NOUN[spec.chart_type]
    if spec.chart_type == "pie" and len(spec.series) == 1:
        noun = "The pie chart below shows"
    desc = spec.description.strip().rstrip(".")
    desc = re.sub(
        r"^(the (graph|chart|bar chart|pie charts?|table|diagram|maps?) below shows?\s+)",
        "",
        desc,
        flags=re.I,
    )
    return f"{noun} {desc}.\n\n{INSTRUCTION}\n\nWrite at least {MIN_WORDS} words."


def fmt(v: float | None, unit: str = "") -> str:
    if v is None:
        return "n/a"
    s = str(int(v)) if float(v).is_integer() else f"{v:.1f}".rstrip("0").rstrip(".")
    if unit == "%":
        return s + "%"
    return s


def data_values(spec: ChartSpec) -> list[float]:
    vals = [v for s in spec.series for v in s.values]
    if spec.table:
        vals += [v for r in spec.table.rows for v in r.values if v is not None]
    if spec.chart_type == "bar" and spec.stacked:  # totals are fair to quote
        vals += [sum(col) for col in zip(*(s.values for s in spec.series), strict=True)]
    return vals


def _feature(text: str, keywords: list[str], values: list[float] | None = None) -> dict[str, Any]:
    return {"text": text, "keywords": keywords, "values": values or []}


def _is_time(categories: list[str]) -> bool:
    months = {"jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"}
    return all(re.fullmatch(r"\d{4}", c.strip()) or c.strip()[:3].lower() in months for c in categories)


def key_features(spec: ChartSpec) -> list[dict[str, Any]]:
    """The main features an examiner expects in the summary, computed from the data (not by an LLM)."""
    t, u = spec.chart_type, spec.unit
    out: list[dict[str, Any]] = []
    if t in ("line", "bar", "mixed"):
        cats = spec.categories
        timeline = _is_time(cats)
        for s in spec.series:
            v = s.values
            hi = max(range(len(v)), key=v.__getitem__)
            lo = min(range(len(v)), key=v.__getitem__)
            if timeline:
                change = v[-1] - v[0]
                rel = abs(change) / max(abs(v[0]), 1e-9)
                verb = "ended at a similar level" if rel < 0.1 else ("rose" if change > 0 else "fell")
                out.append(_feature(f"{s.name} {verb} from {fmt(v[0], u)} in {cats[0]} to {fmt(v[-1], u)} in {cats[-1]}",
                                    [s.name], [v[0], v[-1]]))  # fmt: skip
                if 0 < hi < len(v) - 1:
                    out.append(
                        _feature(f"{s.name} peaked at {fmt(v[hi], u)} in {cats[hi]}", [s.name], [v[hi]])
                    )
            else:
                out.append(_feature(f"{s.name}: highest for {cats[hi]} ({fmt(v[hi], u)}), lowest for {cats[lo]} "
                                    f"({fmt(v[lo], u)})", [s.name, cats[hi]], [v[hi], v[lo]]))  # fmt: skip
        if len(spec.series) > 1:
            last = len(cats) - 1
            if spec.stacked:
                totals = [sum(col) for col in zip(*(s.values for s in spec.series), strict=True)]
                hi = max(range(len(totals)), key=totals.__getitem__)
                out.append(_feature(f"The total was highest in {cats[hi]} ({fmt(totals[hi], u)})", [cats[hi]],
                                    [totals[hi]]))  # fmt: skip
            if timeline:
                top = max(spec.series, key=lambda s: s.values[last])
                out.append(_feature(f"{top.name} had the highest figure in {cats[last]} ({fmt(top.values[last], u)})",
                                    [top.name], [top.values[last]]))  # fmt: skip
            else:
                wins = [sum(1 for k in range(len(cats)) if s.values[k] == max(x.values[k] for x in spec.series))
                        for s in spec.series]  # fmt: skip
                top = spec.series[wins.index(max(wins))]
                out.append(_feature(f"{top.name} had higher figures in {max(wins)} of {len(cats)} categories",
                                    [top.name]))  # fmt: skip
    elif t == "pie":
        for s in spec.series:
            v = s.values
            hi = max(range(len(v)), key=v.__getitem__)
            lo = min(range(len(v)), key=v.__getitem__)
            out.append(_feature(f"In {s.name}, {spec.categories[hi]} was the largest share ({fmt(v[hi], u)})",
                                [spec.categories[hi]], [v[hi]]))  # fmt: skip
            out.append(_feature(f"In {s.name}, {spec.categories[lo]} was the smallest share ({fmt(v[lo], u)})",
                                [spec.categories[lo]], [v[lo]]))  # fmt: skip
        if len(spec.series) > 1:
            a, b = spec.series[0].values, spec.series[-1].values
            i = max(range(len(a)), key=lambda k: abs(b[k] - a[k]))
            verb = "grew" if b[i] > a[i] else "shrank"
            out.append(_feature(f"{spec.categories[i]} {verb} the most, from {fmt(a[i], u)} to {fmt(b[i], u)}",
                                [spec.categories[i]], [a[i], b[i]]))  # fmt: skip
    elif t == "table" and spec.table:
        tb = spec.table
        for ci, col in enumerate(tb.columns):
            cells = [(r.label, r.values[ci]) for r in tb.rows if r.values[ci] is not None]
            if not cells:
                continue
            hi, lo = max(cells, key=lambda c: c[1]), min(cells, key=lambda c: c[1])
            out.append(_feature(f"{col}: {hi[0]} highest ({fmt(hi[1], u)}), {lo[0]} lowest ({fmt(lo[1], u)})",
                                [hi[0]], [hi[1], lo[1]]))  # fmt: skip
            if len(out) >= 4:
                break
        if len(tb.columns) > 1:
            changes = [(r.label, r.values[0], r.values[-1]) for r in tb.rows
                       if r.values[0] is not None and r.values[-1] is not None]  # fmt: skip
            if changes:
                big = max(changes, key=lambda c: abs(c[2] - c[1]))
                out.append(_feature(f"{big[0]} changed the most, from {fmt(big[1], u)} ({tb.columns[0]}) to "
                                    f"{fmt(big[2], u)} ({tb.columns[-1]})", [big[0]], [big[1], big[2]]))  # fmt: skip
    elif t == "process":
        n = len(spec.stages)
        out.append(_feature(f"The process has {n} stages{' and is cyclical' if spec.cyclic else ''}, "
                            f"starting with {spec.stages[0].label.lower()} and ending with "
                            f"{spec.stages[-1].label.lower()}", [_head(spec.stages[0].label)]))  # fmt: skip
        for st in spec.stages[1:]:
            out.append(_feature(f"Stage: {st.label}", [_head(st.label)]))
    elif t == "map":
        first, last = spec.maps[0], spec.maps[-1]
        before = {f.name.lower(): f for f in first.features}
        after = {f.name.lower(): f for f in last.features}
        added = [f.name for k, f in after.items() if k not in before]
        removed = [f.name for k, f in before.items() if k not in after]
        kept = [f.name for k, f in after.items() if k in before]
        for name in added:
            out.append(_feature(f"{name} was added by {last.label}", [name]))
        for name in removed:
            out.append(_feature(f"{name} (in {first.label}) was removed", [name]))
        if kept:
            out.append(_feature(f"Unchanged: {', '.join(kept[:3])}", kept[:1]))
    return out[:10]


_STOP = {"the", "a", "an", "of", "to", "is", "are", "and", "into", "in", "on", "by", "with", "for", "from"}


def _head(label: str) -> str:
    """The most telling word of a stage label (used to check whether the essay mentions it)."""
    words = [w for w in re.findall(r"[A-Za-z]+", label) if w.lower() not in _STOP]
    return max(words, key=len) if words else label


def compact_data(spec: ChartSpec) -> str:
    """A short, exact text rendering of the chart for the grading model."""
    u = spec.unit
    lines = [f"Title: {spec.title}", f"Type: {spec.chart_type}{' (stacked)' if spec.stacked else ''}",
             f"Unit: {u or 'n/a'}"]  # fmt: skip
    if spec.categories:
        lines.append("Categories: " + ", ".join(spec.categories))
    for s in spec.series:
        lines.append(f"{s.name}{f' [{s.mark}]' if spec.chart_type == 'mixed' else ''}: "
                     + ", ".join(f"{c}={fmt(v, u)}" for c, v in zip(spec.categories, s.values, strict=True)))  # fmt: skip
    if spec.table:
        lines.append("Columns: " + ", ".join(spec.table.columns))
        for r in spec.table.rows:
            lines.append(f"{r.label}: " + ", ".join(fmt(v, u) for v in r.values))
    for i, st in enumerate(spec.stages, 1):
        lines.append(f"Stage {i}: {st.label}{' - ' + st.detail if st.detail else ''}")
    for m in spec.maps:
        lines.append(f"Map {m.label}: " + "; ".join(f"{f.name} ({f.kind}) at x={fmt(f.x)},y={fmt(f.y)}"
                                                    for f in m.features))  # fmt: skip
    return "\n".join(lines)
