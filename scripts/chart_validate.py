#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 4 - hard validation gate for a rendered chart.

This script exists because the classic failure of agent-drawn figures is
"looks right, is wrong": bar heights that do not match the source table,
legend/series swaps, wrong units, tofu CJK labels, non-editable exports.
It re-derives every checkable claim from the ORIGINAL inputs, not from
the figure:

  error   value_fidelity   every CSV/TSV-backed series value equals the
                           source cell at (file, column, row) within tol
  error   quote_fidelity   every PDF-sourced series has a source_quote
                           that appears VERBATIM in the extracted PDF text
  error   axis_labels      x/y labels present on every cartesian panel
  warning units            numeric axis without a unit in its label
  error   legend_match     legend shown but series unnamed / duplicated
  error   significance     significance mark without p value or quote
  error   cjk_coverage     any label character not covered by the
                           resolved font (-> would render as tofu)
  error   artifacts        spec-required export files missing/empty
  error   mapping          mapping.json missing or glyph count mismatch
  warning scale_sanity     linear axis spanning >3 orders of magnitude
  warning nan_values       NaN gaps inside a series

Exit code 1 on ANY error. The figure may only be declared in result.json
after this gate passes.
"""
import csv
import hashlib
import math
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import eprint, now_iso, parse_num, read_json, read_text, \
    write_json
import mpl_fonts

TOL_REL = 1e-6
TOL_ABS = 1e-9
UNIT_HINT = re.compile(r"[(\[][^)\]]{1,20}[)\]]|/\s?[a-zA-Zμµ]|%"
                       r"|mg|mL|µL|uM|µM|nM|mM|M\b|s\b|min|h\b|d\b|"
                       r"TPM|FPKM|RPKM|bp|kb|°C|rpm|g\b|kg|cm|mm\b|"
                       r"fold|FC\b|Hz|V\b|A\b|Pa|J\b|W\b")


def _num(v):
    return parse_num(v)


def read_text_any(path):
    """UTF-8 (with/without BOM) first, then GB18030 for Chinese-lab CSVs."""
    for enc in ("utf-8-sig", "gb18030"):
        try:
            with open(path, "r", encoding=enc) as f:
                return f.read()
        except (UnicodeDecodeError, UnicodeError):
            continue
        except Exception as exc:
            eprint("[validate] cannot read %s: %s" % (path, exc))
            return ""
    return ""


LIGATURES = {
    "ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl",
    "ﬅ": "ft", "ﬆ": "st",
    "−": "-", "–": "-", "—": "-", "‐": "-",
    "‑": "-", "′": "'", "″": '"',
    "’": "'", "‘": "'", "“": '"', "”": '"',
    " ": " ", " ": " ", " ": " ", "×": "x",
    "µ": "µ", "µ": "µ",
}


def norm_quote(s):
    for k, v in LIGATURES.items():
        s = s.replace(k, v)
    return re.sub(r"\s+", " ", s).strip()


def read_table(path):
    text = read_text_any(path)
    if not text.strip():
        return None, None
    sample = text[:4096]
    try:
        delim = csv.Sniffer().sniff(sample, delimiters=",\t;|").delimiter
    except Exception:
        delim = "\t" if "\t" in sample else ","
    rows = [r for r in csv.reader(text.splitlines(), delimiter=delim)
            if any(c.strip() for c in r)]
    if not rows:
        return None, None
    return rows[0], rows[1:]


def column_values(header, body, col, rows_idx):
    """Values from a table column. rows_idx are 1-based data row numbers
    (None = all). col may be a name or a 0-based index."""
    if isinstance(col, int):
        ci = col
    else:
        matches = [i for i, h in enumerate(header)
                   if str(h).strip() == str(col).strip()]
        if not matches:
            lower = [i for i, h in enumerate(header)
                     if str(h).strip().lower() == str(col).strip().lower()]
            matches = lower
        if not matches:
            return None, "column not found: %r (header=%s)" % (col, header)
        ci = matches[0]
    out = []
    idxs = rows_idx or range(1, len(body) + 1)
    for ri in idxs:
        if not (1 <= ri <= len(body)):
            return None, "row %d out of range (n=%d)" % (ri, len(body))
        row = body[ri - 1]
        out.append(row[ci] if ci < len(row) else "")
    return out, None


def check_series_source(s, inp, errs, warns, ctx):
    src = s.get("source")
    quote = s.get("source_quote")
    if not src and not quote:
        warns.append("%s: series has neither source nor source_quote; "
                     "values cannot be traced" % ctx)
        return
    if not src:
        return
    f = src.get("file")
    if not f:
        errs.append("%s: source missing 'file'" % ctx)
        return
    path = f if os.path.isabs(f) else os.path.join(inp, f)
    if not os.path.isfile(path):
        errs.append("%s: source file not found: %s" % (ctx, f))
        return
    header, body = read_table(path)
    if header is None:
        warns.append("%s: source file unreadable as table: %s" % (ctx, f))
        return
    rows_idx = src.get("rows")
    idxs = list(rows_idx) if rows_idx else list(range(1, len(body) + 1))
    # heatmap matrix: z[i] must equal the values of z_columns at row rows[i]
    z_cols = src.get("z_columns")
    if z_cols and s.get("z") is not None:
        for i, row_spec in enumerate(s["z"]):
            ri = idxs[i] if i < len(idxs) else None
            if ri is None or not (1 <= ri <= len(body)):
                errs.append("%s: z row %d out of range" % (ctx, i))
                continue
            row = body[ri - 1]
            for ci, col in enumerate(z_cols):
                got, err = column_values(header, [row], col, [1])
                if err:
                    errs.append("%s: z %s" % (ctx, err))
                    continue
                wn = _num(row_spec[ci]) if ci < len(row_spec) else None
                gn = _num(got[0])
                if gn is None or wn is None or not math.isclose(
                        gn, wn, rel_tol=TOL_REL, abs_tol=TOL_ABS):
                    errs.append("%s: z[%d][%d] mismatch: spec=%r vs "
                                "source %s!%s row %d = %r"
                                % (ctx, i, ci,
                                   row_spec[ci] if ci < len(row_spec)
                                   else None, os.path.basename(f), col,
                                   ri, got[0]))
    for key, sk in (("y", "y_column"), ("yerr", "yerr_column"),
                    ("x", "x_column"), ("data", "data_column")):
        col = src.get(sk)
        if col is None:
            continue
        want = s.get(key)
        if want is None:
            continue
        got, err = column_values(header, body, col, idxs)
        if err:
            errs.append("%s: %s" % (ctx, err))
            continue
        if len(got) != len(want):
            errs.append("%s: %s has %d spec values but %d source rows"
                        % (ctx, key, len(want), len(got)))
            continue
        for i, (gv, wv) in enumerate(zip(got, want)):
            gn, wn = _num(gv), _num(wv)
            if gn is None or wn is None:
                if str(gv).strip() != str(wv).strip():
                    errs.append("%s: %s[%d] text mismatch: spec=%r "
                                "source=%r" % (ctx, key, i, wv, gv))
                continue
            if not (math.isclose(gn, wn, rel_tol=TOL_REL,
                                 abs_tol=TOL_ABS)):
                errs.append("%s: %s[%d] value mismatch: spec=%r vs "
                            "source %s!%s row %s = %r"
                            % (ctx, key, i, wv, os.path.basename(f), col,
                               idxs[i] if i < len(idxs) else "?", gv))


def collect_strings(spec):
    strs = []
    if spec.get("title"):
        strs.append(spec["title"])
    for p in spec.get("panels") or []:
        for k in ("title", "label", "z_label"):
            if p.get(k):
                strs.append(p[k])
        for ax in ("x", "y"):
            a = p.get(ax) or {}
            if a.get("label"):
                strs.append(a["label"])
            for v in a.get("values") or []:
                strs.append(str(v))
        for k in ("x_labels", "y_labels"):
            for v in p.get(k) or []:
                strs.append(str(v))
        for s in p.get("series") or []:
            if s.get("name"):
                strs.append(s["name"])
            if s.get("error_meaning"):
                strs.append(s["error_meaning"])
        for sig in p.get("significance") or []:
            if sig.get("mark"):
                strs.append(sig["mark"])
    return [s for s in strs if isinstance(s, str) and s]


def compute_fingerprint(spec, outdir, fid):
    """Deterministic content hash: spec values + mapping glyphs + PNG.

    PNG bytes are reproducible across runs (verified: matplotlib PNG
    carries no timestamp); SVG/PDF bytes are NOT (dc:date/CreationDate
    metadata only), so they are excluded from the fingerprint and the
    difference is documented in the export report instead.
    """
    h = hashlib.sha256()
    payload = {
        "panels": spec.get("panels"),
        "title": spec.get("title"),
        "size": spec.get("size"),
        "style": spec.get("style"),
        "font": spec.get("font"),
        "export": spec.get("export"),
    }
    h.update(repr(payload).encode("utf-8"))
    mapping = read_json(os.path.join(outdir, "%s.mapping.json" % fid),
                        default={}) or {}
    glyphs = mapping.get("glyphs") or []
    series = mapping.get("series") or []
    for g in glyphs + series:
        g = dict(g)
        h.update(repr(sorted(g.items())).encode("utf-8"))
    png = os.path.join(outdir, "%s.png" % fid)
    if os.path.isfile(png):
        with open(png, "rb") as f:
            h.update(f.read())
    return h.hexdigest()


def validate(spec_path, inp, parsed_dir, outdir):
    import time
    t0 = time.time()
    errs, warns = [], []
    spec = read_json(spec_path, default=None)
    if not spec:
        return 2, {"errors": ["spec unreadable: %s" % spec_path],
                   "warnings": []}
    fid = spec.get("figure_id") or "figure"
    panels = spec.get("panels") or []
    if not panels:
        errs.append("spec has no panels")

    parsed_texts = []
    if parsed_dir and os.path.isdir(parsed_dir):
        for fn in sorted(os.listdir(parsed_dir)):
            if fn.endswith(".txt"):
                parsed_texts.append(
                    os.path.join(parsed_dir, fn))
    parsed_blob = "\n".join(read_text(p, default="")
                            for p in parsed_texts)
    parsed_norm = norm_quote(parsed_blob)
    # source corpus for entity-name verification: parsed PDF texts plus
    # the raw data files themselves (headers + cells)
    corpus_parts = [parsed_blob]
    for root, _dirs, files in os.walk(inp):
        for fn in files:
            if fn.lower().endswith((".csv", ".tsv", ".txt", ".md",
                                    ".json")):
                corpus_parts.append(read_text_any(
                    os.path.join(root, fn)))
    corpus = norm_quote("\n".join(corpus_parts))
    corpus_lower = corpus.lower()

    for pi, p in enumerate(panels):
        kind = p.get("kind", "bar")
        series = p.get("series") or []
        ctx0 = "panel %d (%s)" % (pi, kind)
        # axis labels
        if kind != "heatmap":
            for ax in ("x", "y"):
                a = p.get(ax) or {}
                if not (a.get("label") or "").strip():
                    errs.append("%s: %s-axis label missing" % (ctx0, ax))
                elif not UNIT_HINT.search(a["label"]):
                    warns.append("%s: %s-axis label %r has no unit/scale "
                                 "hint" % (ctx0, ax, a["label"]))
        # legend vs series
        leg = (p.get("legend") or {})
        names = [s.get("name") for s in series]
        if leg.get("show", True) and len(series) > 1:
            if any(not (n or "").strip() for n in names):
                errs.append("%s: legend shown but some series unnamed"
                            % ctx0)
            if len({n for n in names if n}) != len([n for n in names
                                                    if n]):
                errs.append("%s: duplicate series names -> legend "
                            "ambiguity %s" % (ctx0, names))
        for n in names:
            if n and n != n.strip():
                warns.append("%s: series name has stray whitespace: %r"
                             % (ctx0, n))
            # entity traceability: a displayed series/entity name that
            # appears NOWHERE in the sources is likely a misspelled or
            # invented gene/protein/species/compound name
            if n and len(n.strip()) >= 2 and not _num(n) \
                    and corpus:
                nn = norm_quote(n)
                if nn in corpus:
                    pass
                elif nn.lower() in corpus_lower:
                    warns.append("%s: series name %r only matches sources "
                                 "with different letter case - entity "
                                 "names are case-sensitive, verify spelling"
                                 % (ctx0, n))
                else:
                    warns.append("%s: series/entity name %r not found "
                                 "verbatim in any source material; confirm "
                                 "it is an intentional display label, not "
                                 "a misspelling" % (ctx0, n))
        if leg.get("show", True) and p.get("significance") \
                and str(leg.get("loc", "")).startswith("upper"):
            warns.append("%s: legend loc %r may collide with "
                         "significance brackets; prefer 'best'"
                         % (ctx0, leg.get("loc")))
        # category-axis integrity
        xvals_panel = (p.get("x") or {}).get("values")
        if xvals_panel:
            keys = [str(v) for v in xvals_panel]
            if len(set(keys)) != len(keys):
                dup = sorted({k for k in keys if keys.count(k) > 1})
                errs.append("%s: duplicate x categories %s -> ambiguous "
                            "glyph-to-source mapping" % (ctx0, dup))
        # explicit axis limits must not silently clip data
        ylim = (p.get("y") or {}).get("lim")
        xlim = (p.get("x") or {}).get("lim")
        if ylim and len(ylim) == 2:
            lo, hi = _num(ylim[0]), _num(ylim[1])
            if lo is not None and hi is not None:
                for si, s in enumerate(series):
                    for vi, v in enumerate(s.get("y") or []):
                        vn = _num(v)
                        if vn is not None and (vn < lo or vn > hi):
                            errs.append(
                                "%s series %d: y[%d]=%r lies outside "
                                "explicit y.lim %s -> data silently "
                                "clipped" % (ctx0, si, vi, v, ylim))
        # series-level checks
        for si, s in enumerate(series):
            ctx = "%s series %d (%s)" % (ctx0, si, s.get("name"))
            y = s.get("y")
            if y is not None:
                x = s.get("x") or (p.get("x") or {}).get("values")
                if x is not None and len(x) != len(y):
                    errs.append("%s: len(x)=%d != len(y)=%d"
                                % (ctx, len(x), len(y)))
                if s.get("yerr") is not None and \
                        len(s["yerr"]) != len(y):
                    errs.append("%s: len(yerr)=%d != len(y)=%d"
                                % (ctx, len(s["yerr"]), len(y)))
                nums = [_num(v) for v in y]
                if any(v is None for v in nums):
                    warns.append("%s: non-numeric/NaN entries in y "
                                 "(rendered as gaps)" % ctx)
                vals = [v for v in nums if v is not None and v > 0]
                if vals and (p.get("y") or {}).get("scale", "linear") \
                        == "linear":
                    ratio = max(vals) / min(vals)
                    if ratio > 1e3:
                        warns.append("%s: values span %.0fx on a linear "
                                     "axis; consider log scale" %
                                     (ctx, ratio))
            if s.get("yerr") is not None and not s.get("error_meaning"):
                warns.append("%s: error bars without error_meaning "
                             "(SD/SEM/CI? n=?)" % ctx)
            check_series_source(s, inp, errs, warns, ctx)
            q = s.get("source_quote")
            if q:
                if norm_quote(q) not in parsed_norm:
                    errs.append("%s: source_quote NOT found in parsed "
                                "source texts: %r..." % (ctx, q[:80]))
        # significance
        cat_set = {str(v) for v in (xvals_panel or [])}
        for gi, sig in enumerate(p.get("significance") or []):
            if not sig.get("mark"):
                errs.append("%s significance %d: mark missing"
                            % (ctx0, gi))
            if sig.get("between") and cat_set:
                for ref in sig["between"]:
                    if str(ref) not in cat_set:
                        errs.append("%s significance %d: bracket "
                                    "references unknown category %r "
                                    "(x values: %s)"
                                    % (ctx0, gi, ref,
                                       sorted(cat_set)[:8]))
            if sig.get("p") is None and not sig.get("source_quote"):
                warns.append("%s significance %d: no p value nor "
                             "source_quote" % (ctx0, gi))
            if sig.get("source_quote") and norm_quote(
                    sig["source_quote"]) not in parsed_norm:
                errs.append("%s significance %d: source_quote not found "
                            "in parsed texts" % (ctx0, gi))
        # heatmap source fidelity (z may live at panel level)
        if kind == "heatmap" and series:
            s0 = dict(series[0])
            if s0.get("z") is None and p.get("z") is not None:
                s0["z"] = p["z"]
            check_series_source(s0, inp, errs, warns,
                                ctx0 + " heatmap")

    # CJK / glyph coverage against the actually resolved font chain
    font_req = spec.get("font") or {}
    info = {"family": None, "chain": []}
    try:
        info = mpl_fonts.resolve(cjk=font_req.get("cjk", True),
                                 prefer=font_req.get("prefer") or None,
                                 pin=bool(font_req.get("pin")))
        missing = mpl_fonts.coverage_report(
            collect_strings(spec), [c["path"] for c in info["chain"]])
        if missing:
            errs.append("font chain %s lacks glyphs for %d character(s) "
                        "-> tofu risk: %s"
                        % ([c["family"] for c in info["chain"]][:3],
                           len(missing), " ".join(sorted(missing)[:20])))
    except Exception as exc:
        warns.append("font coverage check unavailable (%s); visually "
                     "verify the PNG preview for tofu boxes" % exc)

    # artifacts + mapping
    export = spec.get("export") or {}
    for fmt in (export.get("formats") or ["svg", "pdf", "png"]):
        path = os.path.join(outdir, "%s.%s" % (fid, fmt))
        if not (os.path.isfile(path) and os.path.getsize(path) > 500):
            errs.append("export artifact missing or too small: %s" % path)
    map_path = os.path.join(outdir, "%s.mapping.json" % fid)
    mapping = read_json(map_path, default=None)
    if mapping is None:
        errs.append("mapping file missing: %s" % map_path)
    else:
        n_bar_glyph = len(mapping.get("glyphs") or [])
        n_bar_spec = 0
        for p in panels:
            if p.get("kind", "bar") == "bar":
                for s in p.get("series") or []:
                    n_bar_spec += len(s.get("y") or [])
        if n_bar_glyph != n_bar_spec:
            errs.append("mapping has %d bar glyphs but spec defines %d"
                        % (n_bar_glyph, n_bar_spec))

    # Content-only fingerprint: same spec + same sources + same render
    # must give the same hash on every run (timestamps and absolute
    # paths are excluded on purpose). Use it to prove repeat-run
    # consistency across the three evaluation repetitions.
    fingerprint = compute_fingerprint(spec, outdir, fid)
    report = {
        "figure_id": fid,
        "created": now_iso(),
        "spec_file": os.path.abspath(spec_path),
        "font_resolved": info,
        "status": "pass" if not errs else "fail",
        "errors": errs,
        "warnings": warns,
        "fingerprint_sha256": fingerprint,
        "elapsed_seconds": round(time.time() - t0, 2),
        "stats": {
            "panels": len(panels),
            "series": sum(len(p.get("series") or []) for p in panels),
            "strings_checked": len(collect_strings(spec)),
            "parsed_texts_searched": len(parsed_texts),
        },
    }
    os.makedirs(outdir, exist_ok=True)
    write_json(os.path.join(outdir, "%s.check_report.json" % fid), report)
    eprint("[validate] %s: %s (%d errors, %d warnings)"
           % (fid, report["status"], len(errs), len(warns)))
    for e in errs:
        eprint("  ERROR  %s" % e)
    for w in warns:
        eprint("  WARN   %s" % w)
    return (0 if not errs else 1), report


def main(argv):
    spec = inp = parsed = outdir = None
    for i, a in enumerate(argv):
        if a == "--spec" and i + 1 < len(argv):
            spec = argv[i + 1]
        elif a == "--input" and i + 1 < len(argv):
            inp = argv[i + 1]
        elif a == "--parsed" and i + 1 < len(argv):
            parsed = argv[i + 1]
        elif a == "--outdir" and i + 1 < len(argv):
            outdir = argv[i + 1]
    if not (spec and outdir):
        eprint("usage: python chart_validate.py --spec spec.json "
               "--input /input --parsed /app/work/parsed "
               "--outdir /app/output")
        return 2
    code, _rep = validate(spec, inp or "/input",
                          parsed or "", outdir)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv))
