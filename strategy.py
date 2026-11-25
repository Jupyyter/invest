"""
Strategy layer: candle sizes, condition variables and the simulator.

One StrategyRun receives base candles (1m, 1h or 1d) one at a time and
  * builds every candle size that is needed from them,
  * keeps one V8 engine per candle size,
  * at each close of the decision candle checks exits, then the buy conditions.
A larger candle is only visible to the conditions after it has closed.
"""
import hashlib
import heapq
import json
import re

from engine import Engine, QL, QH, PL, PH, CONFIRMED
from market_data import BASE_STEP, DataError, Feeder, in_us_regular_hours, us_session

# --------------------------------------------------------------------------
# Condition values. A value is chosen in two steps: WHAT (candle, quick low, ...)
# and WHICH PROPERTY of it (price, swing, span, ...). These tables feed the server
# checks, the two boxes of the condition builder and the explanations on the page.
#   index "candle": [n] = n candles back (0 = the candle that just closed)
#   index "quick":  [n] = n-th most recent quick low / high (false ones skipped)
#   index "pivot":  [n] = n-th most recent valid local low / high
#   index "stat":   no [n]; statistics, empty until the engine has enough moves
# --------------------------------------------------------------------------
CANDLE, QUICK, PIVOT, STAT = "candle", "quick", "pivot", "stat"

OBJECTS = [
    ("candle", "Candle", "One candle of the chosen candle size."),
    ("ql", "Quick Low", "A small turning point down (see The ideas behind the chart)."),
    ("qh", "Quick High", "A small turning point up."),
    ("pl", "Local Low", "An important turning point down (pivot low, PL)."),
    ("ph", "Local High", "An important turning point up (pivot high, PH)."),
]

# property id, label in the second box, explanation (written once for every object that has it)
CANDLE_HELP = "The candle's own values, explained in the Candle box section."
PROPERTIES = [
    ("open", "Open", CANDLE_HELP),
    ("high", "High", CANDLE_HELP),
    ("low", "Low", CANDLE_HELP),
    ("close", "Close", CANDLE_HELP),
    ("volume", "Volume", CANDLE_HELP),
    ("amplitude", "Amplitude %", CANDLE_HELP),
    ("variation", "Variation %", CANDLE_HELP),
    ("price", "Price", "Its price: the low of its candle for a low, the high of its candle for a high."),
    ("type", "Type (1/2)", "1 = identified one candle after it (a sharper turn), 2 = two candles after it. "
                           "For a local low/high: the type of the quick one it was built on."),
    ("ago", "Candles ago", "How many candles ago its candle was."),
    ("swing", "Swing %", "Swing of the move that ended at it, starting from the opposite one before it "
                         "(for a low the move down, for a high the move up)."),
    ("span", "Span", "Candles from the opposite one before it to it."),
    ("confirmed", "Confirmed (1/0)", "1 if an opposite quick extreme came after it; 0 if it is still the one waiting."),
    ("found", "Found (1/0)", "1 if a new one was identified at the close of that candle, else 0. "
                             "Here [n] counts candles back, not quick lows/highs."),
    ("giant", "Giant (1/0)", "1 if its swing was bigger than the giant limit."),
    ("inBand", "In band (1/0)", "1 if it did not reach the reference but came within the band, so it was accepted anyway."),
    ("adjusted", "Adjusted (1/0)", "1 if it was compared with an adjusted reference (because the move before it was giant)."),
    ("intermediate", "Intermediate (1/0)", "1 if it was inserted between two of the opposite kind "
                                           "(the lowest quick low between two local highs, or the highest quick high between two local lows)."),
    ("avgSwing", "Avg swing %", "Statistics: average swing of the recent ones (without the smallest and the largest)."),
    ("swingDev", "Swing deviation %", "Statistics: how much their swings usually differ from that average."),
    ("avgSpan", "Avg span", "Statistics: average span of the recent ones."),
    ("giantLimit", "Giant limit %", "Statistics: avg swing + 2 x deviation; a bigger swing is giant."),
    ("reference", "Reference for the next one", "Price the next one has to reach (within the band) to count."),
    ("adjActive", "Adjusted reference active (1/0)", "1 while the reference for the next one is an adjusted one "
                                                     "(after a giant move the other way)."),
    ("bandB", "Band b %", "Tolerance used with the reference: half the average candle amplitude. Same for lows and highs."),
]

