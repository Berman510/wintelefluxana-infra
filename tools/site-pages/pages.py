#!/usr/bin/env python3
"""Fill the shared parts of every page in site/ from one place: head, header, breadcrumbs, contents, previous/next, footer.

The pages stay complete, committed HTML files: there is no build at publish time. Each shared part sits between
<!-- wtfa:shared NAME --> and <!-- /wtfa:shared NAME --> on lines of their own, and this tool rewrites what is between
them. Everything else in a page is written by hand (or by tools/site-sync, in its own wtfa:generated regions).

  pages.py            # rewrite the shared parts, the responsive image attributes and sitemap.xml
  pages.py --check    # change nothing; exit 1 when a page is out of date (tests/test_site_pages.py runs this)

To add a page: add it to PAGES, create the file with the regions it needs, run this tool. Standard library only.

The Documentation pages (site/docs/) are not listed here: tools/site-sync generates them from the application's guides,
using head(), header() and footer() below. After changing the navigation, run `site_sync.py render` as well.
"""
from __future__ import annotations

import html
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / "site"
BASE = "https://wtfa.bermanoc.net"
REPO = "https://github.com/Berman510/wintelefluxana"
CARD_ALT = "WTFA. Your PC. On the record. The logo next to the Canvas overview, a picture of a PC with live readings."

