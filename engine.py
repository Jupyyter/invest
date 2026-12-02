"""
NOVA PLANN V8 engine: quick extremes (QL / QH) and pivots (PL / PH).

One Engine object handles ONE instrument on ONE candle size. Feed it closed
candles in time order with add_candle(); after each call the engine state is
exactly what was knowable at that candle's close. The same object is used for
the chart and the simulator, so they can never disagree.

Rules follow "NOVA PLANN V8 - Algoritm integrat" (22.11.2026):
  section 4  identification, branch A (type 1) then branch B (type 2), all >= / <=
  section 5  no duplicates, double identification, deferred first double
  section 6  pending / confirmed / false / false-equal
  section 7-8 swing, span, sample of W candles / M segments, trimmed mean and deviation
  section 9  tolerance band b = average candle amplitude / 2
  section 10-11 pivot test against the reference, intermediate pivot
  section 12 invalidation and restore
  section 13 giant swing and adjusted reference
  section 15 start-up: adaptive parts switch on as soon as their statistics exist

Tolerance bands (client's note of 02.12.2026), band_rule="clean" (the default):
  a pivot that lands outside the band of its kind (or the first one) is "clean" and makes a new
  band around itself: base / (1 + b) .. base * (1 + b), with b fixed when the band is made. A pivot
  that lands inside the band is "in band" (letter b): the band stays where it is and counts it.
  The next pivot of that kind is tested against the band edge, not against the latest pivot, so
  pivots in band can no longer lower the reference step by step (band under band under band).
  band_rule="v8" keeps the original rule: every pivot is the reference for the next one.

Nothing is ever deleted: false extremes and false pivots stay in the registries
together with the candle at which each change became known.
"""
from math import ceil, sqrt

QL, QH, PL, PH = "QL", "QH", "PL", "PH"
PENDING, CONFIRMED, FALSE, DEFERRED = "pending", "confirmed", "false", "deferred"
UP, DOWN = "up", "down"


# --------------------------------------------------------------------------
# Pure formulas (also used directly by the tests)
# --------------------------------------------------------------------------
def swing(p1, p2):
    """Symmetric swing between two prices, as a decimal (0.10 = 10%)."""
    return max(p1, p2) / min(p1, p2) - 1.0


def trimmed_mean_sd(values):
    """Drop ONE smallest and ONE largest value, then mean and sample deviation (n-1).
    Returns (mean, sd) or None when fewer than 2 values remain."""
    ys = sorted(values)[1:-1]
    n = len(ys)
    if n < 2:
        return None
    mu = sum(ys) / n
    var = sum((x - mu) * (x - mu) for x in ys) / (n - 1)
    return mu, sqrt(var)


def ph_threshold(ref, b):
    return ref / (1.0 + b)


def pl_threshold(ref, b):
    return ref * (1.0 + b)


def adjusted_reference(pivot_kind, pivot_price, base_price, mu_next, sd_next):
    """Reference used for the NEXT opposite pivot after a giant pivot.
    Returns (value, calculated, s_adj). Clamped so it never goes past the real base."""
    s_adj = mu_next + sd_next
    if pivot_kind == PH:
        calc = pivot_price / (1.0 + s_adj)
        return max(base_price, calc), calc, s_adj
    calc = pivot_price * (1.0 + s_adj)
    return min(base_price, calc), calc, s_adj


# --------------------------------------------------------------------------
# Records
# --------------------------------------------------------------------------
class Extreme(object):
    __slots__ = ("id", "kind", "idx", "price", "itype", "det_idx", "avail_idx", "order",
                 "status", "status_idx", "equal", "equal_ref", "pivot", "eq_pivot",
                 "session", "prev", "q_swing", "q_span")

    def __init__(self):
        self.order = 0
        self.avail_idx = None
        self.status = DEFERRED
        self.status_idx = None
        self.equal = False
        self.equal_ref = None
        self.pivot = None        # pivot built on this extreme (valid or later false)
        self.eq_pivot = None     # "equal and false" pivot record, if any
        self.prev = None         # previous extreme of the active (alternating) sequence
        self.q_swing = None
        self.q_span = None

    @property
    def label(self):
        s = self.kind + str(self.itype)
        if self.status == FALSE:
            s += "F"
            if self.equal:
                s += "="
        return s


