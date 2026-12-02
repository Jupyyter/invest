"""
Checks for engine.py. Run with:   python test_engine.py

Part 1 reproduces the reference cases written in the V8 documents
(section 16 of the algorithm document / section 15 of the pseudocode).
Part 2 drives the pivot rules by hand, including the tolerance bands of the
client's note of 02.12.2026 (band_rule "clean", the default) next to the
original V8 rule (band_rule "v8").
Part 3 runs the engine on thousands of random candles with every internal
consistency rule switched on, for both band rules, and proves that the state
at any past moment can be rebuilt from the registries.
"""
import random
import sys

from engine import (Engine, QL, QH, PL, PH, PENDING, CONFIRMED, FALSE, DEFERRED,
                    swing, trimmed_mean_sd, ph_threshold, pl_threshold, adjusted_reference)

FAILED = []


def check(name, cond, detail=""):
    if cond:
        print("  ok   " + name)
    else:
        print("  FAIL " + name + ("  -> " + str(detail) if detail else ""))
        FAILED.append(name)


def close(a, b, tol=1e-6):
    return abs(a - b) <= tol


def feed(eng, lows, highs, start=0):
    for i, (lo, hi) in enumerate(zip(lows, highs)):
        eng.add_candle(start + i, (lo + hi) / 2.0, hi, lo, (lo + hi) / 2.0, 1.0)


class Hand(object):
    """Drives the engine with hand-placed extremes (skips identification) so that
    classification and pivot rules can be tested in isolation."""

    def __init__(self, amp=0.002, **kw):
        self.e = Engine(check=True, log_events=True, **kw)
        self.amp = amp
        self.n = 0

    def _candle(self, lo, hi):
        self.e._append(self.n, lo, hi, lo, hi, 1.0)
        self.n += 1
        return self.n - 1

    def put(self, kind, price, gap=4):
        for _ in range(gap):
            self._candle(price, price * (1 + self.amp))
        if kind == QL:
            idx = self._candle(price, price * (1 + self.amp))
        else:
            idx = self._candle(price / (1 + self.amp), price)
        self._candle(price, price * (1 + self.amp))      # the candle whose close reveals it
        t = self.n - 1
        new = []
        self.e._register(new, kind, idx, 1, t)
        x = new[0]
        self.e._process(x, t)
        self.e._verify(t)
        return x


# ==========================================================================
print("\n1. Reference cases from the documents")
# ==========================================================================
e = Engine(check=True)
feed(e, [101, 100, 98, 101], [105, 106, 107, 108])
x = e.extremes
check("QL type 1 (16.1)", len(x) == 1 and x[0].kind == QL and x[0].idx == 2 and x[0].price == 98
      and x[0].itype == 1 and x[0].det_idx == 3, [(q.kind, q.idx, q.price, q.itype) for q in x])

e = Engine(check=True)
feed(e, [101, 100, 98, 99, 100], [109, 106, 107, 106, 106])
x = e.extremes
check("QL type 2 (16.2)", len(x) == 1 and x[0].kind == QL and x[0].idx == 2 and x[0].price == 98
      and x[0].itype == 2 and x[0].det_idx == 4, [(q.kind, q.idx, q.price, q.itype) for q in x])

e = Engine(check=True)
feed(e, [103, 102, 101, 98, 99, 100], [106, 105, 104, 103, 103, 104])
x = e.extremes
check("B does not re-record what A already found", len(x) == 1 and x[0].itype == 1 and x[0].det_idx == 4,
      [(q.kind, q.idx, q.itype, q.det_idx) for q in x])

e = Engine(check=True)
feed(e, [101, 100, 95, 97, 98], [104, 105, 106, 106, 105])
x = e.extremes
check("B may add the opposite type later on the same candle (5.3)",
      len(x) == 2 and (x[0].kind, x[0].idx, x[0].itype, x[0].det_idx) == (QL, 2, 1, 3)
      and (x[1].kind, x[1].idx, x[1].itype, x[1].det_idx) == (QH, 2, 2, 4)
      and x[0].status == CONFIRMED and x[1].status == PENDING and x[1].q_span == 0,
      [(q.kind, q.idx, q.itype, q.det_idx, q.status) for q in x])

