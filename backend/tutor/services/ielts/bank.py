"""Built-in Task 1 generator: used when no AI key is set or the AI returns an invalid chart.

Each template gives a realistic IELTS topic; the numbers are generated (seeded) so that every task
is different but still has clear trends, a peak and comparisons worth reporting."""

import math
import random
import re
from collections.abc import Callable

from tutor.services.ielts.charts import ChartSpec


def _walk(rng: random.Random, n: int, start: float, end: float, noise: float, lo: float = 0, hi: float = 1e9,
          peak: bool = False, digits: int = 0) -> list[float]:  # fmt: skip
    """n points going from start to end with noise; optionally a peak in the middle."""
    out = []
    mid = rng.randint(1, n - 2) if peak and n > 2 else -1
    for i in range(n):
        base = start + (end - start) * i / (n - 1)
        if i == mid:
            base = max(start, end) * rng.uniform(1.15, 1.35)
        v = base + (rng.uniform(-noise, noise) if 0 < i < n - 1 else 0)
        out.append(round(min(max(v, lo), hi), digits))
    return out


def _shares(rng: random.Random, n: int) -> list[float]:
    raw = [rng.uniform(4, 40) for _ in range(n)]
    total = sum(raw)
    vals = [round(r * 100 / total) for r in raw]
    vals[vals.index(max(vals))] += 100 - sum(vals)
    return [float(v) for v in vals]


def _years(start: int, end: int, step: int) -> list[str]:
    return [str(y) for y in range(start, end + 1, step)]


MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


# ---- line -----------------------------------------------------------------------------------
def line_internet(rng: random.Random) -> dict:
    years = _years(2000, 2020, 4)
    countries = rng.sample(["Canada", "Brazil", "Vietnam", "Germany", "Kenya", "Japan"], 3)
    starts = sorted(rng.sample(range(5, 55), 3), reverse=True)
    series = [{"name": c, "values": _walk(rng, len(years), s, min(96, s + rng.randint(25, 70)), 4, 0, 100)}
              for c, s in zip(countries, starts, strict=True)]  # fmt: skip
    return {"chart_type": "line", "title": "Households with internet access, 2000–2020",
            "description": f"the percentage of households with internet access in {', '.join(countries[:-1])} and "
                           f"{countries[-1]} between 2000 and 2020",
            "unit": "%", "x_label": "Year", "y_label": "% of households", "categories": years, "series": series}  # fmt: skip


def line_museums(rng: random.Random) -> dict:
    years = _years(2012, 2022, 2)
    names = ["Science Museum", "History Museum", "Art Gallery"]
    series = []
    for i, n in enumerate(names):
        s = rng.uniform(1.5, 4.5)
        series.append({"name": n, "values": _walk(rng, len(years), s, s * rng.uniform(0.5, 1.8), 0.4, 0.2, 20,
                                                  peak=(i == 0), digits=1)})  # fmt: skip
    return {"chart_type": "line", "title": "Visitors to three museums in a city, 2012–2022",
            "description": "the number of visitors (in millions) to three museums in a European city from 2012 to 2022",
            "unit": "million visitors", "x_label": "Year", "y_label": "Visitors (millions)", "categories": years,
            "series": series}  # fmt: skip


def line_temperature(rng: random.Random) -> dict:
    cities = rng.sample([("Sydney", -1), ("Moscow", 1), ("Toronto", 1), ("Cape Town", -1), ("Seoul", 1)], 2)
    series = []
    for name, hemi in cities:
        base, amp = rng.uniform(8, 16), rng.uniform(6, 14)
        vals = [round(base + hemi * amp * -math.cos(m / 12 * 2 * math.pi), 1) for m in range(12)]
        series.append({"name": name, "values": vals})
    return {"chart_type": "line", "title": "Average monthly temperature in two cities",
            "description": f"the average monthly temperature (in °C) in {cities[0][0]} and {cities[1][0]} over a year",
            "unit": "°C", "x_label": "Month", "y_label": "Temperature (°C)", "categories": MONTHS, "series": series}  # fmt: skip


