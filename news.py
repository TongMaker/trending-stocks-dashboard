"""Live news as a factor of the trending-stocks block: headline -> tone -> weight -> fade -> relative to the other stocks.

The study (research_news.py) and, if it is ever adopted, the bot use the same functions: the factor must be the same number in both.
Source: Finnhub company news (Yahoo, Benzinga, CNBC, SeekingAlpha, MarketWatch ...; free plan: one year back, 60 requests a minute).
Alpaca's own news has a new provider (fiscal.ai) and starts only on Apr 29 2026, without an option to choose another source.

1. Collect   an item is usable DELAY seconds after its release time.
2. Clean     what is left out (weight 0): the headline does not name the company; it only reports a price move (the model already sees the price); it is
             an opinion, a list or a fund's holdings and not an event; a bank of the list is only the author of a rating on another company.
3. Tone      -1 (bad) .. +1 (good) from a language model for financial news (research_news.tones). It misreads two kinds of headline (it calls "lowers price
             target to $132" good and "sued by the Justice Department" neutral), so ratings and legal trouble are read by fixed rules: `tone_of`.
4. Weight    focus x newness: focus = 1 / number of our companies in the headline; newness = 1 - largest word overlap with the stock's headlines of 24 hours.
5. Fade      pressure(stock, now) = sum of weight x tone x 0.5^(age / half-life).
6. Relative  news = tanh((pressure - average pressure of all stocks now) / usual spread of the pressures, last 20 sessions), -1 .. +1.
             attention = log((1 + weight of the fresh items) / (1 + the stock's usual)): how much is written, without a direction."""
from __future__ import annotations

import re
import threading
import time
from datetime import date, datetime, timedelta, timezone

import numpy as np

import fundamentals as F

DELAY = 120                                       # seconds until an item can be used: the bot looks once a minute
GAP = 1.15                                        # seconds between two requests
NAMES = {"AAPL": "Apple", "MSFT": "Microsoft", "NVDA": "N[Vv][Ii][Dd][Ii][Aa]", "AMZN": "Amazon|AWS", "META": "Meta|Facebook", "GOOGL": "Google|Alphabet", "TSLA": "Tesla",
         "AMD": "AMD|Advanced Micro", "AVGO": "Broadcom", "NFLX": "Netflix", "JPM": r"J\.?P\.? ?Morgan|Chase", "BAC": "Bank [Oo]f America|B ?of ?A", "WFC": "Wells Fargo", "GS": "Goldman",
         "V": "Visa", "MA": "Master[Cc]ard", "UNH": "United ?[Hh]ealth", "LLY": "Lilly", "JNJ": "Johnson & Johnson|J&J", "MRK": "Merck", "ABBV": "Abb[Vv]ie", "PFE": "Pfizer", "XOM": "Exxon",
         "CVX": "Chevron", "CAT": "Caterpillar", "GE": "GE|General Electric", "BA": "Boeing", "HD": "Home Depot", "COST": "Costco", "WMT": "Wal-?[Mm]art", "KO": "Coca-?[ -]?Cola|Coke", "PEP": "Pepsi",
         "MCD": "McDonald", "NKE": "Nike", "DIS": "Disney", "CRM": "Salesforce", "ORCL": "Oracle", "QCOM": "Qualcomm", "ADBE": "Adobe", "PLTR": "Palantir"}
MOVE = r"(?:trading|moving|falling|rising|gaining|sliding|soaring|jumping|dropping|up|down|higher|lower|surg\w+|soar\w*|jump\w*|gain\w*|rise\w*|fell|falls?|sink\w*|drop\w*|dips?|declin\w+|plung\w+|plummet\w*|tumbl\w+|slip\w*|slid\w*|climb\w*|rall\w+|rose|retreat\w*|rebound\w*|crater\w*|pop(?:s|ped)?|spik\w+)"
# "Pfizer Falls 4%": the price; "Tesla deliveries fall 8%": the business
JUMP = {s: re.compile(rf"\b(?:{n})(?:,? (?:Inc|Corp|Co|& Co|Sachs|Chase|Platforms|Aerospace|Technologies|Mobil|Wholesale)\.?)*(?: ?\([^)]*\))? (?i:{MOVE}) (?i:by |nearly |about |over |more than |almost |as much as )?[+-]?\d+(?:\.\d+)?%")
        for s, n in NAMES.items()}
IS = {s: re.compile(rf"\b(?:{n})|[(:$]{s}\b") for s, n in NAMES.items()}
ECHO = re.compile(rf"\b(?:shares?|stocks?)\b.{{0,40}}\b{MOVE}\b|\b(?:surg\w+|soar\w*|jump\w*|sink\w*|plung\w+|tumbl\w+|slip\w*|climb\w*|rall\w+|drag\w*|lift\w*|send\w*|sent)\b.{{0,25}}\b(?:shares?|stocks?)\b|\(\w+\) (?:dips|declines|gains|rises|falls|advances|ascends|outpaces|laps|stock)|what'?s going on with"
                  r"|why (?:is|are|did)\b.{0,60}\b(?:shares?|stocks?|moving|trading)\b|\b(?:gainers|losers|movers|52-week|all-time high|record high|premarket|pre-market|after-hours)\b|unusual (?:options|activity)|options activity"
                  r"|whale|short interest|stock market today|market cap\b|sell-?off|big moves", re.I)
