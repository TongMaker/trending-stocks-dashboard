"""Real-price replay for options.simulate: Alpaca's historical daily SPY option bars (available from early 2024).

Strikes are chosen as the live bot chooses them: the contract whose own price implies the delta closest to the target
(market=False: by the formula at that day's VIX, whose skew is measured new every day). If a contract did not trade on the
entry day, the nearest one that did is used. Positions are marked and closed at each contract's real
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


def implied_delta(kind, px, s, k, t):
    """|delta| of a contract at the volatility its own price implies; None if the price is below its exercise value."""
    lo, hi = 0.01, 4.0
    if not px or px <= O.bs(kind, s, k, t, lo)[0]:
        return None
    for _ in range(40):
        m = (lo + hi) / 2
        lo, hi = (m, hi) if O.bs(kind, s, k, t, m)[0] < px else (lo, m)
    return abs(O.bs(kind, s, k, t, lo)[1])


class RealPricer:
    name = "real"

    def __init__(self, fetch=None, market=True):
        self.market = market                       # True: strikes by the market's own delta, as the live bot takes them; False: by the formula's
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
        for i in range(0, len(need), 100):                                                       # Alpaca: at most 100 contracts a request
            chunk = need[i:i + 100]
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

    def market_legs(self, spec, d, s, t, atm, exp):
        """The live bot's choice (options_trader.choose_legs): the contract whose own delta is closest to the target, wings by % of the price."""
        legs, shorts, move = [], {}, atm * t ** 0.5
        for kind, side, delta, wing in spec.legs:
            out = -1 if kind == "put" else 1
            if delta is None:
                k = round(shorts[kind] + out * wing * s)
            elif delta == 0.5:
                k = round(s)
            else:
                ks = [round(s) + out * i for i in range(int(0.2 * move * s), int(3 * move * s) + 2)]          # deltas of about 0.45 to 0.05
                self.ensure([occ(exp, kind, k) for k in ks], d, exp)
                got = {k: implied_delta(kind, (self.bars.get(occ(exp, kind, k)) or {}).get(d), s, k, t) for k in ks}
                got = {k: x for k, x in got.items() if x is not None}
                k = min(got, key=lambda k: abs(got[k] - delta)) if got else O.strike_for_delta(kind, s, t, atm, delta)
            if side < 0:
                shorts[kind] = k
            legs.append({"kind": kind, "side": side, "k": float(k)})
        return legs

    # ---- the pricer interface used by options.simulate
    def open(self, spec, d, s, t, atm, exp):
        legs = self.market_legs(spec, d, s, t, atm, exp) if self.market else O.open_legs(spec, s, t, atm)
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