class Pivot(object):
    __slots__ = ("id", "kind", "src", "idx", "price", "origin", "acc_idx", "valid", "inv_idx",
                 "pred", "swing", "span", "relation", "ref_real", "ref_eff", "b", "b_avail",
                 "threshold", "adjusted", "ctx_used", "ctx_consumed", "ctx_created",
                 "adj_unavailable", "giant", "U", "equal_false", "session", "tx",
                 "in_band", "band_prev", "band_made", "band_in")

    def __init__(self):
        self.valid = True
        self.inv_idx = None
        self.pred = None
        self.swing = None
        self.span = None
        self.relation = None      # 'break' | 'equal' | 'band' | None (init / intermediate)
        self.ref_real = None
        self.ref_eff = None
        self.b = 0.0
        self.b_avail = False
        self.threshold = None
        self.adjusted = False
        self.ctx_used = None      # context whose value served as reference in the test
        self.ctx_consumed = None  # context this pivot consumed when accepted
        self.ctx_created = None   # context this pivot created (it was giant)
        self.adj_unavailable = False
        self.giant = None         # True / False / None (not evaluable statistically)
        self.U = None
        self.equal_false = False
        self.tx = 0
        self.in_band = False      # landed inside the band of its kind (it did not make a new band)
        self.band_prev = None     # the band of its kind just before it was accepted
        self.band_made = None     # the band it made (it was clean)
        self.band_in = None       # the band it landed in

    @property
    def label(self):
        if self.equal_false:
            return self.kind + "=F"
        s = self.kind
        if self.origin == "intermediate":
            s += "i"
        if self.in_band:
            s += "b"
        if self.adjusted:
            s += "a"
        if self.giant:
            s += "G"
        if not self.valid:
            s += "F"
        return s


class Context(object):
    """Adjusted reference created by a giant pivot, for the next opposite pivot."""
    __slots__ = ("id", "source", "target", "value", "calc", "base", "s_adj", "mu", "sd",
                 "act_idx", "state", "consumed_by", "end_idx")


class Band(object):
    """Tolerance band of one kind (PH or PL), made by a clean pivot. spans = [[from, to], ...] candle
    indexes during which it was the band in use: in use at the close of candle h when from <= h < to
    (to None = still in use). It has more than one span only if it was put back after a cancel."""
    __slots__ = ("id", "kind", "src", "base", "b", "b_avail", "low", "high", "width_idx", "made_idx",
                 "spans", "members", "members_all", "state", "session")

    def set_width(self, b, available, t):
        self.b = b if available else 0.0
        self.b_avail = bool(available)
        self.low = self.base / (1.0 + self.b)
        self.high = self.base * (1.0 + self.b)
        self.width_idx = t if available else None

    def count(self):
        """Pivots in the band now: the one that made it plus the valid ones that landed inside."""
        return 1 + len(self.members)


class DirStats(object):
    __slots__ = ("muS", "sdS", "muT", "sdT", "n")

    def __init__(self, muS, sdS, muT, sdT, n):
        self.muS, self.sdS, self.muT, self.sdT, self.n = muS, sdS, muT, sdT, n


class EngineError(Exception):
    pass


