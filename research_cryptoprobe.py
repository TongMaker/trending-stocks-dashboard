import json, sys
from datetime import datetime, timezone
import alpaca_api as A
from crypto_signals import STABLE
rows = []
for status in ("active", "inactive"):
    for a in A.trade("GET", "/v2/assets", status=status, asset_class="crypto") or []:
        if a["symbol"].endswith("/USD") and a["symbol"].split("/")[0] not in STABLE:
            rows.append((a["symbol"], status, a.get("tradable")))
print("PROBE assets", len(rows), rows)
syms = sorted({r[0] for r in rows})
for s in syms:
    try:
        b = A.crypto_bars([s], "1Month", "2019-01-01T00:00:00Z").get(s) or []
        d = A.crypto_bars([s], "1Day", "2019-01-01T00:00:00Z").get(s) or []
        print(f"PROBE {s}: months {len(b)} first {b[0]['t'][:10] if b else '-'} last {b[-1]['t'][:10] if b else '-'} | days {len(d)} first {d[0]['t'][:16] if d else '-'} last {d[-1]['t'][:10] if d else '-'}"
              f" | median daily $ volume {sorted(x['c']*(x.get('v') or 0) for x in d[-60:])[len(d[-60:])//2] if d else 0:,.0f}", flush=True)
    except Exception as e:
        print("PROBE", s, str(e)[:100])
