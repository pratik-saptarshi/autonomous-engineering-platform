#!/usr/bin/env python3
"""Render the sanitized files for one host.

Usage: render.py <host.json> <out-dir>
host.json maps each {{TOKEN}} used in this tree to the real value on your host (see host.example.json).
Nothing host-specific is stored in the repo; rendering reproduces the working files.
"""
import json, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
host = json.load(open(sys.argv[1]))
out = Path(sys.argv[2])
order = sorted(host, key=len, reverse=True)
for p in HERE.rglob("*"):
    if not p.is_file() or p.name in ("render.py", "host.example.json", "README.md") or p.suffix == ".patch":
        continue
    t = p.read_text()
    for tok in order:
        t = t.replace(tok, host[tok])
    dst = out / p.relative_to(HERE)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(t)
    dst.chmod(p.stat().st_mode & 0o777)
print("rendered into", out)
