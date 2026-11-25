"""
Market data: where candles come from and where they are kept.

  Crypto  -> Binance public market-data API (no key needed).
  Stocks  -> Alpaca market-data API (free account keys).

Every candle that is downloaded is stored in savedData/market.db (SQLite), with
volume, so the same range is never downloaded twice. Only CLOSED candles are
stored. Candles are kept at three base sizes (1m, 1h, 1d); every other candle
size is built from one of them.
"""
import datetime
import json
import os
import re
import sqlite3
import threading
import time

import requests

BASE_STEP = {"1m": 60, "1h": 3600, "1d": 86400}
BINANCE_HOSTS = ["https://api.binance.com", "https://data-api.binance.vision", "https://api1.binance.com"]
if os.environ.get("NOVA_BINANCE_HOST"):          # used by the automatic tests only
    BINANCE_HOSTS = [os.environ["NOVA_BINANCE_HOST"]]
ALPACA_DATA_HOST = os.environ.get("NOVA_ALPACA_DATA_HOST", "https://data.alpaca.markets")
ALPACA_TRADING_HOSTS = ([os.environ["NOVA_ALPACA_TRADING_HOST"]] if os.environ.get("NOVA_ALPACA_TRADING_HOST")
                        else ["https://paper-api.alpaca.markets", "https://api.alpaca.markets"])
BINANCE_FIRST_DAY = 1502928000                    # 2017-08-17, first Binance candles
QUOTE_RANK = ["USDC", "EUR", "USDT", "FDUSD", "BTC", "ETH", "BNB", "TRY", "BRL", "JPY"]
FALLBACK_SYMBOLS = [("BTCUSDC", "BTC", "USDC"), ("BTCEUR", "BTC", "EUR"), ("ETHUSDC", "ETH", "USDC"),
                    ("ETHEUR", "ETH", "EUR"), ("SOLUSDC", "SOL", "USDC"), ("BNBUSDC", "BNB", "USDC"),
                    ("XRPUSDC", "XRP", "USDC"), ("BTCUSDT", "BTC", "USDT"), ("ETHUSDT", "ETH", "USDT")]


# Names people type instead of tickers. Anything else is looked up in Alpaca's list of stocks.
STOCK_NAMES = {"NVIDIA": "NVDA", "APPLE": "AAPL", "MICROSOFT": "MSFT", "TESLA": "TSLA", "AMAZON": "AMZN",
               "GOOGLE": "GOOGL", "ALPHABET": "GOOGL", "FACEBOOK": "META", "NETFLIX": "NFLX", "INTEL": "INTC",
               "BROADCOM": "AVGO", "PALANTIR": "PLTR", "COINBASE": "COIN", "MICROSTRATEGY": "MSTR",
               "STRATEGY": "MSTR", "SP500": "SPY", "NASDAQ": "QQQ"}
CRYPTO_NAMES = {"BITCOIN": "BTC", "ETHEREUM": "ETH", "ETHER": "ETH", "SOLANA": "SOL", "RIPPLE": "XRP",
                "DOGECOIN": "DOGE", "CARDANO": "ADA", "LITECOIN": "LTC", "BINANCECOIN": "BNB"}
TICKER_RE = re.compile(r"^[A-Z]{1,5}(\.[A-Z])?$")


def name_key(text):
    return re.sub(r"[^A-Z0-9]", "", (text or "").upper())


class DataError(Exception):
    def __init__(self, msg, kind=""):
        Exception.__init__(self, msg)
        self.kind = kind


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------
def utc_ts(y, m, d):
    return int(datetime.datetime(y, m, d, tzinfo=datetime.timezone.utc).timestamp())


def iso(ts):
    if ts is None:
        return ""
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M")


def _nth_sunday(year, month, n):
    d = datetime.date(year, month, 1)
    first_sunday = 1 + (6 - d.weekday()) % 7
    return first_sunday + 7 * (n - 1)


def us_eastern_offset(ts):
    """Hours New York is behind UTC at this moment (4 in summer time, 5 otherwise)."""
    year = datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).year
    start = utc_ts(year, 3, _nth_sunday(year, 3, 2)) + 7 * 3600     # 2:00 EST = 07:00 UTC
    end = utc_ts(year, 11, _nth_sunday(year, 11, 1)) + 6 * 3600     # 2:00 EDT = 06:00 UTC
    return 4 if start <= ts < end else 5


