#!/usr/bin/env python3
"""Shared code for the NIFTY options trader skills. Standard library only.

Everything here is about NIFTY 50 index options (NSE_FNO, OPTIDX) on the NIFTY 50
index (IDX_I 13), bought CE or PE, and paper traded. Market data comes from
Dhan's v2 Data APIs through a read-only client: an allowlist of market-data
paths, so no request can ever reach an order, position, funds or kill-switch
endpoint. Paper fills, positions and P&L live in local JSON files.

    python3 niftyopt.py token              # client id and when the token expires (never prints it)
    python3 niftyopt.py token --renew      # trade an ACTIVE web token for a fresh 24-hour one
    python3 niftyopt.py token --set        # paste a new token (hidden input) into ~/.dhan/credentials.json
    python3 niftyopt.py market [--now T]   # NSE open or closed, next open, today's expiry
    python3 niftyopt.py config [key=value ...]   # show or change your rules
    python3 niftyopt.py telegram --set     # your Telegram bot (token from @BotFather, hidden input): every alert
                                           # also goes to your chat; ~/.telegram/credentials.json (chmod 600)
    python3 niftyopt.py telegram --test    # send a test message

Files
  credentials   $DHAN_CLIENT_ID / $DHAN_ACCESS_TOKEN, else ~/.dhan/credentials.json
                {"client_id": "...", "access_token": "..."} (chmod 600)
  trader home   $NIFTY_TRADER_HOME, else ~/dayT/trader: config.json, context.json,
                entry.json, plan.json, order.json, risk.json, ledger.json,
                alerts.json, cache/
"""

import argparse
import base64
import datetime
import fcntl
import getpass
import hashlib
import html
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

# ------------------------------------------------------------------ constants

UNDERLYING = "NIFTY"
NIFTY_ID = 13             # NIFTY 50 index, segment IDX_I
IDX_SEG = "IDX_I"
FNO_SEG = "NSE_FNO"
STRIKE_STEP = 50
TICK = 0.05
DEFAULT_LOT = 65          # NSE lot size since the Jan 2026 series; checked against the scrip master
API = "https://api.dhan.co/v2"
SCRIP_MASTER = "https://images.dhan.co/api-data/api-scrip-master.csv"

# The only Dhan paths this code will call, with their rate-limit bucket.
# Orders, super orders, positions, funds, kill switch: not here, so impossible.
DATA_PATHS = {
    "/marketfeed/ltp": "quote",
    "/marketfeed/ohlc": "quote",
    "/marketfeed/quote": "quote",
    "/optionchain": "chain",
    "/optionchain/expirylist": "chain",
    "/charts/intraday": "data",
    "/charts/historical": "data",
    "/charts/rollingoption": "data",
}
GAP = {"quote": 1.05, "chain": 3.05, "data": 0.21, "auth": 1.0}   # seconds between calls

HOME = os.path.expanduser(os.environ.get("NIFTY_TRADER_HOME") or "~/dayT/trader")
CRED_FILE = os.path.expanduser(os.environ.get("DHAN_CREDENTIALS") or "~/.dhan/credentials.json")
TG_FILE = os.path.expanduser(os.environ.get("TELEGRAM_CREDENTIALS") or "~/.telegram/credentials.json")

DEFAULTS = {
    "capital": 200000,            # paper account starting cash, ₹
    "max_loss_per_trade": 4000,   # loss at the stop, charges included, ₹ (2% of capital)
    "daily_loss_limit": 8000,     # realized losses today + open risk, ₹
    "max_trades_per_day": 3,
    "max_lots": 10,
    "max_premium_outlay": 60000,  # premium paid for one trade, ₹
    "min_rr": 1.5,                # reward:risk at the plan
    "target_r": 2.0,
    "stop_pct": 30,               # premium stop, % below the entry premium
    "spot_stop": "orb-mid",       # orb-mid | orb-far | none
    "strike": "ATM",              # ATM | ITM1 | ITM2 | OTM1 | OTM2
    "roll_on_expiry_day": True,   # on expiry day buy the next expiry instead
    "or_minutes": 15,
    "interval": 5,
    "no_entries_before": "09:30",
    "no_entries_after": "14:30",
    "sweep_bias": "15m",          # liquidity sweeps: only setups with the 15m trend (flips on a CHoCH); "off" = both sides
    "sweep_strong": True,         # sweeps: only a medium / strong pool with a pin bar or engulfing candle; false = all
    "sweep_overlap": "stronger",  # sweeps: a setup confirming while another is open: keep the stronger pool; "all" = keep both
    "sweep_exit": "trail",        # sweeps: "trail" = breakeven at +1R, then the stop follows the previous 5-min candle,
                                  # no target; "target" = the frozen fixed 2R target
    "sweep_trail_style": "atr",   # sweeps, trailing exit: "atr" = best price -+ sweep_trail_atr x ATR(5m);
                                  # "candle" = the previous candle's low / high -+ sweep_trail_buffer
    "sweep_trail_atr": 1.5,
    "sweep_trail_buffer": 5,      # sweeps, trailing exit (candle style): points of space behind the previous candle
    "sweep_htf_labels": True,     # sweeps: name 15m / 45m / daily swings, this week's and last month's high / low
                                  # inside each pool (labels only; the grade does not change)
    "sweep_weak_pools": True,     # sweeps: a weak pool (one level) with a pin bar / engulfing is a setup too
    "sweep_stop_floor": 0.07,     # sweeps: the stop at least max(sweep_stop_floor_pts, this x daily ATR) from the
    "sweep_stop_floor_pts": 15,   # entry (the frozen rule: 0.10 and 20)
    "sweep_max_stop": 40,         # sweeps: no setup if the NIFTY stop is more than this many points away; 0 = no limit
    "sweep_pyramid": "level",     # sweeps: add 1 lot when a 5-min close crosses PDH / PDL / PDC / PWH / PWL or a round
                                  # 100 in the trade's direction (pyramid.py); "off" = never add
    "sweep_pyramid_max": 2,       # sweeps: at most this many adds to one trade (1 lot each, all on the trade's stop)
    "sweep_pyramid_after_r": 0,   # sweeps: adds only once the trade has gone this many R (1 = after breakeven); 0 = any time
    "sweep_pyramid_lots": 1,      # sweeps, while sweep_pyramid is on: lots for the entry and for each add (tested: 1 + 1 + 1)
    "flat_by": "15:15",
    "min_premium": 20,
    "max_spread_pct": 3.0,        # (ask - bid) / mid, %
    "lot_size": None,             # None: read from Dhan's scrip master once a week
    "brokerage_per_order": 20,
    "stt_sell_pct": 0.15,         # STT on option premium, sell side (Budget 2026 rate)
    "exchange_pct": 0.03503,      # NSE transaction charge on option premium
    "sebi_pct": 0.0001,
    "stamp_buy_pct": 0.003,
    "gst_pct": 18,
    "notify": True,               # macOS notification when an alert rings
    "notify_telegram": True,      # the same alert to your Telegram chat (niftyopt.py telegram sets it up)
    # the playbook (entry --setup pdh): Setups A / B at the prior day's levels
    "levels": "body",             # PDH / PDL at the prior day's candle body, or "wick"
    "pdh_min_range": 40,          # no-trade day if PDH - PDL is narrower (points); 0 = off
    "pdh_max_attempts": 2,        # candle-1 attempts per level per day; 0 = no limit
    "pdh_min_stop": 40,           # spot stop distance, at least (points)
    "pdh_rr": 1.5,                # target = 1.5 x the stop distance
    "pdh_breakeven": 0.5,         # stop to the entry once spot covers this share of the target distance
    "pdh_first_entry": "09:15",
    "pdh_last_entry": "13:00",
    "pdh_last_entry_expiry": "12:00",
    "pdh_flat_by": "14:00",
    "pdh_max_trades": 2,          # win-gate: trade 1 loses = day over; trade 1 wins = one more
    "pdh_lots": 1,
    "pdh_stale_minutes": 10,      # a signal not taken within this many minutes is passed over
    "option_delta": 0.5,          # premium points per spot point, for spot-defined stops and targets
}
PLAYBOOK = ("A", "B")


class NiftyError(Exception):
    pass


class DhanError(NiftyError):
    transient = False     # a timeout or a 5xx: worth retrying later or with less data


class DhanBusy(DhanError):
    transient = True


# ------------------------------------------------------------------ files

def path(name):
    return name if os.path.isabs(name) else os.path.join(HOME, name)


def read_json(name, default=None):
    p = path(name)
    if not os.path.exists(p):
        return default
    with open(p) as f:
        try:
            return json.load(f)
        except ValueError as e:
            raise NiftyError("%s is not valid JSON: %s" % (p, e))


def write_json(name, data):
    p = path(name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2, sort_keys=False, default=str)
        f.write("\n")
    os.replace(tmp, p)
    return p


def config():
    cfg = dict(DEFAULTS)
    cfg.update(read_json("config.json", {}) or {})
    return cfg


def fingerprint(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:16]


# ------------------------------------------------------------------ IST and the NSE calendar

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
OPEN = datetime.time(9, 15)
CLOSE = datetime.time(15, 30)

