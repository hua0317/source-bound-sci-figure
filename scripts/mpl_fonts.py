#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CJK-aware font resolution for matplotlib figures.

Generic agents routinely emit charts whose Chinese labels render as tofu
boxes because matplotlib's default DejaVu Sans has no CJK glyphs. This
module builds an ordered font FALLBACK CHAIN (matplotlib >= 3.6 falls back
per glyph across font.sans-serif), and provides a per-character coverage
check against the WHOLE chain so chart_validate.py can fail loudly *before*
a broken figure ships.

Only matplotlib itself is required (it bundles ft2font).
"""
import os

from common import eprint

# Preference order inside each group; Linux evaluation images usually ship
# Noto CJK, Windows dev machines ship Microsoft YaHei / SimHei.
CJK_PREFERENCE = [
    "Noto Sans CJK SC", "Noto Sans CJK JP", "Noto Sans CJK TC",
    "Source Han Sans SC", "Source Han Sans CN", "Source Han Sans",
    "WenQuanYi Zen Hei", "WenQuanYi Micro Hei",
    "Microsoft YaHei", "SimHei", "SimSun", "PingFang SC",
    "Arial Unicode MS",
]
LATIN_PREFERENCE = ["Arial", "Helvetica", "Liberation Sans", "DejaVu Sans"]


def _font_manager():
    import matplotlib.font_manager as fm
    return fm


def available_families():
    """{family_name: font_file_path} for everything matplotlib can see."""
    fm = _font_manager()
    fams = {}
    for f in fm.fontManager.ttflist:
        fams.setdefault(f.name, f.fname)
    return fams


def resolve(cjk=True, prefer=None, pin=False):
    """Build the ordered fallback chain of installed fonts.

    Returns {"family": <first family>, "path": <its file>,
             "chain": [{"family":..., "path":...}, ...],
             "fallbacks": [family names after the first]}.
    With cjk=True the CJK group leads so Chinese labels never fall through
    to a Latin-only default. pin=True restricts the chain to exactly
    `prefer` (used by the regression suite to force a CJK-less font).
    """
    fams = available_families()
    groups = ([CJK_PREFERENCE, LATIN_PREFERENCE] if cjk
              else [LATIN_PREFERENCE, CJK_PREFERENCE])
    order = list(prefer or [])
    if pin:
        if not order:
            order = ["DejaVu Sans"]
    else:
        for g in groups:
            order += g
        order.append("DejaVu Sans")  # matplotlib always bundles this one
    chain, seen = [], set()
    for name in order:
        if name in fams and name not in seen:
            chain.append({"family": name, "path": fams[name]})
            seen.add(name)
    if not chain:
        chain = [{"family": "sans-serif", "path": None}]
    info = {"family": chain[0]["family"], "path": chain[0]["path"],
            "chain": chain,
            "fallbacks": [c["family"] for c in chain[1:7]]}
    eprint("[fonts] chain: %s" % " > ".join(c["family"] for c in chain))
    return info


def apply_cjk_rcparams(cjk=True, prefer=None, pin=False):
    """Set matplotlib rcParams for editable-text SVG + CJK-safe rendering.

    svg.fonttype='none' keeps text as real <text> elements (the figure
    stays editable in Inkscape/Illustrator); pdf.fonttype=42 embeds
    TrueType so the vector PDF prints correctly everywhere.
    """
    import matplotlib
    info = resolve(cjk=cjk, prefer=prefer, pin=pin)
    matplotlib.rcParams["font.sans-serif"] = [c["family"]
                                              for c in info["chain"]]
    matplotlib.rcParams["font.family"] = "sans-serif"
    matplotlib.rcParams["axes.unicode_minus"] = False
    matplotlib.rcParams["svg.fonttype"] = "none"
    matplotlib.rcParams["pdf.fonttype"] = 42
    matplotlib.rcParams["ps.fonttype"] = 42
    return info


def char_covered(font_path, ch):
    """True when the font file actually contains a glyph for ch."""
    if not font_path or not os.path.isfile(font_path):
        return False
    try:
        from matplotlib.ft2font import FT2Font
        face = FT2Font(font_path)
        return face.get_char_index(ord(ch)) != 0
    except Exception:
        return False


def coverage_report(strings, font_paths):
    """{char: count} of non-ASCII characters covered by NO font in the
    chain. Everything from U+00A0 up is checked — Latin-1 (µ, ±, ×),
    Greek (α, β, Δ), general punctuation, CJK, fullwidth forms — because
    all of these realistically turn into tofu in scientific labels.
    font_paths: list of file paths (None entries skipped)."""
    paths = [p for p in (font_paths or []) if p]
    missing = {}
    for s in strings:
        for ch in s:
            if ord(ch) < 0x00A0:
                continue
            if not any(char_covered(p, ch) for p in paths):
                missing[ch] = missing.get(ch, 0) + 1
    return missing