# file: (label in navigation and breadcrumbs, group, title, description). Descriptions: 50 to 170 characters.
PAGES: dict[str, tuple[str, str, str, str]] = {
    "index.html": ("Home", "", "WTFA: your PC, on the record. Hardware monitoring with a history",
                   "Monitor your hardware, investigate crashes and benchmark performance with a complete history of your PC. Free, open source, no account."),
    "download.html": ("Download", "", "Download WTFA for Windows, or LTFA (beta) for Linux",
                      "Download the signed WTFA installer for Windows 10 and 11, or the LTFA beta for Linux, tested on SteamOS with AMD graphics only."),
    "linux.html": ("Linux (beta)", "Product", "LTFA (beta): hardware monitoring for Linux and SteamOS | WTFA",
                   "The Linux edition of WTFA, in beta: records sensors and game frame rates in the background. Tested on SteamOS with AMD graphics only."),
    "features.html": ("Features", "Product", "Features: what WTFA records and why | WTFA",
                      "What WTFA records on a Windows PC: sensors, game performance, Windows errors and configuration changes, and the tools that use them."),
    "dashboards.html": ("Dashboards", "Product", "Dashboards: the Canvas overview and every row | WTFA",
                        "The Canvas overview, the full dashboard row by row and the case display: what each one shows and how to read it."),
    "demo.html": ("Explore a recording", "Product", "Explore a recorded gaming session | WTFA",
                  "Two graphics driver failures, one evening of Red Dead Redemption 2. Move through the real recording second by second, in your browser."),
    "how-it-works.html": ("How it works", "Product", "How it works: architecture, buffering and overhead | WTFA",
                          "How WTFA reads sensors, records them in the background, survives an outage and what it costs in CPU, memory and disk."),
    "comparison.html": ("Compare", "Product", "WTFA compared with other PC monitoring tools | WTFA",
                        "How WTFA fits next to HWiNFO64, MSI Afterburner, CapFrameX, OCCT and LibreHardwareMonitor, and when another tool is the better choice."),
    "investigating-failures.html": ("Crashes and freezes", "Use cases", "Why did my PC crash? Investigating failures | WTFA",
                                    "Look back at the minutes before a crash, freeze or reboot: temperatures, clocks, power, driver faults and Windows events together."),
    "benchmarking.html": ("Benchmarks and undervolts", "Use cases", "Benchmark before and after a change | WTFA",
                          "Compare FPS, frame times, temperatures and power before and after an undervolt, driver or cooling change, with the configuration recorded."),
    "hardware-health.html": ("Hardware health", "Use cases", "Hardware health: long-term trends and alerts | WTFA",
                             "Follow temperatures, fans, power, memory, drives and the PCIe link over weeks, and get an alert when something leaves its limits."),
    "guides.html": ("Guides", "Use cases", "Guides: practical PC troubleshooting and tuning | WTFA",
                    "Step-by-step guides for PC enthusiasts: investigate a crash, benchmark an undervolt, find a bottleneck and compare cooling."),
    "guide-gaming-crash.html": ("Investigate a gaming crash", "Guides", "How to investigate a gaming PC crash | WTFA",
                                "From the time of a problem to a short list of things to test: a worked example with two real GPU driver resets."),
    "guide-gpu-undervolt.html": ("Benchmark a GPU undervolt", "Guides", "How to benchmark a GPU undervolt | WTFA",
                                 "Measure an undervolt properly: a baseline, repeated runs, exact frame times, and what to look at besides average FPS."),
    "guide-bottleneck.html": ("Find a CPU or GPU bottleneck", "Guides", "How to find a CPU or GPU bottleneck | WTFA",
                              "Use frame times, CPU and GPU busy time and limit reasons to see what holds a game back, instead of guessing from load."),
    "guide-cooling.html": ("Compare CPU cooling", "Guides", "How to compare CPU cooling configurations | WTFA",
                           "Compare fan curves, coolers and thermal paste fairly: the same load, the same length, and temperature read next to power."),
    "get-started.html": ("Getting started", "Documentation", "Getting started: install WTFA on Windows, step by step | WTFA",
                         "Install WTFA on your Windows gaming PC step by step, with a picture of every setup page, or connect it to a server you already run."),
    "configuration.html": ("Configuration", "Documentation", "Configuration: tray, settings and installer options | WTFA",
                           "Reference for the tray menu, the settings window, the PowerShell scripts, installer options, existing servers and retention."),
    "troubleshooting.html": ("Troubleshooting", "Documentation", "Troubleshooting | WTFA",
                             "Fix a stopped installer, missing sensors, empty graphs or a dashboard that does not open, starting from the tray icon's colour."),
    "compatibility.html": ("Hardware compatibility", "Documentation", "Hardware compatibility | WTFA",
                           "Which CPUs, graphics cards, Windows and Linux systems and databases WTFA has been tested with, and what is untested."),
    "faq.html": ("FAQ", "Documentation", "Frequently asked questions | WTFA",
                 "Short answers on HWiNFO Free and Pro, privacy, resource use, FPS impact, anti-cheat, storage and uninstalling."),
    "glossary.html": ("Glossary", "Documentation", "Glossary: the terms explained | WTFA",
                      "Plain explanations of the terms in WTFA: 1% low, WHEA, throttling, commit charge, collector, retention and more."),
    "about.html": ("About", "Project", "About the project | WTFA",
                   "WTFA is an independent, open-source project. Where the name comes from, its license, how to report a problem and how to help."),
    "roadmap.html": ("Roadmap", "Project", "Roadmap | WTFA",
                     "What was released recently, what comes next in priority order, what is planned for later and what is not planned."),
    "privacy.html": ("Privacy", "Project", "Privacy | WTFA",
                     "No cookies, trackers or accounts. What the WTFA application and this website do with data, and what they never do."),
}

