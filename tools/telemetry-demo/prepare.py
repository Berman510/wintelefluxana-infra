#!/usr/bin/env python3
"""Turn a private recording into the small, public dataset behind site/demo.html.

  prepare.py CONFIG.json --raw PRIVATE_FOLDER          # writes site/assets/demo/ID.js
  prepare.py CONFIG.json --raw PRIVATE_FOLDER --check  # exit 1 when the committed file differs

Input: CSV files as fetch.py writes them (long format: time, sensorName, readingName, value).
Only what the config names is ever copied, by exact sensor and reading name: this is an allowlist, not a filter for
names. Free text from the source never reaches the output. The finished dataset is then checked by validate(), which
accepts only the known keys, types, words and value ranges; anything else stops the run and nothing is written.

Values keep their own second. Nothing is filled in, smoothed or averaged: a second without a reading is null.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
OUT = REPO / "site" / "assets" / "demo"
PREFIX = "window.wtfaRecording("
TOP_KEYS = {"schema", "id", "game", "gpu", "cpu", "driver", "start", "seconds", "offset", "step", "metrics", "events", "constant"}
METRIC_KEYS = {"id", "label", "unit", "decimals", "axis", "values"}
EVENT_KEYS = {"at", "source", "id", "level", "text"}
METRICS = {"fps", "ft", "load", "clock", "power", "volt", "temp", "hot", "memtemp", "vram", "memclock", "v12", "pcie", "cpuload", "cputemp", "cpupower"}
ID_WORDS = {"rdr2", "test"}  # a recording id is one of these and numbers
LEVELS = {"Error", "Warning", "Critical"}
# Words that may appear in the output's strings. Anything else (a PC name, an account, a program) is refused.
WORDS = set("""red dead redemption 2 nvidia geforce rtx 5090 amd ryzen 7 9850x3d frame rate fps time 99th percentile ms gpu load clock mhz
power w core voltage v temperature c hot spot memory junction video in use gb connector pcie link speed gt s cpu display driver error warning critical
performance thermal limit throttling prochot htc active never""".split())


class DataError(Exception):
    """The input or the result is not what was expected. Nothing is published."""


def parse_time(text: str) -> float:
    """UTC seconds. A time without a zone is refused instead of guessed."""
    m = re.fullmatch(r"(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})(\.\d+)?(Z|[+-]\d{2}:\d{2})", text.strip())
    if not m:
        raise DataError("A time without a zone, or not a time")
    whole = datetime.fromisoformat(f"{m[1]}T{m[2]}{'+00:00' if m[4] == 'Z' else m[4]}")
    return whole.astimezone(timezone.utc).timestamp() + float(m[3] or 0)


def delta(values: list[int | None]) -> list[int | None]:
    """Each value as the difference from the last one that exists. Lossless, and much smaller when compressed."""
    out, last = [], 0
    for v in values:
        out.append(None if v is None else v - last)
        last = last if v is None else v
    return out


def undelta(values: list[int | None]) -> list[int | None]:
    out, last = [], 0
    for v in values:
        last = last if v is None else last + v
        out.append(None if v is None else last)
    return out


def read_rows(path: Path, columns: tuple[str, ...]):
    if not path.is_file():
        raise DataError(f"{path.name} is missing")
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if not set(columns) <= set(reader.fieldnames or ()):
            raise DataError(f"{path.name} lacks a column of {', '.join(columns)}")
        yield from reader


def build(cfg: dict, raw: Path, measurement: str = "hwinfo") -> dict:
    start, end = parse_time(cfg["start"]), parse_time(cfg["end"])
    seconds = int(end - start)
    if seconds <= 0 or cfg["step_s"] != 1:
        raise DataError("The window is empty, or the step is not one second")
    wanted = {(m["sensor"], m["reading"]): m for m in cfg["metrics"]}
    constant = {(c["sensor"], c["reading"]): c["value"] for c in cfg["constant"]}
    series = {k: [None] * seconds for k in wanted}
    seen_constant: dict[tuple[str, str], int] = dict.fromkeys(constant, 0)
    doubled = 0
    for row in read_rows(raw / f"{measurement}.csv", ("time", "sensorName", "readingName", "value")):
        key = (row["sensorName"], row["readingName"])
        if key not in wanted and key not in constant:
            continue
        slot = math.floor(parse_time(row["time"]) - start)
        if not 0 <= slot < seconds or row["value"] == "":
            continue
        value = float(row["value"])
        if not math.isfinite(value):
            raise DataError(f"{key[1]}: not a number")
        if key in constant:
            if value != constant[key]:
                raise DataError(f"{key[1]}: expected {constant[key]} throughout")
            seen_constant[key] += 1
            continue
        m = wanted[key]
        value /= m.get("divide", 1)
        low, high = m["limits"]
        if not low <= value <= high:
            raise DataError(f"{m['id']}: a value outside {low} to {high}")
        if series[key][slot] is not None:
            doubled += 1
        series[key][slot] = round(value * 10 ** m["decimals"])
    if doubled > seconds * 0.001 * len(wanted):
        raise DataError(f"{doubled} readings share a second with another one: is this one PC?")
    for key, n in seen_constant.items():
        if n < seconds * 0.95:
            raise DataError(f"{key[1]}: too few readings to say it never changed")
    metrics = []
    for key, m in wanted.items():
        have = sum(v is not None for v in series[key])
        if have == 0 or (have < seconds * 0.95 and not m.get("optional")):
            raise DataError(f"{m['id']}: only {have} of {seconds} seconds have a reading")
        metrics.append({"id": m["id"], "label": m["label"], "unit": m["unit"], "decimals": m["decimals"], "axis": m["axis"], "values": delta(series[key])})
    events = []
    for row in read_rows(raw / "win_eventlog.csv", ("time", "EventID", "LevelText", "Source")):
        text = cfg["events"]["sources"].get(row["Source"])
        at = parse_time(row["time"]) - start
        if text and int(row["EventID"]) in cfg["events"]["ids"] and 0 <= at < seconds:
            events.append({"at": int(at), "source": row["Source"], "id": int(row["EventID"]), "level": row["LevelText"], "text": text})
    events.sort(key=lambda e: e["at"])
    if len(events) != cfg["events"]["expected"]:
        raise DataError(f"{len(events)} Windows events, expected {cfg['events']['expected']}")
    data = {"schema": 1, "id": cfg["id"], "game": cfg["game"], "gpu": cfg["gpu"], "cpu": cfg["cpu"], "driver": cfg["driver"], "start": cfg["start"],
            "seconds": seconds, "offset": cfg["utc_offset_minutes"], "step": cfg["step_s"], "metrics": metrics, "events": events,
            "constant": [{"label": k[1], "value": v} for k, v in constant.items()]}
    validate(data)
    return data


def validate(data: dict) -> None:
    """Fails closed: an unknown key, word, type or range is an error, whatever it means."""
    def need(ok: bool, what: str) -> None:
        if not ok:
            raise DataError("Not publishable: " + what)

    def words(text: object, what: str) -> None:
        need(isinstance(text, str) and len(text) <= 60, what)
        found = re.findall(r"[^\W_]+", text.lower().replace("°c", "c"))
        need(all(w in WORDS for w in found), f"{what} holds a word that is not on the list")

    number = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
    need(set(data) == TOP_KEYS, "unexpected or missing keys")
    need(data["schema"] == 1 and re.fullmatch(r"[a-z0-9]+(-[0-9]+)*", data["id"]) is not None and data["id"].split("-")[0] in ID_WORDS, "id")
    for k in ("game", "gpu", "cpu"):
        words(data[k], k)
    need(re.fullmatch(r"\d{3}\.\d{2}", data["driver"]) is not None, "driver version")
    need(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", data["start"]) is not None, "start")
    n = data["seconds"]
    need(isinstance(n, int) and 60 <= n <= 86400 and data["step"] == 1, "length or step")
    need(isinstance(data["offset"], int) and -840 <= data["offset"] <= 840, "offset")
    need(0 < len(data["metrics"]) <= 20, "metrics")
    ids = [m.get("id") for m in data["metrics"]]
    need(len(set(ids)) == len(ids), "a metric twice")
    for m in data["metrics"]:
        need(set(m) == METRIC_KEYS, "keys of a metric")
        need(m["id"] in METRICS, "metric id")
        words(m["label"], "label")
        words(m["unit"], "unit")
        need(m["decimals"] in (0, 1, 2, 3), "decimals")
        need(len(m["axis"]) == 2 and all(number(a) for a in m["axis"]) and m["axis"][0] < m["axis"][1], "axis")
        need(len(m["values"]) == n and all(v is None or type(v) is int for v in m["values"]), f"values of {m['id']}")
        real = [v / 10 ** m["decimals"] for v in undelta(m["values"]) if v is not None]
        need(bool(real), f"{m['id']} is empty")
        need(m["axis"][0] <= min(real) and max(real) <= m["axis"][1], f"{m['id']} does not fit its axis, so a peak would be cut off")
    need(0 < len(data["events"]) <= 100, "events")
    for e in data["events"]:
        need(set(e) == EVENT_KEYS and type(e["at"]) is int and 0 <= e["at"] < n and type(e["id"]) is int, "event")
        need(e["source"] == "nvlddmkm" and e["level"] in LEVELS, "event source or level")
        words(e["text"], "event text")
    need([e["at"] for e in data["events"]] == sorted(e["at"] for e in data["events"]), "event order")
    for c in data["constant"]:
        need(set(c) == {"label", "value"} and number(c["value"]), "constant")
        words(c["label"], "constant label")


def render(data: dict) -> str:
    return PREFIX + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ");\n"


def load(path: Path) -> dict:
    """The committed file, checked again: what the tests use."""
    text = path.read_text(encoding="utf-8")
    if not (text.startswith(PREFIX) and text.endswith(");\n")):
        raise DataError("Not a recording file")
    data = json.loads(text[len(PREFIX):-3])
    validate(data)
    return data


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("config", type=Path)
    ap.add_argument("--raw", type=Path, required=True)
    ap.add_argument("--measurement", default="hwinfo")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    raw = a.raw.resolve()
    if raw == REPO or REPO in raw.parents:
        raise SystemExit("Keep the raw recording outside the repository.")
    try:
        text = render(build(json.loads(a.config.read_text(encoding="utf-8")), raw, a.measurement))
    except DataError as e:
        raise SystemExit(f"Stopped, nothing written: {e}") from None
    target = OUT / f"{a.config.stem}.js"
    if a.check:
        if not target.is_file() or target.read_text(encoding="utf-8") != text:
            raise SystemExit(f"{target.name} differs from the recording")
        print("Unchanged")
        return
    OUT.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8", newline="\n")
    print(f"{target.relative_to(REPO).as_posix()}: {len(text) / 1024:.0f} KB")


if __name__ == "__main__":
    main()
