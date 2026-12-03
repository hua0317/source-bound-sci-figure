#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Source-preserving SVG edit for figure-revision cases.

Editing an existing vector figure must not silently rewrite the parts the
user did not ask to change. This script applies a JSON edit list to a
source SVG and then PROVES preservation:

  * the XML stays well-formed;
  * every text node NOT targeted by an edit keeps its exact old string;
  * every edit reports how many nodes it touched (0 = error unless the
    edit sets "optional": true);
  * a render preview (PNG and, when possible, PDF) is attempted through
    the first available tool: cairosvg, rsvg-convert, inkscape, soffice;
    if none exists the report says so honestly instead of faking one.

Edits file schema (see templates/edits.example.json):
[
  {"op": "replace_text", "old": "CTRL", "new": "Control",
   "note": "spell out group name"},
  {"op": "set_attr", "target_id": "p0-s0-b1", "attr": "fill",
   "value": "#D55E00"},
  {"op": "remove", "target_id": "legend_1"}
]
"""
import os
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import eprint, file_bytes, now_iso, read_json, \
    sha256_file, write_json

SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)


def iter_text_nodes(root):
    for el in root.iter():
        tag = el.tag.split("}")[-1]
        if tag in ("text", "tspan"):
            yield el


def text_of(el):
    return "".join(el.itertext())


CSS_PROPS = {"fill", "stroke", "stroke-width", "stroke-linejoin",
             "stroke-linecap", "stroke-dasharray", "opacity",
             "fill-opacity", "stroke-opacity", "font-size",
             "font-family", "font-weight", "font-style"}


def set_style_prop(el, prop, value):
    """Set a presentation property the way SVG renderers respect.

    matplotlib writes styling as an inline `style` attribute, which wins
    over plain XML attributes; patch BOTH so the change is visible.
    """
    el.set(prop, value)
    style = el.get("style")
    if style is not None:
        parts = [p.strip() for p in style.split(";") if p.strip()]
        kv, found = [], False
        for p in parts:
            if ":" in p:
                k, v = p.split(":", 1)
                if k.strip() == prop:
                    kv.append("%s: %s" % (prop, value))
                    found = True
                else:
                    kv.append(p)
            else:
                kv.append(p)
        if not found:
            kv.append("%s: %s" % (prop, value))
        el.set("style", "; ".join(kv))


_NORM_CHARS = {"−": "-", "–": "-", "ﬁ": "fi", "ﬂ": "fl",
               "“": '"', "”": '"', "‘": "'", "’": "'"}


def norm_text(s):
    return "".join(_NORM_CHARS.get(c, c) for c in s)


def norm_map(s):
    """Return (normalized string, raw_index per normalized position)."""
    out, idx = [], []
    for i, c in enumerate(s):
        rep = _NORM_CHARS.get(c, c)
        out.append(rep)
        idx.extend([i] * len(rep))
    return "".join(out), idx


def apply_edits(src_path, edits):
    tree = ET.parse(src_path)
    root = tree.getroot()
    before_texts = [text_of(el) for el in iter_text_nodes(root)]
    applied = []
    errors = []
    for ei, ed in enumerate(edits):
        op = ed.get("op")
        n_touch = 0
        if op == "replace_text":
            old, new = ed.get("old"), ed.get("new")
            if old is None or new is None:
                errors.append("edit %d: replace_text needs old and new"
                              % ei)
                continue
            norm_old = None
            for el in iter_text_nodes(root):
                if not el.text:
                    continue
                if old in el.text:
                    el.text = el.text.replace(old, new)
                    n_touch += 1
                    continue
                # fallback: the agent may quote with normalized
                # characters (ligatures, unicode minus) while the SVG
                # holds the raw glyphs - match on normalized form and
                # translate the span back to raw indices
                if norm_old is None:
                    norm_old = norm_text(old)
                nt, nmap = norm_map(el.text)
                pos = nt.find(norm_old) if norm_old else -1
                if pos >= 0 and nt != el.text:
                    start = nmap[pos]
                    end = nmap[pos + len(norm_old) - 1] + 1
                    el.text = el.text[:start] + new + el.text[end:]
                    n_touch += 1
        elif op == "set_attr":
            tid = ed.get("target_id")
            attr, value = ed.get("attr", ""), str(ed.get("value", ""))
            for el in root.iter():
                if el.get("id") == tid:
                    # gid groups wrap the visible element: apply to the
                    # group AND its descendants so e.g. recoloring a bar
                    # (a <path> inside <g id="p0-s1-b2">) actually lands.
                    targets = [el] + [c for c in el.iter() if c is not el]
                    for t in targets:
                        if attr in CSS_PROPS:
                            set_style_prop(t, attr, value)
                        else:
                            t.set(attr, value)
                        n_touch += 1
        elif op == "remove":
            tid = ed.get("target_id")
            for parent in root.iter():
                for child in list(parent):
                    if child.get("id") == tid:
                        parent.remove(child)
                        n_touch += 1
        else:
            errors.append("edit %d: unknown op %r" % (ei, op))
            continue
        if n_touch == 0 and not ed.get("optional"):
            errors.append("edit %d (%s) touched 0 nodes; target missing? "
                          "old=%r target_id=%r"
                          % (ei, op, ed.get("old"), ed.get("target_id")))
        applied.append({"op": op, "nodes_touched": n_touch,
                        "note": ed.get("note", "")})
    return tree, root, before_texts, applied, errors


def render_preview(svg_path, out_png, out_pdf, warnings):
    """Try cairosvg -> rsvg-convert -> inkscape -> soffice. Record tool."""
    try:
        import cairosvg
        cairosvg.svg2png(url=svg_path, write_to=out_png, dpi=300)
        try:
            cairosvg.svg2pdf(url=svg_path, write_to=out_pdf)
        except Exception:
            pass
        return "cairosvg"
    except ImportError:
        pass
    except Exception as exc:
        warnings.append("cairosvg failed: %s" % exc)
    for tool, args in (
        ("rsvg-convert", ["rsvg-convert", "-d", "300", "-p", "300",
                          "-f", "png", "-o", out_png, svg_path]),
        ("inkscape", ["inkscape", svg_path, "--export-type=png",
                      "--export-dpi=300",
                      "--export-filename=%s" % out_png]),
        ("soffice", ["soffice", "--headless", "--convert-to", "png",
                     "--outdir", os.path.dirname(out_png) or ".",
                     svg_path]),
    ):
        exe = shutil.which(tool)
        if not exe:
            continue
        try:
            p = subprocess.run([exe] + args[1:], capture_output=True,
                               timeout=180)
            if p.returncode == 0 and os.path.isfile(out_png):
                return tool
            warnings.append("%s preview failed: %s"
                            % (tool, p.stderr.decode(
                                "utf-8", "replace")[:200]))
        except Exception as exc:
            warnings.append("%s preview error: %s" % (tool, exc))
    warnings.append("no SVG rasterizer available (cairosvg/rsvg-convert/"
                    "inkscape/soffice all unavailable); preview not "
                    "rendered - install one or check the office-renderer "
                    "tool in environment/resources.yaml")
    return None


def main(argv):
    src = edits_path = outdir = None
    for i, a in enumerate(argv):
        if a == "--source" and i + 1 < len(argv):
            src = argv[i + 1]
        elif a == "--edits" and i + 1 < len(argv):
            edits_path = argv[i + 1]
        elif a == "--outdir" and i + 1 < len(argv):
            outdir = argv[i + 1]
    if not (src and edits_path and outdir):
        eprint("usage: python svg_edit.py --source figure.svg --edits "
               "edits.json --outdir /app/output")
        return 2
    edits = read_json(edits_path, default=None)
    if not isinstance(edits, list):
        eprint("[svg_edit] edits file must be a JSON list")
        return 2
    os.makedirs(outdir, exist_ok=True)
    base = os.path.splitext(os.path.basename(src))[0]
    out_svg = os.path.join(outdir, base + ".edited.svg")

    warnings = []
    try:
        tree, root, before_texts, applied, errors = \
            apply_edits(src, edits)
    except Exception as exc:
        eprint("[svg_edit] cannot parse %s: %s" % (src, exc))
        return 2
    tree.write(out_svg, encoding="utf-8", xml_declaration=True)

    after_root = ET.parse(out_svg).getroot()
    after_texts = [text_of(el) for el in iter_text_nodes(after_root)]
    replaced = {e.get("old") for e in edits if e.get("op") == "replace_text"}
    preserved_ok = True
    for t in before_texts:
        if t in after_texts:
            continue
        if any(old and old in t for old in replaced):
            continue  # legitimately edited
        nt = norm_text(t)
        if any(old and norm_text(old) in nt for old in replaced):
            continue  # legitimately edited via normalized matching
        preserved_ok = False
        errors.append("non-target text node changed or lost: %r"
                      % t[:120])
    out_png = os.path.join(outdir, base + ".edited.png")
    out_pdf = os.path.join(outdir, base + ".edited.pdf")
    preview_tool = render_preview(out_svg, out_png, out_pdf, warnings)

    report = {
        "source": os.path.abspath(src),
        "output_svg": out_svg,
        "output_svg_sha256": sha256_file(out_svg),
        "created": now_iso(),
        "edits_applied": applied,
        "preservation_check": {
            "text_nodes_before": len(before_texts),
            "text_nodes_after": len(after_texts),
            "non_target_text_preserved": preserved_ok,
        },
        "preview": {
            "tool": preview_tool,
            "png": out_png if preview_tool else None,
            "png_bytes": file_bytes(out_png) if preview_tool else None,
            "pdf": out_pdf if (preview_tool and os.path.isfile(out_pdf))
                   else None,
        },
        "errors": errors,
        "warnings": warnings,
        "status": "pass" if not errors else "fail",
    }
    rep_path = os.path.join(outdir, base + ".edit_report.json")
    write_json(rep_path, report)
    eprint("[svg_edit] %s: %d edits, preserved=%s, preview=%s -> %s"
           % (base, len(applied), preserved_ok, preview_tool,
              report["status"]))
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