# what, property, stored key (old keys kept, so saved conditions still work), index kind
_TABLE = [
    ("candle", "open", "open", CANDLE), ("candle", "high", "high", CANDLE), ("candle", "low", "low", CANDLE),
    ("candle", "close", "close", CANDLE), ("candle", "volume", "volume", CANDLE),
    ("candle", "amplitude", "amplitude", CANDLE), ("candle", "variation", "variation", CANDLE),
]
for _o, _x in (("ql", "quickLow"), ("qh", "quickHigh")):
    _TABLE += [(_o, "price", _x, QUICK), (_o, "type", _o + "Type", QUICK), (_o, "ago", _o + "Ago", QUICK),
               (_o, "swing", _o + "Swing", QUICK), (_o, "span", _o + "Span", QUICK),
               (_o, "confirmed", _o + "Confirmed", QUICK), (_o, "found", _o + "New", CANDLE)]
for _o, _x, _d in (("pl", "lowPivot", "Down"), ("ph", "highPivot", "Up")):
    _TABLE += [(_o, "price", _x, PIVOT), (_o, "swing", _o + "Swing", PIVOT), (_o, "span", _o + "Span", PIVOT),
               (_o, "ago", _o + "Ago", PIVOT), (_o, "type", _o + "Type", PIVOT), (_o, "giant", _o + "Giant", PIVOT),
               (_o, "inBand", _o + "Band", PIVOT), (_o, "adjusted", _o + "Adj", PIVOT),
               (_o, "intermediate", _o + "Inter", PIVOT),
               (_o, "avgSwing", "muS" + _d, STAT), (_o, "swingDev", "sdS" + _d, STAT), (_o, "avgSpan", "muT" + _d, STAT),
               (_o, "giantLimit", "u" + _d, STAT), (_o, "reference", "ref" + _o.upper(), STAT),
               (_o, "adjActive", _o + "AdjActive", STAT), (_o, "bandB", _o + "BandB", STAT)]

VAR = dict((key, {"key": key, "obj": obj, "prop": prop, "index": index}) for obj, prop, key, index in _TABLE)
VARIABLES = [VAR[row[2]] for row in _TABLE]
VALUE_TYPES = set(VAR) | {"avg"}
ALLOWED_OPS = {">", "<", ">=", "<=", "==", "!="}
TF_RE = re.compile(r"^([1-9]\d{0,3})([mhd])$")
UNIT_SECONDS = {"m": 60, "h": 3600, "d": 86400}


def tf_seconds(tf):
    m = TF_RE.match(tf or "")
    return int(m.group(1)) * UNIT_SECONDS[m.group(2)] if m else None