# --------------------------------------------------------------------------
# Engine
# --------------------------------------------------------------------------
class Engine(object):
    def __init__(self, W=200, M=10, K=2.0, log_events=False, check=False, band_rule="clean"):
        self.W, self.M, self.K = int(W), int(M), float(K)
        self.band_rule = "v8" if band_rule == "v8" else "clean"
        self.log_events = log_events
        self.check = check

        # candles (index = position in these lists)
        self.ts, self.o, self.h, self.l, self.c, self.v = [], [], [], [], [], []
        self.sess = []           # session number of each candle
        self.ql_at, self.qh_at = [], []   # 1 when a QL / QH was identified at this candle's close

        # registries (never shrink)
        self.extremes = []       # every extreme identified, in order of identification
        self.by_key = {}         # (candle index, kind) -> Extreme
        self.processed = []      # extremes in processing order; processed[e.order - 1] is e
        self.pivots = []         # every pivot record: valid, false, equal-and-false
        self.contexts = []
        self.bands = []          # every tolerance band ever made
        self.events = []         # (seq, candle index when known, type, record id, text)
        self.inconsistencies = []

        # active state of the current session
        self.session = 0
        self.sess_start = 0
        self.Q = None            # the one extreme in waiting
        self.P = []              # active succession of valid pivots
        self.ctx = {}            # target kind -> active Context
        self.band_now = {}       # kind -> the Band in use
        self.init_queue = []     # doubles waiting for the first simple identification
        self._tx = 0
        self._stats_key = None
        self._stats_cache = None

        # what the last add_candle() produced
        self.step_new = []       # extremes identified at this close
        self.step_ql = None
        self.step_qh = None

    # ------------------------------------------------------------------
    def _log(self, t, kind, rec_id, text=""):
        if self.log_events:
            self.events.append((len(self.events) + 1, t, kind, rec_id, text))

    def new_session(self):
        """Start over (data gap / market reopened). Registries keep their history;
        only the active state is cleared. Takes effect with the next candle."""
        if not self.ts:
            return
        self.session += 1
        self.sess_start = len(self.ts)
        self.Q = None
        self.P = []
        self.ctx = {}
        for bd in self.band_now.values():
            bd.state = "ended"
            bd.spans[-1][1] = len(self.ts)
        self.band_now = {}
        self.init_queue = []
        self._log(len(self.ts) - 1, "session_reset", self.session)

    def add_candle(self, ts, o, h, l, c, v=0.0, new_session=False):
        """Process one CLOSED candle. Returns False if it was already processed."""
        if self.ts and ts <= self.ts[-1]:
            return False
        if not (l > 0 and h >= l):
            raise EngineError("invalid candle at %s" % ts)
        if new_session:
            self.new_session()
        self._append(ts, o, h, l, c, v)
        self._step(len(self.ts) - 1)
        if self.check:
            self._verify(len(self.ts) - 1)
        return True

    def _append(self, ts, o, h, l, c, v=0.0):
        self.ts.append(ts); self.o.append(o); self.h.append(h)
        self.l.append(l); self.c.append(c); self.v.append(v)
        self.sess.append(self.session)
        self.ql_at.append(0); self.qh_at.append(0)
        self.step_new = []
        self.step_ql = None
        self.step_qh = None

    # ------------------------------------------------------------------
    # Identification (section 4 and 5)
    # ------------------------------------------------------------------
    def _register(self, new, kind, idx, itype, t):
        key = (idx, kind)
        if key in self.by_key:
            return
        e = Extreme()
        e.id = len(self.extremes) + 1
        e.kind = kind
        e.idx = idx
        e.price = self.l[idx] if kind == QL else self.h[idx]
        e.itype = itype
        e.det_idx = t
        e.session = self.session
        self.extremes.append(e)
        self.by_key[key] = e
        new.append(e)
        self.step_new.append(e)
        if kind == QL:
            self.ql_at[t] = 1
            self.step_ql = e
        else:
            self.qh_at[t] = 1
            self.step_qh = e
        self._log(t, "identified", e.id, "%s type %d on candle %d" % (kind, itype, idx))

    def _step(self, t):
        n = t - self.sess_start + 1          # candles of this session up to t
        if n < 4:
            return
        L, H = self.l, self.h
        new = []
        # Branch A: candidate is t-1 (type 1)
        a_ql = L[t - 2] >= L[t - 1] and L[t - 1] <= L[t] and L[t - 3] >= L[t - 1] and H[t - 1] <= H[t]
        a_qh = H[t - 2] <= H[t - 1] and H[t - 1] >= H[t] and H[t - 3] <= H[t - 1] and L[t - 1] >= L[t]
        if a_ql or a_qh:
            if a_ql:
                self._register(new, QL, t - 1, 1, t)
            if a_qh:
                self._register(new, QH, t - 1, 1, t)
        elif n >= 5:
            # Branch B: candidate is t-2 (type 2); only kinds not yet recorded on that candle
            j = t - 2
            if (j, QL) not in self.by_key:
                if (L[t - 3] >= L[j] and L[j] <= L[t - 1] and L[t - 4] >= L[j]
                        and H[j] >= H[t - 1] and L[j] <= L[t]):
                    self._register(new, QL, j, 2, t)
            if (j, QH) not in self.by_key:
                if (H[t - 3] <= H[j] and H[j] >= H[t - 1] and H[t - 4] <= H[j]
                        and L[j] <= L[t - 1] and H[j] >= H[t]):
                    self._register(new, QH, j, 2, t)
        if not new:
            return

        if len(new) == 2:
            if self.Q is None:
                # first identification of the session is a double: wait for a simple one
                self.init_queue.append(new)
                self._log(t, "double_deferred", new[0].id)
                return
            first = QH if self.Q.kind == QL else QL
            new.sort(key=lambda e: 0 if e.kind == first else 1)
            for e in new:
                self._process(e, t)
            return

        e = new[0]
        if self.Q is None and self.init_queue:
            for pair in self.init_queue:
                pair.sort(key=lambda x: 0 if x.kind == e.kind else 1)
                for x in pair:
                    self._process(x, t)
            self.init_queue = []
        self._process(e, t)

    # ------------------------------------------------------------------
    # Classification (section 6)
    # ------------------------------------------------------------------
    def _process(self, E, t):
        self.processed.append(E)
        E.order = len(self.processed)
        E.avail_idx = t
        Q = self.Q
        if Q is None:
            E.status = PENDING
            self.Q = E
            self._log(t, "pending", E.id)
            self._evaluate(E, t)
            return
        if E.kind != Q.kind:
            Q.status = CONFIRMED
            Q.status_idx = t
            self._log(t, "confirmed", Q.id)
            E.status = PENDING
            E.prev = Q
            E.q_swing = swing(Q.price, E.price)
            E.q_span = E.idx - Q.idx
            self.Q = E
            self._log(t, "pending", E.id)
            self._evaluate(E, t)
            return
        more = (E.price < Q.price) if E.kind == QL else (E.price > Q.price)
        if more:
            Q.status = FALSE
            Q.status_idx = t
            self._log(t, "false", Q.id, "replaced by %d" % E.id)
            E.status = PENDING
            E.prev = Q.prev
            if E.prev is not None:
                E.q_swing = swing(E.prev.price, E.price)
                E.q_span = E.idx - E.prev.idx
            self.Q = E
            self._log(t, "pending", E.id)
            self._invalidate_pivot_of(Q, t)
            self._evaluate(E, t)
        elif E.price == Q.price:
            E.status = FALSE
            E.status_idx = t
            E.equal = True
            E.equal_ref = Q.id
            self._log(t, "false_equal", E.id, "equal to %d" % Q.id)
            self._equal_false(E, Q, t)
        else:
            E.status = FALSE
            E.status_idx = t
            self._log(t, "false", E.id, "weaker than %d" % Q.id)

    # ------------------------------------------------------------------
    # Statistics (section 7, 8, 9)
    # ------------------------------------------------------------------
    def stats(self, t=None):
        """{'up': DirStats|None, 'down': DirStats|None} from the active pivots, as known now."""
        if t is None:
            t = len(self.ts) - 1
        P, M = self.P, self.M
        lo = t - self.W + 1
        sw = {UP: [], DOWN: []}
        sp = {UP: [], DOWN: []}
        open_ = {UP: True, DOWN: True}
        k = len(P) - 1
        while k >= 1 and (open_[UP] or open_[DOWN]):
            p = P[k]
            d = UP if p.kind == PH else DOWN
            if open_[d]:
                if P[k - 1].idx >= lo or len(sw[d]) < M:
                    sw[d].append(p.swing)
                    sp[d].append(p.span)
                else:
                    open_[d] = False
            k -= 1
        out = {}
        for d in (UP, DOWN):
            res = None
            if len(sw[d]) >= M:
                a = trimmed_mean_sd(sw[d])
                b = trimmed_mean_sd(sp[d])
                if a is not None and b is not None:
                    res = DirStats(a[0], a[1], b[0], b[1], len(sw[d]))
            out[d] = res
        return out

    def band(self, stat, t=None):
        """(b, available, N). b = half the trimmed average candle amplitude over N candles."""
        if t is None:
            t = len(self.ts) - 1
        up, dn = stat[UP], stat[DOWN]
        if up is None or dn is None:
            return 0.0, False, 0
        N = max(3, int(ceil(up.muT + dn.muT)))
        if t - self.sess_start + 1 < N:
            return 0.0, False, N
        H, L = self.h, self.l
        amps = sorted(H[i] / L[i] - 1.0 for i in range(t - N + 1, t + 1))[1:-1]
        return (sum(amps) / len(amps)) / 2.0, True, N

    # ------------------------------------------------------------------
    # Pivot evaluation (section 10, 11, 13)
    # ------------------------------------------------------------------
    def _last_pivot(self, kind):
        P = self.P
        for k in range(len(P) - 1, -1, -1):
            if P[k].kind == kind:
                return P[k]
        return None

    def _test(self, E, stat, b, b_avail=False, t=None):
        """Threshold test. Returns None when there is no reference of that type yet,
        otherwise (ok, ref_real, ref_eff, threshold, ctx)."""
        target = PH if E.kind == QH else PL
        last = self._last_pivot(target)
        if last is None:
            return None
        ctx = self.ctx.get(target)
        if self.band_rule == "v8":
            ref_real = last.price
        else:
            band = self.band_now[target]
            if not band.b_avail and b_avail:
                # made before band b existed: it gets its width now
                band.set_width(b, True, t)
                self._log(t, "band_width", band.id, "b %r" % b)
            ref_real = band.base
        ref_eff = ctx.value if ctx is not None else ref_real
        if ctx is not None or self.band_rule == "v8":
            thr = ph_threshold(ref_eff, b) if target == PH else pl_threshold(ref_eff, b)
        else:
            thr = band.low if target == PH else band.high
        ok = E.price >= thr if target == PH else E.price <= thr
        return ok, ref_real, ref_eff, thr, ctx

    def _evaluate(self, E, t):
        stat = self.stats(t)
        b, b_avail, _n = self.band(stat, t)
        res = self._test(E, stat, b, b_avail, t)
        info = {"relation": None, "ref_real": None, "ref_eff": None, "thr": None,
                "ctx": None, "b": b, "b_avail": b_avail}
        if res is None:
            origin = "init"
        else:
            ok, ref_real, ref_eff, thr, ctx = res
            if not ok:
                self._log(t, "pivot_rejected", E.id, "price %r threshold %r" % (E.price, thr))
                return
            if E.price == ref_eff:
                rel = "equal"
            elif (E.kind == QH and E.price > ref_eff) or (E.kind == QL and E.price < ref_eff):
                rel = "break"
            else:
                rel = "band"
            info.update(relation=rel, ref_real=ref_real, ref_eff=ref_eff, thr=thr, ctx=ctx)
            origin = "direct"

        target = PH if E.kind == QH else PL
        P = self.P
        if not P:
            self._accept(E, t, origin, None, stat, info)
        elif P[-1].kind != target:
            self._accept(E, t, origin, P[-1], stat, info)
        else:
            # two pivots of the same kind in a row: put the opposite extreme between them
            last = P[-1]
            opp = QL if target == PH else QH
            best = None
            for x in self.processed[last.src.order:E.order - 1]:
                if x.kind == opp and x.status == CONFIRMED and x.session == E.session:
                    if best is None or (x.price < best.price if opp == QL else x.price > best.price):
                        best = x
            if best is None:
                msg = "no intermediate between pivot %d and candidate extreme %d" % (last.id, E.id)
                self.inconsistencies.append((t, msg))
                self._log(t, "candidate_not_integrated", E.id, msg)
                return
            self._tx += 1
            blank = {"relation": None, "ref_real": None, "ref_eff": None, "thr": None,
                     "ctx": None, "b": b, "b_avail": b_avail}
            mid = self._accept(best, t, "intermediate", last, stat, blank, tx=self._tx)
            self._accept(E, t, origin, mid, stat, info, tx=self._tx)

    def _accept(self, src, t, origin, pred, stat, info, tx=0):
        p = Pivot()
        p.id = len(self.pivots) + 1
        p.kind = PH if src.kind == QH else PL
        p.src = src
        p.idx = src.idx
        p.price = src.price
        p.origin = origin
        p.acc_idx = t
        p.session = self.session
        p.pred = pred
        p.relation = info["relation"]
        p.ref_real = info["ref_real"]
        p.ref_eff = info["ref_eff"]
        p.threshold = info["thr"]
        p.b = info["b"]
        p.b_avail = info["b_avail"]
        p.ctx_used = info["ctx"]
        p.adjusted = info["ctx"] is not None
        p.tx = tx
        if pred is not None:
            p.swing = swing(pred.price, p.price)
            p.span = p.idx - pred.idx
        self.pivots.append(p)
        self.P.append(p)
        src.pivot = p
        self._log(t, "pivot_accepted", p.id, "%s %s on candle %d" % (p.kind, origin, p.idx))

        # a valid pivot of the target kind consumes the adjusted reference
        c = self.ctx.pop(p.kind, None)
        if c is not None:
            c.state = "consumed"
            c.consumed_by = p.id
            c.end_idx = t
            p.ctx_consumed = c
            self._log(t, "ctx_consumed", c.id, "by pivot %d" % p.id)

        self._band_update(p, t, info["b"], info["b_avail"])

        # giant swing?
        d = UP if p.kind == PH else DOWN
        st = stat[d]
        if pred is None or st is None:
            p.giant = None
            return p
        p.U = st.muS + self.K * st.sdS
        p.giant = p.swing > p.U
        if not p.giant:
            return p
        nxt = stat[DOWN if p.kind == PH else UP]
        if nxt is None:
            p.adj_unavailable = True
            return p
        value, calc, s_adj = adjusted_reference(p.kind, p.price, pred.price, nxt.muS, nxt.sdS)
        c = Context()
        c.id = len(self.contexts) + 1
        c.source = p
        c.target = PL if p.kind == PH else PH
        c.value, c.calc, c.base, c.s_adj = value, calc, pred.price, s_adj
        c.mu, c.sd = nxt.muS, nxt.sdS
        c.act_idx = t
        c.state = "active"
        c.consumed_by = None
        c.end_idx = None
        self.contexts.append(c)
        self.ctx[c.target] = c
        p.ctx_created = c
        self._log(t, "ctx_activated", c.id, "target %s value %r" % (c.target, value))
        return p

    # ------------------------------------------------------------------
    # Tolerance bands
    # ------------------------------------------------------------------
    def _band_update(self, p, t, b, b_avail):
        """A pivot that lands outside the band of its kind (or the first one) makes a new band around
        itself; one that lands inside joins the band, which stays where it is. With band_rule "v8"
        every pivot makes a new band (only drawn; its test uses the latest pivot as before)."""
        cur = self.band_now.get(p.kind)
        p.band_prev = cur
        if self.band_rule == "v8":
            p.in_band = p.relation == "band"
            inside = False
        else:
            inside = cur is not None and cur.low <= p.price <= cur.high
            p.in_band = inside
            if p.origin == "direct" and p.ctx_used is None:
                p.relation = "band" if inside else "break"
        if inside:
            cur.members.append(p)
            cur.members_all.append(p)
            p.band_in = cur
            self._log(t, "band_member", cur.id, "pivot %d" % p.id)
            return
        nb = Band()
        nb.id = len(self.bands) + 1
        nb.kind = p.kind
        nb.src = p
        nb.base = p.price
        nb.session = self.session
        nb.made_idx = t
        nb.spans = [[t, None]]
        nb.members = []
        nb.members_all = []
        nb.state = "active"
        nb.set_width(b, b_avail, t)
        self.bands.append(nb)
        if cur is not None:
            cur.state = "replaced"
            self._close_span(cur, t)
        self.band_now[p.kind] = nb
        p.band_made = nb
        self._log(t, "band_made", nb.id, "%s base %r b %r" % (nb.kind, nb.base, nb.b))

    @staticmethod
    def _close_span(bd, t):
        """End the band's current span at candle t. A span that would be empty (the band was put back
        and replaced again at the same close) is dropped."""
        if bd.spans[-1][0] == t and len(bd.spans) > 1:
            bd.spans.pop()
        else:
            bd.spans[-1][1] = t

    # ------------------------------------------------------------------
    # Invalidation and restore (section 12), equal-and-false (section 10.3)
    # ------------------------------------------------------------------
    def _invalidate_pivot_of(self, ext, t):
        p = ext.pivot
        if p is None or not p.valid:
            return
        if self.P and self.P[-1] is p:
            self.P.pop()
        elif p in self.P:
            self.inconsistencies.append((t, "invalidated pivot %d was not the last one" % p.id))
            self.P.remove(p)
        p.valid = False
        p.inv_idx = t
        self._log(t, "pivot_invalidated", p.id)
        c = p.ctx_created
        if c is not None and c.state == "active":
            c.state = "cancelled"
            c.end_idx = t
            if self.ctx.get(c.target) is c:
                del self.ctx[c.target]
            self._log(t, "ctx_cancelled", c.id)
        c = p.ctx_consumed
        if c is not None and c.state == "consumed" and c.consumed_by == p.id and c.source.valid:
            c.state = "active"
            c.consumed_by = None
            c.end_idx = None
            self.ctx[c.target] = c
            self._log(t, "ctx_restored", c.id)
        nb = p.band_made
        if nb is not None and nb.state == "active":
            # the band it made is cancelled and the band before it is in use again
            nb.state = "cancelled"
            self._close_span(nb, t)
            if self.band_now.get(p.kind) is nb:
                prev = p.band_prev
                if prev is not None and prev.session == self.session and prev.src.valid:
                    prev.state = "active"
                    prev.spans.append([t, None])
                    self.band_now[p.kind] = prev
                    self._log(t, "band_restored", prev.id)
                else:
                    self.band_now.pop(p.kind, None)
            self._log(t, "band_cancelled", nb.id)
        if p.band_in is not None and p in p.band_in.members:
            p.band_in.members.remove(p)

    def _equal_false(self, E, Q, t):
        stat = self.stats(t)
        b, b_avail, _n = self.band(stat, t)
        res = self._test(E, stat, b, b_avail, t)
        make = False
        if Q.pivot is not None and Q.pivot.valid:
            make = True
        elif res is not None and res[0]:
            make = True
        if not make:
            return
        p = Pivot()
        p.id = len(self.pivots) + 1
        p.kind = PH if E.kind == QH else PL
        p.src = E
        p.idx = E.idx
        p.price = E.price
        p.origin = "equal"
        p.acc_idx = t
        p.inv_idx = t
        p.valid = False
        p.equal_false = True
        p.session = self.session
        p.b, p.b_avail = b, b_avail
        if res is not None:
            p.ref_real, p.ref_eff, p.threshold = res[1], res[2], res[3]
        p.relation = "equal"
        self.pivots.append(p)
        E.eq_pivot = p
        self._log(t, "pivot_equal_false", p.id)

    # ------------------------------------------------------------------
    # Reading the state
    # ------------------------------------------------------------------
    def quick_list(self, kind, count):
        """Up to `count` most recent extremes of that kind in the active quick sequence
        (the one waiting first, then the confirmed ones; false ones are not in it)."""
        out = []
        x = self.Q
        while x is not None and len(out) < count:
            if x.kind == kind:
                out.append(x)
            x = x.prev
        return out

    def pivot_list(self, kind, count):
        """Up to `count` most recent valid pivots of that kind (latest first)."""
        out = []
        P = self.P
        for q in range(len(P) - 1, -1, -1):
            if P[q].kind == kind:
                out.append(P[q])
                if len(out) >= count:
                    break
        return out

    def band_of(self, kind):
        """The tolerance band of that kind in use now (or None)."""
        return self.band_now.get(kind)

    def stats_now(self):
        """(stats, band) for the current state; computed once per state change."""
        key = (len(self.ts), len(self.P), self.P[-1].id if self.P else 0, len(self.pivots), len(self.contexts))
        if key != self._stats_key:
            st = self.stats()
            self._stats_cache = (st, self.band(st))
            self._stats_key = key
        return self._stats_cache

    def pivot_price(self, want_low, k):
        """Price of the k-th most recent valid pivot of that kind (0 = latest), or None."""
        kind = PL if want_low else PH
        P = self.P
        cnt = 0
        for q in range(len(P) - 1, -1, -1):
            if P[q].kind == kind:
                if cnt == k:
                    return P[q].price
                cnt += 1
        return None

    def state_at(self, t0):
        """What was known at the close of candle t0, rebuilt from the registries only.
        Returns (statuses, pivots): statuses = {extreme id: status}, pivots = ids of the
        valid succession in order. Used to prove that history can be reconstructed."""
        if t0 < 0 or t0 >= len(self.ts):
            return {}, []
        session = self.sess[t0]
        statuses = {}
        for e in self.extremes:
            if e.det_idx > t0:
                continue
            if e.avail_idx is None or e.avail_idx > t0:
                statuses[e.id] = DEFERRED
            elif e.status != PENDING and e.status_idx is not None and e.status_idx <= t0:
                statuses[e.id] = e.status
            else:
                statuses[e.id] = PENDING
        piv = [p for p in self.pivots
               if not p.equal_false and p.session == session and p.acc_idx <= t0
               and (p.inv_idx is None or p.inv_idx > t0)]
        piv.sort(key=lambda p: p.src.order)
        return statuses, [p.id for p in piv]

    # ------------------------------------------------------------------
    # Consistency checks (section 17). Only run when check=True.
    # ------------------------------------------------------------------
    def _verify(self, t):
        def fail(msg):
            raise EngineError("candle %d: %s" % (t, msg))
        sess_proc = [e for e in self.processed[-400:] if e.session == self.session]
        if sess_proc:
            if self.Q is None or self.Q.status != PENDING:
                fail("no extreme in waiting")
            if sum(1 for e in sess_proc if e.status == PENDING) != 1:
                fail("more than one extreme in waiting")
        e = self.Q
        steps = 0
        while e is not None and e.prev is not None and steps < 50:
            if e.prev.kind == e.kind:
                fail("active quick sequence does not alternate")
            if e.prev.status != CONFIRMED:
                fail("active quick sequence contains a non-confirmed extreme")
            e = e.prev
            steps += 1
        P = self.P
        for k in range(max(1, len(P) - 60), len(P)):
            if P[k].kind == P[k - 1].kind:
                fail("pivots do not alternate")
            if P[k].span is None or P[k].span < 0:
                fail("negative span")
            if P[k].pred is not P[k - 1]:
                fail("pivot predecessor link broken")
        for k in range(max(0, len(P) - 60), len(P)):
            p = P[k]
            if not p.valid or p.src.status == FALSE:
                fail("valid pivot on a false extreme")
            if k < len(P) - 1 and p.src.status != CONFIRMED:
                fail("only the last pivot may sit on the extreme in waiting")
        for kind in (PL, PH):
            bd = self.band_now.get(kind)
            last = self._last_pivot(kind)
            if (bd is None) != (last is None):
                fail("band and pivots of %s disagree" % kind)
            if bd is None:
                continue
            if bd.state != "active" or not bd.src.valid or bd.kind != kind or bd.session != self.session:
                fail("band in use without a valid source")
            if any(not m.valid for m in bd.members):
                fail("a false pivot is counted in a band")
            if last is not bd.src and last not in bd.members:
                fail("the latest %s is neither the base nor a member of the band in use" % kind)
            if not bd.low <= bd.base <= bd.high:
                fail("band edges around the wrong base")
        if len(self.ctx) > 1:
            fail("two adjusted references active")
        for c in self.ctx.values():
            if c.state != "active" or not c.source.valid:
                fail("adjusted reference without a valid source")
        if self.inconsistencies:
            fail(self.inconsistencies[-1][1])