# ---- bar ------------------------------------------------------------------------------------
def bar_spending(rng: random.Random) -> dict:
    cats = ["Food", "Housing", "Transport", "Leisure", "Education"]
    countries = rng.sample(
        [
            ("the UK", "UK"),
            ("Australia", "Australia"),
            ("Singapore", "Singapore"),
            ("Mexico", "Mexico"),
            ("Italy", "Italy"),
        ],
        2,
    )
    series = [
        {"name": short, "values": [float(rng.randrange(20, 320, 5)) for _ in cats]} for _, short in countries
    ]
    countries = [long for long, _ in countries]
    return {"chart_type": "bar", "title": "Weekly family spending by category",
            "description": f"the average amount of money (in US dollars) spent per week by families in "
                           f"{countries[0]} and {countries[1]} on five categories",
            "unit": "US$", "x_label": "Category", "y_label": "US$ per week", "categories": cats, "series": series}  # fmt: skip


def bar_exercise(rng: random.Random) -> dict:
    ages = ["16–24", "25–34", "35–44", "45–54", "55–64", "65+"]
    men = _walk(rng, len(ages), rng.randint(55, 75), rng.randint(15, 30), 6, 0, 100)
    women = _walk(rng, len(ages), rng.randint(40, 60), rng.randint(20, 35), 6, 0, 100)
    return {"chart_type": "bar", "title": "Adults doing regular exercise by age group, 2023",
            "description": "the percentage of men and women in six age groups who did regular exercise in 2023",
            "unit": "%", "x_label": "Age group", "y_label": "% doing regular exercise", "categories": ages,
            "series": [{"name": "Men", "values": men}, {"name": "Women", "values": women}]}  # fmt: skip


def bar_energy_stacked(rng: random.Random) -> dict:
    years = _years(1990, 2020, 10)
    coal = _walk(rng, 4, rng.randint(120, 180), rng.randint(30, 70), 10)
    gas = _walk(rng, 4, rng.randint(40, 70), rng.randint(70, 110), 8)
    nuclear = _walk(rng, 4, rng.randint(30, 50), rng.randint(25, 45), 4)
    renew = _walk(rng, 4, rng.randint(3, 10), rng.randint(60, 120), 8)
    return {"chart_type": "bar", "stacked": True, "title": "Electricity generation by source, 1990–2020",
            "description": "the amount of electricity (in terawatt-hours) generated from four sources in one country "
                           "between 1990 and 2020",
            "unit": "TWh", "x_label": "Year", "y_label": "Electricity (TWh)", "categories": years,
            "series": [{"name": "Coal", "values": coal}, {"name": "Natural gas", "values": gas},
                       {"name": "Nuclear", "values": nuclear}, {"name": "Renewables", "values": renew}]}  # fmt: skip


# ---- pie ------------------------------------------------------------------------------------
def pie_energy(rng: random.Random) -> dict:
    cats = ["Gas", "Electricity", "Oil", "Coal", "Solar", "Wood"]
    return {"chart_type": "pie", "title": "Household energy sources, 1990 and 2020",
            "description": "the main sources of energy used in homes in one country in 1990 and 2020",
            "unit": "%", "categories": cats,
            "series": [{"name": "1990", "values": _shares(rng, 6)}, {"name": "2020", "values": _shares(rng, 6)}]}  # fmt: skip


def pie_student_time(rng: random.Random) -> dict:
    cats = ["Lectures", "Self-study", "Part-time work", "Sport", "Socialising"]
    return {"chart_type": "pie", "title": "How university students spend their week",
            "description": "how first-year and final-year students at a university spend their time in a typical week",
            "unit": "%", "categories": cats,
            "series": [{"name": "First-year students", "values": _shares(rng, 5)},
                       {"name": "Final-year students", "values": _shares(rng, 5)}]}  # fmt: skip


# ---- table ----------------------------------------------------------------------------------
def table_students(rng: random.Random) -> dict:
    cols = ["2010", "2015", "2020"]
    countries = ["USA", "UK", "Australia", "Canada", "Germany", "Japan"]
    rows = []
    for c in countries:
        s = rng.randint(40, 700)
        rows.append(
            {"label": c, "values": [float(v) for v in _walk(rng, 3, s, s * rng.uniform(0.7, 1.9), 20, 5)]}
        )
    return {"chart_type": "table", "title": "International students by host country (thousands)",
            "description": "the number of international students (in thousands) in six countries in 2010, 2015 and 2020",
            "unit": "thousand students", "table": {"columns": cols, "rows": rows}}  # fmt: skip


