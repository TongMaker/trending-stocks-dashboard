"""Meta-labeling (López de Prado, 2018): a second model that decides whether to TAKE a method's signal.

The trading methods stay rule-based and say when and in which direction to trade. A gradient-boosted classifier,
trained only on past trades, estimates the chance that a signal ends with a profit AFTER costs, from what is known
at the signal bar (time of day, volatility, distance from VWAP, gap, opening volume, trend, the market's state, the
method). Signals below a probability threshold are skipped. Few, better trades is the aim, because costs, not the
direction calls, are what sank the 20 benchmarked methods.

Needs numpy + scikit-learn (research and, if adopted, the live runner).
"""
from __future__ import annotations

import math

import strategy as S

FEATURES = ("tod", "side", "atrp", "vwap_z", "day_ret", "gap", "rvol", "rsi", "ema_x", "dtrend", "spy_ret",
            "spy_vwap", "bw_rank", "vol_ratio", "rs")


def _num(x):
    return float("nan") if x is None else float(x)


def features(b: dict, sb: dict | None, side: str) -> list[float]:
    """Feature vector for a signal on the completed bar `b` (sb = SPY bar at the same time). No look-ahead: every
    input is a field of bars that have already closed."""
    c, atr = b["c"], b.get("atr") or 0.0
    t = b["end"].time()
    pc = b.get("prev_close")
    sret = sb.get("day_ret") if sb else None
    return [t.hour * 60 + t.minute - 570, 1.0 if side == "long" else -1.0,
            atr / c if c else float("nan"),
            (c - b["vwap"]) / atr if atr else float("nan"),
            _num(b.get("day_ret")),
            (b["d_open"] / pc - 1) if pc and b.get("d_open") else float("nan"),
            _num(b.get("f5_rvol")), _num(b.get("rsi")),
            (b["ema_x"] / atr) if atr and b.get("ema_x") is not None else float("nan"),
            float("nan") if b.get("dtrend") is None else float(b["dtrend"]),
            _num(sret), float("nan") if not sb else float(sb["c"] > sb["vwap"]),
            _num(b.get("bw_rank")),
            (b["v"] / b["vsma"]) if b.get("vsma") else float("nan"),
            (b["day_ret"] - sret) if b.get("day_ret") is not None and sret is not None else float("nan")]


def trade_rows(res: dict, series: dict, spy, method_idx: int) -> tuple[list, list, list]:
    """(X, y, t0) for the trades of an engine result: features of each trade's signal bar (the bar that ended when
    the entry filled), label = net P&L > 0."""
    idx = {s: {b["end"]: b for b in bars} for s, bars in series.items()}
    X, y, t = [], [], []
    from datetime import datetime
    for tr in res["trades"]:
        t0 = datetime.fromisoformat(tr["t0"])
        b = idx.get(tr["sym"], {}).get(t0)
        if b is None:
            continue
        X.append(features(b, S.spy_bar_at(spy, b["end"]), tr["side"]) + [method_idx])
        y.append(1 if tr["pnl"] > 0 else 0)
        t.append(t0.date())
    return X, y, t


def fit(X, y):
    import numpy as np
    from sklearn.ensemble import HistGradientBoostingClassifier
    m = HistGradientBoostingClassifier(max_depth=3, learning_rate=0.05, max_iter=200, min_samples_leaf=40,
                                       l2_regularization=1.0, random_state=7)
    m.fit(np.array(X, dtype=float), np.array(y))
    return m


class Vetoed:
    """Wrap a method: its signals are taken only when the model's win probability is >= `thr`."""

    def __init__(self, inner: S.Method, model, thr: float, method_idx: int):
        self.inner, self.model, self.thr, self.mi = inner, model, thr, method_idx
        self.vetoed = 0

    def __getattr__(self, name):          # everything else behaves as the wrapped method
        return getattr(self.inner, name)

    def decide(self, b, sym=None):
        side = self.inner.decide(b, sym)
        if not side:
            return None
        import numpy as np
        x = features(b, S.spy_bar_at(self.inner.spy, b["end"]), side) + [self.mi]
        p = self.model.predict_proba(np.array([x], dtype=float))[0, 1]
        if p < self.thr:
            self.vetoed += 1
            return None
        return side


def auc(y, p):
    pos = [q for q, l in zip(p, y) if l]
    neg = [q for q, l in zip(p, y) if not l]
    if not pos or not neg:
        return None
    wins = sum(1.0 if a > b_ else 0.5 if a == b_ else 0.0 for a in pos for b_ in neg)
    return wins / (len(pos) * len(neg))


def safe_log(x):
    return math.log(x) if x > 0 else float("-inf")
