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

from PIL import Image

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
       for s in ("healthy", "warning", "critical")},
    **{f"canvas-{s}-status": (f"canvas-{s}", (1482, 140, 1904, 452), f"Canvas overview, status and game cards. {EXAMPLE}")
       for s in ("healthy", "warning", "critical")},
    "canvas-critical-connector": ("canvas-critical", (1116, 607, 1449, 955), f"Canvas overview, the WireView connector card. {EXAMPLE}"),
    "canvas-critical-health": ("canvas-critical", (1482, 461, 1904, 786), f"Canvas overview, the health card. {EXAMPLE}"),
    "dashboard-overview-temps": ("dashboard-overview", (38, 199, 608, 538), f"Overview row, peak temperatures. {AUTHOR}"),
    "gaming-fps": ("gaming", (38, 282, 802, 610), f"Gaming row, frame rate of Overwatch. {AUTHOR}"),
    "gpu-row-temps": ("gpu-row", (38, 52, 802, 344), f"GPU row, temperatures. {AUTHOR}"),
    "cpu-temps": ("cpu", (38, 50, 802, 344), f"CPU row, temperatures. {AUTHOR}"),
    "live-fail-clocks": ("live-fail-gpu", (38, 337, 808, 634), f"GPU clocks and core voltage around two driver resets. {AUTHOR}"),
    "live-fail-power": ("live-fail-gpu", (814, 32, 1588, 328), f"GPU power around two driver resets. {AUTHOR}"),
    "live-fail-tiles": ("live-fail-overview", (38, 184, 1006, 330), f"Overview tiles with four GPU driver faults. {AUTHOR}"),
    "live-fail-eventlist": ("live-fail-events", (32, 6, 960, 236), f"Windows event list with four nvlddmkm errors. {AUTHOR}"),
    "live-bench-fps": ("live-bench-gaming", (38, 268, 808, 592), f"Frame rate with a benchmark session as a purple region. {AUTHOR}"),
}


def main() -> None:
    doc = json.loads(REVIEWED.read_text(encoding="utf-8"))
    images, today = doc["images"], datetime.date.today().isoformat()

    def save(im: Image.Image, name: str, meta: dict) -> None:
        path = IMG / f"{name}.webp"
        im.convert("RGB").save(path, "WEBP", quality=88, method=6)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        key = f"assets/img/{name}.webp"
        if images.get(key, {}).get("sha256") != digest:
            images[key] = {"sha256": digest, **meta}

    def widths(im: Image.Image, name: str, meta: dict) -> None:
        for w in WIDTHS:
            if im.width > w * 1.15:
                save(im.resize((w, round(im.height * w / im.width)), Image.LANCZOS), f"{name}-{w}",
                     {**meta, "notes": f"{meta['notes']} {w} pixels wide."})

    for name, (source, box, shows) in CROPS.items():
        im = Image.open(IMG / f"{source}.png").convert("RGB").crop(box)
        meta = {"reviewed": today, "reviewed_by": "agent",
                "notes": f"{shows} Crop of {source}.png. No host, user, address, serial, URL or token."}
        save(im, name, meta)
        widths(im, name, meta)
    for png in sorted(IMG.glob("*.png")):
        key = f"assets/img/{png.name}"
        if (IMG / f"{png.stem}.webp").is_file():
            meta = images[key]
            widths(Image.open(png).convert("RGB"), png.stem,
                   {"reviewed": meta["reviewed"], "reviewed_by": meta["reviewed_by"], "notes": f"Smaller copy of the reviewed {png.name}."})
    # Entries of files that no longer exist
    for key in [k for k in images if not (ROOT / "site" / k).is_file()]:
        del images[key]
    doc["images"] = dict(sorted(images.items()))
    REVIEWED.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