# Weekday closures. 2026 through Oct 21 checked against Dhan's daily NIFTY bars.
HOLIDAYS = {
    "2026-01-15": "Municipal Corporation elections (Maharashtra)",
    "2026-01-26": "Republic Day",
    "2026-03-03": "Holi",
    "2026-03-26": "Shri Ram Navami",
    "2026-03-31": "Shri Mahavir Jayanti",
    "2026-04-03": "Good Friday",
    "2026-04-14": "Dr. Baba Saheb Ambedkar Jayanti",
    "2026-05-01": "Maharashtra Day",
    "2026-05-28": "Bakri Id",
    "2026-06-26": "Muharram",
    "2026-09-14": "Ganesh Chaturthi",
    "2026-10-02": "Mahatma Gandhi Jayanti",
    "2026-10-20": "Dussehra",
    "2026-11-10": "Diwali Balipratipada",
    "2026-11-24": "Guru Nanak Jayanti",
    "2026-12-25": "Christmas",
    # 2027: provisional until NSE publishes its list (usually in December)
    "2027-01-26": "Republic Day",
    "2027-03-10": "Id-ul-Fitr",
    "2027-03-22": "Holi",
    "2027-03-26": "Good Friday",
    "2027-04-14": "Dr. Baba Saheb Ambedkar Jayanti",
    "2027-04-16": "Shri Ram Navami",
    "2027-05-17": "Bakri Id",
    "2027-06-16": "Muharram",
    "2027-08-25": "Milad-un-Nabi",
    "2027-10-29": "Diwali Laxmi Pujan",
    "2027-11-13": "Guru Nanak Jayanti",
}
SPECIAL_SESSIONS = {"2026-02-01": "Union Budget (Sunday session)"}


def now_ist(text=None):
    """Naive IST datetime: now, or the --now text (IST unless it carries an offset)."""
    if not text:
        return datetime.datetime.now(IST).replace(tzinfo=None, microsecond=0)
    t = text.strip().replace("T", " ").replace("Z", "+00:00")
    try:
        dt = datetime.datetime.fromisoformat(t)
    except ValueError:
        raise NiftyError('--now wants an IST time like "2026-10-22 10:30"')
    if dt.tzinfo is not None:
        dt = dt.astimezone(IST).replace(tzinfo=None)
    return dt


def ts_to_ist(ts):
    return datetime.datetime.fromtimestamp(int(ts), IST).replace(tzinfo=None)


def parse_hhmm(text, flag="time"):
    m = re.match(r"^\s*(\d{1,2}):(\d{2})\s*$", str(text or ""))
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise NiftyError("%s wants an IST time like 14:30, got %r" % (flag, text))
    return datetime.time(int(m.group(1)), int(m.group(2)))


def trading_day(d):
    """(is_trading_day, reason)."""
    iso = d.isoformat()
    if iso in SPECIAL_SESSIONS:
        return True, SPECIAL_SESSIONS[iso]
    if d.weekday() >= 5:
        return False, "weekend"
    if iso in HOLIDAYS:
        return False, "NSE holiday: " + HOLIDAYS[iso]
    return True, ""


def prev_trading_day(d):
    d -= datetime.timedelta(days=1)
    while not trading_day(d)[0]:
        d -= datetime.timedelta(days=1)
    return d


def next_trading_day(d):
    d += datetime.timedelta(days=1)
    while not trading_day(d)[0]:
        d += datetime.timedelta(days=1)
    return d


def market_status(now):
    """{'open': bool, 'phase': 'pre-open'|'open'|'closed', 'reason', 'next_open'}."""
    ok, why = trading_day(now.date())
    t = now.time()
    if ok and OPEN <= t < CLOSE:
        return {"open": True, "phase": "open", "reason": "", "closes": datetime.datetime.combine(now.date(), CLOSE)}
    if ok and t < OPEN:
        return {"open": False, "phase": "pre-open", "reason": "opens at 9:15 AM IST",
                "next_open": datetime.datetime.combine(now.date(), OPEN)}
    nd = next_trading_day(now.date())
    reason = why or "closed for the day (3:30 PM IST)"
    return {"open": False, "phase": "closed", "reason": reason, "next_open": datetime.datetime.combine(nd, OPEN)}


def clock(t):
    """datetime or time -> '10:15 AM'."""
    h = t.hour % 12 or 12
    return "%d:%02d %s" % (h, t.minute, "AM" if t.hour < 12 else "PM")


def stamp(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S") if dt else None


def money(x):
    sign = "-" if x < 0 else ""
    return "%s₹%s" % (sign, "{:,.2f}".format(abs(x)))


def num(x, nd=2):
    return ("{:,.%df}" % nd).format(x)


def sweep_entry_level(setup):
    option = setup["option"]
    direction = "above" if option == "CE" else "below"
    return "Buy %s %s NIFTY %s" % (option, direction, num(setup["entry"]))


# ------------------------------------------------------------------ credentials

def _jwt_claims(token):
    try:
        part = token.split(".")[1]
        part += "=" * (-len(part) % 4)
        return json.loads(base64.urlsafe_b64decode(part))
    except Exception:
        return {}


def credentials():
    cid = os.environ.get("DHAN_CLIENT_ID")
    tok = os.environ.get("DHAN_ACCESS_TOKEN")
    if not (cid and tok) and os.path.exists(CRED_FILE):
        with open(CRED_FILE) as f:
            d = json.load(f)
        cid = cid or str(d.get("client_id") or "")
        tok = tok or d.get("access_token") or ""
    if not cid or not tok:
        raise DhanError("No Dhan credentials. Run: python3 niftyopt.py token --set "
                        "(or export DHAN_CLIENT_ID and DHAN_ACCESS_TOKEN).")
    return str(cid), tok


def token_expiry(tok):
    exp = _jwt_claims(tok).get("exp")
    return ts_to_ist(exp) if exp else None


def save_credentials(cid, tok):
    os.makedirs(os.path.dirname(CRED_FILE), mode=0o700, exist_ok=True)
    old = os.umask(0o077)
    try:
        tmp = CRED_FILE + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"client_id": str(cid), "access_token": tok}, f, indent=2)
        os.replace(tmp, CRED_FILE)
    finally:
        os.umask(old)
    os.chmod(CRED_FILE, 0o600)


TOKEN_HELP = ("Make a new one at web.dhan.co > My Profile > Access DhanHQ APIs (24-hour token), "
              "then save it with: python3 niftyopt.py token --set. An active token can be extended "
              "instead with: python3 niftyopt.py token --renew")


# ------------------------------------------------------------------ the read-only Dhan client

class Dhan:
    """POSTs to Dhan's market-data paths only. Throttled across processes.

    $DHAN_RECORD=dir saves every response; $DHAN_FIXTURES=dir serves saved
    responses instead of the network (tests, offline replays).
    """

    def __init__(self):
        self.fixtures = os.environ.get("DHAN_FIXTURES")
        self.record = os.environ.get("DHAN_RECORD")
        self.calls = 0
        if not self.fixtures:
            self.client_id, self.token = credentials()
            exp = token_expiry(self.token)
            if exp and exp <= now_ist():
                raise DhanError("Your Dhan access token expired at %s IST. %s" % (stamp(exp), TOKEN_HELP))

    @staticmethod
    def _key(p, body):
        return hashlib.sha1((p + json.dumps(body, sort_keys=True)).encode()).hexdigest()[:20]

    def post(self, p, body):
        if p not in DATA_PATHS:
            raise DhanError("Refused %s: not a market-data endpoint. These skills only read data; "
                            "they never place, modify or cancel orders." % p)
        key = self._key(p, body)
        if self.fixtures:
            f = os.path.join(self.fixtures, key + ".json")
            if not os.path.exists(f):
                raise DhanError("offline: no saved response for %s %s (%s)" % (p, json.dumps(body), key))
            with open(f) as fh:
                return json.load(fh)
        data = self._send(p, body, DATA_PATHS[p])
        if self.record:
            os.makedirs(self.record, exist_ok=True)
            with open(os.path.join(self.record, key + ".json"), "w") as fh:
                json.dump(data, fh)
        return data

    def _throttle(self, bucket):
        d = path("cache")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, ".throttle-" + bucket), "a+") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            f.seek(0)
            try:
                last = float(f.read().strip() or 0)
            except ValueError:
                last = 0.0
            wait = last + GAP[bucket] - time.time()
            if wait > 0:
                time.sleep(wait)
            f.seek(0)
            f.truncate()
            f.write(repr(time.time()))
            # the lock is released when the file closes

    def _send(self, p, body, bucket, method="POST", headers=None):
        if p not in DATA_PATHS and p != "/RenewToken":
            raise DhanError("Refused %s: not a market-data endpoint." % p)
        hdr = {"access-token": self.token, "client-id": self.client_id,
               "Content-Type": "application/json", "Accept": "application/json"}
        hdr.update(headers or {})
        data = json.dumps(body).encode() if method == "POST" else None
        for attempt in (1, 2):
            self._throttle(bucket)
            self.calls += 1
            req = urllib.request.Request(API + p, data=data, headers=hdr, method=method)
            try:
                with urllib.request.urlopen(req, timeout=40 if bucket == "data" else 20) as r:
                    out = json.loads(r.read() or b"{}")
            except urllib.error.HTTPError as e:
                text = e.read().decode("utf-8", "replace")
                code, msg = _dhan_error(text)
                if attempt == 1 and (e.code == 429 or code in ("805", "DH-904")):
                    time.sleep(2.5)
                    continue
                if e.code >= 500:
                    raise DhanBusy("Dhan's server did not answer %s (HTTP %d). Try again in a minute." % (p, e.code))
                raise DhanError(_explain(e.code, code, msg, p))
            except (TimeoutError, OSError) as e:   # URLError is an OSError
                if attempt == 1 and not isinstance(e, TimeoutError):
                    time.sleep(1.5)
                    continue
                raise DhanBusy("Could not get %s from Dhan: %s" % (p, getattr(e, "reason", e) or "timed out"))
            if isinstance(out, dict) and out.get("status") == "failure":
                code, msg = _dhan_error(json.dumps(out.get("remarks") or out.get("data") or out))
                raise DhanError(_explain(200, code, msg, p))
            return out
        raise DhanError("Dhan kept refusing %s" % p)

    def renew_token(self):
        """GET /RenewToken: the one non-data call, and it only returns a token."""
        out = self._send("/RenewToken", None, "auth", method="GET", headers={"dhanClientId": self.client_id})
        tok = out.get("accessToken") or out.get("token")
        if not tok:
            raise DhanError("Dhan did not return a new token: %s" % {k: v for k, v in out.items() if "oken" not in k})
        return tok, out.get("expiryTime")