def in_us_regular_hours(ts):
    """True for 09:30-16:00 New York time, Monday to Friday."""
    local = ts - us_eastern_offset(ts) * 3600
    d = datetime.datetime.fromtimestamp(local, datetime.timezone.utc)
    if d.weekday() >= 5:
        return False
    minutes = d.hour * 60 + d.minute
    return 570 <= minutes < 960


def us_day(ts):
    """Number of the New York calendar day containing ts (same for every candle of one trading day)."""
    return (ts - us_eastern_offset(ts) * 3600) // 86400


def us_session(ts, regular=True):
    """(open, close) in UTC seconds of the US session on the New York day containing ts.
    Regular hours 09:30-16:00, otherwise 04:00-20:00 (pre-market to after-hours)."""
    off = us_eastern_offset(ts) * 3600
    midnight = (ts - off) // 86400 * 86400 + off
    if regular:
        return midnight + 570 * 60, midnight + 960 * 60
    return midnight + 240 * 60, midnight + 1200 * 60


def rfc3339(ts):
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_rfc3339(text):
    text = text.replace("Z", "+00:00")
    if "." in text:                                   # drop fractions of a second
        head, tail = text.split(".", 1)
        tz = ""
        for sign in ("+", "-"):
            if sign in tail:
                tz = sign + tail.split(sign, 1)[1]
                break
        text = head + tz
    return int(datetime.datetime.fromisoformat(text).timestamp())


def parse_period(period_type, period_val, now=None):
    """(start, end) in UTC seconds. start is None for 'all'."""
    now = time.time() if now is None else now
    tz = datetime.timezone.utc
    try:
        if period_type == "day":
            s = datetime.datetime.strptime(period_val, "%d/%m/%y").replace(tzinfo=tz)
            e = s + datetime.timedelta(days=1)
        elif period_type == "week":
            b = datetime.datetime.strptime(period_val, "%d/%m/%y").replace(tzinfo=tz)
            s = b - datetime.timedelta(days=b.weekday())
            e = s + datetime.timedelta(days=7)
        elif period_type == "month":
            s = datetime.datetime.strptime(period_val, "%m/%y").replace(tzinfo=tz)
            e = datetime.datetime(s.year + (1 if s.month == 12 else 0), 1 if s.month == 12 else s.month + 1, 1, tzinfo=tz)
        elif period_type == "year":
            y = int(period_val)
            s = datetime.datetime(y, 1, 1, tzinfo=tz)
            e = datetime.datetime(y + 1, 1, 1, tzinfo=tz)
        elif period_type == "all":
            return None, int(now) + 1
        else:
            raise ValueError
    except Exception:
        raise DataError("Invalid date for the chosen period.")
    return int(s.timestamp()), int(e.timestamp())


def split_symbol(symbol):
    """'BINANCE:BTCUSDC' -> ('BINANCE', 'BTCUSDC')."""
    if ":" in symbol:
        src, code = symbol.split(":", 1)
        src = src.upper()
        if src in ("BINANCE", "ALPACA"):
            return src, re.sub(r"[^A-Z0-9.\-]", "", code.upper())
    raise DataError("Unknown symbol '%s'." % symbol)