def table_transport(rng: random.Random) -> dict:
    cols = ["Car", "Bus", "Train", "Bicycle", "Walking"]
    cities = ["London", "Paris", "Tokyo", "Hanoi", "Berlin"]
    rows = [{"label": c, "values": _shares(rng, 5)} for c in cities]
    return {"chart_type": "table", "title": "How people travel to work in five cities (%)",
            "description": "the percentage of commuters using five different ways of travelling to work in five cities",
            "unit": "%", "table": {"columns": cols, "rows": rows}}  # fmt: skip


# ---- mixed (bar + line, one shared axis) ----------------------------------------------------
def mixed_passengers(rng: random.Random) -> dict:
    years = _years(2015, 2022, 1)
    train = _walk(rng, len(years), rng.randint(20, 35), rng.randint(30, 45), 3, 1, digits=1)
    bus = _walk(rng, len(years), rng.randint(30, 45), rng.randint(15, 30), 3, 1, digits=1)
    if len(years) > 5:  # a pandemic-style dip
        train[5], bus[5] = round(train[5] * 0.45, 1), round(bus[5] * 0.5, 1)
    total = [round(a + b, 1) for a, b in zip(train, bus, strict=True)]
    return {"chart_type": "mixed", "title": "Public transport passengers in a city, 2015–2022",
            "description": "the number of passengers (in millions) who used trains and buses in a city between 2015 "
                           "and 2022, together with the total",
            "unit": "million passengers", "x_label": "Year", "y_label": "Passengers (millions)", "categories": years,
            "series": [{"name": "Train", "values": train, "mark": "bar"}, {"name": "Bus", "values": bus, "mark": "bar"},
                       {"name": "Total", "values": total, "mark": "line"}]}  # fmt: skip


def mixed_sales(rng: random.Random) -> dict:
    months = MONTHS[:6]
    online = _walk(rng, 6, rng.randint(40, 80), rng.randint(90, 160), 10)
    store = _walk(rng, 6, rng.randint(100, 150), rng.randint(60, 110), 10)
    avg = [round((a + b) / 2, 1) for a, b in zip(online, store, strict=True)]
    return {"chart_type": "mixed", "title": "Monthly sales of a clothing company, January–June",
            "description": "the value of online and in-store sales (in thousands of US dollars) of a clothing company "
                           "from January to June, together with the average of the two",
            "unit": "thousand US$", "x_label": "Month", "y_label": "Sales (US$ thousands)", "categories": months,
            "series": [{"name": "Online", "values": online, "mark": "bar"},
                       {"name": "In-store", "values": store, "mark": "bar"},
                       {"name": "Average", "values": avg, "mark": "line"}]}  # fmt: skip


# ---- process --------------------------------------------------------------------------------
def process_glass(rng: random.Random) -> dict:
    return {"chart_type": "process", "title": "Recycling glass bottles", "cyclic": True,
            "description": "how glass bottles are recycled",
            "stages": [{"label": "Collection", "detail": "Used bottles are collected from bottle banks"},
                       {"label": "Transport to plant", "detail": "Taken by truck to a recycling plant"},
                       {"label": "Cleaning", "detail": "Washed with high-pressure water"},
                       {"label": "Sorting by colour", "detail": "Separated into green, brown and clear glass"},
                       {"label": "Crushing and melting", "detail": "Crushed and melted in a furnace at 1,500°C"},
                       {"label": "Moulding", "detail": "Molten glass is shaped into new bottles"},
                       {"label": "Filling and delivery", "detail": "New bottles are filled and sent to shops"}]}  # fmt: skip


def process_chocolate(rng: random.Random) -> dict:
    return {"chart_type": "process", "title": "How chocolate is produced", "cyclic": False,
            "description": "the process of making chocolate from cocoa beans",
            "stages": [{"label": "Harvesting pods", "detail": "Ripe cocoa pods are cut from the trees"},
                       {"label": "Fermentation", "detail": "Beans are removed and left to ferment for a week"},
                       {"label": "Drying", "detail": "Beans are dried in the sun for several days"},
                       {"label": "Transport", "detail": "Dried beans are packed in sacks and shipped"},
                       {"label": "Roasting", "detail": "Beans are roasted at 350°C"},
                       {"label": "Crushing", "detail": "Outer shells are removed and the beans are crushed"},
                       {"label": "Pressing", "detail": "The paste is pressed to produce liquid chocolate"}]}  # fmt: skip


