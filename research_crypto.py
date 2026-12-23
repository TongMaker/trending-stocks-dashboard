"""research.yml mode crypto: long-only intraday crypto on 5- and 10-minute bars (Alpaca spot, UTC days, 24/7).

Declared before the run:
  * in-sample START -> IS_END chooses everything (method, bar size, entry type, coin list rule); OOS is only reported;
  * signal on a bar's close, fill at the NEXT bar's open; stop checked on lows, gaps fill at the open;
  * costs per side: taker fee 0.25% (maker 0.15% for resting limit entries that trade through) + the coin's own
    half-spread measured on Alpaca's book (at least 2 bps);
  * positions last at most 24 hours; five equal slots; no shorts and no leverage (Alpaca spot has neither);
  * coin lists are re-ranked daily from data up to the previous UTC close, so they can be traded live as tested.
"""
from __future__ import annotations

import json
import math
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import numpy as np

import alpaca_api as A
from crypto_signals import DAY, MAKER, SLOTS, STABLE, TAKER, lists, signals, stop_frac, tenmin

START, IS_END = "2024-01-01", "2025-12-31"


def load():
    assets = A.trade("GET", "/v2/assets", status="active", asset_class="crypto")
    syms = sorted(a["symbol"] for a in assets if a.get("tradable") and a["symbol"].endswith("/USD")
                  and a["symbol"].split("/")[0] not in STABLE)
    print("coins:", " ".join(syms), flush=True)
    acct = A.trade("GET", "/v2/account")
    print("account crypto status:", acct.get("crypto_status"), "| tier", acct.get("crypto_tier"),
          "| example asset", json.dumps({k: v for k, v in next(a for a in assets if a["symbol"] == "BTC/USD").items() if k != "id"}))
    half = {}
    for _ in range(5):
        for s, q in A.crypto_quotes(syms).items():
            if q.get("ap") and q.get("bp"):
                half.setdefault(s, []).append((q["ap"] - q["bp"]) / (q["ap"] + q["bp"]))
        time.sleep(4)
    half = {s: max(0.0002, float(np.median(v))) for s, v in half.items()}
    print("half-spread bps:", " ".join(f"{s.split('/')[0]} {v*1e4:.1f}" for s, v in sorted(half.items(), key=lambda x: x[1])), flush=True)
    t0 = int(datetime.fromisoformat(START).replace(tzinfo=timezone.utc).timestamp())
    now = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    n = (int(now.timestamp()) - t0) // 300
    data = {}

    def fetch(s):
        x = np.full((n, 5), np.nan)
        for r in A.crypto_bars([s], "5Min", START + "T00:00:00Z", now.strftime("%Y-%m-%dT%H:%M:%SZ")).get(s) or []:
            i = (int(datetime.fromisoformat(r["t"].replace("Z", "+00:00")).timestamp()) - t0) // 300
            if 0 <= i < n:
                x[i] = r["o"], r["h"], r["l"], r["c"], r.get("v") or 0
        return x
    known = [s for s in syms if s in half]
    with ThreadPoolExecutor(5) as ex:
        got = dict(zip(known, ex.map(fetch, known)))
    for s, x in got.items():
        have = ~np.isnan(x[:, 3])
        if have.sum() < 60 * DAY:
            print(f"{s}: only {have.sum()} bars, skipped")
            continue
        last = np.maximum.accumulate(np.where(have, np.arange(n), -1))
        c = np.where(last >= 0, x[np.maximum(last, 0), 3], np.nan)
        for k in (0, 1, 2, 3):
            x[:, k] = np.where(have, x[:, k], c)
        x[:, 4] = np.where(have, x[:, 4], 0.0)
        data[s] = x
        print(f"{s}: first {START if have[0] else datetime.fromtimestamp(t0 + int(np.argmax(have)) * 300, timezone.utc).date()} "
              f"bars present {have[np.argmax(have):].mean():.0%}, traded {(x[:, 4] > 0).mean():.0%}", flush=True)
    return data, half, t0, n