OPINION = re.compile(r"\?|^\W*\d+\b|\b(?:top|best|these|my|\d+|two|three|four|five) .{0,40}\bstocks?\b|prediction|here'?s (?:why|what|how)|should you|time to buy|if you(?:'d| had)? invest|better buy|no-brainer|never sell"
                     r"|\bvs\.? |versus|13f|holdings?\b|portfolio|stake|position in|shares (?:of|in)\b|\bbought by\b|\bsold by\b|\bLLC\b|cramer|\bETFs?\b|narrative|valuation|undervalued|overvalued|dividend stock|warren buffett"
                     r"|\bcould\b|\bmight\b|(?-i:\bmay\b)|what (?:investors|to)|how (?:to|much|the)|why (?:i|it|the)|bull case|bear case|\bworth\b|look(?:ing)? (?:at|like)|a buy\b|buy now|investors? (?:need|should|heavily)|earnings (?:preview|call|transcript)"
                     r"|transcript|attracting investor|trending stock|zacks|analyst (?:reports|blog|calls)|expert outlook|(?:all |what )?you (?:need|should|ought)|to know\b|dozen|screaming|forget |smart money|investment story"
                     r"|\((?:rating )?(?:up|down)grade\)|(?:through|in) the eyes|deep dive|heavily dominated|buy point|supplement|growth story|\bopportunity\b|betting on|bets on|S&P 500|dow jones|nasdaq(?!:)|wall street|roundup|week ahead", re.I)
RATING = re.compile(r"price target|\bPT\b|rating|upgrad|downgrad|initiat|reiterat|overweight|underweight|outperform|underperform|neutral|\bbuy\b|\bhold\b|analyst|coverage|forecast|sees |expects|says|strategist|economist", re.I)
STOP = set("a an and are as at be by for from has have in is it its of on or says that the to was will with after before over new inc corp co".split())
BANKS = {"JPM", "BAC", "WFC", "GS"}
_turn, _next = threading.Lock(), [0.0]


# ---------------------------------------------------------------- 1. collect
def ask(sym, a, b):
    """One polite request; it fails in the end instead of leaving a hole."""
    for k in range(8):
        with _turn:
            wait = _next[0] - time.time()
            _next[0] = max(time.time(), _next[0]) + GAP
        if wait > 0:
            time.sleep(wait)
        try:
            return F._get("/company-news", symbol=sym, **{"from": a.isoformat(), "to": b.isoformat()}) or []
        except Exception as e:
            if k == 7:
                raise
            print(f"asked again: {sym} {type(e).__name__} {str(e)[:60]}", flush=True)
            time.sleep(15 + 15 * k)


def fetch(sym, first: date, last: date):
    """([[id, time (seconds), headline, source, symbol]], days with more items than one answer holds). Finnhub returns the newest ~250 of a period: walk back from there."""
    got, to, cut = {}, last, 0
    while to >= first:
        n = ask(sym, first, to)
        if not n:
            break
        for x in n:
            got[x["id"]] = [x["id"], x["datetime"], x.get("headline") or "", x.get("source") or "", sym]
        old = datetime.fromtimestamp(min(x["datetime"] for x in n), timezone.utc).date()
        cut += old >= to and len(n) >= 200
        to = old if old < to else to - timedelta(days=1)
    return sorted(got.values(), key=lambda r: r[1]), cut


# ---------------------------------------------------------------- 2. clean
def kind(sym, text):
    """'news', or why the headline does not count: 'other company', 'price report', 'opinion' (also "Tesla: ..." = the title of an essay), 'as analyst'."""
    if not IS[sym].search(text):
        return "other company"
    if sym in BANKS and RATING.search(text) and not re.search(rf"\({sym}\)|(?:on|for|of) (?:{NAMES[sym]})|(?:{NAMES[sym]})(?: Sachs| Chase| & Co\.?| Group)*(?:'s)? (?i:price target|pt|upgraded|downgraded|rating)\b", text):
        return "as analyst"
    if ECHO.search(text) or JUMP[sym].search(text):
        return "price report"
    return "opinion" if OPINION.search(text) or re.match(rf"\W*(?:{NAMES[sym]})[^:]{{0,22}}:\s", text) else "news"