NAV = [
    ("Product", ["features.html", "dashboards.html", "demo.html", "how-it-works.html", "comparison.html",
                 ("Windows download", "/download.html"), ("Linux (beta)", "/linux.html")]),
    ("Use cases", ["investigating-failures.html", "benchmarking.html", "hardware-health.html",
                   ("Gaming performance", "/features.html#game-performance"), "guides.html"]),
    ("Documentation", ["get-started.html", "configuration.html", "troubleshooting.html", "compatibility.html",
                       ("Performance overhead", "/how-it-works.html#overhead"), "faq.html", "glossary.html",
                       ("All documentation", "/docs/index.html")]),
    ("Project", ["about.html", "roadmap.html", ("Releases", REPO + "/releases"),
                 ("Contributing", REPO + "/blob/master/.github/CONTRIBUTING.md"),
                 ("Security policy", REPO + "/blob/master/.github/SECURITY.md"), "privacy.html"]),
]
# Files only one page needs, so no other page loads them.
EXTRA_HEAD = {"demo.html": ['<link rel="stylesheet" href="/assets/demo/demo.css">', '<script src="/assets/demo/demo.js" defer></script>']}
# Previous/next links follow this reading order.
SEQUENCES = [
    ["download.html", "get-started.html", "configuration.html", "troubleshooting.html"],
    ["features.html", "dashboards.html", "how-it-works.html", "comparison.html"],
    ["investigating-failures.html", "benchmarking.html", "hardware-health.html", "guides.html"],
    ["guide-gaming-crash.html", "guide-gpu-undervolt.html", "guide-bottleneck.html", "guide-cooling.html"],
]
GITHUB_ICON = ('<svg viewBox="0 0 24 24" width="20" height="20" fill="currentColor" aria-hidden="true"><path d="M12 .8a11.2 11.2 0 0 0-3.54 '
               '21.83c.56.1.77-.24.77-.54v-2.09c-3.12.68-3.78-1.32-3.78-1.32-.51-1.3-1.25-1.65-1.25-1.65-1.02-.7.08-.69.08-.69 1.13.08 1.73 '
               '1.16 1.73 1.16 1 1.72 2.63 1.22 3.27.93.1-.73.39-1.22.71-1.5-2.49-.28-5.11-1.25-5.11-5.54 0-1.22.44-2.22 1.15-3-.12-.28-.5-1.42'
               '.11-2.96 0 0 .94-.3 3.08 1.15a10.7 10.7 0 0 1 5.6 0c2.14-1.45 3.08-1.15 3.08-1.15.61 1.54.23 2.68.11 2.96.71.78 1.15 1.78 1.15 3 '
               '0 4.3-2.62 5.25-5.12 5.53.4.35.76 1.03.76 2.08v3.09c0 .3.2.65.77.54A11.2 11.2 0 0 0 12 .8Z"/></svg>')
# The platform marks beside download and menu links: our own one-colour drawings (a penguin after Tux, by Larry Ewing).
# Pages copy them unchanged (tests/test_site_pages.py); they never stand without text.
WINDOWS_ICON = ('<svg class="os-icon" viewBox="0 0 24 24" width="20" height="20" fill="currentColor" aria-hidden="true" focusable="false"><path d="'
    'M3 3h8.4v8.4H3zM12.6 3H21v8.4h-8.4zM3 12.6h8.4V21H3zM12.6 12.6H21V21h-8.4z"/></svg>')
LINUX_ICON = ('<svg class="os-icon" viewBox="0 0 24 24" width="20" height="20" fill="currentColor" aria-hidden="true" focusable="false"><path fil'
    'l-rule="evenodd" d="M12 1.2c-2.9 0-4.6 2.2-4.6 5.1 0 1.7.1 2.6-.5 3.8-1.1 1.8-3 4-3 6.8 0 .9.3 1.7.8 2.3l-1.9 1.4c-.7.5-.4 1.6.5 1'
    '.7l4.9.6c.9.1 1.6-.3 2-1 .5.1 1.1.2 1.8.2s1.3-.1 1.8-.2c.4.7 1.1 1.1 2 1l4.9-.6c.9-.1 1.2-1.2.5-1.7l-1.9-1.4c.5-.6.8-1.4.8-2.3 0-2'
    '.8-1.9-5-3-6.8-.6-1.2-.5-2.1-.5-3.8 0-2.9-1.7-5.1-4.6-5.1ZM12 10.8c-1.9 1.1-3.5 3.6-3.5 5.9 0 2 1.5 3.1 3.5 3.1s3.5-1.1 3.5-3.1c0-'
    '2.3-1.6-4.8-3.5-5.9ZM10.2 4.4a1 1.2 0 1 0 0 2.4 1 1.2 0 0 0 0-2.4ZM13.8 4.4a1 1.2 0 1 0 0 2.4 1 1.2 0 0 0 0-2.4ZM12 7.2 9.8 8.4 12'
    ' 10l2.2-1.6Z"/></svg>')