h = Hand()
a = h.put(QL, 98)
b = h.put(QL, 100)
c = h.put(QL, 98)
check("filter: weaker is false, equal is false-equal (16.3)",
      a.status == PENDING and b.status == FALSE and not b.equal
      and c.status == FALSE and c.equal and c.equal_ref == a.id)
check("labels", (a.label, b.label, c.label) == ("QL1", "QL1F", "QL1F="), (a.label, b.label, c.label))
pa = a.pivot
check("equal extreme leaves the active reference untouched, records an equal-and-false pivot",
      h.e.P == [pa] and c.eq_pivot is not None and c.eq_pivot.equal_false and c.eq_pivot.label == "PL=F")
d = h.put(QL, 96)
check("replacement: old one false, its pivot false, new one in waiting",
      a.status == FALSE and pa.valid is False and pa.inv_idx == d.avail_idx
      and d.status == PENDING and h.e.P == [d.pivot] and d.pivot.origin == "init")
f = h.put(QH, 105)
check("opposite extreme confirms the one in waiting",
      d.status == CONFIRMED and f.status == PENDING and h.e.Q is f
      and len([q for q in h.e.extremes if q.status == PENDING]) == 1)
check("all five identifications stay in the registry", len(h.e.extremes) == 5)

# double identification on a real candle sequence (16.4, mirrored: Q is a QH)
e = Engine(check=True)
feed(e, [101, 100, 98, 101, 103, 104, 102, 102], [105, 106, 107, 108, 107, 106, 110, 110])
x = e.extremes
check("double identification records both extremes on one candle",
      [(q.kind, q.idx) for q in x] == [(QL, 2), (QH, 3), (QL, 6), (QH, 6)],
      [(q.kind, q.idx, q.itype) for q in x])
check("double: order is opposite-of-waiting first (Q was QH -> QL then QH)",
      x[2].order < x[3].order and x[2].status == CONFIRMED and x[3].status == PENDING)
check("double: both become pivots, span between them is zero",
      [p.label for p in e.P] == ["PL", "PH", "PLi", "PH"] and e.P[3].span == 0 and e.P[3].acc_idx == 7,
      [(p.label, p.idx, p.span) for p in e.P])

# first identification of the series is a double -> deferred until a simple one arrives
for rule in ("v8", "clean"):
    e = Engine(check=True, band_rule=rule)
    feed(e, [100, 100, 99, 99], [105, 105, 106, 106])
    check("first double is deferred (%s)" % rule, len(e.extremes) == 2 and all(q.status == DEFERRED for q in e.extremes)
          and e.Q is None and not e.P)
    feed(e, [100, 98], [104, 103], start=4)
    x = e.extremes
    check("deferred double resolved by the next simple identification (5.4): simple is QH -> QH, QL, then it (%s)" % rule,
          len(x) == 3 and (x[2].kind, x[2].idx, x[2].itype) == (QH, 3, 2)
          and [q.kind for q in e.processed] == [QH, QL, QH]
          and all(q.avail_idx == 5 for q in x) and x[0].det_idx == 3 and x[1].det_idx == 3
          and [p.kind for p in e.P] == [PH, PL, PH],
          [(q.kind, q.idx, q.order, q.status, q.det_idx, q.avail_idx) for q in x])
    if rule == "v8":
        check("v8: a PH exactly at the previous PH is 'equal'", e.P[2].relation == "equal" and e.P[2].label == "PH")
    else:
        check("clean: a PH exactly at the band base lands inside the band (PHb), the band stays",
              e.P[2].in_band and e.P[2].label == "PHb" and e.band_now[PH].src is e.P[0] and e.band_now[PH].count() == 2,
              e.P[2].label)

# band thresholds (16.5)
check("band: PH threshold 99.9001, 99.95 accepted, 99.89 rejected",
      close(ph_threshold(100, 0.001), 99.900100) and 99.95 >= ph_threshold(100, 0.001) > 99.89)
check("band: PL threshold 100.10, 100.05 accepted, 100.11 rejected",
      close(pl_threshold(100, 0.001), 100.10) and 100.05 <= pl_threshold(100, 0.001) < 100.11)

