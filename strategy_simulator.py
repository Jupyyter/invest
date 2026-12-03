"""
NOVA PLANN V8 strategy tester - start this file:   python strategy_simulator.py

Files that belong together (keep them in one folder):
  strategy_simulator.py  the web server (this file)
  engine.py              V8 quick extremes and pivots
  market_data.py         Binance (crypto) / Alpaca (stocks) downloads and the candle database
  strategy.py            candle sizes, condition variables, simulator
  ui.html                the page
"""
import sys
import os
import bisect
import hashlib
import json
import re
import threading
import time
import traceback
import webbrowser


def pause_before_exit():
    # Keeps the console window open (when double-clicked) so the error can be read
    try:
        input("\nPress Enter to close...")
    except (EOFError, KeyboardInterrupt):
        pass


try:
    import requests  # noqa: F401 -- only checks that it is installed
    from flask import Flask, jsonify, request, Response
except ImportError as e:
    print("\nMissing library: %s" % (e.name or e))
    print("Python %s is running from: %s" % (sys.version.split()[0], sys.executable))
    print("Every Python version has its own separate libraries, so they must be installed for this one.")
    print("Open a terminal and run:\n")
    print('    "%s" -m pip install flask requests' % sys.executable)
    pause_before_exit()
    sys.exit(1)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

try:
    from engine import PH, PL
    from market_data import BASE_STEP, NO_KEY_TEXT, DataError, MarketData, iso, parse_period, utc_ts
    from strategy import (DEFAULT_TRADE, OBJECTS, PCT_PROPS, PROPERTIES, VARIABLES, StrategyRun, UNIT_SECONDS, base_for,
                          clean_joins, clean_trade, condition_steps, conditions_hash, normalize_clauses, tf_text,
                          trade_stats, trade_steps, validate_clauses)
except ImportError as e:
    print("\nA program file is missing: %s" % e)
    print("Keep these five files together in one folder:")
    print("    strategy_simulator.py, engine.py, market_data.py, strategy.py, ui.html")
    pause_before_exit()
    sys.exit(1)
if not os.path.exists(os.path.join(BASE_DIR, "ui.html")):
    print("\nThe file ui.html is missing. It must be in the same folder as strategy_simulator.py.")
    pause_before_exit()
    sys.exit(1)

COND_DIR = os.path.join(BASE_DIR, "savedConditions")
PROJECT_DIR = os.path.join(BASE_DIR, "savedProjects")
SAVED_DATA_DIR = os.path.join(BASE_DIR, "savedData")
SETTINGS_FILE = os.path.join(BASE_DIR, "settings.json")
for directory in [COND_DIR, PROJECT_DIR, SAVED_DATA_DIR]:
    if not os.path.exists(directory):
        os.makedirs(directory)

MAX_BASE_CANDLES = 800000      # most stored candles one request may read
MAX_CHART_CANDLES = 60000      # most candles drawn in one chart
MAX_CHARTS = 4                 # charts side by side

DEFAULT_SETTINGS = {
    "alpaca_key_id": "",            # free Alpaca account: stocks
    "alpaca_secret": "",
    "gap_policy": "reset",          # "reset": start the engine over after a gap; "continue": ignore gaps
    "stock_regular_hours": True,    # stocks: only 09:30-16:00 New York time
    "warmup_candles": 600,          # candles processed before the visible period so statistics exist
    "W": 200, "M": 10, "K": 2,      # statistics window, minimum segments per direction, giant multiplier
    "band_rule": "clean",           # "clean": a band moves only with a pivot outside it; "v8": every pivot is the reference
}


class Settings(dict):
    def load(self):
        self.update(DEFAULT_SETTINGS)
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            for k in DEFAULT_SETTINGS:
                if k in data:
                    self[k] = data[k]
        except Exception:
            pass
        return self

    def save(self):
        try:
            with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
                json.dump(dict(self), f, indent=1)
        except Exception:
            pass

    def engine_signature(self):
        return "%s|%s|%s|%s|%s|%s|%s" % (self["gap_policy"], self["stock_regular_hours"], self["warmup_candles"],
                                         self["W"], self["M"], self["K"], self["band_rule"])


