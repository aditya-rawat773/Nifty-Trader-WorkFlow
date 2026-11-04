#!/usr/bin/env python3
"""Trade-stage alerts for the sweep day. Alerts only: it reads liquidity.read's output and never changes which
setups exist, their sizing or their exits.

Every pierce or setup gets a number for the day, kept from the plan to the trade it becomes, and every title
says what to do:
  PLAN #n · LONG / SHORT · watch, don't buy yet   a pool was pierced and its sweep could still give a setup
                                                  (it is in o['pending']); with a trade open: "watch only"
  PLAN #n CANCELLED · don't buy                   that pierce ended without a setup: the break held, the sweep
                                                  gave none (stop over the limit, no rejection candle, another
                                                  setup open), or it went too far for the stop
  TRADE #n · BUY NOW · long NIFTY (buy CE)        a sweep confirmed with a setup: the only alerts that mean buy.
  TRADE #n · SELL NOW · short NIFTY (buy PE)      SELL NOW is a short on NIFTY by buying the PE; never writing
  TRADE #n · ADD NOW · +1 lot                     a level-cross add to that trade
  TRADE #n · MOVE SL TO BREAKEVEN                 it reached +1R: its stop is now the entry
  TRADE #n CHANGED · off                          it was replaced by a stronger setup
  TRADE #n · BOOK PROFIT · ...                    it ended in profit (trailing stop, target, or flat at 15:15)
  TRADE #n · CLOSE · SL hit / breakeven / 15:15   it ended on its stop, at breakeven, or flat without profit
The exit alerts follow the setup on NIFTY spot. When a paper position is that setup's trade, the paper broker's
own exit alert (with the rupee result) speaks for it instead, so the two never disagree.

    st = Stages(); st.seed(first_read)   # a late start: what already happened is not alerted again
    for title, msg in st.step(o, taken): notify(title, msg)
    st.recap()                           # the day by number, for the end-of-day message
"""

import datetime

import niftyopt as N