NAV_ICONS = {"/download.html": WINDOWS_ICON, "/linux.html": LINUX_ICON}
BRAND = ('<a class="brand" href="/" aria-label="WTFA home"><img src="/assets/logo.svg" width="32" height="32" alt="">'
         '<span>WTFA</span></a>')


class PageError(Exception):
    pass


def esc(s: str) -> str:
    return html.escape(s, quote=True)


def url(page: str) -> str:
    return "/" if page == "index.html" else "/" + page


def link(item, current: str = "") -> str:
    label, href = item if isinstance(item, tuple) else (PAGES[item][0], url(item))
    here = ' aria-current="page"' if current and href == url(current) else ""
    return f'<a href="{esc(href)}"{here}>{NAV_ICONS.get(href, "")}{esc(label)}</a>'


def group_of(page: str, meta: tuple | None = None) -> str:
    group = (meta or PAGES[page])[1]
    return "Use cases" if group == "Guides" else group


def head(page: str, _text: str, meta: tuple | None = None) -> str:
    """meta is (label, group, title, description), for a generated page that PAGES does not list."""
    _, _, title, desc = meta or PAGES[page]
    address = BASE + url(page)
    lines = ['<meta charset="utf-8">', '<meta name="viewport" content="width=device-width, initial-scale=1">']
    if page == "index.html":
        lines.append('<meta name="google-site-verification" content="gStbt36q7POg_cDzJwBqAETImxfJSDztbQCZjBrH-l8">')
    lines += [
        f"<title>{esc(title)}</title>", f'<meta name="description" content="{esc(desc)}">',
        '<meta name="theme-color" content="#0a0f17">', '<meta name="color-scheme" content="dark">',
        f'<link rel="canonical" href="{address}">',
        f'<meta property="og:type" content="{"article" if page.startswith("guide-") or (meta and not page.endswith("index.html")) else "website"}">',
        '<meta property="og:site_name" content="WTFA">',
        f'<meta property="og:title" content="{esc(title.removesuffix(" | WTFA"))}">',
        f'<meta property="og:description" content="{esc(desc)}">', f'<meta property="og:url" content="{address}">',
        f'<meta property="og:image" content="{BASE}/assets/social-card.png">',
        '<meta property="og:image:width" content="1200">', '<meta property="og:image:height" content="630">',
        f'<meta property="og:image:alt" content="{esc(CARD_ALT)}">',
        '<meta name="twitter:card" content="summary_large_image">',
        '<link rel="icon" type="image/svg+xml" href="/assets/logo.svg">',
        '<link rel="stylesheet" href="/assets/site.css">',
        # Without JavaScript the menu is open and every showcase view is reachable by its link.
        '<noscript><link rel="stylesheet" href="/assets/noscript.css"></noscript>',
        '<script src="/assets/site.js" defer></script>',
    ]
    lines += EXTRA_HEAD.get(page, [])
    return "\n".join(lines) + "\n"


def header(page: str, _text: str, meta: tuple | None = None) -> str:
    out = ['<a class="skip" href="#main">Skip to content</a>', '<header class="header"><div class="wrap nav">', BRAND,
           '<button class="menu-button" type="button" aria-expanded="false" aria-controls="site-menu"><span class="menu-icon" '
           'aria-hidden="true"></span>Menu</button>',
           '<nav class="menu" id="site-menu" aria-label="Main">']
    for name, items in NAV:
        here = " here" if group_of(page, meta) == name else ""
        out.append(f'<details class="group{here}" name="nav"><summary>{name}</summary><ul>')
        out += [f"<li>{link(i, page)}</li>" for i in items]
        out.append("</ul></details>")
    here = ' aria-current="page"' if page == "download.html" else ""
    out += [f'<a class="menu-github" href="{REPO}">{GITHUB_ICON}<span>GitHub</span></a>', "</nav>",
            f'<a class="button primary small nav-download" href="/download.html"{here}>Download</a>', "</div></header>"]
    return "\n".join(out) + "\n"


