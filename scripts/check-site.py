#!/usr/bin/env python3
"""Dependency-free checks for the public document root and local links."""
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit, unquote
import xml.etree.ElementTree as ET

root = Path(__file__).resolve().parents[1] / 'site'
allowed = {'.html', '.css', '.js', '.svg', '.png', '.jpg', '.jpeg', '.webp', '.ico', '.txt', '.xml'}
class Page(HTMLParser):
    def __init__(self):
        super().__init__(); self.ids = set(); self.links = []
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if 'id' in a:
            assert a['id'] not in self.ids, f'Duplicate id: {a["id"]}'
            self.ids.add(a['id'])
        for key in ('href', 'src'):
            if key in a: self.links.append(a[key])

for f in root.rglob('*'):
    assert not f.is_symlink(), f'Symlink in public root: {f}'
    if f.is_file():
        assert f.suffix.lower() in allowed and not any(x.startswith('.') for x in f.relative_to(root).parts), f'Unexpected public file: {f}'
for f in root.glob('*.html'):
    p = Page(); p.feed(f.read_text(encoding='utf-8'))
    for link in p.links:
        u = urlsplit(link)
        if u.scheme or u.netloc:
            assert u.scheme == 'https', f'Non-HTTPS link: {link}'
            continue
        if not u.path:
            assert not u.fragment or u.fragment in p.ids, f'Missing anchor: {link}'
            continue
        target = (root / unquote(u.path).lstrip('/')).resolve()
        assert target.is_relative_to(root), f'Path escapes site: {link}'
        if target.is_dir(): target /= 'index.html'
        assert target.is_file(), f'Missing local asset: {link}'
for f in list(root.rglob('*.svg')) + list(root.glob('*.xml')): ET.parse(f)
for f in ('index.html', '404.html', 'robots.txt', 'sitemap.xml'): assert (root / f).is_file()
print('Static site checks passed.')
