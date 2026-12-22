"""Real-price replay for options.simulate: Alpaca's historical daily SPY option bars (available from early 2024).

Strikes are chosen exactly as in the model test (target delta from the model at that day's VIX), then snapped to the
nearest listed strike that actually traded on the entry day. Positions are marked and closed at each contract's real
daily close (carried forward on days it did not trade); expiry settles at intrinsic value. Fill cost per leg: half a
spread of max($0.01, 0.8% of the price) — the median real SPY half-spread measured by research_options.py — plus
$0.02 regulatory fees per contract.
"""
from __future__ import annotations

from datetime import date, timedelta

import alpaca_api as A
import options as O

HALF_SPREAD = 0.008
OFFSETS = (0, 1, -1, 2, -2, 3, -3, 5, -5)


def occ(exp: date, kind: str, k: float, root="SPY"):
    return f"{root}{exp:%y%m%d}{'C' if kind == 'call' else 'P'}{int(round(k * 1000)):08d}"


class RealPricer:
    name = "real"

    def __init__(self, fetch=None):
        self.bars: dict[str, dict] = {}            # symbol -> {date: close}
        self.fetch = fetch or self._fetch
        self.missing_opens = 0
        self.fallback_marks = 0

    def _fetch(self, symbols, start: date, end: date):
        """Historical bars only: requests reaching into the last day count as real-time data (needs an OPRA
        agreement), so `end` is capped at yesterday."""
        end = min(end, date.today() - timedelta(days=2))
        if end < start:
            return {}
        out, token = {}, None
        for _ in range(20):
            j = A.call("GET", A.DATA + "/v1beta1/options/bars" + A._q({
                "symbols": ",".join(symbols), "timeframe": "1Day", "start": start.isoformat(),
                "end": (end + timedelta(days=1)).isoformat(), "limit": 10000, "page_token": token}))
            for s, rows in (j.get("bars") or {}).items():
                out.setdefault(s, []).extend(rows)
            token = j.get("next_page_token")
            if not token:
                break
        return out

    def ensure(self, symbols, start, end):
        need = [s for s in symbols if s not in self.bars]
        for i in range(0, len(need), 50):
            chunk = need[i:i + 50]
            try:
                got = self.fetch(chunk, start, end)
            except A.AlpacaError as e:
                print(f"option bars {chunk[0]}…: {e}")
                got = {}
            for s in chunk:
                self.bars[s] = {date.fromisoformat(r["t"][:10]): float(r["c"]) for r in got.get(s, [])}

    def px(self, sym, d):
        """Last real close on or before d (None if the contract had not traded yet)."""
        b = self.bars.get(sym) or {}
        best = None
        for x, c in b.items():
            if x <= d and (best is None or x > best[0]):
                best = (x, c)
        return best[1] if best else None

    # ---- the pricer interface used by options.simulate
    def open(self, spec, d, s, t, atm, exp):
        legs = O.open_legs(spec, s, t, atm)
        cands = {(i, off): occ(exp, l["kind"], l["k"] + off) for i, l in enumerate(legs) for off in OFFSETS}
        self.ensure(list(cands.values()), d, exp)
        out = []
        for i, l in enumerate(legs):
            pick = next((off for off in OFFSETS if d in (self.bars.get(cands[(i, off)]) or {})), None)
            if pick is None:
                self.missing_opens += 1
                return None
            out.append({**l, "k": l["k"] + pick, "sym": cands[(i, pick)]})
        return out

    def value(self, legs, d, s, t, atm):
        v = 0.0
        for l in legs:
            p = self.px(l["sym"], d)
            if p is None:
                self.fallback_marks += 1
                p = O.price(l["kind"], s, l["k"], t, atm)
            v += l["side"] * p
        return v

    def cost(self, legs, d, s, t, atm):
        c = 0.0
        for l in legs:
            p = self.px(l["sym"], d) or O.price(l["kind"], s, l["k"], t, atm)
            c += max(0.01, HALF_SPREAD * p)
        return c * 100 + O.FEE * len(legs)
