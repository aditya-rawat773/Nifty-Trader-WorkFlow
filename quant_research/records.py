"""Canonical, hash-checked, write-once experiment artifacts."""
from dataclasses import fields, is_dataclass
from datetime import date, datetime, time, timedelta
from hashlib import sha256
from pathlib import Path
import gzip
import json
import os
import re
import tempfile


def encode(value):
    if is_dataclass(value):
        return {field.name: getattr(value, field.name) for field in fields(value)}
    if isinstance(value, (date, datetime, time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return value.total_seconds()
    raise TypeError(f"Cannot serialize {type(value).__name__}")


def canonical(value):
    return json.dumps(value, default=encode, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()


def checksum(value):
    return sha256(canonical(value)).hexdigest()


def write_once(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
            try:
                os.link(temporary, path)
            except FileExistsError:
                if path.read_bytes() != payload:
                    raise ValueError(f"Artifact differs from existing record at {path}")
        finally:
            temporary.unlink()


class Records:
    def __init__(self, root):
        self.root = Path(root)

    def save(self, record, replay=()):
        key = record["experiment_id"]
        directory = self.directory(key)
        links = {}
        for day in replay:
            name = f"{day.session.day}.json.gz"
            blob = gzip.compress(canonical(day), mtime=0)
            write_once(directory / name, blob)
            links[day.session.day.isoformat()] = {"path": name, "sha256": sha256(blob).hexdigest()}
        complete = {**record, "replay_artifacts": links}
        write_once(directory / "record.json", canonical({"sha256": checksum(complete), "record": complete}))
        return directory / "record.json"

    def directory(self, key):
        if not re.fullmatch("[0-9a-f]{64}", key):
            raise ValueError("Invalid experiment id")
        return self.root / key

    def read(self, key):
        document = json.loads((self.directory(key) / "record.json").read_bytes())
        record = document["record"]
        if document["sha256"] != checksum(record) or record["experiment_id"] != key:
            raise ValueError("Experiment integrity check failed")
        return record

    def frame(self, key, at):
        record = self.read(key)
        day = at.date().isoformat()
        item = record["replay_artifacts"].get(day)
        if item is None or item["path"] != f"{day}.json.gz":
            raise FileNotFoundError("Replay day unavailable")
        blob = (self.directory(key) / item["path"]).read_bytes()
        if sha256(blob).hexdigest() != item["sha256"]:
            raise ValueError("Replay integrity check failed")
        frame = json.loads(gzip.decompress(blob))
        stamp = at.isoformat()
        visible = lambda value: value <= stamp
        latest_zones, latest_pools = {}, {}
        for time_at, zone in frame["zones"]:
            if visible(time_at):
                latest_zones[zone["zone_id"]] = zone
        for time_at, pool in frame["pools"]:
            if visible(time_at):
                latest_pools[pool["pool_id"]] = pool
        frame["zones"] = [z for z in latest_zones.values() if z["status"] != "expired"]
        frame["pools"] = list(latest_pools.values())
        frame["levels"] = [level for level in frame["levels"] if visible(level["known_at"])]
        frame["bars"] = [bar for bar in frame["bars"]
                         if datetime.fromisoformat(bar["start"]) + timedelta(seconds=bar["duration"]) <= at]
        frame["events"] = [e for e in frame["events"] if visible(e["at"])]
        frame["candidates"] = [c for c in frame["candidates"] if datetime.fromisoformat(c["sweep"]["start"])
                               + timedelta(seconds=c["sweep"]["duration"]) <= at]
        frame["signals"] = [s for s in frame["signals"] if datetime.fromisoformat(s["confirmation"]["start"])
                            + timedelta(seconds=s["confirmation"]["duration"]) <= at]
        frame["rejected"] = [r for r in frame["rejected"] if visible(r["at"])]
        frame["execution"] = []
        for name, scenario in record.get("results", {}).get("full", {}).items():
            for variant, result in scenario.items():
                for trade in result["trades"]:
                    if trade["entry"]["available_at"][:10] != day or not visible(trade["entry"]["available_at"]):
                        continue
                    view = {**trade, "variant": variant, "scenario": name}
                    if not visible(trade["exit"]["available_at"]):
                        for field in ("exit", "net", "gross", "r", "fees", "realized_loss", "reason", "trigger_at"):
                            del view[field]
                    frame["execution"].append(view)
                for unresolved in result["unresolved"]:
                    entry = unresolved["entry"]
                    if entry["available_at"][:10] != day or not visible(entry["available_at"]):
                        continue
                    view = {field: unresolved[field] for field in ("entry", "signal_id", "spot_stop", "target")}
                    frame["execution"].append({**view, "variant": variant, "scenario": name,
                                               "side": unresolved["contract"]["side"]})
                frame["rejected"].extend({**r, "variant": variant, "scenario": name}
                                         for r in result["rejected"] if r["at"][:10] == day and visible(r["at"]))
        return frame