# ---- map ------------------------------------------------------------------------------------
def map_village(rng: random.Random) -> dict:
    then, now = rng.choice([("1995", "today"), ("1990", "2020"), ("2000", "2025")])
    before = [
        {"name": "Main road", "kind": "road", "x": 0, "y": 45, "w": 100, "h": 8},
        {"name": "Farmland", "kind": "green", "x": 5, "y": 5, "w": 40, "h": 35},
        {"name": "Forest", "kind": "green", "x": 60, "y": 5, "w": 35, "h": 35},
        {"name": "Houses", "kind": "housing", "x": 10, "y": 60, "w": 30, "h": 25},
        {"name": "School", "kind": "building", "x": 55, "y": 62, "w": 15, "h": 15},
        {"name": "River", "kind": "water", "x": 80, "y": 55, "w": 8, "h": 45},
    ]
    after = [
        {"name": "Main road", "kind": "road", "x": 0, "y": 45, "w": 100, "h": 8},
        {"name": "Housing estate", "kind": "housing", "x": 5, "y": 5, "w": 40, "h": 35},
        {"name": "Forest", "kind": "green", "x": 70, "y": 5, "w": 25, "h": 35},
        {"name": "Car park", "kind": "facility", "x": 50, "y": 10, "w": 15, "h": 20},
        {"name": "Houses", "kind": "housing", "x": 10, "y": 60, "w": 30, "h": 25},
        {"name": "School", "kind": "building", "x": 55, "y": 62, "w": 22, "h": 15},
        {"name": "River", "kind": "water", "x": 80, "y": 55, "w": 8, "h": 45},
        {"name": "Supermarket", "kind": "building", "x": 45, "y": 85, "w": 25, "h": 12},
    ]
    return {"chart_type": "map", "title": f"A village in {then} and {now}",
            "description": f"the changes that took place in a village between {then} and {now}",
            "maps": [{"label": then, "features": before}, {"label": now, "features": after}]}  # fmt: skip


def map_campus(rng: random.Random) -> dict:
    before = [
        {"name": "Library", "kind": "building", "x": 10, "y": 10, "w": 25, "h": 20},
        {"name": "Sports field", "kind": "green", "x": 50, "y": 10, "w": 40, "h": 35},
        {"name": "Path", "kind": "road", "x": 0, "y": 50, "w": 100, "h": 6},
        {"name": "Lecture hall", "kind": "building", "x": 10, "y": 65, "w": 30, "h": 25},
        {"name": "Car park", "kind": "facility", "x": 60, "y": 65, "w": 30, "h": 25},
    ]
    after = [
        {"name": "Library", "kind": "building", "x": 10, "y": 10, "w": 25, "h": 20},
        {"name": "Sports centre", "kind": "building", "x": 50, "y": 10, "w": 25, "h": 25},
        {"name": "Garden", "kind": "green", "x": 78, "y": 10, "w": 15, "h": 25},
        {"name": "Path", "kind": "road", "x": 0, "y": 50, "w": 100, "h": 6},
        {"name": "Lecture hall", "kind": "building", "x": 10, "y": 65, "w": 30, "h": 25},
        {"name": "Student housing", "kind": "housing", "x": 60, "y": 65, "w": 30, "h": 25},
    ]
    return {"chart_type": "map", "title": "A university campus, 2010 and now",
            "description": "a university campus in 2010 and the campus as it is today",
            "maps": [{"label": "2010", "features": before}, {"label": "Today", "features": after}]}  # fmt: skip


TEMPLATES: dict[str, list[Callable[[random.Random], dict]]] = {
    "line": [line_internet, line_museums, line_temperature],
    "bar": [bar_spending, bar_exercise, bar_energy_stacked],
    "pie": [pie_energy, pie_student_time],
    "table": [table_students, table_transport],
    "mixed": [mixed_passengers, mixed_sales],
    "process": [process_glass, process_chocolate],
    "map": [map_village, map_campus],
}


def generate(chart_type: str, topic: str | None, seed: int, stacked: bool | None = None) -> ChartSpec:
    rng = random.Random(seed)
    options = TEMPLATES[chart_type]
    if chart_type == "bar" and stacked is not None:
        options = [f for f in options if (f is bar_energy_stacked) == stacked] or options
    words = set(re.findall(r"[a-z]{4,}", (topic or "").lower()))
    scored = [(len(words & set(re.findall(r"[a-z]{4,}", f.__name__ + " " + (f(random.Random(0))["description"])))), f)
              for f in options]  # fmt: skip
    best = max(s for s, _ in scored)
    pick = rng.choice([f for s, f in scored if s == best])
    return ChartSpec.model_validate(pick(rng))