def walk(x, enter, leave, stopd, tf, cost_in, cost_out, limit, t_lo, t_hi):
    """Trades [(exit bar, net return, gross return)] of one coin; at most one position, at most 24 h."""
    o, h, l, c, _ = x.T
    n, hold, trades = len(c), 24 * 60 // tf, []
    ent = np.flatnonzero(enter[t_lo:t_hi]) + t_lo
    lv = np.flatnonzero(leave)
    i = -1
    for e in ent.tolist():
        if e <= i or e + 2 >= n:
            continue
        sd = stopd[e]
        if not sd == sd or sd <= 0:
            continue
        a = e + 1
        if limit:
            if not l[a] < c[e]:
                continue
            px = min(o[a], c[e])
        else:
            px = o[a]
        k = np.searchsorted(lv, a)
        z = min(a + hold, n - 1, (lv[k] + 1) if k < len(lv) else n - 1)       # exit at that bar's open
        stop = px * (1 - stop_frac(sd))
        w = l[a:z]
        hit = np.flatnonzero(w <= stop)
        if len(hit):
            z = a + int(hit[0])
            out = min(o[z], stop) if z > a else stop
        else:
            out = o[z]
        g = out / px - 1
        trades.append((z, (1 + g) * (1 - cost_out) * (1 - cost_in) - 1, g))
        i = z
    return trades


def stats(trades, days, d_lo, d_hi, weight):
    r = np.zeros(days)
    for z, net in trades:
        r[z] += weight * net
    r = r[d_lo:d_hi]
    eq = np.cumprod(1 + r)
    sd = r.std()
    dd = (eq / np.maximum.accumulate(np.maximum(eq, 1)) - 1).min()
    return {"total": round(float(eq[-1] - 1), 4), "sharpe": round(float(r.mean() / sd * math.sqrt(365)), 2) if sd else 0.0,
            "dd": round(float(dd), 4)}, r


