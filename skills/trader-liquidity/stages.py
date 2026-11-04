#!/usr/bin/env python3
"""Trade-stage alerts for the sweep day. Alerts only: it reads liquidity.read's output and never changes which
setups exist, their sizing or their exits.

From each read it says, once each:
  PLANNING LONG / SHORT ENTRY  a pool was pierced and its sweep could still give a setup (it is in o['pending'])
  PLAN CANCELLED               that pierce ended without a setup: the break held, the sweep gave none (stop over the
                               limit, no rejection candle, another setup open), or it went too far for the stop
  BUY NOW / SELL NOW           a sweep confirmed with a setup. BUY NOW: long, buy the CE. SELL NOW: short NIFTY,
                               buy the PE (an option is never written)
  PLAN CHANGED                 an announced setup was replaced by a stronger one
  ADD NOW                      +1 lot to the open setup
  MOVE SL TO BREAKEVEN         the setup reached +1R: its stop is now the entry
  BOOK PROFIT                  the setup ended in profit (trailing stop, target, or flat at 15:15)
  CLOSE TRADE                  it ended on its stop (SL hit), at breakeven, or flat at 15:15 without profit
The exit alerts follow the setup on NIFTY spot. When a paper position is that setup's trade, the paper broker's
own exit alert (with the rupee result) speaks for it instead, so the two never disagree.

    st = Stages(); st.seed(first_read)   # a late start: what already happened is not alerted again
    for title, msg in st.step(o, taken): notify(title, msg)
"""

import datetime

import niftyopt as N

STEP = datetime.timedelta(minutes=5)


def n0(x):
    return "{:,.0f}".format(x)


def setup_key(e):
    return (e["bar"], e["side"])


def taken_bars(led):
    """The setup bars that have a paper trade (open or closed): its signal is the setup's confirming close."""
    out = set()
    for p in led["positions"] + led["trades"]:
        if p.get("setup") == "sweep" and p.get("signal_time"):
            out.add(N.stamp(datetime.datetime.fromisoformat(p["signal_time"]) - STEP))
    return out