# --------------------------------------------------------------------------
# Storage
# --------------------------------------------------------------------------
class Store(object):
    def __init__(self, path):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        with self.lock:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=NORMAL")
            self.db.execute("CREATE TABLE IF NOT EXISTS candles (symbol TEXT, base TEXT, ts INTEGER, "
                            "o REAL, h REAL, l REAL, c REAL, v REAL, PRIMARY KEY (symbol, base, ts)) WITHOUT ROWID")
            self.db.execute("CREATE TABLE IF NOT EXISTS coverage (symbol TEXT, base TEXT, a INTEGER, b INTEGER)")

    def insert(self, symbol, base, rows):
        if not rows:
            return
        with self.lock:
            self.db.execute("BEGIN")
            self.db.executemany("INSERT OR REPLACE INTO candles VALUES (?,?,?,?,?,?,?,?)",
                                [(symbol, base, r[0], r[1], r[2], r[3], r[4], r[5]) for r in rows])
            self.db.execute("COMMIT")

    def load(self, symbol, base, start, end):
        with self.lock:
            cur = self.db.execute("SELECT ts,o,h,l,c,v FROM candles WHERE symbol=? AND base=? AND ts>=? AND ts<? ORDER BY ts",
                                  (symbol, base, start, end))
            return cur.fetchall()

    def signature(self, symbol, base, start, end):
        with self.lock:
            cur = self.db.execute("SELECT COUNT(*), MAX(ts) FROM candles WHERE symbol=? AND base=? AND ts>=? AND ts<?",
                                  (symbol, base, start, end))
            return cur.fetchone()

    def first_ts(self, symbol, base):
        with self.lock:
            return self.db.execute("SELECT MIN(ts) FROM candles WHERE symbol=? AND base=?", (symbol, base)).fetchone()[0]

    def coverage(self, symbol, base):
        with self.lock:
            cur = self.db.execute("SELECT a,b FROM coverage WHERE symbol=? AND base=? ORDER BY a", (symbol, base))
            return cur.fetchall()

    def add_coverage(self, symbol, base, a, b):
        if b <= a:
            return
        with self.lock:
            ivs = self.coverage(symbol, base) + [(a, b)]
            ivs.sort()
            merged = []
            for x, y in ivs:
                if merged and x <= merged[-1][1]:
                    merged[-1][1] = max(merged[-1][1], y)
                else:
                    merged.append([x, y])
            self.db.execute("BEGIN")
            self.db.execute("DELETE FROM coverage WHERE symbol=? AND base=?", (symbol, base))
            self.db.executemany("INSERT INTO coverage VALUES (?,?,?,?)", [(symbol, base, x, y) for x, y in merged])
            self.db.execute("COMMIT")

    def missing(self, symbol, base, start, end):
        out = []
        pos = start
        for a, b in self.coverage(symbol, base):
            if b <= pos:
                continue
            if a >= end:
                break
            if a > pos:
                out.append((pos, min(a, end)))
            pos = max(pos, b)
            if pos >= end:
                break
        if pos < end:
            out.append((pos, end))
        return out


