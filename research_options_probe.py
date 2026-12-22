"""Probe: which index/ETF option roots does this Alpaca account get (contracts, snapshots, historical bars)?"""
from __future__ import annotations

from datetime import date, timedelta

import alpaca_api as A


def main():
    today = date.today()
    for root in ("XSP", "SPX", "SPXW", "IVV", "VOO", "SPLG", "SPY"):
        try:
            cs = A.option_contracts(root, status="active", expiration_date_gte=(today + timedelta(days=20)).isoformat(),
                                    expiration_date_lte=(today + timedelta(days=40)).isoformat())
        except Exception as e:
            print(f"{root}: contracts error {e}")
            continue
        print(f"{root}: {len(cs)} active contracts 20–40 days out" + (f" e.g. {cs[0]['symbol']} style={cs[0].get('style')} "
              f"root={cs[0].get('root_symbol')} size={cs[0].get('size')}" if cs else ""))
        if not cs:
            continue
        try:
            sn = A.option_snapshots(root, expiration_date=cs[0]["expiration_date"])
            q = next(iter(sn.values()), {}).get("latestQuote")
            print(f"   snapshots: {len(sn)} | sample quote {q}")
        except Exception as e:
            print(f"   snapshots error {e}")
        try:
            old = A.option_contracts(root, status="inactive", expiration_date="2025-06-20")
            print(f"   expired 2025-06-20 contracts: {len(old)}")
            if old:
                sym = old[len(old) // 2]["symbol"]
                j = A.call("GET", A.DATA + "/v1beta1/options/bars" + A._q({"symbols": sym, "timeframe": "1Day",
                                                                             "start": "2025-05-01", "end": "2025-06-21"}))
                print(f"   bars {sym}: {len((j.get('bars') or {}).get(sym, []))} days")
        except Exception as e:
            print(f"   history error {e}")


if __name__ == "__main__":
    main()