settings = Settings().load()
md = MarketData(SAVED_DATA_DIR, settings)
app = Flask(__name__)

_cache = {}                 # version -> (payload, run, time)
_cache_lock = threading.Lock()


# --------------------------------------------------------------------------
# Conditions on disk
# --------------------------------------------------------------------------
def clean_name(name):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '', str(name)).strip().strip('.').strip()
    return name[:60].strip()


def read_condition(name):
    path = os.path.join(COND_DIR, clean_name(name) + ".json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        clauses = normalize_clauses(data.get("clauses"))
        if clauses is None or not validate_clauses(clauses):
            return None
        return {"name": clean_name(name), "clauses": clauses}
    except Exception:
        return None


# --------------------------------------------------------------------------
# Building the charts
# --------------------------------------------------------------------------
def _pct(x):
    return None if x is None else round(x * 100.0, 4)


def _ext_dict(e, x):
    ts = e.ts
    return {"id": x.id, "k": x.kind, "t": ts[x.idx], "p": x.price, "ty": x.itype, "st": x.status,
            "eq": x.equal, "eqref": x.equal_ref, "det": ts[x.det_idx],
            "av": None if x.avail_idx is None else ts[x.avail_idx],
            "stt": None if x.status_idx is None else ts[x.status_idx],
            "o": x.order, "sw": _pct(x.q_swing), "sp": x.q_span, "sess": x.session}


def _piv_dict(e, p):
    ts = e.ts
    return {"id": p.id, "k": p.kind, "t": ts[p.idx], "p": p.price, "org": p.origin, "src": p.src.id,
            "ty": p.src.itype, "acc": ts[p.acc_idx], "inv": None if p.inv_idx is None else ts[p.inv_idx],
            "eqf": p.equal_false, "rel": p.relation, "rr": p.ref_real, "re": p.ref_eff, "b": _pct(p.b),
            "bav": p.b_avail, "thr": p.threshold, "adj": p.adjusted, "giant": p.giant, "U": _pct(p.U),
            "sw": _pct(p.swing), "sp": p.span, "sess": p.session, "o": p.src.order,
            "ctx": None if p.ctx_created is None else round(p.ctx_created.value, 8),
            "adjna": p.adj_unavailable, "inb": p.in_band}


def _band_dict(e, bd):
    """A tolerance band, with the moments (candle times) at which it was in use and its members."""
    ts = e.ts
    return {"id": bd.id, "k": bd.kind, "base": bd.base, "lo": bd.low, "hi": bd.high, "b": _pct(bd.b), "bav": bd.b_avail,
            "t": ts[bd.src.idx], "src": bd.src.id, "made": ts[bd.made_idx], "st": bd.state, "sess": bd.session,
            "spans": [[ts[a], None if z is None else ts[z]] for a, z in bd.spans],
            "w": None if bd.width_idx is None else ts[bd.width_idx],
            # every pivot that landed in it: when it was accepted and when it turned false (or None)
            "mem": [[ts[m.acc_idx], None if m.inv_idx is None else ts[m.inv_idx]] for m in bd.members_all]}


def _bands_from(e, first):
    """Bands made in the period or still in use when it starts."""
    if first >= len(e.ts):
        return []
    t0 = e.ts[first]
    out = []
    for bd in e.bands:
        if bd.src.idx >= first or any(z is None or e.ts[z] >= t0 for _a, z in bd.spans):
            out.append(_band_dict(e, bd))
    return out


def _stats_now(e):
    st = e.stats()
    b, avail, n = e.band(st)
    out = {"b": _pct(b), "b_avail": avail, "N": n, "pivots": len(e.P), "W": e.W, "M": e.M, "K": e.K}
    for d in ("up", "down"):
        s = st[d]
        out[d] = None if s is None else {"muS": _pct(s.muS), "sdS": _pct(s.sdS), "muT": round(s.muT, 2),
                                         "sdT": round(s.sdT, 2), "n": s.n}
    out["ctx"] = [{"target": c.target, "value": c.value, "source": c.source.id} for c in e.ctx.values()]
    out["waiting"] = None if e.Q is None else {"k": e.Q.kind, "p": e.Q.price, "t": e.ts[e.Q.idx]}
    ph, pl = e._last_pivot(PH), e._last_pivot(PL)
    out["href"] = None if ph is None else ph.price
    out["lref"] = None if pl is None else pl.price
    return out


def _num(value, default, lo=None, hi=None):
    try:
        x = float(value)
        if x != x:
            return default
    except (TypeError, ValueError):
        return default
    if lo is not None:
        x = max(lo, x)
    if hi is not None:
        x = min(hi, x)
    return x


def read_charts(raw, with_conditions):
    """The charts of a request, sorted from the biggest candle size (left) to the smallest (right)."""
    if not isinstance(raw, list) or not raw:
        raise DataError("There is no chart.")
    if len(raw) > MAX_CHARTS:
        raise DataError("At most %d charts at once." % MAX_CHARTS)
    charts = []
    for c in raw:
        if not isinstance(c, dict):
            raise DataError("There is no chart.")
        num = int(_num(c.get("num"), 5, 1, 9999))
        unit = c.get("unit") if c.get("unit") in UNIT_SECONDS else "d"
        names = sorted(set(clean_name(n) for n in (c.get("conds") or []) if isinstance(n, str)))
        conds = []
        if with_conditions:
            conds = [x for x in (read_condition(n) for n in names) if x is not None]
        charts.append({"step": num * UNIT_SECONDS[unit], "tf": "%d%s" % (num, unit), "conds": conds})
    charts.sort(key=lambda c: -c["step"])
    for i in range(1, len(charts)):
        if charts[i]["step"] == charts[i - 1]["step"]:
            raise DataError("Two charts have the same candle size (%s). Give each chart its own candle size."
                            % charts[i]["tf"])
    return charts


def view_request(body):
    """Reads the request, makes sure the data exists (or asks before a download) and returns
    everything needed to compute all the charts."""
    symbol = md.resolve(str(body.get("symbol") or "BINANCE:BTCUSDC"))
    label = symbol.split(":", 1)[1]
    sim = bool(body.get("sim"))
    charts = read_charts(body.get("charts"), sim)
    invest = _num(body.get("invest"), 100.0)
    if not invest > 0:
        invest = 100.0
    download = body.get("download") if body.get("download") in ("ask", "yes", "no") else "ask"

    trade = clean_trade(body.get("trade"))
    # the tolerance band rule chosen on the page (TOLERANCE BAND: New / Old); settings.json gives the default
    band_rule = body.get("band_rule") if body.get("band_rule") in ("clean", "v8") else settings["band_rule"]
    is_stock = md.is_stock(symbol)
    all_conds = [c for ch in charts for c in ch["conds"]]
    steps = set(ch["step"] for ch in charts) | condition_steps(all_conds)
    if sim and all_conds:
        steps |= trade_steps(trade)
    by_base = {}
    for s in steps:
        by_base.setdefault(base_for(s, is_stock), []).append(s)
    period_type = str(body.get("period_type") or "all")
    period_val = str(body.get("period_val") or "")
    start, end = parse_period(period_type, period_val)
    now = time.time()
    live = end > now
    end_eff = int(min(end, now + 1))
    if start is not None and start >= end_eff:
        raise DataError("This period has not started yet.")

    bases = {}
    starts = {}
    for base in sorted(by_base, key=lambda x: BASE_STEP[x]):
        bstep = BASE_STEP[base]
        warm = 0
        if start is None:
            first = md.earliest(symbol, base) // bstep * bstep
        else:
            first = start
            resets_daily = is_stock and base != "1d" and settings["gap_policy"] == "reset"
            if not resets_daily:
                warm = int(settings["warmup_candles"]) * max(by_base[base])
        if (end_eff - first + warm) / bstep > MAX_BASE_CANDLES:
            raise DataError("That is too much data for %s candles. Choose a shorter period or bigger candles."
                            % ", ".join(tf_text(x) for x in sorted(by_base[base])))
        bases[base] = {"start": first, "load_from": first - warm}
        for x in by_base[base]:
            # each candle size warms up over its own number of candles, whatever else is on screen
            starts[x] = first - (int(settings["warmup_candles"]) * x if warm else 0)

    # downloads: ask first, except for the short tail of a chart that is already loaded
    plans = dict((base, md.download_plan(symbol, base, b["load_from"], end_eff)) for base, b in bases.items())
    total = sum(p[0] for p in plans.values())
    quiet = total == 0 or all(p[1] for p in plans.values())
    asked = None
    missing = 0
    if download == "no":
        missing = 0 if quiet else total
    elif download == "ask" and not quiet:
        if is_stock and not md.source(symbol).has_key():
            raise DataError(NO_KEY_TEXT)
        src = md.source(symbol).title
        secs = md.download_seconds(symbol, total)
        took = "a few seconds" if secs < 8 else ("about %d seconds" % (round(secs / 5.0) * 5) if secs < 90
                                                 else "about %d minutes" % max(2, round(secs / 60.0)))
        asked = {"candles": total,
                 "text": "About %s candles of %s are not saved on this computer yet. Download them from %s? "
                         "(%s)" % ("{:,}".format(total), label, src, took)}
    else:
        for base in bases:
            md.ensure(symbol, base, bases[base]["load_from"], end_eff)
    sigs = []
    for base in sorted(bases):
        b = bases[base]
        sigs.append([base, b["load_from"], md.store.signature(symbol, base, b["load_from"], end_eff)])
    # the version changes only when the request or the stored candles change (not with the clock)
    key = json.dumps([symbol, period_type, period_val, [c["step"] for c in charts], sim,
                      [conditions_hash(c["conds"]) for c in charts] if sim else "", invest if sim else 0,
                      trade if sim else "", band_rule, settings.engine_signature(), sigs])
    version = hashlib.md5(key.encode("utf-8")).hexdigest()[:16]
    return {"symbol": symbol, "label": label, "charts": charts, "sim": sim, "invest": invest, "trade": trade,
            "band_rule": band_rule, "is_stock": is_stock, "bases": bases, "start": start, "end": end_eff,
            "live": live, "version": version, "asked": asked, "download": download, "missing": missing,
            "starts": starts}


def _no_data_message(rq, base):
    label = rq["label"]
    msg = "No data found for %s in this period." % label
    if rq["download"] == "no":
        return "Nothing is saved on this computer for %s in this period. Press Yes to download it." % label
    if rq["is_stock"]:
        src = md.source(rq["symbol"])
        start = rq["bases"][base]["start"]
        if md.store.first_ts(rq["symbol"], base) is None:
            msg = "%s has no data for the ticker %s. %s" % (src.title, label, md.stock_hint(rq["symbol"]))
        elif rq["live"]:
            msg += " The US market may not have opened yet"
            if src.delay():
                msg += ", and the free %s plan is %d minutes behind" % (src.title, src.delay() // 60)
            msg += "."
        elif start < utc_ts(2016, 1, 1):
            msg += " Alpaca's stock history starts in 2016."
        else:
            msg += " The US market may have been closed then."
    return msg.strip()


def compute_view(rq):
    rows = {}
    for base, b in rq["bases"].items():
        rows[base] = md.store.load(rq["symbol"], base, b["load_from"], rq["end"])
    run = StrategyRun([(c["step"], c["conds"]) for c in rq["charts"]], rq["is_stock"], settings,
                      invest=rq["invest"], trade_from=rq["bases"][base_for(rq["charts"][-1]["step"], rq["is_stock"])]["start"],
                      simulate=rq["sim"], starts=rq["starts"], trade=rq["trade"], band_rule=rq["band_rule"])
    for c in rq["charts"]:
        base = run.base_of[c["step"]]
        r = rows[base]
        start = rq["bases"][base]["start"]
        if not r or r[-1][0] < start:
            raise DataError(_no_data_message(rq, base))
        visible = sum(1 for x in r if x[0] >= start) * BASE_STEP[base] / float(c["step"])
        if visible > MAX_CHART_CANDLES:
            raise DataError("The %s chart would draw about %d candles (limit %d). Choose a shorter period "
                            "or a bigger candle for it." % (c["tf"], visible, MAX_CHART_CANDLES))
    run.feed_all(rows)
    if not rq["live"]:
        run.flush()

    charts = []
    for c in rq["charts"]:
        base = run.base_of[c["step"]]
        e = run.series[c["step"]].eng
        first = bisect.bisect_left(e.ts, rq["bases"][base]["start"])
        n = len(e.ts)
        if first >= n:
            raise DataError("No closed %s candle in this period yet." % c["tf"])
        feeder = run.feeders[base]
        charts.append({
            "tf": c["tf"], "step": c["step"], "base": base, "conds": [x["name"] for x in c["conds"]],
            "candles": [[e.ts[i], e.o[i], e.h[i], e.l[i], e.c[i], e.v[i]] for i in range(first, n)],
            "sessions": [e.ts[i] for i in range(first + 1, n) if e.sess[i] != e.sess[i - 1]],
            "extremes": [_ext_dict(e, x) for x in e.extremes if x.idx >= first],
            "pivots": [_piv_dict(e, p) for p in e.pivots if p.idx >= first],
            "bands": _bands_from(e, first),
            "now": _stats_now(e), "engine_start": e.ts[0], "warmup": first,
            "quality": {"gaps": feeder.gaps, "invalid": feeder.invalid, "policy": settings["gap_policy"],
                        "restart": feeder.mode, "inconsistencies": len(e.inconsistencies),
                        "regular_hours": bool(rq["is_stock"] and base != "1d" and settings["stock_regular_hours"])},
        })
    payload = {"success": True, "version": rq["version"], "symbol": rq["symbol"], "label": rq["label"],
               "source": md.describe(rq["symbol"]), "charts": charts, "decision": rq["charts"][-1]["tf"],
               "sim": None}
    if rq["sim"]:
        e = run.dec.eng
        trades = []
        for t in run.trades:
            trades.append({"side": t["side"], "entry_ts": t["entry_ts"], "entry": t["entry"], "sl": t["sl"], "tp": t["tp"],
                           "tp_pct": t["tp_pct"], "sl_pct": t["sl_pct"],
                           "exit_ts": t["exit_ts"], "exit": t["exit"], "reason": t["reason"],
                           "pnl": round(t["pnl"], 4), "both": t["both"]})
        pos = None
        if run.pos is not None:
            p = run.pos
            move = e.c[-1] - p["entry"] if p["side"] == "long" else p["entry"] - e.c[-1]
            pos = {"side": p["side"], "entry_ts": p["entry_ts"], "entry": p["entry"], "sl": p["sl"], "tp": p["tp"],
                   "open_pnl": round(p["units"] * move, 2)}
        payload["sim"] = {
            "trades": trades, "open": pos, "trade": run.trade, "invest": rq["invest"], "skipped": run.skipped,
            "exit_candles": run.dec_base,
            "tfs": sorted(set(tf_text(s) for s in run.series)),
            # how far the entry check got, chart by chart (only counted while no trade was open)
            "funnel": {"checks": run.checks,
                       "charts": [{"tf": c["tf"], "conds": len(c["conds"]), "passed": run.passed[i]}
                                  for i, c in enumerate(rq["charts"])]},
            "stats": trade_stats(trades),
        }
    return payload, run


def get_view(rq):
    with _cache_lock:
        hit = _cache.get(rq["version"])
        if hit is not None:
            _cache[rq["version"]] = (hit[0], hit[1], time.time())
            return hit[0], hit[1]
    payload, run = compute_view(rq)
    with _cache_lock:
        _cache[rq["version"]] = (payload, run, time.time())
        while len(_cache) > 4:
            oldest = min(_cache, key=lambda k: _cache[k][2])
            del _cache[oldest]
    return payload, run


def forming_candle(rq, run, step):
    """The candle of one chart that is still being built (drawn, never fed to the engine)."""
    if not rq["live"] or rq["download"] == "no":
        return None
    ser = run.series[step]
    base = run.base_of[step]
    last_ts = ser.eng.ts[-1] if ser.eng.ts else 0
    f = md.forming_candle(rq["symbol"], base)
    part = ser.partial()
    fed = run.last_ts.get(base)
    if f is not None and fed is not None and f[0] <= fed:
        f = None
    if ser.same:
        out = f
    elif part is None:
        out = f
    elif f is None:
        out = part
    elif (f[0] - ser.origin) // ser.step == ser.cur_bid:
        out = (part[0], part[1], max(part[2], f[2]), min(part[3], f[3]), f[4], part[5] + f[5])
    else:
        out = f
    if out is None or out[0] <= last_ts:
        return None
    return [out[0], out[1], out[2], out[3], out[4], out[5]]


def forming_all(rq, run):
    return [forming_candle(rq, run, c["step"]) for c in rq["charts"]]


# --------------------------------------------------------------------------
# Projects on disk: the symbol, the period, the charts and what is ticked on each
# --------------------------------------------------------------------------
LAYER_NAMES = ("zigzag", "pivots", "falsePivots", "quick", "falseQuick", "bands", "volume", "asof")


def clean_project(data):
    if not isinstance(data, dict):
        return None
    charts = []
    raw = [c for c in (data.get("charts") if isinstance(data.get("charts"), list) else []) if isinstance(c, dict)]
    for c in raw:
        charts.append({"num": int(_num(c.get("num"), 5, 1, 9999)),
                       "unit": c.get("unit") if c.get("unit") in UNIT_SECONDS else "d",
                       "conds": sorted(set(clean_name(n) for n in (c.get("conds") or []) if isinstance(n, str)))})
    if not charts:
        return None
    # SHOW is one choice for all charts; projects saved when each chart had its own keep the open chart's
    show = data.get("show")
    if not isinstance(show, dict):
        old = raw[int(_num(data.get("selected"), 0, 0, len(raw) - 1))].get("layers")
        show = old if isinstance(old, dict) else {}
    show = dict((k, bool(show[k])) for k in LAYER_NAMES if k in show)
    charts = charts[:MAX_CHARTS]
    charts.sort(key=lambda c: -c["num"] * UNIT_SECONDS[c["unit"]])
    ptype = data.get("period_type") if data.get("period_type") in ("day", "week", "month", "year", "all") else "all"
    return {"symbol": str(data.get("symbol") or "BINANCE:BTCUSDC")[:60],
            "label": str(data.get("label") or "")[:60],
            "period_type": ptype, "period_val": str(data.get("period_val") or "")[:20],
            "invest": _num(data.get("invest"), 100.0, 0.01), "trade": clean_trade(data.get("trade")),
            "band_rule": data.get("band_rule") if data.get("band_rule") in ("clean", "v8") else settings["band_rule"],
            "charts": charts, "show": show, "selected": int(_num(data.get("selected"), 0, 0, len(charts) - 1))}


def read_project(name):
    path = os.path.join(PROJECT_DIR, clean_name(name) + ".json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = clean_project(json.load(f))
        if data is None:
            return None
        data["name"] = clean_name(name)
        data["saved"] = int(os.path.getmtime(path))
        return data
    except Exception:
        return None


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------
@app.route("/")
def get_ui():
    with open(os.path.join(BASE_DIR, "ui.html"), "r", encoding="utf-8") as f:
        page = f.read()
    info = {"objects": [{"id": o[0], "label": o[1], "help": o[2]} for o in OBJECTS],
            "properties": [{"id": p[0], "label": p[1], "help": p[2]} for p in PROPERTIES],
            "variables": VARIABLES, "percent": list(PCT_PROPS), "default_trade": DEFAULT_TRADE}
    page = page.replace("/*__VALUES__*/{}", json.dumps(info))
    return Response(page, mimetype="text/html; charset=utf-8")


@app.route("/api/view", methods=["POST"])
def api_view():
    try:
        body = request.get_json(silent=True) or {}
        rq = view_request(body)
        if rq["asked"] is not None:
            return jsonify({"success": True, "needs_download": True, "question": rq["asked"]["text"],
                            "candles": rq["asked"]["candles"]})
        if body.get("have") == rq["version"]:
            hit = _cache.get(rq["version"])
            if hit is not None:
                return jsonify({"success": True, "unchanged": True, "version": rq["version"],
                                "forming": forming_all(rq, hit[1]), "not_downloaded": rq["missing"]})
        payload, run = get_view(rq)
        out = dict(payload)
        out["forming"] = forming_all(rq, run)
        out["not_downloaded"] = rq["missing"]       # candles left out because the answer was No
        return jsonify(out)
    except DataError as ex:
        return jsonify({"success": False, "error": str(ex)})
    except Exception as ex:
        traceback.print_exc()
        return jsonify({"success": False, "error": "%s: %s" % (ex.__class__.__name__, ex)})


@app.route("/api/progress")
def api_progress():
    p = md.progress
    if not p:
        return jsonify({})
    return jsonify({"text": "Downloading %s %s candles: reached %s" % (p["symbol"].split(":", 1)[1], p["base"], iso(p["until"]))})


@app.route("/api/search")
def api_search():
    try:
        return jsonify(md.search(request.args.get("q", "")))
    except Exception:
        return jsonify([])


@app.route("/api/resolve")
def api_resolve():
    try:
        sym = md.resolve(request.args.get("q", ""))
        return jsonify({"success": True, "symbol": sym, "label": sym.split(":", 1)[1]})
    except DataError as ex:
        return jsonify({"success": False, "error": str(ex)})


@app.route("/api/settings", methods=["GET", "POST"])
def api_settings():
    if request.method == "POST":
        body = request.get_json(silent=True) or {}
        for k in ("alpaca_key_id", "alpaca_secret"):
            if isinstance(body.get(k), str):
                settings[k] = body[k].strip()
        if body.get("gap_policy") in ("reset", "continue"):
            settings["gap_policy"] = body["gap_policy"]
        if isinstance(body.get("stock_regular_hours"), bool):
            settings["stock_regular_hours"] = body["stock_regular_hours"]
        settings.save()
        md.clear_errors()
    alp = md.sources["ALPACA"]
    check = ""
    if request.method == "POST" and alp.has_key() and ("alpaca_key_id" in (request.get_json(silent=True) or {})):
        try:
            n = len(alp.assets(refresh=True))       # new keys: ask Alpaca now, which also checks them
            check = "ok: %d stocks available" % n if n else ("problem: " + (alp._assets_error or "no stocks returned"))
        except Exception as ex:
            check = "problem: %s" % ex
    return jsonify({"has_alpaca_keys": alp.has_key(),
                    "alpaca_key_id_hint": (settings["alpaca_key_id"][:4] + "...") if settings["alpaca_key_id"] else "",
                    "stock_source": md.sources[md.stock_source()].title, "stock_delay_min": alp.delay() // 60,
                    "alpaca_check": check, "gap_policy": settings["gap_policy"],
                    "stock_regular_hours": bool(settings["stock_regular_hours"]),
                    "W": settings["W"], "M": settings["M"], "K": settings["K"], "band_rule": settings["band_rule"],
                    "warmup_candles": settings["warmup_candles"]})


@app.route("/api/conditions")
def list_conditions():
    if not os.path.isdir(COND_DIR):
        return jsonify({"folderExists": False, "conditions": []})
    conditions = []
    for fname in sorted(os.listdir(COND_DIR)):
        if not fname.lower().endswith('.json'):
            continue
        c = read_condition(fname[:-5])
        if c is not None:
            conditions.append({"name": fname[:-5], "clauses": c["clauses"]})
    return jsonify({"folderExists": True, "conditions": conditions})


@app.route("/api/conditions/save", methods=["POST"])
def save_condition():
    if not os.path.isdir(COND_DIR):
        return jsonify({"success": False, "error": 'Folder "savedConditions" not found next to the python file. Create it first.'})
    body = request.get_json(silent=True) or {}
    name = clean_name(body.get('name', ''))
    clauses = body.get('clauses')
    if not name:
        return jsonify({"success": False, "error": "Invalid name."})
    if not validate_clauses(clauses):
        return jsonify({"success": False, "error": "Invalid rules."})
    clauses = clean_joins(clauses)
    path = os.path.join(COND_DIR, name + ".json")
    if os.path.exists(path) and not body.get('overwrite'):
        return jsonify({"success": False, "exists": True})
    try:
        with open(path, 'w', encoding='utf-8') as f:
            json.dump({"name": name, "clauses": clauses}, f, indent=2, ensure_ascii=False)
        return jsonify({"success": True, "name": name})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)})


