#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Environment capability probe - run once at the start of a case.

Reports which optional backends this machine actually has, so the agent
can pick the right path up front instead of discovering gaps mid-run
(e.g. no pdftoppm -> skip page-preview expectations; no CJK font ->
plan label wording; no cairosvg/rsvg/inkscape/soffice -> SVG edit
previews will be reported as unavailable, honestly).

Writes <out>/env.json and prints a one-line summary per capability.
"""
import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import eprint, now_iso, write_json


def which(tool):
    return shutil.which(tool)


def mod_version(name):
    try:
        mod = __import__(name)
        return getattr(mod, "__version__", "present")
    except Exception:
        return None


def probe(out_path):
    info = {"created": now_iso(), "python": sys.version.split()[0]}
    info["modules"] = {m: mod_version(m) for m in
                       ("matplotlib", "numpy", "pandas", "fitz",
                        "pypdf", "cairosvg", "openpyxl", "PIL")}
    info["tools"] = {t: bool(which(t)) for t in
                     ("pdftotext", "pdftoppm", "pdfinfo", "pdftocairo",
                      "rsvg-convert", "inkscape", "soffice", "fc-list")}
    fonts = {"checked": False}
    try:
        import mpl_fonts
        chain = mpl_fonts.resolve(cjk=True)
        fonts = {
            "checked": True,
            "chain": [c["family"] for c in chain["chain"]],
            "cjk_available": any(
                k in " ".join(c["family"] for c in chain["chain"])
                for k in ("CJK", "Han", "WenQuanYi", "YaHei", "SimHei",
                          "SimSun", "PingFang", "Unicode")),
        }
    except Exception as exc:
        fonts["error"] = str(exc)
    info["fonts"] = fonts

    # derived advice for the agent
    advice = []
    if not info["modules"].get("matplotlib"):
        advice.append("matplotlib MISSING: chart_render/chart_validate "
                      "cannot run; record honest failure in result.json")
    if not info["tools"].get("pdftotext") and not (
            info["modules"].get("fitz") or info["modules"].get("pypdf")):
        advice.append("no PDF text backend: scanned/image PDFs need the "
                      "OCR tool from environment/resources.yaml")
    if not info["tools"].get("pdftoppm"):
        advice.append("no pdftoppm: PDF page previews unavailable")
    if not any(info["tools"].get(t) for t in
               ("rsvg-convert", "inkscape", "soffice")) \
            and not info["modules"].get("cairosvg"):
        advice.append("no SVG rasterizer: svg_edit previews will be "
                      "reported as unavailable (honest, not an error)")
    if fonts.get("checked") and not fonts.get("cjk_available"):
        advice.append("no CJK font detected: Chinese labels will tofu; "
                      "keep labels English or install fonts via "
                      "font-discovery tooling")
    info["advice"] = advice
    write_json(out_path, info)
    eprint("[env] python=%s matplotlib=%s pandas=%s poppler=%s "
           "cjk_font=%s svg_raster=%s -> %s"
           % (info["python"], info["modules"].get("matplotlib"),
              info["modules"].get("pandas"),
              info["tools"].get("pdftotext"),
              fonts.get("cjk_available"),
              info["modules"].get("cairosvg") or any(
                  info["tools"].get(t)
                  for t in ("rsvg-convert", "inkscape", "soffice")),
              out_path))
    for a in advice:
        eprint("[env] NOTE: %s" % a)
    return info


def main(argv):
    out = "/app/work/env.json"
    for i, a in enumerate(argv):
        if a == "--out" and i + 1 < len(argv):
            out = argv[i + 1]
    probe(out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