def _dhan_error(text):
    try:
        d = json.loads(text)
    except ValueError:
        return "", text[:200]
    if isinstance(d, dict):
        code = str(d.get("errorCode") or d.get("error_code") or "")
        msg = d.get("errorMessage") or d.get("error_message") or d.get("message") or ""
        if not code and isinstance(d.get("data"), dict):
            # {"data": {"807": "Access token is expired"}, "status": "failed"}
            for k, v in d["data"].items():
                code, msg = str(k), str(v)
                break
        return code, msg or text[:200]
    return "", text[:200]


def _explain(http, code, msg, p):
    if code in ("DH-901", "807", "808", "809", "810") or http == 401 and "subscription" not in msg.lower():
        return "Dhan says the client id or access token is invalid or expired (%s: %s). %s" % (code or http, msg, TOKEN_HELP)
    if code in ("DH-902", "806"):
        return "Dhan says this account cannot use %s (%s: %s)." % (p, code, msg)
    if code in ("DH-904", "805") or http == 429:
        return "Dhan rate limit hit on %s (%s). Wait a minute and try again." % (p, code or http)
    if code in ("DH-905", "DH-907", "811", "812", "813", "814"):
        return "Dhan could not serve %s: %s (%s)." % (p, msg, code)
    return "Dhan error on %s: HTTP %s %s %s" % (p, http, code, msg)


# ------------------------------------------------------------------ market data

def _bars(raw):
    if not raw or not raw.get("timestamp"):
        return []
    out = []
    oi = raw.get("open_interest") or []
    vol = raw.get("volume") or []
    for i, ts in enumerate(raw["timestamp"]):
        out.append({"t": ts_to_ist(ts), "o": raw["open"][i], "h": raw["high"][i], "l": raw["low"][i],
                    "c": raw["close"][i], "v": vol[i] if i < len(vol) else 0, "oi": oi[i] if i < len(oi) else 0})
    return out


def intraday(dh, sec_id, seg, instrument, day_from, day_to, interval=5, oi=False):
    """Bars from day_from through day_to (both inclusive), IST."""
    body = {"securityId": str(sec_id), "exchangeSegment": seg, "instrument": instrument,
            "interval": str(interval), "oi": bool(oi),
            "fromDate": day_from.isoformat(), "toDate": (day_to + datetime.timedelta(days=1)).isoformat()}
    bars = _bars(dh.post("/charts/intraday", body))
    return [b for b in bars if day_from <= b["t"].date() <= day_to]


def index_bars(dh, day_from, day_to, interval=5):
    out = []
    d = day_from
    while d <= day_to:                     # 90 days per request
        end = min(day_to, d + datetime.timedelta(days=85))
        out += intraday(dh, NIFTY_ID, IDX_SEG, "INDEX", d, end, interval)
        d = end + datetime.timedelta(days=1)
    return out


def option_bars(dh, sec_id, day, interval=5):
    return intraday(dh, sec_id, FNO_SEG, "OPTIDX", day, day, interval, oi=True)


def rolling_strike_bars(dh, side, strike, day, expiry_code=1, max_off=10):
    """5-minute bars of ONE fixed strike on `day`, from Dhan's expired-options data (rolling ATM +/- n):
    each bar is found at the offset where that strike sat at that time. Works for expired contracts.

    Only the CLOSE is used. In that data a bar's open / high / low mix two strikes whenever the ATM
    moves inside the bar (checked against the real contract on 28 Oct 2026: closes within 1.6 pts,
    opens / highs / lows off by up to 39 pts in about 10% of bars). So each bar is rebuilt close to
    close: open = the previous close, high / low = the larger / smaller of the two. Targets and stops
    on these bars therefore trigger on closes only, never on an intrabar spike."""
    atm_bars = rolling(dh, side, 0, day, day, expiry_code)
    series, out = {0: {b["t"]: b for b in atm_bars}}, []
    for b in atm_bars:
        off = int(round((strike - b["k"]) / STRIKE_STEP))
        if abs(off) > max_off:
            continue
        if off not in series:
            series[off] = {x["t"]: x for x in rolling(dh, side, off, day, day, expiry_code)}
        x = series[off].get(b["t"])
        if x and abs(x["k"] - strike) < 1e-6:
            o = out[-1]["c"] if out else x["c"]
            out.append({"t": x["t"], "o": o, "h": max(o, x["c"]), "l": min(o, x["c"]), "c": x["c"], "v": 0, "oi": 0,
                        "iv": x["iv"]})
    return out


def contract_bars(dh, contract, day, interval=5):
    """A contract's 5-minute bars on `day`: from its security id, or, for an expired contract that a
    replay priced from the rolling data (contract['rolling']), from rolling_strike_bars."""
    r = contract.get("rolling")
    if r:
        return rolling_strike_bars(dh, contract["side"], contract["strike"], day, r["code"])
    return option_bars(dh, contract["security_id"], day, interval)


def replay_expiry(day, roll_on_expiry_day=True):
    """The weekly expiry an entry on a past `day` would have bought, from the calendar, and the rolling
    data's expiry code for it (1 = nearest, 2 = the next one, on expiry day when rolling)."""
    exps = sorted(weekly_expiry_days(day, day + datetime.timedelta(days=21)))
    exp = pick_expiry(exps, day, roll_on_expiry_day)
    return exp, (2 if exps and exps[0] == day and exp != day else 1)


def daily_bars(dh, day_from, day_to):
    """Daily NIFTY bars through day_to. Dhan posts the daily bar late, so a missing
    last trading day is rebuilt from its 5-minute bars."""
    body = {"securityId": str(NIFTY_ID), "exchangeSegment": IDX_SEG, "instrument": "INDEX", "expiryCode": 0,
            "oi": False, "fromDate": day_from.isoformat(), "toDate": (day_to + datetime.timedelta(days=1)).isoformat()}
    raw = _bars(dh.post("/charts/historical", body))
    days = []
    for b in raw:
        d = b["t"].date()
        if day_from <= d <= day_to:
            days.append({"day": d, "o": b["o"], "h": b["h"], "l": b["l"], "c": b["c"]})
    have = {x["day"] for x in days}
    last = day_to if trading_day(day_to)[0] else prev_trading_day(day_to)
    missing = []
    d = last
    while d >= day_from and d not in have and len(missing) < 3:
        missing.append(d)
        d = prev_trading_day(d)
    if missing:
        bars = index_bars(dh, min(missing), max(missing), 5)
        for d in sorted(missing):
            bs = [b for b in bars if b["t"].date() == d]
            if bs:
                days.append({"day": d, "o": bs[0]["o"], "h": max(b["h"] for b in bs),
                             "l": min(b["l"] for b in bs), "c": bs[-1]["c"], "rebuilt": True})
    days.sort(key=lambda x: x["day"])
    return days


def ltp(dh, fno_ids=(), spot=True):
    """{'spot': x, id: ltp, ...} in one call."""
    body = {}
    if spot:
        body[IDX_SEG] = [NIFTY_ID]
    ids = sorted({int(i) for i in fno_ids})
    if ids:
        body[FNO_SEG] = ids
    data = (dh.post("/marketfeed/ltp", body).get("data") or {})
    out = {}
    if spot:
        out["spot"] = ((data.get(IDX_SEG) or {}).get(str(NIFTY_ID)) or {}).get("last_price")
    for k, v in (data.get(FNO_SEG) or {}).items():
        out[int(k)] = v.get("last_price")
    return out


def quotes(dh, fno_ids):
    """{id: {ltp, bid, ask, bid_qty, ask_qty, oi, volume, prev_close, time}} with the best bid/ask."""
    ids = sorted({int(i) for i in fno_ids})
    if not ids:
        return {}
    data = (dh.post("/marketfeed/quote", {FNO_SEG: ids}).get("data") or {}).get(FNO_SEG) or {}
    out = {}
    for k, v in data.items():
        depth = v.get("depth") or {}
        buy = [x for x in depth.get("buy") or [] if x.get("price")]
        sell = [x for x in depth.get("sell") or [] if x.get("price")]
        out[int(k)] = {"ltp": v.get("last_price"), "bid": buy[0]["price"] if buy else None,
                       "ask": sell[0]["price"] if sell else None,
                       "bid_qty": buy[0]["quantity"] if buy else 0, "ask_qty": sell[0]["quantity"] if sell else 0,
                       "oi": v.get("oi"), "volume": v.get("volume"),
                       "prev_close": (v.get("ohlc") or {}).get("close"), "time": v.get("last_trade_time"),
                       "atp": v.get("average_price"), "ohlc": v.get("ohlc"),
                       "depth_buy": sum(x.get("quantity") or 0 for x in buy),
                       "depth_sell": sum(x.get("quantity") or 0 for x in sell),
                       "total_buy": v.get("buy_quantity"), "total_sell": v.get("sell_quantity")}
    return out