@app.route("/api/projects")
def list_projects():
    projects = []
    if os.path.isdir(PROJECT_DIR):
        for fname in sorted(os.listdir(PROJECT_DIR), key=lambda x: x.lower()):
            if not fname.lower().endswith(".json"):
                continue
            p = read_project(fname[:-5])
            if p is not None:
                projects.append({"name": p["name"], "label": p["label"] or p["symbol"].split(":", 1)[-1],
                                 "charts": ["%d%s" % (c["num"], c["unit"]) for c in p["charts"]],
                                 "saved": p["saved"]})
    return jsonify({"projects": projects})


@app.route("/api/project")
def get_project():
    p = read_project(request.args.get("name", ""))
    if p is None:
        return jsonify({"success": False, "error": "That project could not be read."})
    return jsonify({"success": True, "project": p})


@app.route("/api/projects/save", methods=["POST"])
def save_project():
    body = request.get_json(silent=True) or {}
    name = clean_name(body.get("name", ""))
    if not name:
        return jsonify({"success": False, "error": "Give the project a name first."})
    data = clean_project(body.get("project"))
    if data is None:
        return jsonify({"success": False, "error": "The project is empty."})
    try:
        if not os.path.isdir(PROJECT_DIR):
            os.makedirs(PROJECT_DIR)
        path = os.path.join(PROJECT_DIR, name + ".json")
        if os.path.exists(path) and not body.get("overwrite"):
            return jsonify({"success": False, "exists": True})
        data["name"] = name
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        return jsonify({"success": True, "name": name})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)})


def open_browser():
    time.sleep(1.5)
    webbrowser.open("http://127.0.0.1:5000")


if __name__ == '__main__':
    try:
        if not os.environ.get("NOVA_NO_BROWSER"):
            threading.Thread(target=open_browser, daemon=True).start()
        app.run(port=int(os.environ.get("NOVA_PORT", "5000")), debug=False, threaded=True)
    except KeyboardInterrupt:
        pass
    except SystemExit:
        # Flask already printed the reason (e.g. port 5000 is in use by another program)
        pause_before_exit()
        raise
    except Exception:
        traceback.print_exc()
        pause_before_exit()
