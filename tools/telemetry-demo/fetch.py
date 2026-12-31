#!/usr/bin/env python3
"""Read a session's raw data from a Grafana InfluxDB data source (InfluxQL) into two CSV files, for prepare.py.

Read-only: SELECT statements only, through Grafana's query API, with a token that can view. The result is private:
the output folder must be outside this repository. The token file is JSON with "url" and "token"; neither is printed.

  fetch.py CONFIG.json --token-file FILE --datasource UID --out PRIVATE_FOLDER

The data must come from one PC. If the window holds more, it stops; name yours with --host.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
FIELDS = ("value", "temp", "clock", "power", "volt", "usage", "fan", "current", "other", "none")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args):
        return None


# Never follows a redirect: urllib would send the token along to wherever it points.
DIRECT = urllib.request.build_opener(NoRedirect)


def same_place(url: str, target: str) -> bool:
    """The same host and port, and not from https down to http: the only redirect the token may follow."""
    a, b = urllib.parse.urlsplit(url), urllib.parse.urlsplit(target)
    port = lambda u: u.port or {"http": 80, "https": 443}.get(u.scheme)
    upgraded = (a.scheme, b.scheme) == ("http", "https") and (port(a), port(b)) == (80, 443)
    return bool(a.hostname) and a.hostname == b.hostname and ((a.scheme, port(a)) == (b.scheme, port(b)) or upgraded)


def base_url(url: str) -> str:
    """Grafana behind a proxy redirects its root to the real address. Asked without the token."""
    if urllib.parse.urlsplit(url).scheme not in ("http", "https"):
        raise SystemExit("The Grafana address must start with http:// or https://.")
    try:
        DIRECT.open(url.rstrip("/") + "/", timeout=20)
    except urllib.error.HTTPError as e:
        if e.headers.get("Location"):
            target = urllib.parse.urljoin(url.rstrip("/") + "/", e.headers["Location"])
            if not same_place(url, target):
                raise SystemExit("Grafana redirects to another host or to plain http. Put its real address in the token file.") from None
            return re.sub(r"/(login)?$", "", target)
    return url.rstrip("/")


def quote(text: str) -> str:
    return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"


def one_pc(names: list[str], cols: list[list], hosts: set[str]) -> None:
    """Two PCs in one recording would be mixed second by second. The names are not printed."""
    if "host" in names:
        hosts |= {h for h in cols[names.index("host")] if h}
    if len(hosts) > 1:
        raise SystemExit("The window holds data of more than one PC. Name yours with --host.")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("config", type=Path)
    ap.add_argument("--token-file", type=Path, required=True)
    ap.add_argument("--datasource", required=True)
    ap.add_argument("--measurement", default="hwinfo")
    ap.add_argument("--host", help="the host tag of the PC, exactly as stored")
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    out = a.out.resolve()
    if out == REPO or REPO in out.parents:
        raise SystemExit("The raw data is private: choose a folder outside the repository.")
    out.mkdir(parents=True, exist_ok=True)
    cfg = json.loads(a.config.read_text(encoding="utf-8"))
    secret = json.loads(a.token_file.read_text(encoding="utf-8-sig"))
    root = base_url(secret["url"])

    def select(query: str) -> tuple[list[str], list[list]]:
        body = {"from": "0", "to": "now", "queries": [{"refId": "A", "datasource": {"uid": a.datasource}, "rawQuery": True,
                                                    "query": query, "resultFormat": "table", "maxDataPoints": 1_000_000}]}
        req = urllib.request.Request(root + "/api/ds/query", data=json.dumps(body).encode(),
                                     headers={"Authorization": "Bearer " + secret["token"], "Content-Type": "application/json"})
        with DIRECT.open(req, timeout=120) as r:
            result = json.load(r)["results"]["A"]
        if result.get("error"):
            raise SystemExit("Query failed: " + result["error"][:200])
        frames = result.get("frames") or []
        if not frames:
            return [], []
        return [f["name"] for f in frames[0]["schema"]["fields"]], frames[0]["data"]["values"]

    window = f"time >= '{cfg['start']}' AND time <= '{cfg['end']}'" + (f' AND "host" = {quote(a.host)}' if a.host else "")
    hosts: set[str] = set()
    stamp = lambda ms: datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    rows = 0
    with (out / f"{a.measurement}.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["time", "sensorName", "readingName", "value"])
        for m in cfg["metrics"] + cfg["constant"]:
            names, cols = select(f'SELECT * FROM "{a.measurement}" WHERE {window} AND "sensorName" = {quote(m["sensor"])} AND "readingName" = {quote(m["reading"])}')
            if not names:
                print("no data:", m["reading"])
                continue
            one_pc(names, cols, hosts)
            used = [cols[names.index(n)] for n in FIELDS if n in names]
            for i, t in enumerate(cols[0]):
                value = next((c[i] for c in used if c[i] is not None), None)
                w.writerow([stamp(t), m["sensor"], m["reading"], value])
                rows += 1
    names, cols = select(f'SELECT * FROM "win_eventlog" WHERE {window}')  # tags alone return nothing; only three columns are kept
    one_pc(names, cols, hosts)
    with (out / "win_eventlog.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["time", "EventID", "LevelText", "Source"])
        for i in range(len(cols[0]) if cols else 0):
            get = lambda n: cols[names.index(n)][i]
            w.writerow([stamp(cols[0][i]), get("EventID"), get("LevelText"), get("Source")])
    print(f"{rows} readings written to the private folder")


if __name__ == "__main__":
    main()
