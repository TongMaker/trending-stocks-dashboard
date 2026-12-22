"""Probe: how much historical SPY option price data does this Alpaca account get? (research.yml mode options_probe)"""
from __future__ import annotations

import alpaca_api as A


def bars(symbols, start, end):
    out, token = {}, None
    for _ in range(20):
        j = A.call("GET", A.DATA + "/v1beta1/options/bars" + A._q({"symbols": ",".join(symbols), "timeframe": "1Day",
                                                                    "start": start, "end": end, "limit": 10000,
                                                                    "page_token": token}))
        for s, rows in (j.get("bars") or {}).items():
            out.setdefault(s, []).extend(rows)
        token = j.get("next_page_token")
        if not token:
            break
    return out


def main():
    for exp, lo, hi in (("2023-06-16", 420, 440), ("2024-02-16", 490, 505), ("2024-03-15", 505, 515),
                        ("2025-04-17", 520, 540), ("2026-06-18", 690, 700), ("2026-11-20", 700, 710)):
        try:
            cs = A.option_contracts("SPY", status="inactive", expiration_date=exp, type="put",
                                    strike_price_gte=str(lo), strike_price_lte=str(hi))
        except Exception as e:
            print(f"contracts {exp}: {e}")
            continue
        syms = [c["symbol"] for c in cs][:6]
        print(f"contracts expiring {exp} (puts {lo}-{hi}): {len(cs)} | e.g. {syms[:3]}")
        if not syms:
            continue
        try:
            y, m, d = exp.split("-")
            b = bars(syms, f"{int(y) - (1 if m == '01' else 0)}-{(int(m) - 2) % 12 + 1:02d}-01", exp)
            for s in syms[:3]:
                rows = b.get(s, [])
                print(f"   bars {s}: {len(rows)} days" + (f" first {rows[0]['t'][:10]} c={rows[0]['c']} last {rows[-1]['t'][:10]} c={rows[-1]['c']}"
                                                         if rows else ""))
        except Exception as e:
            print(f"   bars {exp}: {e}")


if __name__ == "__main__":
    main()