class Stages:
    def __init__(self):
        self.plans = []           # [{'side', 'since', 'level', 'zone'}] pierces announced as PLANNING
        self.announced = {}       # setup key -> 'dir' for setups announced (or already known at the start)
        self.armed, self.done, self.adds = set(), set(), set()

    # -------------------------------------------------------------- a late start
    def seed(self, o):
        """Mark what already happened as known, without alerts. A setup or add still live, and pierces still
        pending, are left for step() to announce."""
        live = (o["now"]["bar"], o["now"]["side"]) if o.get("now") else None
        for e in o["events"]:
            st = e.get("setup") or {}
            if e["kind"] != "sweep" or "none" in st or setup_key(e) == live:
                continue
            k = setup_key(e)
            self.announced[k] = st["dir"]
            r = st.get("result") or {}
            if r.get("armed"):
                self.armed.add(k)
            if r.get("why") not in (None, "open"):
                self.done.add(k)
            for a in st.get("adds") or []:
                self.adds.add((e["bar"], a["n"]))
        a = o.get("add_now")
        for e in o["events"]:                                 # adds of the live setup, except the live one
            if live and setup_key(e) == live:
                for x in (e.get("setup") or {}).get("adds") or []:
                    if not (a and a["n"] == x["n"]):
                        self.adds.add((e["bar"], x["n"]))

    # -------------------------------------------------------------- each read
    def step(self, o, taken=()):
        out = []
        tol = max(o.get("tol") or 0, 5.0)
        sweeps = [e for e in o["events"] if e["kind"] in ("sweep", "accepted")]

        # pierces that could still give a setup
        for p in o.get("pending") or []:
            if any(self._same(x, p["side"], p["since"], p["confirm_level"], tol) for x in self.plans):
                continue
            self.plans.append({"side": p["side"], "since": p["since"], "level": p["confirm_level"], "zone": p["zone"]})
            short = p["side"] == "BSL"
            stop = p["extreme"] + (0.05 * o["datr"] if short else -0.05 * o["datr"])
            out.append(("PLANNING %s ENTRY" % ("SHORT" if short else "LONG"),
                        "%s pool %s (%s) pierced at %s. If a 5m candle closes %s %s by %s: %s NIFTY, buy the %s; "
                        "stop about %s." % ("buy-side" if short else "sell-side", self._rng(p["zone"]),
                                            ", ".join(p["zone"]["labels"][:2]), p["since"], p["confirm_close"],
                                            N.num(p["confirm_level"]), p["deadline"], "short" if short else "long",
                                            "PE" if short else "CE", n0(stop))))

        # plans that are no longer pending: a setup (announced below) or a cancel
        still = []
        for x in self.plans:
            if any(self._same(x, p["side"], p["since"], p["confirm_level"], tol) for p in o.get("pending") or []):
                still.append(x)
                continue
            e = next((e for e in sweeps if e["side"] == x["side"] and e["pierced_at"] == x["since"]
                      and abs(e["edge"] - x["level"]) <= tol), None)
            if e is not None and e["kind"] == "sweep" and "none" not in e["setup"]:
                continue                                      # it became a setup: BUY / SELL NOW below
            why = ("the break held (no close back inside): the liquidity was taken, no sweep" if e is not None
                   and e["kind"] == "accepted" else "the sweep gave no setup: %s" % e["setup"]["none"] if e is not None
                   else "the pierce went too far: the stop would be over the limit")
            out.append(("PLAN CANCELLED", "%s %s pierced at %s: %s." % (
                "Short" if x["side"] == "BSL" else "Long", self._rng(x["zone"]), x["since"], why)))
        self.plans = still

        # setups: announce, follow, and close
        for e in o["events"]:
            if e["kind"] != "sweep":
                continue
            k, st = setup_key(e), e["setup"]
            if "none" in st:
                if k in self.announced and k not in self.done:  # announced, then replaced by a stronger one
                    self.done.add(k)
                    out.append(("PLAN CHANGED", "The %s %s setup is off: %s." % (e["at"], self.announced[k], st["none"])))
                continue
            r = st["result"]
            if k not in self.announced:
                self.announced[k] = st["dir"]
                if r["why"] == "open":
                    out.append(self._now(e, o))
            if r.get("armed") and k not in self.armed:
                self.armed.add(k)
                if r["why"] == "open":
                    out.append(("MOVE SL TO BREAKEVEN", "The %s %s reached +1R: stop NIFTY %s (the entry), then it "
                                "trails." % (e["at"], st["dir"], N.num(st["entry"]))))
            if r["why"] != "open" and k not in self.done:
                self.done.add(k)
                if e["bar"] not in taken:                     # a paper trade: the broker's exit alert speaks
                    out.append(self._exit(e))
            for a in st.get("adds") or []:
                if (e["bar"], a["n"]) not in self.adds:
                    self.adds.add((e["bar"], a["n"]))
                    out.append(("ADD NOW · +1 lot %s" % st["option"],
                                "The %s %s: the %s candle closed %s %s across %s. Add %d of %d; all lots ride stop "
                                "NIFTY %s." % (e["at"], st["dir"], a["at"], "above" if st["dir"] == "long" else "below",
                                               N.num(a["price"]), ", ".join(a["levels"]), a["n"], a["max"],
                                               N.num(r.get("stop_now", st["stop"])))))
        return out

    # -------------------------------------------------------------- texts
    @staticmethod
    def _same(x, side, since, level, tol):
        return x["side"] == side and x["since"] == since and abs(x["level"] - level) <= tol

    @staticmethod
    def _rng(z):
        return n0(z["lo"]) if abs(z["hi"] - z["lo"]) < 0.5 else "%s-%s" % (n0(z["lo"]), n0(z["hi"]))

    @staticmethod
    def _now(e, o):
        st = e["setup"]
        long_ = st["dir"] == "long"
        c = (o.get("now") or {}).get("contract") if (o.get("now") or {}).get("bar") == e["bar"] else None
        what = ("BUY the %s" % c["name"] + (" @ %s" % N.num(c["ask"]) if c.get("ask") else "")) \
            if c and not c.get("error") and c.get("name") else "BUY the %s" % st["option"]
        title = "BUY NOW · long NIFTY" if long_ else "SELL NOW · short NIFTY"
        plan = "breakeven at %s, then trail" % N.num(st["be_level"]) if st.get("exit_model") == "trail" else \
            "target %s" % N.num(st["target"])
        return (title, "%s. NIFTY entry %s, stop %s (%s pts), %s. Take it on the dashboard or /trader-sweep-day." % (
            what, N.num(st["entry"]), N.num(st["stop"]), n0(st["risk"]), plan))

    @staticmethod
    def _exit(e):
        st, r = e["setup"], e["setup"]["result"]
        tail = "The %s %s: out at NIFTY %s on the %s bar, %+.1fR." % (e["at"], st["dir"], N.num(r["exit"]), r["at"], r["R"])
        if r["why"] == "stop":
            return ("CLOSE TRADE · SL hit", tail)
        if r["why"] == "breakeven":
            return ("CLOSE TRADE · breakeven", tail)
        if r["R"] > 0.05:
            return ("BOOK PROFIT · %s" % {"trail": "trailing stop", "target": "target", "time": "15:15"}.get(r["why"], r["why"]),
                    tail)
        return ("CLOSE TRADE · %s" % ("15:15" if r["why"] == "time" else r["why"]), tail)