def expiries(dh):
    """Active NIFTY option expiries (dates), cached for the day."""
    today = now_ist().date().isoformat()
    cache = read_json("cache/expiries.json", {}) or {}
    if cache.get("day") == today and cache.get("list") and not dh.fixtures:
        return [datetime.date.fromisoformat(x) for x in cache["list"]]
    data = dh.post("/optionchain/expirylist", {"UnderlyingScrip": NIFTY_ID, "UnderlyingSeg": IDX_SEG}).get("data") or []
    if not dh.fixtures:
        write_json("cache/expiries.json", {"day": today, "list": data})
    return [datetime.date.fromisoformat(x) for x in data]


def chain(dh, expiry):
    """Option chain for one expiry: {'spot', 'expiry', 'rows': {strike: {'CE': {...}, 'PE': {...}}}}."""
    raw = dh.post("/optionchain", {"UnderlyingScrip": NIFTY_ID, "UnderlyingSeg": IDX_SEG,
                                   "Expiry": expiry.isoformat()}).get("data") or {}
    rows = {}
    for k, v in (raw.get("oc") or {}).items():
        strike = float(k)
        row = {}
        for side, key in (("CE", "ce"), ("PE", "pe")):
            x = v.get(key)
            if not x:
                continue
            g = x.get("greeks") or {}
            row[side] = {"security_id": x.get("security_id"), "ltp": x.get("last_price"),
                         "bid": x.get("top_bid_price") or None, "ask": x.get("top_ask_price") or None,
                         "bid_qty": x.get("top_bid_quantity"), "ask_qty": x.get("top_ask_quantity"),
                         "iv": x.get("implied_volatility"), "delta": g.get("delta"), "theta": g.get("theta"),
                         "gamma": g.get("gamma"), "vega": g.get("vega"), "oi": x.get("oi") or 0,
                         "prev_oi": x.get("previous_oi") or 0, "volume": x.get("volume") or 0,
                         "prev_close": x.get("previous_close_price")}
        rows[strike] = row
    out = {"spot": raw.get("last_price"), "expiry": expiry, "rows": rows}
    if not dh.fixtures:
        ids = {"%g%s" % (s, side): r[side]["security_id"] for s, r in rows.items() for side in r}
        write_json("cache/contracts-%s.json" % expiry.isoformat(), ids)
    return out


def contract_id(dh, expiry, strike, side):
    """security_id of NIFTY <expiry> <strike> <side>, from the cached chain or a fresh one."""
    key = "%g%s" % (float(strike), side)
    ids = read_json("cache/contracts-%s.json" % expiry.isoformat(), {}) or {}
    if key not in ids or dh.fixtures:
        ch = chain(dh, expiry)
        row = ch["rows"].get(float(strike)) or {}
        if side not in row:
            raise NiftyError("No %s %g contract for the %s expiry" % (side, strike, expiry))
        return row[side]["security_id"]
    return ids[key]


def rolling_windows(day_from, day_to, today):
    """Fixed 10-day windows (1-10, 11-20, 21-end of month): small requests Dhan answers
    quickly, and the same windows every run so the cache hits."""
    d = day_from.replace(day=1 if day_from.day <= 10 else 11 if day_from.day <= 20 else 21)
    while d <= day_to:
        if d.day == 1:
            end = d.replace(day=10)
        elif d.day == 11:
            end = d.replace(day=20)
        else:
            end = (d + datetime.timedelta(days=15)).replace(day=1) - datetime.timedelta(days=1)
        yield d, min(end, today)
        d = end + datetime.timedelta(days=1)


def _rolling_post(dh, side, strike, expiry_code, interval, day_from, to_date):
    """One /charts/rollingoption request with retries on transient errors. (data, None) or (None, error)."""
    body = {"exchangeSegment": FNO_SEG, "interval": str(interval), "securityId": str(NIFTY_ID),
            "instrument": "OPTIDX", "expiryFlag": "WEEK", "expiryCode": expiry_code, "strike": strike,
            "drvOptionType": "CALL" if side == "CE" else "PUT",
            "requiredData": ["open", "high", "low", "close", "iv", "spot", "strike"],
            "fromDate": day_from.isoformat(), "toDate": to_date.isoformat()}
    err = None
    for pause in (0, 5, 15):
        time.sleep(pause)
        try:
            raw = dh.post("/charts/rollingoption", body)
            return (raw.get("data") or {}).get(side.lower()) or {}, None
        except DhanError as e:
            if not e.transient:
                raise
            err = e
    return None, err


def _rolling_days(dh, side, strike, expiry_code, interval, start, end, today):
    """A window fetched one session at a time (Dhan has served only one-day ranges since late Oct 2026),
    each day cached in its own file. Returns the merged data, or None if a day could not be had."""
    keys = ("timestamp", "open", "high", "low", "close", "iv", "spot", "strike")
    merged = {k: [] for k in keys}
    d = start
    while d <= end:
        if trading_day(d)[0]:
            name = "cache/rolling/%s-%s-%d-day-%s.json" % (side, strike, expiry_code, d.isoformat())
            day = read_json(name)
            if day is None or (d >= today - datetime.timedelta(days=1) and day.get("fetched") != today.isoformat()):
                data, err = _rolling_post(dh, side, strike, expiry_code, interval, d, d + datetime.timedelta(days=1))
                if data is None:
                    return None
                keep = [i for i, ts in enumerate(data.get("timestamp") or []) if ts_to_ist(ts).date() == d]
                day = {"fetched": today.isoformat(), "data": {k: [(data.get(k) or [])[i] for i in keep] for k in keys}}
                if not dh.fixtures:
                    write_json(name, day)
            for k in keys:
                merged[k] += day["data"].get(k) or []
        d += datetime.timedelta(days=1)
    return merged


def rolling(dh, side, offset, day_from, day_to, expiry_code=1, interval=5, progress=None, on_busy=None):
    """Expired-and-current weekly option bars for strike ATM+offset (Dhan's rolling ATM).
    Returns bars with an extra 'k' (strike), 'spot' and 'iv'. Cached on disk per window.
    When Dhan refuses the window's date range (DH-905: it now serves one day per request),
    only the requested days are fetched, one request each, and cached per day.
    on_busy(start, end): called for a window Dhan keeps timing out on, which is then
    skipped (not cached) instead of failing the whole run."""
    strike = "ATM" if offset == 0 else "ATM%+d" % offset
    today = now_ist().date()
    out = []
    for start, end in rolling_windows(day_from, day_to, today):
        name = "cache/rolling/%s-%s-%d-%s.json" % (side, strike, expiry_code, start.isoformat())
        cached = read_json(name)
        recent = end >= today - datetime.timedelta(days=4)
        if cached is None or (recent and cached.get("fetched") != today.isoformat()):
            if progress:
                progress("%s %s%s %s..%s" % (side, strike, " next-expiry" if expiry_code == 2 else "", start, end))
            try:
                data, err = _rolling_post(dh, side, strike, expiry_code, interval, start, end + datetime.timedelta(days=1))
            except DhanError as e:
                if "DH-905" not in str(e):
                    raise
                data = _rolling_days(dh, side, strike, expiry_code, interval, max(start, day_from), min(end, day_to), today)
                err = DhanError("Dhan could not serve the rolling option data for %s..%s" % (start, end))
                if data is None:
                    if on_busy is None:
                        raise err
                    on_busy(start, end)
                    continue
                cached = {"data": data}                  # only the requested days: not written as the window
            else:
                if data is None:
                    if on_busy is None:
                        raise err
                    on_busy(start, end)
                    continue
                cached = {"fetched": today.isoformat(), "data": data}
                if not dh.fixtures:
                    write_json(name, cached)
        data = cached["data"] or {}
        for i, ts in enumerate(data.get("timestamp") or []):
            t = ts_to_ist(ts)
            if day_from <= t.date() <= day_to:
                out.append({"t": t, "o": data["open"][i], "h": data["high"][i], "l": data["low"][i],
                            "c": data["close"][i], "k": data["strike"][i], "spot": data["spot"][i],
                            "iv": data["iv"][i]})
    return out


# ------------------------------------------------------------------ options

def atm(spot):
    return round(spot / STRIKE_STEP) * STRIKE_STEP


def strike_offset(choice, side):
    """Strikes away from ATM, in Dhan's ATM+n sense (n>0 = higher strike)."""
    c = (choice or "ATM").upper()
    if c == "ATM":
        return 0
    m = re.match(r"^(ITM|OTM)([1-5])$", c)
    if not m:
        raise NiftyError("strike choice must be ATM, ITM1..ITM5 or OTM1..OTM5, got %r" % choice)
    n = int(m.group(2))
    higher = (m.group(1) == "OTM") == (side == "CE")   # OTM call / ITM put are above the spot
    return n if higher else -n


def pick_strike(spot, side, choice):
    return atm(spot) + strike_offset(choice, side) * STRIKE_STEP


def pick_expiry(exps, day, roll_on_expiry_day=True):
    """Nearest active expiry on or after `day`; the next one on expiry day if rolling."""
    live = sorted(e for e in exps if e >= day)
    if not live:
        raise NiftyError("No active NIFTY expiry on or after %s" % day)
    if live[0] == day and roll_on_expiry_day and len(live) > 1:
        return live[1]
    return live[0]


def contract_name(expiry, strike, side):
    return "NIFTY %s %s %g %s" % (expiry.strftime("%d"), expiry.strftime("%b").upper(), strike, side)