def crumbs(page: str, _text: str) -> str:
    label, group, _, _ = PAGES[page]
    trail: list[tuple[str, str]] = [("Home", "/")]
    if group == "Guides":
        trail.append(("Guides", "/guides.html"))
    out = ['<nav class="crumbs" aria-label="Breadcrumb"><ol itemscope itemtype="https://schema.org/BreadcrumbList">']
    for n, (name, href) in enumerate(trail, 1):
        out.append(f'<li itemprop="itemListElement" itemscope itemtype="https://schema.org/ListItem"><a itemprop="item" href="{href}">'
                   f'<span itemprop="name">{name}</span></a><meta itemprop="position" content="{n}"></li>')
    if group and group != "Guides":
        out.append(f"<li><span>{group}</span></li>")
    out.append(f'<li itemprop="itemListElement" itemscope itemtype="https://schema.org/ListItem"><span itemprop="name" aria-current="page">'
               f'{esc(label)}</span><meta itemprop="position" content="{len(trail) + 1}"></li>')
    return "\n".join(out) + "\n</ol></nav>\n"


H2 = re.compile(r'<h2\b[^>]*\bid="([^"]+)"[^>]*?(?:\bdata-toc="([^"]+)")?[^>]*>(.*?)</h2>', re.S)


def toc(page: str, text: str) -> str:
    """Contents from the page's own h2 headings; data-toc on a heading gives a shorter label."""
    items = []
    for m in H2.finditer(text):
        short = re.search(r'data-toc="([^"]+)"', m.group(0).split(">", 1)[0])
        label = short.group(1) if short else re.sub(r"<[^>]+>", "", m.group(3)).strip()
        items.append(f'<li><a href="#{m.group(1)}">{label}</a></li>')
    if len(items) < 2:
        raise PageError(f"{page}: a contents region needs at least two h2 headings with an id")
    return ('<nav class="toc" aria-label="On this page">\n<details><summary>On this page</summary>\n<ul>\n'
            + "\n".join(items) + "\n</ul></details>\n</nav>\n")


def pager(page: str, _text: str) -> str:
    seq = next((s for s in SEQUENCES if page in s), None)
    if not seq:
        raise PageError(f"{page}: has a pager region but is in no sequence")
    i, out = seq.index(page), ['<nav class="pager" aria-label="Previous and next page">']
    if i:
        out.append(f'<a class="prev" href="{url(seq[i - 1])}"><span>Previous</span>{esc(PAGES[seq[i - 1]][0])}</a>')
    if i + 1 < len(seq):
        out.append(f'<a class="next" href="{url(seq[i + 1])}"><span>Next</span>{esc(PAGES[seq[i + 1]][0])}</a>')
    return "\n".join(out) + "\n</nav>\n"


def footer(page: str, _text: str) -> str:
    out = ['<footer class="footer"><div class="wrap footer-grid">', f"<div>{BRAND}",
           "<p>Windows Telemetry &amp; Failure Analysis. Free and open source under the MIT license.</p></div>"]
    for name, items in NAV:
        extra = [("License", REPO + "/blob/master/LICENSE"), ("Sponsor", "https://github.com/sponsors/Berman510")] if name == "Project" else []
        out.append(f"<div><h2>{name}</h2><ul>" + "".join(f"<li>{link(i, page)}</li>" for i in [*items, *extra]) + "</ul></div>")
    out += ["</div>", '<div class="wrap footer-end"><p>Independent project, not affiliated with Grafana Labs, InfluxData, REALiX (HWiNFO), '
            "Intel, NVIDIA, Microsoft or Valve. Windows, Linux and SteamOS are trademarks of their owners. "
            "HWiNFO is separate software with its own license.</p>"
            "<p>No cookies, trackers or third-party scripts.</p></div></footer>"]
    return "\n".join(out) + "\n"