# statistics (16.6)
sw = [0.7, 0.9, 1.1, 1.3, 1.6, 1.9, 2.2, 2.6, 3.0, 4.0]
mu, sd = trimmed_mean_sd(sw)
check("statistics: mean 1.825, deviation 0.740174, U 3.305347, mu+sd 2.565174",
      close(mu, 1.825) and close(sd, 0.740174) and close(mu + 2 * sd, 3.305347) and close(mu + sd, 2.565174),
      (mu, sd))
check("statistics: constant list still drops two values", trimmed_mean_sd([2.0] * 10) == (2.0, 0.0))
check("swing is symmetric: 100->110 and 110->100 are both 10%", close(swing(100, 110), 0.10) and close(swing(110, 100), 0.10))

# adjustment (16.7)
val, calc, s_adj = adjusted_reference(PH, 110.0, 100.0, 0.017, 0.008)
check("adjustment after giant PH: S 2.5%, Lref 107.317073, PL threshold 107.424390",
      close(s_adj, 0.025) and close(val, 107.317073) and close(pl_threshold(val, 0.001), 107.424390), (val, calc))
val2, _c, _s = adjusted_reference(PH, 110.0, 109.0, 0.017, 0.008)
check("adjustment never goes past the real base", val2 == 109.0)
val3, _c, _s = adjusted_reference(PL, 100.0, 110.0, 0.017, 0.008)
check("adjustment after giant PL: Href = PL x 1.025", close(val3, 102.5))

# ==========================================================================
print("\n2. Pivot rules driven through the engine")
# ==========================================================================
def uptrend(steps=13):
    """Rising zigzag: QL 100, QH 102, QL 101, QH 103 ... gives PH direct + PL intermediate."""
    h = Hand()
    rnd = random.Random(5)
    for n in range(steps):
        h.put(QL, 100.0 + n + rnd.random() * 0.05)
        h.put(QH, 102.0 + n + rnd.random() * 0.05)
    return h

h = uptrend(4)
check("start-up: first two extremes become pivots, then intermediate rule",
      [p.label for p in h.e.P] == ["PL", "PH", "PLi", "PH", "PLi", "PH", "PLi", "PH"],
      [p.label for p in h.e.P])
st = h.e.stats()
check("statistics unavailable below 10 segments -> no band, nothing divides by zero",
      st["up"] is None and st["down"] is None and h.e.band(st) == (0.0, False, 0))
check("pivot not statistically evaluable is marked so", all(p.giant is None for p in h.e.P))