def parse_contract(text):
    """'22700CE' / '22700 PE' / 'NIFTY 22700 CE' -> (22700.0, 'CE')."""
    m = re.match(r"^\s*(?:NIFTY\s*)?(\d{4,6}(?:\.\d+)?)\s*(CE|PE|CALL|PUT)\s*$", (text or "").upper())
    if not m:
        raise NiftyError("contract wants a strike and a side like 22700CE or 22700PE, got %r" % text)
    return float(m.group(1)), "CE" if m.group(2) in ("CE", "CALL") else "PE"


def tick_down(x):
    return round(math.floor(round(x / TICK, 6)) * TICK, 2)


def tick_up(x):
    return round(math.ceil(round(x / TICK, 6)) * TICK, 2)


def tick_round(x):
    return round(round(x / TICK) * TICK, 2)


def opening_range(bars, day, minutes):
    """(high, low, n_bars) of bars that start inside the first `minutes` after 9:15."""
    start = datetime.datetime.combine(day, OPEN)
    end = start + datetime.timedelta(minutes=minutes)
    rng = [b for b in bars if start <= b["t"] < end]
    if not rng:
        return None
    return max(b["h"] for b in rng), min(b["l"] for b in rng), len(rng)


def signal(bars, now, cfg, interval, or_minutes, side="both", above=None, below=None, calendar=True):
    """The entry rule, shared by trader-entry and trader-timemachine. No I/O.
    bars: the day's index bars. Returns a status dict.

    status: closed | not-open | building | waiting | triggered | expired
    """
    day = now.date()
    ok, why = trading_day(day) if calendar else (True, "")
    if not ok:
        return {"status": "closed", "why": why}
    if now.time() < OPEN:
        return {"status": "not-open", "why": "NSE opens at 9:15 AM IST"}
    step = datetime.timedelta(minutes=interval)
    done = [b for b in bars if b["t"].date() == day and b["t"] + step <= now]
    need = max(1, or_minutes // interval)
    orr = opening_range(done, day, or_minutes)
    level_mode = above is not None or below is not None
    if not level_mode and (not orr or orr[2] < need):
        return {"status": "building", "why": "opening range forms until %s"
                % clock(datetime.datetime.combine(day, OPEN) + datetime.timedelta(minutes=or_minutes)),
                "bars": len(done)}
    orh, orl = (orr[0], orr[1]) if orr else (None, None)
    up = above if level_mode else orh
    dn = below if level_mode else orl
    if side == "ce":
        dn = None
    elif side == "pe":
        up = None
    first = parse_hhmm(cfg["no_entries_before"], "no_entries_before")
    last = parse_hhmm(cfg["no_entries_after"], "no_entries_after")
    or_end = datetime.datetime.combine(day, OPEN) + datetime.timedelta(minutes=or_minutes)
    base = {"or": {"high": orh, "low": orl, "mid": round((orh + orl) / 2, 2) if orr else None,
                   "minutes": or_minutes} if orr else None,
            "up": up, "down": dn, "setup": "level" if level_mode else "orb", "interval": interval}
    for b in done:
        if not level_mode and b["t"] < or_end:
            continue
        end = b["t"] + step
        if end.time() < first:
            continue
        if end.time() > last:
            break
        hit = None
        if up is not None and b["c"] > up:
            hit = "CE"
        elif dn is not None and b["c"] < dn:
            hit = "PE"
        if hit:
            base.update({"status": "triggered", "side": hit, "bar": b["t"], "time": end, "spot": b["c"],
                         "level": up if hit == "CE" else dn})
            return base
    last_c = done[-1]["c"] if done else None
    base.update({"last": last_c, "last_bar": done[-1]["t"] if done else None})
    if now.time() > last:
        base.update({"status": "expired", "why": "no trigger by %s (no_entries_after)" % clock(last)})
    else:
        base.update({"status": "waiting"})
    return base


# ------------------------------------------------------------------ playbook setups (PDH / PDL)

def candle_ok(b, side, body=0.6, wick=0.2):
    """The playbook's 60 / 20 test: a candle of the trade's colour whose body is at least
    60% of its range and whose wrong-side wick (top for a CE, bottom for a PE) is at most 20%."""
    rng = b["h"] - b["l"]
    if rng <= 0:
        return False
    if side == "CE":
        return b["c"] > b["o"] and b["c"] - b["o"] >= body * rng and b["h"] - b["c"] <= wick * rng
    return b["c"] < b["o"] and b["o"] - b["c"] >= body * rng and b["c"] - b["l"] <= wick * rng


def day_levels(prev_bars, mode="body"):
    """(PDH, PDL) from the prior session's 5-minute bars: the daily candle's body
    (max / min of open and close), or its wicks with mode='wick'."""
    if mode == "wick":
        return max(b["h"] for b in prev_bars), min(b["l"] for b in prev_bars)
    o, c = prev_bars[0]["o"], prev_bars[-1]["c"]
    return max(o, c), min(o, c)


def level_signal(bars, i0, hi, lo, avg_range, attempts, setups=("A", "B"), last_entry=None,
                 min_stop=40.0, buffer=0.1, rr=1.5, step=5, max_attempts=2):
    """The playbook's PDH / PDL decision tree, scanning bars[i0:]. No lookahead: every
    decision uses closed bars only. `attempts` ({'hi': n, 'lo': n}) is updated in place
    (max_attempts per level per day; 0 = no limit). Returns (signal or None, index to resume scanning from).

    Candle 1: a CROSSING close beyond a level (the previous close, or the open of the
    day's first bar, was inside). Then:
      A  candle 2 or 3 closes further beyond than every close since candle 1, same
         colour, 60/20; or candle 1 itself if its range >= 2x avg_range (stop at its middle).
         Stop: candle 1's far side -/+ 10% of its range.
      B  the first close back inside comes on candle 2, 3 or 4 and passes 60/20 the
         other way; entry against the break. Stop: beyond the failed break's extreme +10%
         of that candle's range.
    Stops widen to at least min_stop points; target = rr x the stop distance.
    A break that confirms A is not a trap: with A switched off it ends the attempt."""
    stepd = datetime.timedelta(minutes=step)
    i = max(i0, 0)
    while i < len(bars):
        b = bars[i]
        if last_entry is not None and (b["t"] + stepd).time() > last_entry:
            return None, len(bars)
        prev = bars[i - 1]["c"] if i > 0 else b["o"]
        if prev <= hi < b["c"]:
            key, up = "hi", True
        elif prev >= lo > b["c"]:
            key, up = "lo", False
        else:
            i += 1
            continue
        if max_attempts and attempts.get(key, 0) >= max_attempts:
            i += 1
            continue
        attempts[key] = attempts.get(key, 0) + 1
        level = hi if up else lo
        with_side, against = ("CE", "PE") if up else ("PE", "CE")
        k = i
        c1 = b
        rng1 = c1["h"] - c1["l"]

        def make(setup, side, j, stop):
            e = bars[j]["c"]
            dist = max(min_stop, abs(e - stop))
            sign = 1 if side == "CE" else -1
            return {"setup": setup, "side": side, "i": j, "bar": bars[j]["t"], "time": bars[j]["t"] + stepd,
                    "spot": e, "stop": e - sign * dist, "target": e + sign * rr * dist, "dist": dist,
                    "level": level, "level_key": key, "attempt": attempts[key]}

        if avg_range and rng1 >= 2 * avg_range:                      # large-candle exception
            if "A" in setups:
                return make("A", with_side, k, (c1["h"] + c1["l"]) / 2), k + 1
            i = k + 1
            continue
        result = None
        for j in range(k + 1, min(k + 4, len(bars))):
            cj = bars[j]
            if last_entry is not None and (cj["t"] + stepd).time() > last_entry:
                return None, len(bars)
            inside = cj["c"] <= level if up else cj["c"] >= level
            if inside:                                                   # back inside: trap or nothing
                if "B" in setups and candle_ok(cj, against):
                    seg = bars[k:j + 1]
                    ext = max(seg, key=lambda x: x["h"]) if up else min(seg, key=lambda x: x["l"])
                    buf = buffer * (ext["h"] - ext["l"])
                    stop = ext["h"] + buf if up else ext["l"] - buf
                    result = make("B", against, j, stop)
                i = j + 1
                break
            closes = [x["c"] for x in bars[k:j]]
            further = cj["c"] > max(closes) if up else cj["c"] < min(closes)
            if j - k <= 2 and further and candle_ok(cj, with_side):        # breakout confirmed
                if "A" in setups:
                    buf = buffer * rng1
                    result = make("A", with_side, j, c1["l"] - buf if up else c1["h"] + buf)
                i = j + 1
                break
        else:
            i = k + 4                                                    # unresolved: skip the level
        if result:
            return result, i
    return None, len(bars)


def prior_session(dh, day, n=20):
    """The session before `day` from Dhan's 5-minute index bars: its day, open, high, low,
    close, and the average 5-minute bar range over the n sessions before `day`."""
    name = "cache/prior-%s.json" % day.isoformat()
    cached = None if dh.fixtures else read_json(name)
    if cached:
        return cached
    by = {}
    for b in index_bars(dh, day - datetime.timedelta(days=45), day - datetime.timedelta(days=1), 5):
        if OPEN <= b["t"].time() < CLOSE:
            by.setdefault(b["t"].date(), []).append(b)
    ds = sorted(d for d in by if len(by[d]) >= 60)
    if not ds:
        raise NiftyError("no prior session before %s in Dhan's bars" % day)
    prev = sorted(by[ds[-1]], key=lambda b: b["t"])
    ranges = [b["h"] - b["l"] for d in ds[-n:] for b in by[d]]
    out = {"prev_day": ds[-1].isoformat(), "o": prev[0]["o"], "h": max(b["h"] for b in prev),
           "l": min(b["l"] for b in prev), "c": prev[-1]["c"], "avg_range": round(sum(ranges) / len(ranges), 2)}
    if not dh.fixtures:
        write_json(name, out)
    return out


def session_levels(prior, mode="body"):
    """(PDH, PDL): the prior day's candle body by default, its wicks with mode='wick'."""
    if mode == "wick":
        return prior["h"], prior["l"]
    return max(prior["o"], prior["c"]), min(prior["o"], prior["c"])


def playbook_taken(led, day):
    """{signal time: exit time, or None while open} of the day's playbook trades in a ledger."""
    d = day.isoformat()
    out = {}
    for x in led["trades"] + led["positions"]:
        if x.get("setup") in PLAYBOOK and (x.get("entry_time") or "")[:10] == d and x.get("signal_time"):
            out[x["signal_time"]] = x.get("exit_time")
    return out


def win_gate(led, day, cfg):
    """None if the playbook allows another entry today, else why not. Trade 1 loses: the day
    is over. Trade 1 wins: one more. Never more than pdh_max_trades, never two at once."""
    d = day.isoformat()
    open_ = [p for p in led["positions"] if p.get("setup") in PLAYBOOK and (p.get("entry_time") or "")[:10] == d]
    if open_:
        return "a playbook trade is still open (%s)" % open_[0]["name"]
    done = sorted((t for t in led["trades"] if t.get("setup") in PLAYBOOK and (t.get("entry_time") or "")[:10] == d),
                  key=lambda t: t["entry_time"])
    if len(done) >= cfg["pdh_max_trades"]:
        return "%d playbook trades today already (pdh_max_trades %d)" % (len(done), cfg["pdh_max_trades"])
    if done and done[0]["pnl"] <= 0:
        return "trade 1 lost %s: the day is over (win-gate)" % money(done[0]["pnl"])
    return None


def pdh_scan(bars, now, prior, cfg, setups=PLAYBOOK, taken=None, expiry_day=False, interval=5):
    """The playbook day for an entry timer, no I/O: the first Setup A / B signal that is
    neither already traded nor stale. `taken` is playbook_taken(): the scan resumes after
    each taken trade's exit, the same way the backtest does.

    status: not-open | no-trade | waiting | triggered | in-trade | expired"""
    day = now.date()
    if now.time() < OPEN:
        return {"status": "not-open", "why": "NSE opens at 9:15 AM IST"}
    hi, lo = session_levels(prior, cfg["levels"])
    base = {"setup": "pdh", "hi": hi, "lo": lo, "levels": cfg["levels"], "prev_day": prior["prev_day"],
            "avg_range": prior["avg_range"], "interval": interval, "or": None, "skipped": [],
            "max_attempts": cfg["pdh_max_attempts"]}
    if hi - lo < cfg["pdh_min_range"]:
        base.update({"status": "no-trade", "why": "PDH - PDL is %s points, under %s" % (num(hi - lo), cfg["pdh_min_range"])})
        return base
    step = datetime.timedelta(minutes=interval)
    done = [b for b in bars if b["t"].date() == day and OPEN <= b["t"].time() < CLOSE and b["t"] + step <= now]
    last = parse_hhmm(cfg["pdh_last_entry_expiry"] if expiry_day else cfg["pdh_last_entry"])
    first = parse_hhmm(cfg["pdh_first_entry"])
    taken = taken or {}
    attempts, i = {}, 0
    while True:
        sig, nxt = level_signal(done, i, hi, lo, prior["avg_range"], attempts, setups, last,
                                cfg["pdh_min_stop"], 0.1, cfg["pdh_rr"], interval, cfg["pdh_max_attempts"])
        if not sig:
            break
        if sig["time"].time() < first:
            i = nxt
            continue
        key = stamp(sig["time"])
        if key in taken:
            if taken[key] is None:
                base.update(sig)
                base.update({"status": "in-trade", "why": "the %s trade from %s is open" % (sig["setup"], clock(sig["time"]))})
                return base
            out = now_ist(taken[key])
            i = next((n for n, b in enumerate(done) if b["t"] >= out), len(done))
            continue
        if (now - sig["time"]).total_seconds() / 60 > cfg["pdh_stale_minutes"]:
            base["skipped"].append({"setup": sig["setup"], "side": sig["side"], "time": stamp(sig["time"])})
            i = nxt
            continue
        base.update(sig)
        base.update({"status": "triggered", "attempts": dict(attempts)})
        return base
    base.update({"attempts": dict(attempts), "last": done[-1]["c"] if done else None})
    if now.time() > last:
        base.update({"status": "expired", "why": "no playbook entries after %s IST%s" % (
            clock(last), " (expiry day)" if expiry_day else "")})
    else:
        base["status"] = "waiting"
    return base


def is_expiry_day(day, dh=None):
    """A NIFTY weekly expiry day: the calendar rule, or Dhan's expiry list when at hand."""
    if day in weekly_expiry_days(day, day):
        return True
    if dh is not None:
        try:
            return day in expiries(dh)
        except NiftyError:
            return False
    return False


def bar_exit(bar, stop, target):
    """('stop'|'target', price) if an option bar touches the stop or the target, else None.
    A bar that touches both counts as the stop: bars do not say which came first.
    A gap through a level fills at the open."""
    if bar["l"] <= stop:
        return "stop", min(stop, bar["o"])
    if bar["h"] >= target:
        return "target", max(target, bar["o"])
    return None


def option_at_spot(ob, ib, level, side):
    """The option's price when NIFTY traded at `level` inside a bar, interpolated across
    the two bars' ranges (a CE moves with NIFTY, a PE against it). A bar that opens
    through the level fills at the option's open."""
    up = side == "CE"
    if (ib["o"] <= level) if up else (ib["o"] >= level):
        return ob["o"]
    rng = ib["h"] - ib["l"]
    if rng <= 0:
        return ob["c"]
    f = (level - ib["l"]) / rng
    px = ob["l"] + f * (ob["h"] - ob["l"]) if up else ob["h"] - f * (ob["h"] - ob["l"])
    return round(min(max(px, ob["l"]), ob["h"]), 2)


def spot_broken(side, close, level):
    """A NIFTY close through the spot stop: below it for a CE, above it for a PE."""
    if level is None or close is None:
        return False
    return close < level if side == "CE" else close > level


def weekly_expiry_days(day_from, day_to):
    """NIFTY weekly expiry days in a range: Tuesdays since Sep 2025 (Thursdays before),
    moved to the previous trading day when the exchange is shut."""
    out = set()
    d = day_from - datetime.timedelta(days=7)
    while d <= day_to + datetime.timedelta(days=7):
        wd = 1 if d >= datetime.date(2025, 9, 1) else 3
        if d.weekday() == wd:
            e = d
            while not trading_day(e)[0]:
                e -= datetime.timedelta(days=1)
            if day_from <= e <= day_to:
                out.add(e)
        d += datetime.timedelta(days=1)
    return out


def instruments(dh=None):
    """{'lot', 'futures': [{'security_id', 'expiry', 'symbol'}], 'checked'} for NIFTY, from Dhan's
    scrip master, read in one pass and cached for a week (cache/instruments.json)."""
    cache = read_json("cache/instruments.json", {}) or {}
    today = now_ist().date()
    fresh = cache.get("checked") and (today - datetime.date.fromisoformat(cache["checked"])).days < 7
    if fresh or dh is None or getattr(dh, "fixtures", None):
        return cache
    try:
        out = _scan_master()
    except Exception as e:  # network trouble: keep going on the last known values
        sys.stderr.write("note: could not read Dhan's scrip master (%s)\n" % e)
        return cache
    out["checked"] = today.isoformat()
    write_json("cache/instruments.json", out)
    return out


def lot_size(cfg, dh=None):
    """cfg['lot_size'], else the weekly-cached value from Dhan's scrip master, else 65."""
    if cfg.get("lot_size"):
        return int(cfg["lot_size"])
    return int(instruments(dh).get("lot") or (read_json("cache/lot.json", {}) or {}).get("lot") or DEFAULT_LOT)


def nifty_future(dh, day):
    """(security_id, expiry) of the NIFTY future to read volume and OI from: the nearest
    month, or the next one on and after its expiry day (volume has rolled by then)."""
    futs = sorted(instruments(dh).get("futures") or [], key=lambda f: f["expiry"])
    live = [f for f in futs if datetime.date.fromisoformat(f["expiry"]) > day]
    if not live:
        raise NiftyError("no NIFTY future in the cached scrip master after %s" % day)
    return int(live[0]["security_id"]), datetime.date.fromisoformat(live[0]["expiry"])


def _scan_master():
    sys.stderr.write("reading Dhan's scrip master for the NIFTY lot size and futures (once a week)...\n")
    best, futs = None, []
    with urllib.request.urlopen(SCRIP_MASTER, timeout=90) as r:
        header = r.readline().decode().strip().split(",")
        ix = {name: i for i, name in enumerate(header)}
        for raw in r:
            line = raw.decode("utf-8", "replace")
            if ",NIFTY-" not in line or (",OPTIDX," not in line and ",FUTIDX," not in line):
                continue
            f = line.rstrip("\n").split(",")
            if f[ix["SEM_EXM_EXCH_ID"]] != "NSE" or not f[ix["SEM_TRADING_SYMBOL"]].startswith("NIFTY-"):
                continue
            exp = f[ix["SEM_EXPIRY_DATE"]][:10]
            if f[ix["SEM_INSTRUMENT_NAME"]] == "FUTIDX":
                futs.append({"security_id": int(f[ix["SEM_SMST_SECURITY_ID"]]), "expiry": exp,
                             "symbol": f[ix["SEM_TRADING_SYMBOL"]]})
                continue
            lot = int(float(f[ix["SEM_LOT_UNITS"]]))
            if best is None or exp < best[0]:
                best = (exp, lot)
    if not best:
        raise NiftyError("no NIFTY OPTIDX rows")
    return {"lot": best[1], "futures": sorted(futs, key=lambda x: x["expiry"])}


def chain_stats(ch, spot, band=0.06):
    """PCR, max pain, OI walls, today's OI additions and the ATM straddle, within +/- band of spot."""
    rows = {k: v for k, v in ch["rows"].items() if abs(k - spot) <= spot * band}
    if not rows:
        return {}
    ce_oi = sum((v.get("CE") or {}).get("oi", 0) for v in rows.values())
    pe_oi = sum((v.get("PE") or {}).get("oi", 0) for v in rows.values())
    strikes = sorted(rows)
    pain = None
    for x in strikes:
        cost = sum((rows[k].get("CE") or {}).get("oi", 0) * max(0, x - k) +
                   (rows[k].get("PE") or {}).get("oi", 0) * max(0, k - x) for k in strikes)
        if pain is None or cost < pain[1]:
            pain = (x, cost)
    calls_above = sorted(((k, (rows[k].get("CE") or {}).get("oi", 0)) for k in strikes if k > spot), key=lambda x: -x[1])[:3]
    puts_below = sorted(((k, (rows[k].get("PE") or {}).get("oi", 0)) for k in strikes if k < spot), key=lambda x: -x[1])[:3]
    adds = []
    for k in strikes:
        for side in ("CE", "PE"):
            r = rows[k].get(side) or {}
            adds.append((k, side, r.get("oi", 0) - r.get("prev_oi", 0)))
    adds.sort(key=lambda x: -x[2])
    a = atm(spot)
    atm_row = ch["rows"].get(float(a)) or {}
    ce, pe = atm_row.get("CE") or {}, atm_row.get("PE") or {}
    straddle = (ce.get("ltp") or 0) + (pe.get("ltp") or 0)
    return {"pcr": round(pe_oi / ce_oi, 2) if ce_oi else None, "max_pain": pain[0] if pain else None,
            "call_walls": calls_above, "put_walls": puts_below, "oi_adds": adds[:4],
            "atm": a, "atm_ce": ce, "atm_pe": pe, "straddle": round(straddle, 2)}


def history_5m(dh, start=datetime.date(2024, 3, 1)):
    """NIFTY 5-minute index bars from `start` through the last completed session, cached in
    cache/history-5m.json and topped up incrementally. {date: [bars]} (regular session only)."""
    name = "cache/history-5m.json"
    cached = None if dh.fixtures else read_json(name)
    rows = cached["bars"] if cached else []
    today = now_ist().date()
    last_needed = today - datetime.timedelta(days=1)
    have = datetime.date.fromisoformat(rows[-1][0][:10]) if rows else start - datetime.timedelta(days=1)
    if have < last_needed and not (cached and cached.get("checked") == today.isoformat()):
        new = index_bars(dh, have + datetime.timedelta(days=1), last_needed, 5)
        rows += [[b["t"].isoformat(), b["o"], b["h"], b["l"], b["c"]] for b in new]
        if not dh.fixtures:
            write_json(name, {"checked": today.isoformat(), "bars": rows})
    by = {}
    for t, o, h, l, c in rows:
        t = datetime.datetime.fromisoformat(t)
        if OPEN <= t.time() < CLOSE:
            by.setdefault(t.date(), []).append({"t": t, "o": o, "h": h, "l": l, "c": c})
    return {d: v for d, v in sorted(by.items()) if len(v) >= 60}


def charges(buy_value, sell_value, cfg, orders=None):
    """Approximate costs of a round trip (or one leg): brokerage, STT, exchange, SEBI, stamp, GST."""
    n = orders if orders is not None else (1 if buy_value else 0) + (1 if sell_value else 0)
    brok = cfg["brokerage_per_order"] * n
    stt = sell_value * cfg["stt_sell_pct"] / 100
    exch = (buy_value + sell_value) * cfg["exchange_pct"] / 100
    sebi = (buy_value + sell_value) * cfg["sebi_pct"] / 100
    stamp_d = buy_value * cfg["stamp_buy_pct"] / 100
    gst = (brok + exch + sebi) * cfg["gst_pct"] / 100
    return round(brok + stt + exch + sebi + stamp_d + gst, 2)


# ------------------------------------------------------------------ paper ledger

def ledger_name(replay=False):
    return "ledger-replay.json" if replay else "ledger.json"


def load_ledger(cfg, replay=False):
    led = read_json(ledger_name(replay))
    if led is None:
        led = {"capital": cfg["capital"], "cash": cfg["capital"], "positions": [], "trades": [],
               "created": stamp(now_ist()), "mode": "replay" if replay else "paper"}
    return led


class ledger_lock:
    """Exclusive lock around a load-modify-save of the paper ledger, so a background
    `manage --watch` and a new `buy` never overwrite each other.

        with ledger_lock(replay):
            led = load_ledger(cfg, replay)
            ...
            save_ledger(led, replay)
    """

    def __init__(self, replay=False):
        self.name = path(ledger_name(replay) + ".lock")

    def __enter__(self):
        os.makedirs(os.path.dirname(self.name), exist_ok=True)
        self.f = open(self.name, "a+")
        fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()
        return False


def save_ledger(led, replay=False):
    return write_json(ledger_name(replay), led)


def day_stats(led, day):
    """Today's closed trades, realized P&L, entries and the risk still open."""
    d = day.isoformat()
    closed = [t for t in led["trades"] if (t.get("exit_time") or "")[:10] == d]
    entries = [t for t in led["trades"] if (t.get("entry_time") or "")[:10] == d]
    entries += [p for p in led["positions"] if (p.get("entry_time") or "")[:10] == d]
    open_risk = sum(max(0.0, (p["entry"] - p["stop"]) * p["qty"]) for p in led["positions"])
    realized = sum(t["pnl"] for t in closed)
    return {"realized": round(realized, 2), "closed": closed, "entries": len(entries),
            "open_risk": round(open_risk, 2), "open": len(led["positions"])}


# ------------------------------------------------------------------ CLI

def notify(title, message, cfg=None, photo=None):
    """An alert: the terminal bell, a macOS notification, and the same text to your Telegram chat
    (with `photo`, a picture file, when given). Never raises."""
    cfg = cfg or DEFAULTS
    sys.stdout.write("\a")
    if cfg.get("notify") and sys.platform == "darwin":
        try:
            import subprocess
            script = 'display notification %s with title %s sound name "Glass"' % (
                json.dumps(message), json.dumps(title))
            subprocess.run(["osascript", "-e", script], timeout=5, capture_output=True)
        except Exception:
            pass
    if cfg.get("notify_telegram", True):
        telegram(title, message, photo)


# ------------------------------------------------------------------ Telegram (your own bot, one chat)

TG_MARK = (("BUY CE ABOVE", "🟢"), ("BUY PE BELOW", "🔴"), ("BUY NOW", "🟢"), ("SELL NOW", "🔴"), ("PLANNING", "🟡"), ("PLAN CANCELLED", "⚪️"), ("PLAN CHANGED", "🔄"),
           ("ADD NOW", "➕"), ("MOVE SL", "🛡"), ("BOOK PROFIT", "💰"), ("CLOSE TRADE", "🛑"))


def telegram_creds():
    """{'bot_token', 'chat_id', ...} from ~/.telegram/credentials.json, or None (not set up, or fixtures/tests)."""
    if os.environ.get("DHAN_FIXTURES") or not os.path.exists(TG_FILE):
        return None
    try:
        with open(TG_FILE) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    return d if d.get("bot_token") else None


def save_telegram(d):
    os.makedirs(os.path.dirname(TG_FILE), mode=0o700, exist_ok=True)
    old = os.umask(0o077)
    try:
        tmp = TG_FILE + ".tmp"
        with open(tmp, "w") as f:
            json.dump(d, f, indent=2)
        os.replace(tmp, TG_FILE)
    finally:
        os.umask(old)
    os.chmod(TG_FILE, 0o600)


def _tg(creds, method, fields, photo=None, timeout=10):
    """One Telegram Bot API call -> its 'result'. The token never appears in an error message."""
    url = "https://api.telegram.org/bot%s/%s" % (creds["bot_token"], method)
    if photo:
        bound = "----nifty%d" % int(time.time() * 1000)
        parts = []
        for k, v in fields.items():
            parts.append(('--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n' % (bound, k, v)).encode())
        with open(photo, "rb") as f:
            img = f.read()
        parts.append(('--%s\r\nContent-Disposition: form-data; name="photo"; filename="%s"\r\n'
                      'Content-Type: image/png\r\n\r\n' % (bound, os.path.basename(photo))).encode() + img + b"\r\n")
        parts.append(("--%s--\r\n" % bound).encode())
        req = urllib.request.Request(url, data=b"".join(parts),
                                     headers={"Content-Type": "multipart/form-data; boundary=%s" % bound})
    else:
        req = urllib.request.Request(url, data=urllib.parse.urlencode(fields).encode())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            d = json.load(r)
    except urllib.error.HTTPError as e:
        try:
            why = json.load(e).get("description")
        except Exception:
            why = None
        raise NiftyError("Telegram %s: HTTP %s %s" % (method, e.code, why or ""))
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise NiftyError("Telegram %s: %s" % (method, getattr(e, "reason", e)))
    if not d.get("ok"):
        raise NiftyError("Telegram %s: %s" % (method, d.get("description")))
    return d["result"]


def telegram_text(title, message):
    mark = next((m for k, m in TG_MARK if title.startswith(k)), "🔔")
    return "%s <b>%s</b>\n%s" % (mark, html.escape(title), html.escape(message))


def telegram(title, message, photo=None, creds=None):
    """Send an alert to your Telegram chat. True when sent; False when not set up or it failed (logged, never raised)."""
    c = creds or telegram_creds()
    if not c or not c.get("chat_id"):
        return False
    text = telegram_text(title, message)
    try:
        if photo and os.path.exists(photo):
            _tg(c, "sendPhoto", {"chat_id": c["chat_id"], "caption": text[:1024], "parse_mode": "HTML"}, photo, timeout=30)
        else:
            _tg(c, "sendMessage", {"chat_id": c["chat_id"], "text": text[:4096], "parse_mode": "HTML",
                                   "disable_web_page_preview": "true"})
        return True
    except NiftyError as e:
        sys.stderr.write("%s\n" % e)
        return False


def _cmd_telegram(a):
    c = telegram_creds() or {}
    if a.set:
        tok = getpass.getpass("Telegram bot token from @BotFather (hidden): ").strip()
        if not tok:
            raise NiftyError("nothing saved")
        c = {"bot_token": tok}
    if not c.get("bot_token"):
        raise NiftyError("no Telegram bot yet: make one with @BotFather, then run: python3 niftyopt.py telegram --set")
    me = _tg(c, "getMe", {})
    c["bot_username"] = me.get("username")
    if a.set or not c.get("chat_id"):
        chats = {}
        for u in _tg(c, "getUpdates", {}):
            ch = (u.get("message") or u.get("edited_message") or {}).get("chat") or {}
            if ch.get("type") == "private":
                chats[ch["id"]] = ch.get("first_name") or ch.get("username") or ""
        if len(chats) == 1:
            c["chat_id"] = next(iter(chats))
        elif len(chats) > 1:
            raise NiftyError("several people have messaged @%s; keep the bot to yourself and try again" % me.get("username"))
        save_telegram(c)
        if not c.get("chat_id"):
            print("Saved the bot @%s to %s (chmod 600), but it has no chat yet: open @%s in Telegram, tap Start, "
                  "send any message, and run this again." % (me.get("username"), TG_FILE, me.get("username")))
            return
    save_telegram(c)
    print("Telegram: bot @%s, chat %s, saved in %s" % (c["bot_username"], c["chat_id"], TG_FILE))
    if a.test or a.set:
        ok = telegram("NIFTY desk connected", "Your NIFTY paper alerts will come here: PLANNING, BUY / SELL NOW, "
                      "PLAN CANCELLED, ADD NOW, SL to breakeven, BOOK PROFIT / CLOSE TRADE. Paper only.", creds=c)
        print("test message %s" % ("sent" if ok else "NOT sent"))


def _cmd_token(a):
    if a.set:
        cid = input("Dhan client id: ").strip()
        tok = getpass.getpass("Dhan access token (hidden): ").strip()
        if not cid or not tok:
            raise NiftyError("nothing saved")
        save_credentials(cid, tok)
        exp = token_expiry(tok)
        print("Saved to %s (chmod 600). Expires %s IST." % (CRED_FILE, stamp(exp) if exp else "unknown"))
        return
    cid, tok = credentials()
    exp = token_expiry(tok)
    if a.renew:
        tok2, when = Dhan().renew_token()
        save_credentials(cid, tok2)
        exp = token_expiry(tok2)
        print("Renewed. New token saved to %s, expires %s IST." % (CRED_FILE, stamp(exp) if exp else when))
        return
    src = "environment" if os.environ.get("DHAN_ACCESS_TOKEN") else CRED_FILE
    left = (exp - now_ist()) if exp else None
    print("client id %s, token from %s" % (cid, src))
    if exp:
        state = "EXPIRED" if left.total_seconds() <= 0 else "valid for %dh %02dm" % (
            left.total_seconds() // 3600, left.total_seconds() % 3600 // 60)
        print("expires %s IST (%s)" % (stamp(exp), state))
        if left.total_seconds() <= 0:
            print(TOKEN_HELP)


def _cmd_market(a):
    now = now_ist(a.now)
    st = market_status(now)
    print("%s IST: NSE is %s%s" % (now.strftime("%a %Y-%m-%d %H:%M"), "OPEN" if st["open"] else st["phase"].upper(),
                                   "" if st["open"] else " (%s)" % st["reason"]))
    if not st["open"]:
        print("next open: %s" % st["next_open"].strftime("%a %Y-%m-%d 9:15 AM IST"))
    if a.no_network:
        return
    try:
        dh = Dhan()
        exps = expiries(dh)
    except NiftyError as e:
        print("expiries: unavailable (%s)" % e)
        return
    cfg = config()
    today = now.date()
    near = [e for e in exps if e >= today][:3]
    print("NIFTY expiries: %s" % ", ".join(e.strftime("%a %d %b") for e in near))
    if near and near[0] == today:
        print("today is expiry day; entries use %s" % pick_expiry(exps, today, cfg["roll_on_expiry_day"]))


def _cmd_config(a):
    cfg = config()
    current = read_json("config.json", {}) or {}
    for kv in a.set or []:
        if "=" not in kv:
            raise NiftyError("use key=value, got %r" % kv)
        k, v = kv.split("=", 1)
        if k not in DEFAULTS:
            raise NiftyError("unknown rule %r. Rules: %s" % (k, ", ".join(DEFAULTS)))
        try:
            val = json.loads(v)
        except ValueError:
            val = v
        if k in ("no_entries_before", "no_entries_after", "flat_by", "pdh_first_entry", "pdh_last_entry",
                 "pdh_last_entry_expiry", "pdh_flat_by"):
            parse_hhmm(val, k)
        if k == "levels" and val not in ("body", "wick"):
            raise NiftyError("levels must be body or wick")
        if k == "strike":
            strike_offset(val, "CE")
        if k == "sweep_bias" and val not in ("15m", "off"):
            raise NiftyError("sweep_bias must be 15m or off")
        if k == "sweep_max_stop" and not (isinstance(val, (int, float)) and not isinstance(val, bool) and val >= 0):
            raise NiftyError("sweep_max_stop must be points (a number), 0 for no limit")
        if k in ("sweep_stop_floor", "sweep_stop_floor_pts") and not (
                isinstance(val, (int, float)) and not isinstance(val, bool) and val >= 0):
            raise NiftyError("%s must be a number, 0 or more" % k)
        if k == "sweep_trail_style" and val not in ("atr", "candle"):
            raise NiftyError("sweep_trail_style must be atr or candle")
        if k == "sweep_trail_atr" and not (isinstance(val, (int, float)) and not isinstance(val, bool) and val > 0):
            raise NiftyError("sweep_trail_atr must be a number above 0 (ATRs behind the best price)")
        if k == "sweep_trail_buffer" and not (isinstance(val, (int, float)) and not isinstance(val, bool) and val >= 0):
            raise NiftyError("sweep_trail_buffer must be points (a number), 0 or more")
        if k == "sweep_pyramid" and val not in ("level", "off"):
            raise NiftyError("sweep_pyramid must be level or off")
        if k == "sweep_pyramid_max" and not (isinstance(val, int) and not isinstance(val, bool) and 1 <= val <= 5):
            raise NiftyError("sweep_pyramid_max must be a whole number of adds, 1 to 5")
        if k == "sweep_pyramid_lots" and not (isinstance(val, int) and not isinstance(val, bool) and val >= 1):
            raise NiftyError("sweep_pyramid_lots must be a whole number of lots, 1 or more")
        if k == "sweep_pyramid_after_r" and not (isinstance(val, (int, float)) and not isinstance(val, bool) and 0 <= val <= 3):
            raise NiftyError("sweep_pyramid_after_r must be R between 0 (any time) and 3")
        if k == "sweep_exit" and val not in ("trail", "target"):
            raise NiftyError("sweep_exit must be trail or target")
        if k == "sweep_overlap" and val not in ("stronger", "all"):
            raise NiftyError("sweep_overlap must be stronger or all")
        if k in ("sweep_strong", "sweep_htf_labels", "sweep_weak_pools") and not isinstance(val, bool):
            raise NiftyError("%s must be true or false" % k)
        if k == "pdh_max_attempts" and not (isinstance(val, int) and not isinstance(val, bool) and val >= 0):
            raise NiftyError("pdh_max_attempts must be a whole number, 0 for no limit")
        current[k] = val
        cfg[k] = val
    if a.set:
        write_json("config.json", current)
    for k in DEFAULTS:
        mark = "" if k not in current else "  (yours)"
        print("%-20s %s%s" % (k, json.dumps(cfg[k]), mark))
    print("\nfile: %s" % path("config.json"))


def main(argv=None):
    ap = argparse.ArgumentParser(description="NIFTY options helper: token, market, config")
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("token")
    t.add_argument("--renew", action="store_true")
    t.add_argument("--set", action="store_true")
    m = sub.add_parser("market")
    m.add_argument("--now")
    m.add_argument("--no-network", action="store_true")
    c = sub.add_parser("config")
    c.add_argument("set", nargs="*")
    g = sub.add_parser("telegram", help="your Telegram bot for alerts: --set saves its token, --test sends a message")
    g.add_argument("--set", action="store_true")
    g.add_argument("--test", action="store_true")
    a = ap.parse_args(argv)
    try:
        {"token": _cmd_token, "market": _cmd_market, "config": _cmd_config, "telegram": _cmd_telegram}[a.cmd](a)
    except NiftyError as e:
        print("error: %s" % e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