def tf_text(step):
    if step % 86400 == 0:
        return "%dd" % (step // 86400)
    if step % 3600 == 0:
        return "%dh" % (step // 3600)
    return "%dm" % (step // 60)


def choose_base(steps, is_stock):
    """The stored candle size everything else is built from."""
    if all(s % 86400 == 0 for s in steps):
        return "1d"
    if is_stock:
        return "1m"
    if all(s % 3600 == 0 for s in steps):
        return "1h"
    return "1m"


def base_for(step, is_stock):
    """The stored candle size one chart is built from: the biggest one that fits, so a daily chart
    reads daily candles and its history stays small."""
    return choose_base([step], is_stock)


# --------------------------------------------------------------------------
# Conditions: validation and old formats
# --------------------------------------------------------------------------
def _is_int(x):
    return isinstance(x, int) and not isinstance(x, bool)


def _is_num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def valid_operand(o, allow_num):
    if not isinstance(o, dict):
        return False
    t = o.get("type")
    if t == "num":
        return allow_num and _is_num(o.get("value"))
    if t not in VALUE_TYPES:
        return False
    n = o.get("n", 0)
    if not _is_int(n) or n < 0 or n > 100000:
        return False
    if t == "avg":
        p = o.get("period")
        if not _is_int(p) or p < 1 or p > 100000:
            return False
        if o.get("avgType") not in VAR or VAR[o["avgType"]]["index"] == STAT:
            return False
    if "mult" in o and not _is_num(o.get("mult")):
        return False
    tf = o.get("tf", "")
    if tf not in ("", None) and tf_seconds(tf) is None:
        return False
    return True


JOINS = ("and", "or")


def validate_clauses(clauses):
    if not isinstance(clauses, list) or len(clauses) == 0:
        return False
    for c in clauses:
        if not isinstance(c, dict) or c.get("op") not in ALLOWED_OPS:
            return False
        if c.get("join", "and") not in JOINS:
            return False
        if not valid_operand(c.get("left"), False) or not valid_operand(c.get("right"), True):
            return False
    return True


def _migrate_operand_dict(o):
    if not isinstance(o, dict):
        return o
    t = o.get("type")
    if t == "sma":
        o.update(type="avg", avgType="close", n=0)
    elif t == "avgLowPivot":
        o.update(type="avg", avgType="lowPivot", n=0)
    elif t == "avgHighPivot":
        o.update(type="avg", avgType="highPivot", n=0)
    elif t == "bandB":                      # earlier name of the same value
        o["type"] = "plBandB"
    if o.get("avgType") == "bandB":
        o["avgType"] = "plBandB"
    return o


def _migrate_operand(key):
    m = re.fullmatch(r"(open|high|low|close)(\d*)", key)
    if m:
        return {"type": m.group(1), "n": int(m.group(2) or 0)}
    m = re.fullmatch(r"sma(\d+)", key)
    if m:
        return {"type": "avg", "avgType": "close", "period": int(m.group(1)), "n": 0}
    m = re.fullmatch(r"(low|high)Pivot(\d+)", key)
    if m:
        return {"type": m.group(1) + "Pivot", "n": int(m.group(2))}
    if key in ("quickLow", "quickHigh"):
        return {"type": key, "n": 0}
    return None


def _migrate_clause(c):
    if not isinstance(c, dict):
        return c
    if isinstance(c.get("left"), dict):
        c["left"] = _migrate_operand_dict(c.get("left"))
        if isinstance(c.get("right"), dict):
            c["right"] = _migrate_operand_dict(c.get("right"))
        return c
    left = _migrate_operand(str(c.get("left")))
    if left is None:
        return None
    if c.get("rightType") == "num":
        right = {"type": "num", "value": c.get("right")}
    else:
        right = _migrate_operand(str(c.get("right")))
        if right is None:
            return None
        if c.get("mult") is not None:
            right["mult"] = c.get("mult")
    return {"left": left, "op": c.get("op"), "right": right}


def clean_joins(clauses):
    """The block between two rules: "and" (default) or "or". It is stored on the rule after it;
    the first rule has none."""
    for i, c in enumerate(clauses):
        if not isinstance(c, dict):
            continue
        if i == 0:
            c.pop("join", None)
        else:
            c["join"] = "or" if c.get("join") == "or" else "and"
    return clauses


def normalize_clauses(clauses):
    if not isinstance(clauses, list):
        return None
    out = [_migrate_clause(c) for c in clauses]
    if any(c is None for c in out):
        return None
    return clean_joins(out)


def rule_groups(clauses):
    """AND is done before OR, as usual: "A and B or C" means (A and B) or C.
    Returns the groups of rules joined by AND; the condition is true when one group is all true."""
    groups = []
    for i, c in enumerate(clauses):
        if i == 0 or c.get("join") == "or":
            groups.append([])
        groups[-1].append(c)
    return groups


def condition_steps(conditions):
    """Candle sizes (in seconds) named inside the conditions."""
    steps = set()
    for c in conditions:
        for cl in c["clauses"]:
            for o in (cl["left"], cl["right"]):
                s = tf_seconds(o.get("tf") or "")
                if s:
                    steps.add(s)
    return steps


# --------------------------------------------------------------------------
# One candle size
# --------------------------------------------------------------------------
class TFSeries(object):
    def __init__(self, step, base_step, session_fn, reset_on_gap, engine_kw):
        self.step = step
        self.base_step = base_step
        self.same = step == base_step
        self.session_fn = session_fn      # stocks: ts -> (market open, market close) of that day
        self.reset_on_gap = reset_on_gap
        self.eng = Engine(**engine_kw)
        self.on_candle = None
        self.cur = None
        self.cur_bid = None
        self.origin = 0
        self.close = None
        self.flag_new = False
        self.start_ts = None              # candles before this moment are not read
        self.started = False

    def feed(self, ts, o, h, l, c, v, new_session):
        if self.same:
            self._push(ts, o, h, l, c, v, new_session, False)
            return
        if new_session:
            if self.cur is not None:
                self._emit(True)             # unfinished candle of the session that just ended
            if self.session_fn is not None:
                # stock candles start at the market open (09:30 New York) and stop at the close
                self.origin, self.close = self.session_fn(ts)
            self.flag_new = True
        bid = (ts - self.origin) // self.step
        if self.cur is not None and bid != self.cur_bid:
            self._emit(True)
        cur = self.cur
        if cur is None:
            self.cur = [self.origin + bid * self.step, o, h, l, c, v]      # candle time = its official start
            self.cur_bid = bid
        else:
            if h > cur[2]:
                cur[2] = h
            if l < cur[3]:
                cur[3] = l
            cur[4] = c
            cur[5] += v
        end = self.origin + (bid + 1) * self.step
        if self.close is not None and self.close < end:
            end = self.close
        if ts + self.base_step >= end:
            self._emit(False)                # the candle is complete exactly now

    def _emit(self, late):
        cur = self.cur
        self.cur = None
        flag = self.flag_new
        self.flag_new = False
        self._push(cur[0], cur[1], cur[2], cur[3], cur[4], cur[5], flag, late)

    def _push(self, ts, o, h, l, c, v, new_session, late):
        if self.eng.add_candle(ts, o, h, l, c, v, new_session=new_session and self.reset_on_gap):
            if self.on_candle is not None:
                self.on_candle(len(self.eng.ts) - 1, late)

    def partial(self):
        """The candle currently being built from closed base candles (or None)."""
        return None if self.cur is None else tuple(self.cur)


# --------------------------------------------------------------------------
# The run
# --------------------------------------------------------------------------
class StrategyRun(object):
    """One symbol, several charts. `charts` is a list of (candle size in seconds, [conditions]),
    from the left chart (biggest candles) to the right chart (smallest candles).

    A buy needs every chart to agree, checked from left to right: first all the conditions ticked
    on the left chart, then the next chart's, and so on. The check happens each time a candle of
    the right-most chart closes, and the buy is made there. A value without its own candle size
    is read from the chart the condition is ticked on.

    Every candle size is built from the biggest stored size that fits (daily charts from daily
    candles, hourly from hourly, the rest from 1-minute candles), so each chart is exactly what
    it would be alone. Stored candles of all sizes are fed in the order in which they close."""

    def __init__(self, charts, is_stock, settings, invest=100.0,
                 trade_from=0, simulate=True, log_events=False, starts=None):
        # starts: candle size -> first moment that size reads (its own warm-up), so a chart is the
        # same whether it is alone or next to others
        self.starts = dict(starts or {})
        charts = [(int(step), list(conds or [])) for step, conds in charts]
        if not charts:
            raise DataError("There is no chart.")
        sizes = [c[0] for c in charts]
        if len(set(sizes)) != len(sizes):
            raise DataError("Two charts have the same candle size.")
        if sizes != sorted(sizes, reverse=True):
            raise DataError("Charts must go from the biggest candle size (left) to the smallest (right).")
        self.dec_step = sizes[-1]
        self.conds = [c for _, conds in charts for c in conds]
        self.simulate = simulate and bool(self.conds)
        self.invest = float(invest)
        self.trade_from = trade_from
        steps = set(sizes) | condition_steps(self.conds)
        engine_kw = dict(W=int(settings.get("W", 200)), M=int(settings.get("M", 10)), K=float(settings.get("K", 2)))
        reset = settings.get("gap_policy", "reset") == "reset"
        regular = bool(settings.get("stock_regular_hours", True))
        self.base_of = dict((s, base_for(s, is_stock)) for s in steps)
        self.bases = sorted(set(self.base_of.values()), key=lambda b: BASE_STEP[b])
        self.feeders = {}
        self.series = {}
        for base in self.bases:
            bstep = BASE_STEP[base]
            session_fn = None
            keep = None
            if not is_stock:
                mode = "gap"
            elif base == "1d":
                mode = "none"
            else:
                mode = "day"
                session_fn = lambda ts: us_session(ts, regular)      # noqa: E731
                if regular:
                    keep = in_us_regular_hours
            self.feeders[base] = Feeder(bstep, mode, keep)
            for s in sorted(steps):
                if self.base_of[s] != base:
                    continue
                if s % bstep != 0:
                    raise DataError("Candle size %s cannot be built from %s candles." % (tf_text(s), base))
                self.series[s] = TFSeries(s, bstep, session_fn, reset, engine_kw)
                self.series[s].start_ts = self.starts.get(s)
        self.stages = [(self.series[step], conds) for step, conds in charts]      # left -> right
        self.dec = self.series[self.dec_step]
        self.dec_base = self.base_of[self.dec_step]
        for step in sizes:
            self.series[step].eng.log_events = log_events
        self.dec.on_candle = self._decide
        # inside one stored size the deciding chart is fed last, so every other candle that closes
        # at the same moment is already in
        self.order = {}
        for base in self.bases:
            group = [self.series[s] for s in sorted(steps) if self.base_of[s] == base and s != self.dec_step]
            if base == self.dec_base:
                group.append(self.dec)
            self.order[base] = group
        # simulator state
        self.pos = None
        self.trades = []
        self.last_ts = {}                         # stored size -> time of its last candle fed
        self._groups = {}                         # id(condition) -> (condition, its AND-groups)
        self.checks = 0                           # closes of the deciding chart where a buy was possible
        self.passed = [0] * len(self.stages)      # how often each chart agreed (left to right)

    def feed(self, base, row):
        ns = self.feeders[base].check(row)
        if ns is None:
            return
        ts, o, h, l, c, v = row[0], row[1], row[2], row[3], row[4], row[5]
        for s in self.order[base]:
            if s.started:
                s.feed(ts, o, h, l, c, v, ns)
            elif s.start_ts is None or ts >= s.start_ts:
                s.started = True
                s.feed(ts, o, h, l, c, v, True)
        self.last_ts[base] = ts

    def feed_all(self, rows_by_base):
        """Feeds stored candles of every size in the order in which they close. Candles that close
        at the same moment: the deciding chart's stored size comes last."""
        if len(self.bases) == 1:
            base = self.bases[0]
            for row in rows_by_base.get(base) or ():
                self.feed(base, row)
            return
        streams = []
        for base in self.bases:
            step = BASE_STEP[base]
            last = 1 if base == self.dec_base else 0
            streams.append([(r[0] + step, last, base, r) for r in rows_by_base.get(base) or ()])
        for _, _, base, row in heapq.merge(*streams, key=lambda x: (x[0], x[1])):
            self.feed(base, row)

    def flush(self):
        """End of a finished period: close the candles still being built (shown, not traded on)."""
        for base in self.bases:
            for s in self.order[base]:
                if s.cur is not None:
                    s._emit(True)

    # ---- values used by the conditions --------------------------------
    def _series_for(self, o, default=None):
        tf = o.get("tf")
        if not tf:
            return default if default is not None else self.dec
        return self.series[tf_seconds(tf)]

    @staticmethod
    def _candle_value(e, key, j):
        if key == "close":
            return e.c[j]
        if key == "open":
            return e.o[j]
        if key == "high":
            return e.h[j]
        if key == "low":
            return e.l[j]
        if key == "volume":
            return e.v[j]
        if key == "amplitude":
            return (e.h[j] - e.l[j]) / e.l[j] * 100.0
        if key == "variation":
            return (e.c[j] - e.o[j]) / e.o[j] * 100.0
        if key == "qlNew":
            return e.ql_at[j]
        if key == "qhNew":
            return e.qh_at[j]
        return None

    @staticmethod
    def _quick_value(key, x, last):
        k = key[2:] if key[:2] in ("ql", "qh") else "Price"
        if k == "Price":
            return x.price
        if k == "Type":
            return x.itype
        if k == "Ago":
            return last - x.idx
        if k == "Swing":
            return None if x.q_swing is None else x.q_swing * 100.0
        if k == "Span":
            return x.q_span
        if k == "Confirmed":
            return 1 if x.status == CONFIRMED else 0
        return None

    @staticmethod
    def _pivot_value(key, p, last):
        k = key[2:] if key[:2] in ("pl", "ph") else "Price"
        if k == "Price":
            return p.price
        if k == "Swing":
            return None if p.swing is None else p.swing * 100.0
        if k == "Span":
            return p.span
        if k == "Ago":
            return last - p.idx
        if k == "Type":
            return p.src.itype
        if k == "Giant":
            return 1 if p.giant else 0
        if k == "Band":
            return 1 if p.relation == "band" else 0
        if k == "Adj":
            return 1 if p.adjusted else 0
        if k == "Inter":
            return 1 if p.origin == "intermediate" else 0
        return None

    @staticmethod
    def _stat_value(e, key):
        st, band = e.stats_now()
        if key in ("plBandB", "phBandB"):
            return band[0] * 100.0 if band[1] else None
        if key in ("plAdjActive", "phAdjActive"):
            return 1 if (PL if key == "plAdjActive" else PH) in e.ctx else 0
        if key in ("refPH", "refPL"):
            kind = PH if key == "refPH" else PL
            c = e.ctx.get(kind)
            if c is not None:
                return c.value
            last = e.pivot_list(kind, 1)
            return last[0].price if last else None
        d = st["up"] if key.endswith("Up") else st["down"]
        if d is None:
            return None
        if key.startswith("muS"):
            return d.muS * 100.0
        if key.startswith("sdS"):
            return d.sdS * 100.0
        if key.startswith("muT"):
            return d.muT
        if key.startswith("u"):
            return (d.muS + e.K * d.sdS) * 100.0
        return None

    def values(self, e, key, k0, count):
        """Values of one variable for the indexes k0 .. k0+count-1 on engine e, as known now.
        None if any of them does not exist (yet), which makes the rule false."""
        last = len(e.ts) - 1
        kind = VAR[key]["index"]
        out = []
        if kind == CANDLE:
            for k in range(k0, k0 + count):
                j = last - k
                if j < e.sess_start:             # never look back across a gap / before the market open
                    return None
                out.append(self._candle_value(e, key, j))
        elif kind == QUICK:
            want = QL if key == "quickLow" or key.startswith("ql") else QH
            items = e.quick_list(want, k0 + count)
            if len(items) < k0 + count:
                return None
            out = [self._quick_value(key, x, last) for x in items[k0:]]
        elif kind == PIVOT:
            want = PL if key == "lowPivot" or key.startswith("pl") else PH
            items = e.pivot_list(want, k0 + count)
            if len(items) < k0 + count:
                return None
            out = [self._pivot_value(key, p, last) for p in items[k0:]]
        else:
            out = [self._stat_value(e, key)] * count
        if any(x is None for x in out):
            return None
        return out

    def value(self, o, series=None):
        t = o.get("type")
        if t == "num":
            val = float(o.get("value"))
        else:
            e = self._series_for(o, series).eng
            if t == "avg":
                p = max(1, int(o.get("period") or 1))
                vals = self.values(e, o.get("avgType"), 0, p)
                if vals is None:
                    return None
                val = sum(vals) / p
            else:
                n = 0 if VAR[t]["index"] == STAT else int(o.get("n") or 0)
                vals = self.values(e, t, n, 1)
                if vals is None:
                    return None
                val = vals[0]
        mult = o.get("mult")
        if mult is not None and mult != 1:
            val *= mult
        return val

    def _clause(self, cl, series=None):
        a = self.value(cl["left"], series)
        b = self.value(cl["right"], series)
        if a is None or b is None or a != a or b != b:
            return False
        op = cl["op"]
        if op == ">":
            return a > b
        if op == "<":
            return a < b
        if op == ">=":
            return a >= b
        if op == "<=":
            return a <= b
        tol = 1e-9 * max(1.0, abs(a), abs(b))
        if op == "==":
            return abs(a - b) <= tol
        if op == "!=":
            return abs(a - b) > tol
        return False

    def condition_ok(self, c, series=None):
        """One condition on one chart: true when every rule of at least one AND-group is true."""
        groups = self._groups.get(id(c))
        if groups is None:
            groups = self._groups[id(c)] = (c, rule_groups(c["clauses"]))
        return any(all(self._clause(cl, series) for cl in g) for g in groups[1])

    def stage_ok(self, k):
        series, conds = self.stages[k]
        return all(self.condition_ok(c, series) for c in conds)

    def signal(self, count=False):
        """Left to right: stops at the first chart whose ticked conditions are not all true."""
        if not self.conds:
            return False
        if count:
            self.checks += 1
        for k in range(len(self.stages)):
            if not self.stage_ok(k):
                return False
            if count:
                self.passed[k] += 1
        return True

    # ---- the simulator: long only, same rules as before -----------------
    def _decide(self, idx, late):
        if not self.simulate:
            return
        e = self.dec.eng
        ts, hi, lo, cl = e.ts[idx], e.h[idx], e.l[idx], e.c[idx]
        pos = self.pos
        if pos is not None:
            sell, reason = 0.0, ""
            if lo <= pos["sl"]:
                sell, reason = pos["sl"], "SL"
            elif hi >= pos["tp"]:
                sell, reason = pos["tp"], "TP"
            elif e.step_qh is not None:
                sell, reason = cl, "Struct"
            if sell > 0:
                pos.update(exit_ts=ts, exit=sell, reason=reason, pnl=pos["units"] * sell - self.invest)
                self.trades.append(pos)
                self.pos = None
            return
        if late or ts < self.trade_from or idx - e.sess_start < 3:
            return
        if not self.signal(True):
            return
        entry = cl
        latest_low = e.pivot_price(True, 0)
        if e.step_ql is not None:
            structural = e.step_ql.price
        elif latest_low is not None and latest_low < entry:
            structural = latest_low
        else:
            structural = lo
        risk = entry - structural
        if risk <= 0:
            risk = entry * 0.005
        self.pos = {"entry_ts": ts, "entry": entry, "units": self.invest / entry,
                    "sl": structural * 0.998, "tp": entry + risk * 2.0}


def trade_stats(trades):
    n = len(trades)
    wins = sum(1 for t in trades if t["pnl"] > 0)
    return {"n": n, "wins": wins, "win_rate": round(100.0 * wins / n, 1) if n else 0.0,
            "pnl": round(sum(t["pnl"] for t in trades), 2)}


def conditions_hash(conditions):
    return hashlib.md5(json.dumps(conditions, sort_keys=True).encode("utf-8")).hexdigest()[:12]