# --------------------------------------------------------------------------
# Binance (crypto)
# --------------------------------------------------------------------------
class BinanceSource(object):
    name = "BINANCE"
    title = "Binance"
    has_forming = True

    def has_key(self):
        return True                      # public data, no key needed

    def delay(self):
        return 0

    def __init__(self, data_dir):
        self.session = requests.Session()
        self.host = BINANCE_HOSTS[0]
        self.clock_offset_ms = 0
        self.clock_checked = 0
        self.cache_file = os.path.join(data_dir, "binance_symbols.json")
        self._symbols = None
        self._symbols_time = 0
        self.lock = threading.Lock()

    def _get(self, path, params, timeout=15):
        last = None
        hosts = [self.host] + [h for h in BINANCE_HOSTS if h != self.host]
        for host in hosts:
            for attempt in range(3):
                try:
                    r = self.session.get(host + path, params=params, timeout=timeout)
                except requests.RequestException as ex:
                    last = "cannot reach Binance (%s)" % ex.__class__.__name__
                    break
                if r.status_code == 200:
                    self.host = host
                    return r.json()
                if r.status_code in (429, 418):
                    wait = min(60, int(r.headers.get("Retry-After", "5") or 5))
                    last = "Binance rate limit"
                    time.sleep(wait)
                    continue
                if r.status_code == 400:
                    try:
                        msg = r.json().get("msg", "bad request")
                    except Exception:
                        msg = "bad request"
                    raise DataError("Binance: %s" % msg)
                if r.status_code == 451:
                    last = "Binance refuses requests from this location"
                    break
                last = "Binance answered HTTP %d" % r.status_code
                break
        raise DataError(last or "cannot reach Binance")

    def now_ms(self):
        """Binance server time (local clock corrected by the measured difference)."""
        if time.time() - self.clock_checked > 1800:
            try:
                t0 = time.time()
                server = self._get("/api/v3/time", None, timeout=8)["serverTime"]
                self.clock_offset_ms = server - int((t0 + time.time()) / 2 * 1000)
            except Exception:
                pass
            self.clock_checked = time.time()
        return int(time.time() * 1000) + self.clock_offset_ms

    def earliest(self, base):
        return BINANCE_FIRST_DAY

    def fetch(self, code, base, a, b):
        """Yield (closed_rows, covered_until, forming_row_or_None) page by page for [a, b)."""
        step = BASE_STEP[base]
        cursor = a
        while cursor < b:
            data = self._get("/api/v3/klines", {"symbol": code, "interval": base, "startTime": cursor * 1000,
                                                "endTime": b * 1000 - 1, "limit": 1000})
            now_ms = self.now_ms() - 1500          # a candle counts as closed 1.5 s after its end
            closed_limit = (now_ms // (step * 1000)) * step
            rows, forming = [], None
            for k in data:
                ts = int(k[0]) // 1000
                row = (ts, float(k[1]), float(k[2]), float(k[3]), float(k[4]), float(k[5]))
                if ts + step <= closed_limit:
                    rows.append(row)
                else:
                    forming = row
            if len(data) >= 1000 and rows:
                cursor = rows[-1][0] + step
                yield rows, cursor, forming
            else:
                yield rows, max(cursor, min(b, closed_limit)), forming
                return

    def symbols(self):
        with self.lock:
            if self._symbols is not None and time.time() - self._symbols_time < 86400:
                return self._symbols
            try:
                if os.path.exists(self.cache_file) and time.time() - os.path.getmtime(self.cache_file) < 86400:
                    with open(self.cache_file, "r", encoding="utf-8") as f:
                        self._symbols = [tuple(x) for x in json.load(f)]
                        self._symbols_time = os.path.getmtime(self.cache_file)
                        return self._symbols
            except Exception:
                pass
            try:
                info = self._get("/api/v3/exchangeInfo", None, timeout=25)
                syms = [(s["symbol"], s["baseAsset"], s["quoteAsset"]) for s in info.get("symbols", [])
                        if s.get("status") == "TRADING" and s.get("isSpotTradingAllowed", True)]
                if syms:
                    self._symbols = syms
                    self._symbols_time = time.time()
                    try:
                        with open(self.cache_file, "w", encoding="utf-8") as f:
                            json.dump(syms, f)
                    except Exception:
                        pass
                    return syms
            except Exception:
                pass
            if self._symbols is None:
                self._symbols = list(FALLBACK_SYMBOLS)
                self._symbols_time = time.time() - 86400 + 600      # retry in 10 minutes
            return self._symbols

    def known(self, code):
        return any(s[0] == code for s in self.symbols())

    def search(self, q):
        q = re.sub(r"[^A-Z0-9]", "", q.upper())
        if not q:
            return []
        if q.endswith("USD") and len(q) > 3:          # old Yahoo style: BTC-USD
            q = q[:-3]
        q = CRYPTO_NAMES.get(q, q)

        def rank(s):
            sym, base_asset, quote = s
            qr = QUOTE_RANK.index(quote) if quote in QUOTE_RANK else len(QUOTE_RANK)
            if sym == q:
                return (0, qr, sym)
            if base_asset == q:
                return (1, qr, sym)
            if sym.startswith(q):
                return (2, qr, sym)
            return None
        hits = [(rank(s), s) for s in self.symbols()]
        hits = sorted((h for h in hits if h[0] is not None), key=lambda h: h[0])[:7]
        return [{"symbol": "BINANCE:" + s[0], "label": s[0], "name": "%s / %s - Binance" % (s[1], s[2])} for _r, s in hits]


def stock_search(src, q):
    """Search list entries for stocks."""
    text = (q or "").strip()
    Q = text.upper()
    if not name_key(Q):
        return []
    out, seen = [], set()

    def add(ticker, name):
        if ticker not in seen:
            seen.add(ticker)
            out.append({"symbol": src.name + ":" + ticker, "label": ticker, "name": name})
    alias = STOCK_NAMES.get(name_key(Q))
    if alias:
        add(alias, "%s - US stock - %s" % (text.title(), src.title))
    if src.has_key():
        try:
            for ticker, name in src.lookup(text, wait=False)[:6]:
                add(ticker, (name or "US stock") + " - " + src.title)
        except DataError:
            pass
    elif not alias and TICKER_RE.match(Q):
        add(Q, "US stock ticker - %s (needs the keys)" % src.title)
    return out[:6]


# --------------------------------------------------------------------------
# Alpaca (stocks)
# --------------------------------------------------------------------------
NO_KEY_TEXT = ("Stocks need the free Alpaca keys (Key ID and Secret Key). Open the menu (the three lines, "
               "top left), choose 'Data sources' and paste them.")


class AlpacaSource(object):
    """US stocks from Alpaca's market-data API. The free plan gives full-market (SIP) data for
    everything older than 15 minutes; that limit is detected automatically, so a paid plan
    works too without changing anything."""
    name = "ALPACA"
    title = "Alpaca"
    has_forming = False
    FREE_DELAY = 15 * 60 + 20

    def __init__(self, data_dir, get_keys):
        self.session = requests.Session()
        self.get_keys = get_keys
        self.sip_delay = 0               # seconds the newest data must be old (free plan: ~15 minutes)
        self.delay_checked = 0
        self.assets_file = os.path.join(data_dir, "alpaca_assets.json")
        self._assets = None
        self._assets_time = 0
        self._assets_error = ""
        self.lock = threading.Lock()

    def has_key(self):
        kid, sec = self.get_keys()
        return bool(kid and sec)

    def earliest(self, base):
        return utc_ts(2016, 1, 1)        # Alpaca's history starts in 2016

    def delay(self):
        if self.sip_delay and time.time() - self.delay_checked < 6 * 3600:
            return self.sip_delay
        return 0                         # every 6 hours, try real-time again (in case of an upgrade)

    def _get(self, url, params=None, wait=True):
        kid, sec = self.get_keys()
        if not (kid and sec):
            raise DataError(NO_KEY_TEXT, kind="nokey")
        headers = {"APCA-API-KEY-ID": kid, "APCA-API-SECRET-KEY": sec}
        for attempt in range(8):
            try:
                r = self.session.get(url, params=params, headers=headers, timeout=30)
            except requests.RequestException as ex:
                raise DataError("cannot reach Alpaca (%s)" % ex.__class__.__name__)
            if r.status_code == 200:
                return r.json()
            try:
                msg = str(r.json().get("message") or "")
            except Exception:
                msg = r.text[:200]
            if r.status_code == 429:
                if not wait:
                    raise DataError("Alpaca rate limit.")
                time.sleep(min(30, 3 + attempt * 4))
                continue
            if "recent sip" in msg.lower():
                raise DataError(msg, kind="recent_sip")
            low = msg.lower()
            if r.status_code == 401 or (r.status_code == 403 and ("forbidden" in low or "authoriz" in low or not msg)):
                raise DataError("Alpaca rejected the keys. Check the Key ID and the Secret Key "
                                "(keys from the paper-trading account are fine).", kind="badkey")
            if r.status_code in (400, 404, 422):
                raise DataError("Alpaca: %s" % (msg or "bad request"), kind="bad")
            raise DataError("Alpaca answered HTTP %d. %s" % (r.status_code, msg))
        raise DataError("Alpaca rate limit (free plan allows 200 requests a minute). Try again in a minute.")

    def _bars(self, code, base, start, end):
        """Closed bars in [start, end) for one symbol, all pages."""
        url = "%s/v2/stocks/%s/bars" % (ALPACA_DATA_HOST, code)
        params = {"timeframe": "1Min" if base == "1m" else "1Day", "start": rfc3339(start),
                  "end": rfc3339(end - 1), "limit": 10000, "adjustment": "split", "feed": "sip", "sort": "asc"}
        rows = []
        while True:
            data = self._get(url, params)
            for k in data.get("bars") or []:
                ts = parse_rfc3339(k["t"])
                if base == "1d":
                    ts = ts // 86400 * 86400          # midnight New York -> that date at 00:00 UTC
                rows.append((ts, float(k["o"]), float(k["h"]), float(k["l"]), float(k["c"]), float(k.get("v") or 0)))
            token = data.get("next_page_token")
            if not token:
                return rows
            params["page_token"] = token

    def fetch(self, code, base, a, b):
        if base not in ("1m", "1d"):
            raise DataError("Stocks are loaded as 1-minute or daily candles.")
        step = BASE_STEP[base]
        chunk = 30 * 86400 if base == "1m" else 25 * 365 * 86400
        cursor = a
        while cursor < b:
            now = time.time()
            stop = min(b, cursor + chunk)
            old = stop <= now - 2 * 86400
            eff = stop if old else int(min(stop, now - self.delay()))
            rows = []
            if eff > cursor:
                try:
                    rows = self._bars(code, base, cursor, eff)
                except DataError as ex:
                    if ex.kind != "recent_sip":
                        raise
                    # free plan: the newest 15 minutes of full-market data are not allowed
                    self.sip_delay = self.FREE_DELAY
                    self.delay_checked = time.time()
                    eff = int(min(stop, now - self.sip_delay))
                    rows = self._bars(code, base, cursor, eff) if eff > cursor else []
            if old:
                covered = stop
            elif base == "1m":
                covered = max(cursor, eff // 60 * 60)
            else:
                # a daily candle is final only after that day's after-hours session ended
                day = us_day(eff)
                ended = eff >= us_session(eff, regular=False)[1]
                covered = max(cursor, min(stop, (day + (1 if ended else 0)) * 86400))
            rows = [r for r in rows if r[0] + (step if base == "1m" else 0) <= covered and r[0] < covered]
            yield rows, covered, None
            if eff < stop and not old:
                return                       # the rest is newer than the plan allows: try later
            cursor = stop

    # ---- names and tickers ----
    def assets(self, refresh=False):
        """[(symbol, name)] of active US stocks and ETFs on Alpaca (kept for a day).
        refresh=True asks Alpaca now, which also checks that the keys work."""
        with self.lock:
            if not refresh and self._assets is not None and time.time() - self._assets_time < 86400:
                return self._assets
            try:
                if (not refresh and os.path.exists(self.assets_file)
                        and time.time() - os.path.getmtime(self.assets_file) < 86400):
                    with open(self.assets_file, "r", encoding="utf-8") as f:
                        self._assets = [tuple(x) for x in json.load(f)]
                    self._assets_time = os.path.getmtime(self.assets_file)
                    return self._assets
            except Exception:
                pass
            if self.has_key():
                for host in ALPACA_TRADING_HOSTS:
                    try:
                        data = self._get(host + "/v2/assets", {"status": "active", "asset_class": "us_equity"}, wait=False)
                    except DataError as ex:
                        self._assets_error = str(ex)
                        continue
                    found = [(x["symbol"], x.get("name") or "") for x in data
                             if x.get("symbol") and x.get("exchange") != "OTC" and x.get("status", "active") == "active"]
                    if found:
                        self._assets = found
                        self._assets_time = time.time()
                        self._assets_error = ""
                        try:
                            with open(self.assets_file, "w", encoding="utf-8") as f:
                                json.dump(found, f)
                        except Exception:
                            pass
                        return found
            if refresh or not self._assets:
                self._assets = []
                self._assets_time = time.time() - 86400 + 300      # try again in 5 minutes
            return self._assets

    def lookup(self, text, wait=True):
        """Real tickers for a ticker or company name: [(ticker, name)], best match first."""
        q = (text or "").strip().upper()
        k = name_key(q)
        if not k:
            return []
        assets = self.assets()
        if not assets:
            raise DataError(self._assets_error or "The list of Alpaca stocks could not be loaded.")
        ticker = re.sub(r"[^A-Z0-9.]", "", q.replace("-", "."))
        hits = []
        for sym, name in assets:
            n = name_key(name)
            if sym == ticker:
                group = 0
            elif n.startswith(k):
                group = 1
            elif sym.startswith(ticker) and ticker:
                group = 2
            elif k in n:
                group = 3
            else:
                continue
            hits.append((group, len(sym), sym, name))
        hits.sort()
        return [(h[2], h[3]) for h in hits[:10]]

    def search(self, q):
        return stock_search(self, q)


# --------------------------------------------------------------------------
# Facade
# --------------------------------------------------------------------------
class MarketData(object):
    def __init__(self, data_dir, settings):
        self.settings = settings
        self.store = Store(os.path.join(data_dir, "market.db"))
        self.sources = {
            "BINANCE": BinanceSource(data_dir),
            "ALPACA": AlpacaSource(data_dir, lambda: (settings.get("alpaca_key_id", ""), settings.get("alpaca_secret", ""))),
        }
        self.forming = {}            # (symbol, base) -> (row, fetched_at)
        self._live_fetch = {}        # (symbol, base) -> (time, start) of the last request next to "now"
        self.progress = None         # set while a long download is running
        self._errors = {}            # (symbol, base) -> (time, error) of the last failed download
        self._locks = {}
        self._lock = threading.Lock()

    def source(self, symbol):
        return self.sources[split_symbol(symbol)[0]]

    def is_stock(self, symbol):
        return split_symbol(symbol)[0] == "ALPACA"

    def stock_source(self):
        return "ALPACA"

    def describe(self, symbol):
        src = self.source(symbol)
        if src.name == "BINANCE":
            return "Binance"
        text = src.title + ", all US exchanges"
        if src.delay():
            text += ", %d minutes behind (free plan)" % (src.delay() // 60)
        return text

    def earliest(self, symbol, base):
        return self.source(symbol).earliest(base)

    def ensure(self, symbol, base, start, end):
        """Download whatever is missing in [start, end). Returns the end actually reachable (now)."""
        src_name, code = split_symbol(symbol)
        src = self.sources[src_name]
        step = BASE_STEP[base]
        now = time.time()
        end = int(min(end, now))
        start = int(start // step * step)
        if end <= start:
            return end
        with self._lock:
            lock = self._locks.setdefault((symbol, base), threading.Lock())
        key = (symbol, base)
        with lock:
            err = self._errors.get(key)
            if err is not None and time.time() - err[0] < 5:
                raise err[1]                 # it failed a moment ago: report that again instead of retrying
            for a, b in self.store.missing(symbol, base, start, end):
                live = b >= now - 2 * step
                if live:
                    first = self.store.first_ts(symbol, base)
                    if first is not None and first < a:
                        # only the part next to "now" is missing: if nothing new came last time,
                        # ask again only after a pause
                        min_gap = 3.0 if src.has_forming else 60.0
                        last_time, last_a = self._live_fetch.get(key, (0, None))
                        if last_a == a and time.time() - last_time < min_gap:
                            continue
                    self._live_fetch[key] = (time.time(), a)
                try:
                    self._download(src, symbol, code, base, a, b, live)
                except DataError as ex:
                    self._errors[key] = (time.time(), ex)
                    raise
                finally:
                    self.progress = None
            self._errors.pop(key, None)
        return end

    def download_plan(self, symbol, base, start, end):
        """What ensure() would have to download for [start, end), without downloading anything.
        Returns (estimated candles, quiet). quiet = only the short tail next to "now" of data that is
        already stored, which is fetched without asking."""
        step = BASE_STEP[base]
        now = time.time()
        end = int(min(end, now))
        start = int(start // step * step)
        if end <= start:
            return 0, True
        stock = self.is_stock(symbol)
        first = self.store.first_ts(symbol, base)
        total, quiet = 0, True
        for a, b in self.store.missing(symbol, base, start, end):
            n = (b - a) / float(step)
            if stock:
                n *= 5.0 / 7.0                       # no weekends
                if base == "1m":
                    n *= 960.0 / 1440.0              # 04:00-20:00 New York
            n = int(n + 0.999)
            total += n
            tail = b >= now - 2 * step and first is not None and first < a
            if not (tail and n <= 1000):
                quiet = False
        return total, quiet

    def download_seconds(self, symbol, candles):
        """Very rough time a download takes."""
        if self.is_stock(symbol):
            return 2 + candles / 10000.0 * 1.5
        return 1 + candles / 1000.0 * 0.4

    def clear_errors(self):
        """Keys or settings changed: forget recent failures so the next request tries again at once."""
        self._errors.clear()
        self._live_fetch.clear()

    def _download(self, src, symbol, code, base, a, b, live):
        step = BASE_STEP[base]
        for rows, covered, forming in src.fetch(code, base, a, b):
            self.store.insert(symbol, base, rows)
            self.store.add_coverage(symbol, base, a, covered)
            if b - a > 2000 * step:
                self.progress = {"symbol": symbol, "base": base, "until": covered, "target": b}
            if forming is not None:
                self.forming[(symbol, base)] = (forming, time.time())
            elif live and src.has_forming:
                self.forming.pop((symbol, base), None)

    def forming_candle(self, symbol, base):
        item = self.forming.get((symbol, base))
        if item is None or time.time() - item[1] > 45:
            return None
        return item[0]

    def search(self, q):
        q = (q or "").strip()
        if not q:
            return []
        res = []
        try:
            res += self.sources["BINANCE"].search(q)
        except Exception:
            pass
        exact = any(r["label"] == re.sub(r"[^A-Z0-9]", "", q.upper()) for r in res)
        try:
            stocks = self.sources[self.stock_source()].search(q)
        except Exception:
            stocks = []
        return (res + stocks) if exact or not stocks else (res[:4] + stocks + res[4:])[:10]

    def resolve(self, text):
        """Turn whatever was typed ('btc', 'BTC-USD', 'NVDA', 'BINANCE:BTCUSDC') into a full symbol."""
        text = (text or "").strip().upper()
        if ":" in text:
            src, code = split_symbol(text)
            return src + ":" + code
        code = re.sub(r"[^A-Z0-9]", "", text)
        if not code:
            raise DataError("Type a symbol first.")
        binance = self.sources["BINANCE"]
        if binance.known(code):
            return "BINANCE:" + code
        coin = code[:-3] if (text.endswith("-USD") or text.endswith("/USD")) else code
        coin = CRYPTO_NAMES.get(coin, coin)
        for quote in ("USDC", "EUR", "USDT"):
            if binance.known(coin + quote):
                return "BINANCE:" + coin + quote
        # stocks
        name = self.stock_source()
        src = self.sources[name]
        if code in STOCK_NAMES:
            return name + ":" + STOCK_NAMES[code]
        ticker = re.sub(r"[^A-Z.\-]", "", text.replace("-", "."))
        if src.has_key():
            try:
                hits = src.lookup(text)
            except DataError:
                hits = None                    # could not ask: fall back to taking it as a ticker
            if hits:
                return name + ":" + hits[0][0]
            if hits is not None:
                raise DataError("Nothing called '%s' was found on Binance or %s. For stocks, type the "
                                "ticker (for example NVDA for NVIDIA)." % (text, src.title))
        if TICKER_RE.match(ticker):
            return name + ":" + ticker
        raise DataError("'%s' is not a crypto pair or a stock ticker. For stocks, type the ticker "
                        "(for example NVDA for NVIDIA)." % text)

    def stock_hint(self, symbol):
        """A suggestion when a stock ticker returned no data at all."""
        src = self.source(symbol)
        code = split_symbol(symbol)[1]
        alias = STOCK_NAMES.get(code)
        if alias and alias != code:
            return "%s is %s." % (code.title(), alias)
        try:
            hits = src.lookup(code, wait=False)
        except DataError:
            return ""
        hits = [h for h in hits if h[0] != code][:3]
        if not hits:
            return ""
        return "Did you mean " + ", ".join("%s (%s)" % (t, n) for t, n in hits) + "?"


# --------------------------------------------------------------------------
# Cleaning and gaps
# --------------------------------------------------------------------------
class Feeder(object):
    """Checks base candles one by one, in time order: drops invalid ones and marks where a new
    session starts. Works the same for a whole history at once and for candles arriving live.

    mode "gap":  any missing candle starts a new session (crypto trades all the time, so a
                 missing candle means an outage)
    mode "day":  a new US trading day starts a new session (stocks: minutes without trades
                 inside the day are normal and do not restart anything)
    mode "none": never (daily stock candles)
    keep:        optional test a candle must pass (e.g. regular trading hours only)"""

    def __init__(self, step, mode="gap", keep=None):
        self.step = step
        self.mode = mode
        self.keep = keep
        self.prev_ts = None
        self.invalid = 0
        self.gaps = 0
        self.gap_list = []
        self.count = 0

    def check(self, row):
        """Returns None for a candle that must be skipped, else True/False = starts a new session."""
        ts, o, h, l, c = row[0], row[1], row[2], row[3], row[4]
        if self.keep is not None and not self.keep(ts):
            return None
        if not (l > 0 and o > 0 and c > 0 and h >= max(o, c) and l <= min(o, c)):
            self.invalid += 1
            return None
        if self.prev_ts is not None and ts <= self.prev_ts:
            return None
        new_session = False
        if self.prev_ts is None:
            new_session = True
        elif self.mode == "gap" and ts - self.prev_ts != self.step:
            new_session = True
        elif self.mode == "day" and us_day(ts) != us_day(self.prev_ts):
            new_session = True
        if new_session and self.prev_ts is not None:
            self.gaps += 1
            if len(self.gap_list) < 200:
                self.gap_list.append((self.prev_ts + self.step, ts))
        self.prev_ts = ts
        self.count += 1
        return new_session
