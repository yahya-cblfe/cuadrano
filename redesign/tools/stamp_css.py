#!/usr/bin/env python3
"""Cache-bust landing stylesheet: rewrite href="/styles.css[?v=...]" in landing/*.html
to href="/styles.css?v=<first 8 hex of sha256(styles.css)>". Idempotent; run after build_legal.py."""
import hashlib, pathlib, re, sys
root = pathlib.Path(__file__).resolve().parent.parent / "landing"
h = hashlib.sha256((root / "styles.css").read_bytes()).hexdigest()[:8]
pat = re.compile(r'href="/styles\.css(\?v=[0-9a-f]*)?"')
for f in sorted(root.glob("*.html")):
    s = f.read_text(encoding="utf-8")
    n = pat.sub(f'href="/styles.css?v={h}"', s)
    if n != s:
        f.write_text(n, encoding="utf-8"); print(f"stamped {f.name} v={h}")
