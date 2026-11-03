"""Entry after a reclaimed liquidity zone is retested on a completed candle."""
import sweep as S
import strength as Q
import ta


def break_confirmation(event, bars, retest_index):
    """Return a completed continuation candle, or a waiting/cancellation reason."""
    short = event["side"] == "BSL"
    trigger = bars[retest_index]["l" if short else "h"]
    first = retest_index + 1
    for i in range(first, min(first + 2, len(bars))):
        bar = bars[i]
        broken_extreme = bar["h"] >= event["ext"] if short else bar["l"] <= event["ext"]
        failed_zone = bar["c"] > event["zone"]["hi"] if short else bar["c"] < event["zone"]["lo"]
        if broken_extreme or failed_zone:
            return None, "continuation invalidated by a break of the sweep extreme or zone"
        if bar["c"] < trigger if short else bar["c"] > trigger:
            return i, None
    reason = "continuation expired after 2 candles" if len(bars) >= first + 2 else "waiting for a close beyond the retest candle"
    return None, reason


def entries(events, bars, datr, cfg, prior=()):
    atrs = ta.atr(list(prior) + bars) if cfg.get("sweep_retest_stop", "daily") == "intraday" else None
    result = []
    for event in events:
        if event["kind"] != "sweep":
            result.append(event)
            continue
        candidate = dict(event, entry_model="retest", reclaim_t=event["t"],
                         setup={"none": "waiting for a retest within 3 candles"})
        short = event["side"] == "BSL"
        zone = event["zone"]
        first = event["i"] + 1
        for i in range(first, min(first + 3, len(bars))):
            bar = bars[i]
            beyond_extreme = bar["h"] >= event["ext"] if short else bar["l"] <= event["ext"]
            failed_close = bar["c"] > zone["hi"] if short else bar["c"] < zone["lo"]
            if beyond_extreme or failed_close:
                candidate["setup"] = {"none": "retest invalidated by a break of the sweep extreme or zone"}
                break
            touches = bar["l"] <= zone["hi"] and bar["h"] >= zone["lo"]
            reclaimed = bar["c"] < zone["lo"] if short else bar["c"] > zone["hi"]
            directional = bar["c"] < bar["o"] if short else bar["c"] > bar["o"]
            fresh = dict(event, i=i, j=i)
            rejection, reason = Q.check(fresh, {}, bars, cfg.get("sweep_weak_pools", True))
            if touches and reclaimed and directional and rejection:
                candidate["retest_i"] = i
                if cfg.get("sweep_retest_confirmation", "rejection") == "break":
                    confirmation_index, failure = break_confirmation(event, bars, i)
                    if confirmation_index is None:
                        candidate["setup"] = {"none": failure}
                        break
                    i = confirmation_index
                    bar = bars[i]
                candidate.update(i=i, t=bar["t"], close=bar["c"], entry_confirmation=reason)
                candidate["setup"] = S.setup(event, bar, datr)
                if atrs is not None:
                    candidate["stop_buffer"] = max(2.0, min(8.0, 0.25 * atrs[len(prior) + i]))
                clock = (bar["t"] + S.STEP).strftime("%H:%M")
                if not cfg["no_entries_before"] <= clock < cfg["no_entries_after"]:
                    candidate["setup"] = {"none": "retest confirmed outside the entry window"}
                break
        else:
            if len(bars) >= first + 3:
                candidate["setup"] = {"none": "retest expired after 3 candles"}
        result.append(candidate)
    return sorted(result, key=lambda event: event["i"])