UP, DOWN = r"(?:raise|lift|hike|boost|increase|up)(?:s|d|ed|ing)?", r"(?:lower|cut|trim|reduce|slash|decrease|drop)(?:s|d|ed|ting|ping|ing)?"
GOOD = re.compile(rf"\bupgrad|\b{UP}\b.{{0,60}}\b(?:price target|target|PT)\b|(?:price target|target|PT)\b.{{0,25}}\b(?:raised?|lifted|hiked|boosted|increased)\b", re.I)
POOR = re.compile(rf"\bdowngrad|\b{DOWN}\b.{{0,60}}\b(?:price target|target|PT)\b|(?:price target|target|PT)\b.{{0,25}}\b(?:lowered|cut|trimmed|reduced|slashed)\b", re.I)
START = re.compile(r"\b(?:initiat|assum|resum|start)\w*\b.{0,60}\b(?:(buy|overweight|outperform|positive)|(sell|underweight|underperform|reduce|negative)|neutral|hold|equal|market perform|sector)", re.I)
LEGAL = re.compile(r"\b(?:sued|sues|lawsuits?|fined|antitrust|subpoena\w*|probes?|investigat(?:e|es|ed|ing|ions?)|recalls?|indict\w*|class action)\b", re.I)


def tone_of(text, model):
    """(tone, type): type = rating, legal, results or other. A rating counts by what changed: grade first, then price target; only confirmed = 0."""
    if re.search(r"upgrad|downgrad", text, re.I):
        return (0.9 if re.search("upgrad", text, re.I) else -0.9), "rating"
    if GOOD.search(text) or POOR.search(text):
        return (0.9 if GOOD.search(text) and not POOR.search(text) else -0.9 if not GOOD.search(text) else 0.0), "rating"
    if m := START.search(text):
        return (0.9 if m[1] else -0.9 if m[2] else 0.0), "rating"
    if re.search(r"\b(?:maintains?|reiterates?|reaffirms?|keeps?)\b.{0,60}\b(?:buy|overweight|outperform|neutral|hold|sell|underweight|rating|perform)\b", text, re.I):
        return 0.0, "rating"
    if LEGAL.search(text):
        return (model if abs(model) >= 0.3 else -0.9), "legal"
    return model, "results" if re.search(r"earnings|revenue|profit|quarter|\bQ[1-4]\b|guidance|outlook|\bEPS\b|\bsales\b|deliveries", text, re.I) else "other"


def words(text):
    return frozenset(w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP)


# ---------------------------------------------------------------- 4. weight
def weigh(rows, names):
    """rows [id, time, headline, source, symbol, tone of the model], oldest first -> {stock: [(usable from, weight, tone, kind, type), ...]}; other companies' items are left out."""
    out, seen, names = {}, {}, set(names)
    for _, t, text, _, s, tone in rows:
        if s not in names or (k := kind(s, text)) == "other company":
            continue
        t, bag = t + DELAY, words(text)
        old = [x for x in seen.get(s, ()) if x[0] > t - 86400]
        new = 1 - max((len(bag & b) / len(bag | b) for _, b in old if bag | b), default=0.0)
        seen[s] = old + [(t, bag)]
        sign, what = tone_of(text, tone)
        w = new / sum(bool(r.search(text)) for r in IS.values()) if k == "news" else 0.0
        out.setdefault(s, []).append((t, w, sign, k, what))
    return out


# ---------------------------------------------------------------- 5. fade and 6. relative
class News:
    """Pressure of the stocks at any second."""

    def __init__(self, weighed, names):
        self.names, self.t, self.wx, self.w = list(names), {}, {}, {}
        for s in names:
            v = [x for x in weighed.get(s, []) if x[1] > 0]
            self.t[s] = np.array([x[0] for x in v])
            self.w[s] = np.array([x[1] for x in v])
            self.wx[s] = np.array([x[1] * x[2] for x in v])

    def sums(self, s, now, h):
        a, b = np.searchsorted(self.t[s], now - 8 * h * 3600, "right"), np.searchsorted(self.t[s], now, "right")
        if a == b:
            return 0.0, 0.0
        fade = 0.5 ** ((now - self.t[s][a:b]) / (h * 3600))
        return float(self.wx[s][a:b] @ fade), float(self.w[s][a:b] @ fade)

    def table(self, moments, h):
        """(pressure[moment, stock], fresh weight[moment, stock]); moments in seconds, oldest first, the same number in every session."""
        raw = np.array([[self.sums(s, t, h) for s in self.names] for t in moments])
        return raw[:, :, 0], raw[:, :, 1]


def relative(p, a, per):
    """(news, attention) for a table with `per` moments a session. Only the 20 sessions before set the scale; fewer than 5 with news = 0."""
    x, n = p - p.mean(1, keepdims=True), len(p) // per
    news, att = np.zeros_like(p), np.zeros_like(p)
    alive = np.array([a[d * per:(d + 1) * per].any() for d in range(n)])
    for d in range(n):
        lo = max(0, d - 20)
        if alive[lo:d].sum() < 5:
            continue
        i, past = slice(d * per, (d + 1) * per), slice(lo * per, d * per)
        sd = x[past].std()
        news[i] = np.tanh(x[i] / sd) if sd > 1e-9 else 0.0
        att[i] = np.log((1 + a[i]) / (1 + a[past].mean(0)))
    return news, att
