#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Shared helpers for the source-bound sci-figure skill scripts.

Stdlib only. All scripts read and write UTF-8 JSON so that results stay
reviewable and diff-able.
"""
import datetime
import hashlib
import io
import json
import os
import sys

# Force UTF-8 on stdout/stderr so Chinese text survives any console codepage.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def eprint(*args):
    print(*args, file=sys.stderr)


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _sanitize_json(text):
    """Tolerate the JSON agents actually write: ```json fences, //
    and # comments, trailing commas. Applied only after strict parsing
    fails, so well-formed files are never altered."""
    import re
    t = text.strip()
    m = re.match(r"^```(?:json)?\s*(.*?)\s*```$", t, re.S)
    if m:
        t = m.group(1)
    out = []
    for line in t.splitlines():
        # strip // and # comments outside of strings
        buf, in_str, esc, cut = [], False, False, None
        for i, ch in enumerate(line):
            if esc:
                buf.append(ch)
                esc = False
                continue
            if ch == "\\" and in_str:
                buf.append(ch)
                esc = True
                continue
            if ch == '"':
                in_str = not in_str
                buf.append(ch)
                continue
            if not in_str and ch == "/" and i + 1 < len(line) \
                    and line[i + 1] == "/":
                cut = True
                break
            if not in_str and ch == "#":
                cut = True
                break
            buf.append(ch)
        out.append("".join(buf) if cut else line)
    t = "\n".join(out)
    # trailing commas before } or ]
    t = re.sub(r",(\s*[}\]])", r"\1", t)
    return t


def read_json(path, default=None):
    try:
        with io.open(path, "r", encoding="utf-8-sig") as f:
            raw = f.read()
    except Exception as exc:
        eprint("[common] cannot read %s: %s" % (path, exc))
        return default
    try:
        return json.loads(raw)
    except Exception:
        pass
    try:
        obj = json.loads(_sanitize_json(raw))
        eprint("[common] %s parsed after sanitizing (fences/comments/"
               "trailing commas)" % path)
        return obj
    except Exception as exc:
        eprint("[common] cannot parse %s: %s" % (path, exc))
        return default


def write_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with io.open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")


def write_text(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with io.open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def read_text(path, default=""):
    try:
        with io.open(path, "r", encoding="utf-8-sig") as f:
            return f.read()
    except Exception as exc:
        eprint("[common] cannot read %s: %s" % (path, exc))
        return default


def parse_num(v):
    """Tolerant numeric parse for lab data: accepts 2.1, "2.10",
    "12.5%", "1,234", "-3.5" (unicode minus), "2.10-fold"
    (leading token). Returns float or None when no numeric content."""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        try:
            f = float(v)
            return f if f == f else None  # NaN -> None
        except Exception:
            return None
    s = str(v).strip()
    if not s:
        return None
    s = s.replace("−", "-").replace("–", "-").replace(",", "")
    if s.endswith("%"):
        s = s[:-1].strip()
    try:
        return float(s)
    except ValueError:
        pass
    import re
    m = re.match(r"^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?", s)
    if m:
        try:
            return float(m.group(0))
        except ValueError:
            return None
    return None


def sha256_file(path):
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    except Exception as exc:
        eprint("[common] cannot hash %s: %s" % (path, exc))
        return None


def file_bytes(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return None
