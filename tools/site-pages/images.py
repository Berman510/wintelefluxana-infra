#!/usr/bin/env python3
"""Make the web copies of the product screenshots: crops, and smaller widths for phones and small windows.

Originals (site/assets/img/NAME.png) are never changed, and no pixel is retouched: a crop is a rectangle of the original.
  images.py            # write the copies and record them in security/reviewed-images.json
A width of an approved picture keeps that picture's review. A crop is recorded as reviewed by "agent" until the owner looks at it.
Needs Pillow; run by hand when a screenshot changes, never in CI. Then run pages.py, which writes the srcset attributes.
"""
import datetime
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
IMG = ROOT / "site/assets/img"
REVIEWED = ROOT / "security/reviewed-images.json"
WIDTHS = (800, 1280)
EXAMPLE = "Example data made by the application's own preview (EXAMPLE-PC)."
AUTHOR = "From the author's PC, unedited."

# new name: (original, box as left, top, right, bottom, what it shows)
CROPS = {
    **{f"canvas-{s}-wide": (f"canvas-{s}", (0, 138, 1920, 1056), f"Canvas overview without Grafana's toolbar. {EXAMPLE}")
       for s in ("healthy", "warning", "critical")},
    **{f"canvas-{s}-board": (f"canvas-{s}", (180, 262, 1102, 956), f"Canvas overview, the motherboard with its parts. {EXAMPLE}")
       for s in ("healthy", "warning")},
    **{f"canvas-{s}-status": (f"canvas-{s}", (1482, 140, 1904, 452), f"Canvas overview, status and game cards. {EXAMPLE}")
       for s in ("healthy", "warning", "critical")},
    "canvas-critical-connector": ("canvas-critical", (1116, 607, 1449, 955), f"Canvas overview, the WireView connector card. {EXAMPLE}"),
    "canvas-warning-health": ("canvas-warning", (1482, 461, 1904, 786), f"Canvas overview, the health card. {EXAMPLE}"),
    "dashboard-overview-temps": ("dashboard-overview", (38, 199, 608, 538), f"Overview row, peak temperatures. {AUTHOR}"),
    "dashboard-overview-tiles": ("dashboard-overview", (38, 46, 802, 194), f"Overview row, frame rate and GPU driver faults. {AUTHOR}"),
    "gaming-pacing": ("gaming", (808, 276, 1570, 610), f"Gaming row, frame times of Stalker 2. {AUTHOR}"),
    "gaming-fps": ("gaming", (38, 282, 802, 610), f"Gaming row, frame rate of Stalker 2. {AUTHOR}"),
    "gpu-row-temps": ("gpu-row", (38, 52, 802, 344), f"GPU row, temperatures. {AUTHOR}"),
    "cpu-temps": ("cpu", (38, 50, 802, 344), f"CPU row, temperatures. {AUTHOR}"),
    "live-fail-clocks": ("live-fail-gpu", (38, 337, 808, 634), f"GPU clocks and core voltage around two driver resets. {AUTHOR}"),
    "live-fail-power": ("live-fail-gpu", (814, 32, 1588, 328), f"GPU power around two driver resets. {AUTHOR}"),
    "live-fail-tiles": ("live-fail-overview", (38, 184, 1006, 330), f"Overview tiles with four GPU driver faults. {AUTHOR}"),
    "live-fail-summary": ("live-fail-overview", (38, 184, 1198, 672), f"Overview row with four GPU driver faults, without the last column. {AUTHOR}"),
    "live-fail-eventlist": ("live-fail-events", (32, 6, 752, 236), f"Windows event list with four nvlddmkm errors, first five columns. {AUTHOR}"),
    "bench-undervolt-results": ("bench-undervolt-table", (824, 40, 1848, 401), f"Results of eight benchmark runs. {AUTHOR}"),
    "bench-undervolt-first": ("bench-undervolt-power", (0, 0, 830, 318), f"GPU power in the first round of four benchmark runs. {AUTHOR}"),
    "bench-undervolt-graph": ("bench-undervolt-power", (0, 0, 1568, 318), f"GPU power in eight benchmark runs, without the legend. {AUTHOR}"),
    "live-bench-fps": ("live-bench-gaming", (38, 282, 802, 610), f"Frame rate with a benchmark session as a purple region. {AUTHOR}"),
}


def review_of(images: dict, path: Path) -> dict:
    """The review of an original, only if it is of exactly this file: a replaced picture must be reviewed again first."""
    entry = images.get(f"assets/img/{path.name}")
    if not entry or entry["sha256"] != hashlib.sha256(path.read_bytes()).hexdigest():
        raise SystemExit(f"{path.name} is not the picture recorded in {REVIEWED.name}: review it and update its entry first")
    return entry


def main() -> None:
    from PIL import Image  # only needed to make pictures, not to test the check above

    doc = json.loads(REVIEWED.read_text(encoding="utf-8"))
    images, today = doc["images"], datetime.date.today().isoformat()

    def save(im: "Image.Image", name: str, meta: dict) -> None:
        path = IMG / f"{name}.webp"
        im.convert("RGB").save(path, "WEBP", quality=88, method=6)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        key = f"assets/img/{name}.webp"
        old = images.get(key, {})
        # A copy follows the review of its original; a crop keeps its own until the crop itself changes
        if old.get("sha256") != digest or ("Smaller copy" in meta["notes"] and any(old.get(k) != v for k, v in meta.items())):
            images[key] = {"sha256": digest, **meta}

    def widths(im: "Image.Image", name: str, meta: dict) -> None:
        for w in WIDTHS:
            if im.width > w * 1.2:
                save(im.resize((w, round(im.height * w / im.width)), Image.LANCZOS), f"{name}-{w}",
                     {**meta, "notes": f"{meta['notes']} {w} pixels wide."})

    for name, (source, box, shows) in CROPS.items():
        review_of(images, IMG / f"{source}.png")
        im = Image.open(IMG / f"{source}.png").convert("RGB").crop(box)
        meta = {"reviewed": today, "reviewed_by": "agent",
                "notes": f"{shows} Crop of {source}.png. No host, user, address, serial, URL or token."}
        save(im, name, meta)
        widths(im, name, meta)
    for png in sorted(IMG.glob("*.png")):
        if (IMG / f"{png.stem}.webp").is_file():
            meta = review_of(images, png)
            widths(Image.open(png).convert("RGB"), png.stem,
                   {"reviewed": meta["reviewed"], "reviewed_by": meta["reviewed_by"], "notes": f"Smaller copy of the reviewed {png.name}."})
    # Entries of files that no longer exist
    for key in [k for k in images if not (ROOT / "site" / k).is_file()]:
        del images[key]
    doc["images"] = dict(sorted(images.items()))
    REVIEWED.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