h = uptrend(13)
e = h.e
st = e.stats()
b, avail, N = e.band(st)
check("statistics available after 10 segments per direction", st["up"] is not None and st["down"] is not None and avail)
check("band = half of average candle amplitude (0.2% -> b = 0.1%)", close(b, 0.001, 1e-9), b)
check("window N = ceil(avg up span + avg down span), at least 3", N == max(3, int(-(-(st["up"].muT + st["down"].muT) // 1))), N)

last_pl = e._last_pivot(PL)
last_ph = e._last_pivot(PH)
q1 = h.put(QL, last_pl.price * 1.0015)        # outside the band
check("QL just outside the band is not a pivot", q1.pivot is None and q1.status == PENDING)
q2 = h.put(QL, last_pl.price * 1.0005)        # inside the band, replaces q1 (lower)
check("QL inside the band is accepted, labelled 'b'",
      q2.pivot is not None and q2.pivot.relation == "band" and q2.pivot.label.startswith("PLb") and q1.status == FALSE,
      q2.pivot.label if q2.pivot else None)
check("accepted pivot keeps the reference it was tested against",
      q2.pivot.ref_real == last_pl.price and q2.pivot.ref_eff == last_pl.price
      and close(q2.pivot.threshold, last_pl.price * (1 + b), 1e-9))

# giant swing and adjusted reference
h = uptrend(13)
e = h.e
base_pl = e._last_pivot(PL)
stats_before = e.stats()
g = h.put(QH, 130.0)                          # huge move up
pg = g.pivot
check("giant pivot detected (swing above mean + 2 deviations)", pg is not None and pg.giant is True and pg.swing > pg.U)
c = pg.ctx_created
exp_val, _calc, _s = adjusted_reference(PH, 130.0, pg.pred.price, stats_before["down"].muS, stats_before["down"].sdS)
check("giant PH creates an adjusted lower reference for the next PL",
      c is not None and c.state == "active" and c.target == PL and close(c.value, exp_val, 1e-9) and e.ctx.get(PL) is c)
check("giant pivot keeps its real price and swing", pg.price == 130.0 and close(pg.swing, 130.0 / pg.pred.price - 1))

g2 = h.put(QH, 131.0)                         # replaces the giant while still in waiting
check("invalidating the source cancels its adjusted reference, the replacement makes a new one",
      pg.valid is False and c.state == "cancelled" and g2.pivot.giant is True
      and g2.pivot.ctx_created.state == "active" and g2.pivot.ctx_created.value != c.value
      and g2.pivot.label == "PHG" and pg.label == "PHGF", (pg.label, g2.pivot.label))
c2 = g2.pivot.ctx_created
band_now = e.band(e.stats())[0]
far = h.put(QL, c2.value * (1 + band_now) * 1.002)
check("a rejected candidate does not consume the adjusted reference", far.pivot is None and c2.state == "active")
near = h.put(QL, c2.value * 0.9995)
pn = near.pivot
check("next PL is accepted against the adjusted reference, labelled 'a'",
      pn is not None and pn.adjusted and pn.ctx_used is c2 and pn.ref_eff == c2.value
      and pn.ref_real != c2.value and c2.state == "consumed" and c2.consumed_by == pn.id and "a" in pn.label,
      pn.label if pn else None)
lower = h.put(QL, c2.value * 0.9990)
check("invalidating the consumer restores the adjusted reference at its original value",
      pn.valid is False and lower.pivot is not None and lower.pivot.adjusted
      and lower.pivot.ref_eff == c2.value and c2.consumed_by == lower.pivot.id)

# intermediate survives when the final candidate is invalidated (12.3)
h = uptrend(5)
e = h.e
ph_a = e.P[-1]
ql_b = h.put(QL, ph_a.price - 0.6)
qh_c = h.put(QH, ph_a.price + 1.0)
mid = ql_b.pivot
check("intermediate inserted with the new pivot in one transaction",
      mid is not None and mid.origin == "intermediate" and qh_c.pivot.tx == mid.tx and mid.tx > 0
      and mid.acc_idx == qh_c.pivot.acc_idx and mid.idx < mid.acc_idx)
qh_d = h.put(QH, ph_a.price + 2.0)
check("invalidating the final pivot keeps the intermediate; replacement is tested against the older PH",
      qh_c.pivot.valid is False and mid.valid and e.P[-2] is mid and e.P[-1] is qh_d.pivot
      and qh_d.pivot.ref_real == ph_a.price and qh_d.pivot.pred is mid)

# tolerance bands: a pivot in band does not move the band (client's note of 02.12.2026)
def band_story(rule):
    h = uptrend(13)
    h.e.band_rule = rule
    e = h.e
    out = {"h": h}
    ph0 = e._last_pivot(PH)
    out["B0"] = e.band_now[PH]
    out["ph0"] = ph0
    h.put(QL, ph0.price - 0.6)
    out["in1"] = h.put(QH, ph0.price * (1 - 0.0005))       # inside the band around ph0
    h.put(QL, ph0.price - 0.6)
    out["in2"] = h.put(QH, ph0.price * (1 - 0.0014))       # below ph0's band, but inside a band around in1
    return out

v8 = band_story("v8")
cl = band_story("clean")
B0 = cl["B0"]
check("clean: a clean pivot makes a band base / (1 + b) .. base x (1 + b)",
      B0.src is cl["ph0"] and close(B0.low, B0.base / (1 + B0.b), 1e-9) and close(B0.high, B0.base * (1 + B0.b), 1e-9)
      and close(B0.b, 0.001, 1e-9))
p1 = cl["in1"].pivot
check("clean: a PH inside the band is 'in band', joins it and does not make a new band",
      p1 is not None and p1.in_band and "b" in p1.label and p1.band_in is B0 and cl["h"].e.band_now[PH] is B0
      and B0.count() == 2 and p1.band_made is None, p1.label if p1 else None)
check("clean: the next PH is tested against the same band, not against the PH in band (no band under band)",
      cl["in2"].pivot is None and cl["in2"].status == PENDING)
check("v8: the same PH is accepted, because the PH in band became the new reference",
      v8["in2"].pivot is not None and v8["in2"].pivot.ref_real == v8["in1"].pivot.price, v8["in2"].pivot)
h = cl["h"]
e = h.e
up = h.put(QH, cl["ph0"].price * 1.002)                  # replaces in2 in waiting; above the band -> clean
pu = up.pivot
B1 = e.band_now[PH]
check("clean: a PH above the band makes a new band; the old one is replaced",
      pu is not None and not pu.in_band and pu.band_made is B1 and B1 is not B0 and B0.state == "replaced"
      and B0.spans[-1][1] == pu.acc_idx and B1.spans == [[pu.acc_idx, None]], (pu.label if pu else None, B0.state))
up2 = h.put(QH, cl["ph0"].price * 1.0025)                # replaces up in waiting: its pivot turns false
check("clean: when the pivot that made a band turns false, the band is cancelled and the one before comes back,"
      " then the replacement is tested against it",
      pu.valid is False and B1.state == "cancelled" and len(B0.spans) == 1 and B0.state == "replaced"
      and up2.pivot is not None and up2.pivot.band_prev is B0 and e.band_now[PH] is up2.pivot.band_made,
      (B1.state, B0.spans, B0.state))
B2 = e.band_now[PH]
h.put(QL, up2.price - 0.6)
m1 = h.put(QH, B2.base * (1 - 0.0004))                   # in band
m2 = h.put(QH, B2.base * (1 - 0.0002))                   # stronger, still in band: m1's pivot turns false
check("clean: a pivot in band that turns false is no longer counted; its replacement is",
      m1.pivot is not None and m1.pivot.valid is False and m2.pivot is not None and m2.pivot.in_band
      and B2.members == [m2.pivot] and B2.count() == 2 and len(B2.members_all) == 2)

# sessions (gap -> start over)
e = Engine(check=True)
feed(e, [101, 100, 98, 101, 103], [105, 106, 107, 108, 109])
n_before = len(e.extremes)
e.new_session()
feed(e, [201, 200, 198, 201], [205, 206, 207, 208], start=100)
check("after a gap the engine starts over but keeps the old records",
      n_before == 1 and len(e.extremes) == 2 and e.extremes[1].session == 1 and len(e.P) == 1
      and e.P[0].origin == "init" and e.pivots[0].valid and e.pivots[0].session == 0)
check("formulas never look across the gap", e.extremes[1].idx == 7 and e.extremes[1].det_idx == 8)

# same close twice
e = Engine(check=True)
feed(e, [101, 100, 98, 101], [105, 106, 107, 108])
again = e.add_candle(3, 104, 108, 101, 104, 1.0)
check("the same close received twice produces nothing new", again is False and len(e.extremes) == 1 and len(e.ts) == 4)

# ==========================================================================
print("\n3. Random markets with every consistency rule switched on")
# ==========================================================================
def random_candles(seed, n, tick, vol=0.004, jump=0.0):
    rnd = random.Random(seed)
    p = 100.0
    out = []
    for i in range(n):
        o = p
        steps = [o]
        for _ in range(4):
            mv = rnd.gauss(0, vol)
            if jump and rnd.random() < jump:
                mv *= 12
            steps.append(max(1.0, steps[-1] * (1 + mv)))
        c = steps[-1]
        hi, lo = max(steps), min(steps)
        r = lambda x: round(round(x / tick) * tick, 6)
        o, hi, lo, c = r(o), r(hi), r(lo), r(c)
        hi = max(hi, o, c); lo = min(lo, o, c)
        out.append((i * 60, o, hi, lo, c, rnd.random() * 10))
        p = c
    return out


def run(candles, breaks=(), **kw):
    e = Engine(check=True, log_events=True, **kw)
    for i, cd in enumerate(candles):
        e.add_candle(*cd, new_session=(i in breaks))
    return e


total = {"candles": 0, "extremes": 0, "pivots": 0, "false_piv": 0, "giant": 0, "ctx": 0, "restored": 0,
         "band": 0, "double": 0, "type2": 0, "equal": 0, "eqpiv": 0, "inter": 0}
problem = None
bands_seen = {"clean": 0, "v8": 0, "members": 0, "cancelled": 0}
try:
    for seed in range(80):
        rule = "clean" if seed < 60 else "v8"
        tick = [0.01, 0.05, 0.25, 0.5][seed % 4]            # coarse ticks create many equal prices
        cs = random_candles(seed, 2500, tick, jump=0.01 if seed % 3 == 0 else 0.0)
        breaks = set(random.Random(seed).sample(range(50, 2450), 3)) if seed % 5 == 0 else ()
        e = run(cs, breaks, W=[200, 80, 40][seed % 3], M=[10, 6, 4][seed % 3], band_rule=rule)
        bands_seen[rule] += len(e.bands)
        bands_seen["members"] += sum(len(bd.members_all) for bd in e.bands)
        bands_seen["cancelled"] += sum(1 for bd in e.bands if bd.state == "cancelled")
        total["candles"] += len(cs)
        total["extremes"] += len(e.extremes)
        total["pivots"] += len(e.pivots)
        total["false_piv"] += sum(1 for p in e.pivots if not p.valid and not p.equal_false)
        total["giant"] += sum(1 for p in e.pivots if p.giant)
        total["ctx"] += len(e.contexts)
        total["restored"] += sum(1 for ev in e.events if ev[2] == "ctx_restored")
        total["band"] += sum(1 for p in e.pivots if p.in_band and not p.equal_false)
        total["double"] += sum(1 for ev in e.events if ev[2] == "double_deferred")
        seen = {}
        for q in e.extremes:
            seen.setdefault(q.idx, []).append(q)
        total["double"] += sum(1 for v in seen.values() if len(v) == 2 and v[0].det_idx == v[1].det_idx)
        total["type2"] += sum(1 for q in e.extremes if q.itype == 2)
        total["equal"] += sum(1 for q in e.extremes if q.equal)
        total["eqpiv"] += sum(1 for p in e.pivots if p.equal_false)
        total["inter"] += sum(1 for p in e.pivots if p.origin == "intermediate")
        if len(set((q.idx, q.kind) for q in e.extremes)) != len(e.extremes):
            raise AssertionError("duplicate extreme key, seed %d" % seed)
        # reconstruction: state rebuilt from the registries == a fresh run stopped at that candle
        rnd = random.Random(seed + 1000)
        for k in sorted(rnd.sample(range(10, len(cs)), 12)):
            part = run(cs[:k + 1], breaks, W=e.W, M=e.M, band_rule=rule)
            st_full, piv_full = e.state_at(k)
            st_part = dict((q.id, q.status) for q in part.extremes)
            piv_part = [p.id for p in part.P]
            if st_full != st_part or piv_full != piv_part:
                raise AssertionError("history mismatch, seed %d candle %d" % (seed, k))
        # determinism
        again = run(cs, breaks, W=e.W, M=e.M, band_rule=rule)
        if again.events != e.events:
            raise AssertionError("two runs differ, seed %d" % seed)
except Exception as ex:   # noqa
    problem = ex
check("80 random markets (60 clean band rule, 20 v8), 200,000 candles: no rule broken, history reconstructs, "
      "runs are identical", problem is None, problem)
print("       bands: %(clean)d made with the clean rule (%(members)d pivots landed in one, %(cancelled)d cancelled), "
      "%(v8)d with v8" % bands_seen)
print("       covered: %(extremes)d extremes (%(type2)d type 2, %(equal)d false-equal, %(double)d doubles), "
      "%(pivots)d pivots (%(inter)d intermediate, %(band)d in band, %(giant)d giant, %(false_piv)d false, "
      "%(eqpiv)d equal-false), %(ctx)d adjusted references (%(restored)d restored)" % total)
for key in ("type2", "equal", "double", "inter", "band", "giant", "false_piv", "eqpiv", "ctx", "restored"):
    if total[key] == 0:
        check("random markets exercised: " + key, False, "never happened")

print("\n%s" % ("ALL CHECKS PASSED" if not FAILED else "FAILED: %d -> %s" % (len(FAILED), FAILED)))
sys.exit(1 if FAILED else 0)