def main():
    t0 = time.time()
    data, half, ts0, n = load()
    days = n // DAY
    d0 = datetime.fromtimestamp(ts0, timezone.utc).date()
    is_hi = (datetime.fromisoformat(IS_END).date() - d0).days + 1
    lo = 45                                                            # warm-up
    print(f"{len(data)} coins, {days} days, in-sample {d0 + timedelta(days=lo)} -> {IS_END}, out-of-sample -> {d0 + timedelta(days=days-1)} "
          f"| {time.time()-t0:.0f}s", flush=True)
    L, syms = lists(data, days)
    sig = {}
    for s, x in data.items():
        for tf in (5, 10):
            if tf == 10:
                y = tenmin(x)
            else:
                y = x
            sig[(s, tf)] = (y, *signals(y, tf))
    btc = {tf: sig[("BTC/USD", tf)][2] for tf in (5, 10)}
    print(f"signals {time.time()-t0:.0f}s", flush=True)
    for s in ("BTC/USD", "ETH/USD"):
        c = data[s][DAY - 1::DAY, 3][:days]
        f = lambda a, b: f"{c[b]/c[a]-1:+.1%} (worst drop {(c[a:b+1]/np.maximum.accumulate(c[a:b+1])-1).min():.1%})"
        print(f"HOLD {s} IS {f(lo, is_hi-1)} | OOS {f(is_hi-1, days-1)}")
    rows = []
    for tf in (5, 10):
        per = 24 * 60 // tf
        dayix = np.arange(days * per) // per
        for m in sig[("BTC/USD", tf)][1]:
            for trend in ("no filter", "coin > 20d", "coin+BTC > 20d"):
                for entry in ("market", "limit"):
                    for ln, lst in L.items():
                        tr = []
                        for s in syms:
                            y, sg, ok = sig[(s, tf)]
                            en, ex, sd = sg[m]
                            en = en[:len(dayix)] & lst[s][dayix]
                            if trend != "no filter":
                                en = en & ok[:len(dayix)]
                            if trend == "coin+BTC > 20d":
                                en = en & btc[tf][:len(dayix)]
                            hs = half[s]
                            tr += [(z // per, net, g, s) for z, net, g in walk(y[:len(dayix)], en, ex[:len(dayix)], sd, tf,
                                   MAKER if entry == "limit" else TAKER + hs, TAKER + hs, entry == "limit", lo * per, len(dayix))]
                        w = 1 / SLOTS if ln != "all coins" else 1 / len(syms)
                        a, ra = stats([(z, r) for z, r, _, _ in tr], days, lo, is_hi, w)
                        b, rb = stats([(z, r) for z, r, _, _ in tr], days, is_hi, days, w)
                        ga, _ = stats([(z, g) for z, _, g, _ in tr], days, lo, is_hi, w)
                        gb, _ = stats([(z, g) for z, _, g, _ in tr], days, is_hi, days, w)
                        na, nb = sum(z < is_hi for z, *_ in tr), sum(z >= is_hi for z, *_ in tr)
                        coin = {}
                        for z, r, _, s in tr:
                            if z >= is_hi:
                                coin[s] = coin.get(s, 0) + w * r
                        rows.append({"tf": tf, "method": m, "trend": trend, "entry": entry, "list": ln, "is": a, "oos": b,
                                     "is_gross": ga["total"], "oos_gross": gb["total"], "n_is": na, "n_oos": nb, "coins_oos": coin,
                                     "t_is": round(float(ra.mean() / ra.std() * math.sqrt(len(ra))), 2) if ra.std() else 0})
        print(f"{tf}-minute done, {len(rows)} variants | {time.time()-t0:.0f}s", flush=True)
    f = lambda r: (f"{r['tf']:2d}m {r['method']:18s} {r['trend']:14s} {r['entry']:6s} {r['list']:21s} IS {r['is']['total']*100:+7.1f}% S{r['is']['sharpe']:5.2f} "
                   f"DD{r['is']['dd']*100:6.1f}% ({r['n_is']} tr, before costs {r['is_gross']*100:+.0f}%) | OOS {r['oos']['total']*100:+6.1f}% "
                   f"S{r['oos']['sharpe']:5.2f} DD{r['oos']['dd']*100:6.1f}% ({r['n_oos']} tr, before costs {r['oos_gross']*100:+.0f}%)")
    ok = [r for r in rows if r["n_is"] >= 60]
    rank = sorted(ok, key=lambda r: -r["is"]["sharpe"])
    print(f"SUMMARY {len(ok)} variants with 60+ trades: positive IS {sum(r['is']['total']>0 for r in ok)}, positive OOS {sum(r['oos']['total']>0 for r in ok)}, "
          f"both {sum(r['is']['total']>0 and r['oos']['total']>0 for r in ok)}; before costs positive both {sum(r['is_gross']>0 and r['oos_gross']>0 for r in ok)}")
    for r in rank[:25]:
        print("TOP", f(r))
    med = lambda v: float(np.median(v)) if v else float("nan")
    for key in ("tf", "method", "trend", "entry", "list"):
        for v in dict.fromkeys(r[key] for r in ok):
            q = [r for r in ok if r[key] == v]
            print(f"FACTOR {key}={v}: median Sharpe IS {med([r['is']['sharpe'] for r in q]):+.2f} OOS {med([r['oos']['sharpe'] for r in q]):+.2f} | "
                  f"median total IS {med([r['is']['total'] for r in q])*100:+.1f}% OOS {med([r['oos']['total'] for r in q])*100:+.1f}%")
    top = rank[:20]
    print(f"TOP20 out-of-sample: median {med([r['oos']['total'] for r in top])*100:+.1f}%, positive {sum(r['oos']['total']>0 for r in top)}/20")
    c = rank[0]
    print("CHOSEN", f(c), "| t in-sample", c["t_is"], "| coins OOS", json.dumps({k: round(v, 3) for k, v in sorted(c["coins_oos"].items(), key=lambda x: -x[1])}))
    print(f"done in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