STEP = datetime.timedelta(minutes=5)
LEGEND = ("How to read the alerts: only 🟢 TRADE #n · BUY NOW (buy the CE) and 🔴 TRADE #n · SELL NOW (buy the PE) "
          "mean buy. 🟡 PLAN #n = a setup may form, watch, don't buy. ⚪️ PLAN #n CANCELLED = forget it. Later alerts "
          "for the same number (➕ ADD, 🛡 SL to breakeven, 💰 BOOK PROFIT, 🛑 CLOSE) belong to that trade.")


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
        self.count = 0
        self.levels_seen = set()
        self.plans = []           # [{'num', 'side', 'since', 'level', 'zone'}] pierces announced as PLAN, still pending
        self.became = []          # plans that turned into a setup (their number goes to the TRADE)
        self.num = {}             # setup key -> its number
        self.announced = {}       # setup key -> 'dir' for setups announced (or already known at the start)
        self.armed, self.done, self.adds = set(), set(), set()
        self.items = {}           # num -> {'kind': 'plan'|'trade', 'what', 'status'} for the recap

    def _next(self):
        self.count += 1
        return self.count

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
            self.num[k] = n = self._next()
            self.items[n] = {"kind": "trade", "what": "%s %s" % (st["dir"], e["at"]), "status": "before the start"}
            r = st.get("result") or {}
            if r.get("armed"):
                self.armed.add(k)
            if r.get("why") not in (None, "open"):
                self.done.add(k)
                self.items[n]["status"] = "%s %+.1fR" % (r["why"], r["R"])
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
        if "manual_levels" in o:
            # The same message generator serves watch and the background job.
            import liquidity
            return [(title, message) for title, message, _ in liquidity.new_events(o, self.levels_seen)]
        out = []
        tol = max(o.get("tol") or 0, 5.0)
        sweeps = [e for e in o["events"] if e["kind"] in ("sweep", "accepted")]
        open_ = [self.num[k] for k in self.announced if k not in self.done and k in self.num]

        # pierces that could still give a setup
        for p in o.get("pending") or []:
            if any(self._same(x, p["side"], p["since"], p["confirm_level"], tol) for x in self.plans + self.became):
                continue
            n = self._next()
            self.plans.append({"num": n, "side": p["side"], "since": p["since"], "level": p["confirm_level"],
                               "zone": p["zone"]})
            short = p["side"] == "BSL"
            self.items[n] = {"kind": "plan", "what": "%s %s %s" % ("short" if short else "long", self._rng(p["zone"]),
                                                                   p["since"]), "status": "watching"}
            stop = p["extreme"] + (0.05 * o["datr"] if short else -0.05 * o["datr"])
            busy = "Trade #%s is open: watch only. " % ", #".join(str(x) for x in open_) if open_ else ""
            out.append(("PLAN #%d · %s · watch, don't buy yet" % (n, "SHORT" if short else "LONG"),
                        "%s%s pool %s (%s) pierced at %s. A trade comes only if a 5m candle closes %s %s by %s "
                        "(then TRADE #%d · %s NOW, buy the %s; stop about %s)." % (
                            busy, "Buy-side" if short else "Sell-side", self._rng(p["zone"]),
                            ", ".join(p["zone"]["labels"][:2]), p["since"], p["confirm_close"],
                            N.num(p["confirm_level"]), p["deadline"], n, "SELL" if short else "BUY",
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
                self.became.append(x)                         # it became a setup: TRADE #n below
                continue
            why = ("the break held (no close back inside): the liquidity was taken, no sweep" if e is not None
                   and e["kind"] == "accepted" else "the sweep gave no setup: %s" % e["setup"]["none"] if e is not None
                   else "the pierce went too far: the stop would be over the limit")
            self.items[x["num"]]["status"] = "cancelled"
            out.append(("PLAN #%d CANCELLED · don't buy" % x["num"], "The %s %s pierced at %s: %s." % (
                "short" if x["side"] == "BSL" else "long", self._rng(x["zone"]), x["since"], why)))
        self.plans = still

        # setups: announce, follow, and close
        for e in o["events"]:
            if e["kind"] != "sweep":
                continue
            k, st = setup_key(e), e["setup"]
            if "none" in st:
                if k in self.announced and k not in self.done:  # announced, then replaced by a stronger one
                    self.done.add(k)
                    self.items[self.num[k]]["status"] = "replaced"
                    out.append(("TRADE #%d CHANGED · off" % self.num[k],
                                "The %s %s setup is off: %s." % (e["at"], self.announced[k], st["none"])))
                continue
            r = st["result"]
            if k not in self.announced:
                self.announced[k] = st["dir"]
                plan = next((x for x in self.became if x["side"] == e["side"] and x["since"] == e["pierced_at"]
                             and abs(x["level"] - e["edge"]) <= tol), None)
                n = self.num[k] = plan["num"] if plan else self._next()
                self.items[n] = {"kind": "trade", "what": "%s %s" % (st["dir"], e["at"]), "status": "open"}
                if r["why"] == "open":
                    out.append(self._now(n, e, o))
            n = self.num[k]
            if r.get("armed") and k not in self.armed:
                self.armed.add(k)
                if r["why"] == "open":
                    out.append(("TRADE #%d · MOVE SL TO BREAKEVEN" % n, "The %s %s reached +1R: stop NIFTY %s (the "
                                "entry), then it trails." % (e["at"], st["dir"], N.num(st["entry"]))))
            for a in st.get("adds") or []:
                if (e["bar"], a["n"]) not in self.adds:
                    self.adds.add((e["bar"], a["n"]))
                    out.append(("TRADE #%d · ADD NOW · +1 lot %s" % (n, st["option"]),
                                "The %s %s: the %s candle closed %s %s across %s. Add %d of %d; all lots ride stop "
                                "NIFTY %s." % (e["at"], st["dir"], a["at"], "above" if st["dir"] == "long" else "below",
                                               N.num(a["price"]), ", ".join(a["levels"]), a["n"], a["max"],
                                               N.num(r.get("stop_now", st["stop"])))))
            if r["why"] != "open" and k not in self.done:
                self.done.add(k)
                self.items[n]["status"] = "%s %+.1fR" % ({"trail": "trailing stop", "time": "15:15"}.get(r["why"], r["why"]),
                                                         r["R"])
                if e["bar"] not in taken:                     # a paper trade: the broker's exit alert speaks
                    out.append(self._exit(n, e))
        return out

    def recap(self):
        """The day by number: each trade and how it ended, then the plans that were cancelled."""
        trades = ["#%d %s → %s" % (n, x["what"], x["status"]) for n, x in sorted(self.items.items()) if x["kind"] == "trade"]
        gone = ["#%d" % n for n, x in sorted(self.items.items()) if x["kind"] == "plan" and x["status"] == "cancelled"]
        return "Trades: %s. Plans cancelled: %s." % ("; ".join(trades) or "none", ", ".join(gone) or "none")

    # -------------------------------------------------------------- texts
    @staticmethod
    def _same(x, side, since, level, tol):
        return x["side"] == side and x["since"] == since and abs(x["level"] - level) <= tol

    @staticmethod
    def _rng(z):
        return n0(z["lo"]) if abs(z["hi"] - z["lo"]) < 0.5 else "%s-%s" % (n0(z["lo"]), n0(z["hi"]))

    @staticmethod
    def _now(n, e, o):
        st = e["setup"]
        long_ = st["dir"] == "long"
        c = (o.get("now") or {}).get("contract") if (o.get("now") or {}).get("bar") == e["bar"] else None
        what = ("BUY the %s" % c["name"] + (" @ %s" % N.num(c["ask"]) if c.get("ask") else "")) \
            if c and not c.get("error") and c.get("name") else "BUY the %s" % st["option"]
        title = "TRADE #%d · %s" % (n, "BUY NOW · long NIFTY (buy CE)" if long_ else "SELL NOW · short NIFTY (buy PE)")
        plan = "breakeven at %s, then trail" % N.num(st["be_level"]) if st.get("exit_model") == "trail" else \
            "target %s" % N.num(st["target"])
        return (title, "%s. NIFTY entry %s, stop %s (%s pts), %s. Take it on the dashboard or /trader-sweep-day." % (
            what, N.num(st["entry"]), N.num(st["stop"]), n0(st["risk"]), plan))

    @staticmethod
    def _exit(n, e):
        st, r = e["setup"], e["setup"]["result"]
        tail = "The %s %s: out at NIFTY %s on the %s bar, %+.1fR." % (e["at"], st["dir"], N.num(r["exit"]), r["at"], r["R"])
        if r["why"] == "stop":
            return ("TRADE #%d · CLOSE · SL hit" % n, tail)
        if r["why"] == "breakeven":
            return ("TRADE #%d · CLOSE · breakeven" % n, tail)
        if r["R"] > 0.05:
            return ("TRADE #%d · BOOK PROFIT · %s" % (n, {"trail": "trailing stop", "target": "target", "time": "15:15"}
                                                      .get(r["why"], r["why"])), tail)
        return ("TRADE #%d · CLOSE · %s" % (n, "15:15" if r["why"] == "time" else r["why"]), tail)
