import numpy as np
from sklearn.metrics import cohen_kappa_score

LEVELS = ["A1", "A2", "B1", "B2", "C1", "C2"]


def lvl(x):
    x = (x or "").strip().upper().rstrip("+")
    return LEVELS.index(x) if x in LEVELS else None


def boot(fn, n, B=2000, seed=0):
    rng = np.random.default_rng(seed)
    vals = []
    for _ in range(B):
        idx = rng.integers(0, n, n)
        try:
            vals.append(fn(idx))
        except Exception:
            pass
    return float(np.percentile(vals, 2.5)), float(np.percentile(vals, 97.5))


def ordinal_report(gold, pred):
    g = np.array(gold)
    p = np.array(pred)
    n = len(g)
    qwk = lambda i: cohen_kappa_score(g[i], p[i], weights="quadratic", labels=list(range(6)))
    lwk = lambda i: cohen_kappa_score(g[i], p[i], weights="linear", labels=list(range(6)))
    ex = lambda i: float(np.mean(g[i] == p[i]))
    adj = lambda i: float(np.mean(abs(g[i] - p[i]) <= 1))
    out = {"n": n}
    for name, f in [("qwk", qwk), ("lwk", lwk), ("exact", ex), ("within1", adj)]:
        v = f(np.arange(n))
        lo, hi = boot(f, n)
        out[name] = [round(v, 3), round(lo, 3), round(hi, 3)]
    out["mean_bias"] = round(float(np.mean(p - g)), 3)
    cm = np.zeros((6, 6), int)
    for a, b in zip(g, p):
        cm[a, b] += 1
    out["confusion_gold_rows"] = cm.tolist()
    return out


def mean_ci(xs):
    xs = np.array([x for x in xs if x is not None], float)
    n = len(xs)
    if n == 0:
        return [None, None, None, 0]
    lo, hi = boot(lambda i: float(np.mean(xs[i])), n)
    return [round(float(xs.mean()), 3), round(lo, 3), round(hi, 3), n]