REGIONS = {"head": head, "header": header, "crumbs": crumbs, "toc": toc, "pager": pager, "footer": footer}
REQUIRED = ("head", "header", "footer")
MARK = re.compile(r"<!-- (/?)wtfa:shared ([a-z]+) -->")
IMG = re.compile(r'<img\b[^>]*\bsrc="/assets/img/([a-z0-9-]+)\.webp"[^>]*>')
WIDTHS = (800, 1280)  # widths made by tools/site-pages/images.py, as NAME-WIDTH.webp


def responsive(text: str, site: Path) -> str:
    """Give every product image the smaller copies that exist. `sizes` is kept when the page sets it."""
    def one(m: re.Match) -> str:
        tag, name = re.sub(r'\s+srcset="[^"]*"', "", m.group(0)), m.group(1)
        copies = [w for w in WIDTHS if (site / f"assets/img/{name}-{w}.webp").is_file()]
        if not copies:
            return tag
        width = re.search(r'\bwidth="(\d+)"', tag)
        if not width:
            raise PageError(f"{name}: image without a width")
        srcset = ", ".join([f"/assets/img/{name}-{w}.webp {w}w" for w in copies] + [f"/assets/img/{name}.webp {width.group(1)}w"])
        if ' sizes="' not in tag:
            tag = tag[:-1] + ' sizes="(max-width: 1100px) 94vw, 780px">'
        return tag[:-1] + f' srcset="{srcset}">'
    return IMG.sub(one, text)


def render(page: str, text: str, site: Path = SITE) -> str:
    names = [(m.group(1), m.group(2)) for m in MARK.finditer(text)]
    opened = [n for slash, n in names if not slash]
    if names != [x for n in opened for x in (("", n), ("/", n))] or len(set(opened)) != len(opened):
        raise PageError(f"{page}: shared regions must open and close once each, not nested")
    missing = [n for n in REQUIRED if n not in opened]
    unknown = [n for n in opened if n not in REGIONS]
    if missing or unknown:
        raise PageError(f"{page}: missing regions {missing}, unknown regions {unknown}")
    for name in opened:
        body = REGIONS[name](page, text)
        text = re.sub(rf"(<!-- wtfa:shared {name} -->\n).*?(<!-- /wtfa:shared {name} -->)",
                      lambda m, body=body: m.group(1) + body + m.group(2), text, flags=re.S)
    return responsive(text, site)


def sitemap(generated: list[str] = ()) -> str:
    """generated: the Documentation pages (docs/x.html)."""
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            + "".join(f"<url><loc>{BASE}{url(p)}</loc></url>\n" for p in [*PAGES, *sorted(generated)]) + "</urlset>\n")


def outputs(site: Path = SITE) -> dict[Path, str]:
    """Every file this tool owns or fills, with its new text."""
    found = {p.name for p in site.glob("*.html")} - {"404.html"}
    if found != set(PAGES):
        raise PageError(f"PAGES and site/ differ: only in site/ {sorted(found - set(PAGES))}, only in PAGES {sorted(set(PAGES) - found)}")
    out = {site / p: render(p, (site / p).read_text(encoding="utf-8"), site) for p in PAGES}
    out[site / "sitemap.xml"] = sitemap([p.relative_to(site).as_posix() for p in (site / "docs").glob("*.html")])
    return out


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    try:
        stale = {p: t for p, t in outputs().items() if not p.is_file() or p.read_text(encoding="utf-8") != t}
    except PageError as e:
        print(f"Shared page parts: {e}", file=sys.stderr)
        return 1
    if "--check" in argv:
        for p in stale:
            print(f"{p.name} is out of date: run python tools/site-pages/pages.py", file=sys.stderr)
        return 1 if stale else 0
    for p, text in stale.items():
        with open(p, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        print(f"updated {p.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
