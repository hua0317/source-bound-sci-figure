#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 3 - render a declarative chart spec into publication artifacts.

Input : a chart spec JSON (see templates/chart_spec.example.json). Every
        series carries the VALUES the agent transcribed plus a `source`
        record (file + columns + rows, or a verbatim source_quote for
        PDF-sourced numbers). The spec is the single source of truth.

Output (per figure, into --outdir):
  <figure_id>.svg        editable vector text (svg.fonttype=none), artists
                         carry semantic gids (p0-s1-b3 = panel/series/bar)
  <figure_id>.pdf        vector PDF, TrueType embedded (fonttype 42)
  <figure_id>.png        raster at spec dpi (default 300), RGB
  <figure_id>.mapping.json     glyph -> value -> source cell/quote
  <figure_id>.export_report.json  size, dpi, fonts, sha256, warnings

The renderer is deliberately dumb: it draws exactly the numbers in the
spec and records where each one came from. Checking those numbers against
the original files is chart_validate.py's job (separation of concerns).
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import eprint, file_bytes, now_iso, read_json, sha256_file, \
    write_json
import mpl_fonts

SK_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

PALETTES = {
    # Okabe-Ito: colorblind-safe, the safe default for journals.
    "okabe_ito": ["#E69F00", "#56B4E9", "#009E73", "#F0E442",
                  "#0072B2", "#D55E00", "#CC79A7", "#000000"],
    "category10": ["#1f77b4", "#ff7f0e", "#2ca02c", "#d62728",
                   "#9467bd", "#8c564b", "#e377c2", "#7f7f7f",
                   "#bcbd22", "#17becf"],
    "grayscale": ["#252525", "#636363", "#969696", "#bdbdbd",
                  "#d9d9d9", "#525252", "#737373", "#000000"],
}


def load_style(spec):
    presets = read_json(os.path.join(SK_ROOT, "templates",
                                     "style_presets.json"), default={}) or {}
    style = dict(presets.get("default") or {})
    req = spec.get("style")
    if isinstance(req, str):
        style.update(presets.get(req) or {})
    elif isinstance(req, dict):
        style.update(req)
    return style


def fnum(v):
    """Coerce spec value to float; None/empty/unparseable -> nan
    (plotted as gap). Tolerates "12.5%", "1,234", unicode minus."""
    from common import parse_num
    x = parse_num(v)
    return x if x is not None else float("nan")


def fnum_or(v, default):
    """fnum with a real fallback (nan is truthy, so `fnum(v) or d` is
    a bug: an explicit null in the spec would yield nan, not d)."""
    x = fnum(v)
    return x if not math.isnan(x) else default


def flist(values):
    return [fnum(v) for v in (values or [])]


def is_categorical(x_values, x_spec=None):
    """Categorical when the spec says so, or when any value is a JSON
    string (numeric-looking strings like "0","6","12" are categories the
    agent chose to quote; true numbers stay a continuous axis)."""
    if x_spec and x_spec.get("type") in ("category", "number"):
        return x_spec["type"] == "category"
    for v in x_values or []:
        if isinstance(v, str):
            return True
    return False


def significance_bracket(ax, sig, cat_pos, y_max, y_span, warnings,
                         fontsize):
    """Draw a significance bracket between two x positions."""
    try:
        if "between" in sig:
            a, b = sig["between"]
            x1 = cat_pos.get(a, a) if cat_pos else a
            x2 = cat_pos.get(b, b) if cat_pos else b
            x1, x2 = float(x1), float(x2)
        else:
            x1, x2 = float(sig["x1"]), float(sig["x2"])
        y = fnum_or(sig.get("y"), y_max + 0.06 * y_span)
        h = 0.02 * y_span
        ax.plot([x1, x1, x2, x2], [y, y + h, y + h, y],
                color="black", linewidth=0.8, clip_on=False)
        ax.text((x1 + x2) / 2.0, y + h, sig.get("mark", "*"),
                ha="center", va="bottom", fontsize=fontsize)
        return y + 2 * h
    except Exception as exc:
        warnings.append("significance bracket skipped (%s): %s"
                        % (sig, exc))
        return y_max


def write_caption(spec, outdir, figure_id):
    """Assemble a caption DRAFT from the spec so the figure legend text
    (样本量、误差线含义、显著性、数据来源) cannot drift from what is
    actually plotted. Agent reviews/edits it; keep it next to the figure.
    """
    lines = []
    if spec.get("title"):
        lines.append("**%s**" % spec["title"])
        lines.append("")
    for p in spec.get("panels") or []:
        seg = []
        head = []
        if p.get("label"):
            head.append("(%s)" % p["label"])
        head.append({"bar": "Bar chart", "line": "Line chart",
                     "scatter": "Scatter plot", "box": "Box plot",
                     "heatmap": "Heatmap"}.get(p.get("kind", "bar"),
                                               p.get("kind", "plot")))
        if p.get("title"):
            head.append("of %s" % p["title"])
        seg.append(" ".join(head) + ".")
        xs, ys = p.get("x") or {}, p.get("y") or {}
        if xs.get("label") or ys.get("label"):
            seg.append("Axes: %s vs %s." % (ys.get("label", "?"),
                                            xs.get("label", "?")))
        for s in p.get("series") or []:
            part = s.get("name") or "series"
            if s.get("data"):
                part += " (n=%d)" % len(s["data"])
            if s.get("error_meaning"):
                part += ", error bars: %s" % s["error_meaning"]
            src = s.get("source") or {}
            if src.get("file"):
                cols = [src.get(k) for k in
                        ("y_column", "yerr_column", "x_column",
                         "data_column") if src.get(k)]
                part += " [data: %s%s%s]" % (
                    src["file"],
                    " columns " + ",".join(cols) if cols else "",
                    " rows " + ",".join(str(r) for r in src["rows"])
                    if src.get("rows") else "")
            seg.append(part + ".")
        for sig in p.get("significance") or []:
            st = "Significance %s" % sig.get("mark", "")
            if sig.get("between"):
                st += " between %s" % " vs ".join(
                    str(v) for v in sig["between"])
            if sig.get("p") is not None:
                st += " (p=%s)" % sig["p"]
            seg.append(st + ".")
        lines.append(" ".join(seg))
        lines.append("")
    lines.append("Values were transcribed from the cited source files/"
                 "quotes and machine-verified against them "
                 "(see %s.check_report.json)." % figure_id)
    from common import write_text
    path = os.path.join(outdir, "%s.caption.md" % figure_id)
    write_text(path, "\n".join(lines))
    return path


def render(spec_path, outdir):
    import time
    t0 = time.time()
    spec = read_json(spec_path, default=None)
    if not spec:
        eprint("[render] cannot read spec: %s" % spec_path)
        return 2, None
    figure_id = spec.get("figure_id") or "figure"
    warnings = []

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    style = load_style(spec)
    font_req = spec.get("font") or {}
    font_info = mpl_fonts.apply_cjk_rcparams(
        cjk=font_req.get("cjk", True),
        prefer=font_req.get("prefer") or None,
        pin=bool(font_req.get("pin")))
    base_size = fnum_or(font_req.get("size_pt"),
                        fnum_or(style.get("font_size_pt"), 8.0))
    matplotlib.rcParams.update({
        "font.size": base_size,
        "axes.linewidth": fnum_or(style.get("axis_width_pt"), 0.8),
        "lines.linewidth": fnum_or(style.get("line_width_pt"), 1.2),
        "xtick.labelsize": base_size - 1,
        "ytick.labelsize": base_size - 1,
        "legend.fontsize": base_size - 1,
        "axes.titlesize": base_size,
        "axes.labelsize": base_size,
    })
    palette = PALETTES.get(style.get("palette", "okabe_ito"),
                           PALETTES["okabe_ito"])

    size = spec.get("size") or {}
    w_mm = fnum_or(size.get("width_mm"), 89.0)
    h_mm = fnum_or(size.get("height_mm"), 70.0)
    panels = spec.get("panels") or []
    if not panels:
        eprint("[render] spec has no panels")
        return 2, None
    grid = spec.get("grid") or {}
    n = len(panels)
    ncol = int(grid.get("ncol") or (2 if n > 1 else 1))
    nrow = int(grid.get("nrow") or math.ceil(n / ncol))

    fig, axes = plt.subplots(nrow, ncol,
                             figsize=(w_mm / 25.4, h_mm / 25.4),
                             constrained_layout=True, squeeze=False)
    mapping = {"figure_id": figure_id, "created": now_iso(),
               "spec_file": os.path.abspath(spec_path), "glyphs": [],
               "series": []}

    for pi, panel in enumerate(panels):
        ax = axes.flat[pi]
        kind = panel.get("kind", "bar")
        series = panel.get("series") or []
        xvals = (panel.get("x") or {}).get("values")
        cat = is_categorical(xvals, panel.get("x")) if xvals else any(
            is_categorical(s.get("x"), panel.get("x"))
            for s in series if s.get("x"))
        cat_pos = {}
        if cat:
            labels = xvals or (series[0].get("x") if series else [])
            cat_pos = {str(v): i for i, v in enumerate(labels or [])}

        ymax_seen, ymin_seen = float("-inf"), float("inf")

        if kind == "heatmap":
            z = panel.get("z") or (series[0].get("z") if series else None)
            if z is None:
                warnings.append("panel %d heatmap has no z matrix" % pi)
                continue
            zf = [[fnum(v) for v in row] for row in z]
            im = ax.imshow(zf, aspect="auto",
                           cmap=panel.get("cmap", "viridis"))
            ax.set_xticks(range(len(panel.get("x_labels") or [])))
            ax.set_xticklabels(panel.get("x_labels") or [], rotation=45,
                               ha="right")
            ax.set_yticks(range(len(panel.get("y_labels") or [])))
            ax.set_yticklabels(panel.get("y_labels") or [])
            cb = fig.colorbar(im, ax=ax)
            if panel.get("z_label"):
                cb.set_label(panel["z_label"])
            mapping["series"].append({
                "panel": pi, "kind": kind,
                "shape": [len(zf), len(zf[0]) if zf else 0],
                "source": (series[0].get("source") if series else None),
                "source_quote": (series[0].get("source_quote")
                                 if series else None)})
        elif kind == "box":
            data = [flist(s.get("data")) for s in series]
            labels = [s.get("name", "g%d" % i)
                      for i, s in enumerate(series)]
            try:  # matplotlib >= 3.9 renamed labels -> tick_labels
                bp = ax.boxplot(data, tick_labels=labels, widths=0.6,
                                patch_artist=True, showfliers=True)
            except TypeError:
                bp = ax.boxplot(data, labels=labels, widths=0.6,
                                patch_artist=True, showfliers=True)
            for bi, box in enumerate(bp["boxes"]):
                box.set_facecolor(palette[bi % len(palette)])
                box.set_alpha(0.6)
                box.set_gid("p%d-s%d-box" % (pi, bi))
            for si, s in enumerate(series):
                vals = flist(s.get("data"))
                if vals:
                    ymax_seen = max(ymax_seen, max(vals))
                    ymin_seen = min(ymin_seen, min(vals))
                mapping["series"].append({
                    "panel": pi, "kind": kind, "name": s.get("name"),
                    "n": len(vals), "source": s.get("source"),
                    "source_quote": s.get("source_quote")})
        else:
            ns = max(1, len(series))
            width = 0.8 / ns
            for si, s in enumerate(series):
                x = s.get("x") if s.get("x") is not None else xvals
                y = flist(s.get("y"))
                yerr = s.get("yerr")
                yerr = flist(yerr) if yerr is not None else None
                color = s.get("color") or palette[si % len(palette)]
                if cat:
                    pos = [cat_pos[str(v)] for v in x]
                else:
                    pos = [fnum(v) for v in (x or range(len(y)))]
                for v in y:
                    if not math.isnan(v):
                        ymax_seen = max(ymax_seen, v)
                        ymin_seen = min(ymin_seen, v)
                if kind == "bar":
                    off = (si - (ns - 1) / 2.0) * width
                    bars = ax.bar([p + off for p in pos], y, width=width,
                                  yerr=yerr, capsize=2,
                                  label=s.get("name"), color=color,
                                  edgecolor="black", linewidth=0.5,
                                  error_kw={"elinewidth": 0.8,
                                            "capthick": 0.8})
                    for bi, rect in enumerate(bars):
                        gid = "p%d-s%d-b%d" % (pi, si, bi)
                        rect.set_gid(gid)
                        mapping["glyphs"].append({
                            "gid": gid, "panel": pi, "series": si,
                            "series_name": s.get("name"),
                            "index": bi,
                            "x": (x[bi] if bi < len(x or []) else None),
                            "y": y[bi] if bi < len(y) else None,
                            "yerr": (yerr[bi] if yerr and bi < len(yerr)
                                     else None),
                            "source": s.get("source"),
                            "source_quote": s.get("source_quote")})
                elif kind == "scatter":
                    if yerr is not None:
                        eb = ax.errorbar(pos, y, yerr=yerr, fmt="o",
                                         color=color, markersize=4,
                                         capsize=2, elinewidth=0.8,
                                         linestyle="none",
                                         label=s.get("name"),
                                         zorder=3)
                        try:
                            eb[0].set_gid("p%d-s%d" % (pi, si))
                        except Exception:
                            pass
                    else:
                        coll = ax.scatter(pos, y, label=s.get("name"),
                                          color=color, s=18, zorder=3)
                        coll.set_gid("p%d-s%d" % (pi, si))
                    mapping["series"].append({
                        "panel": pi, "kind": kind, "name": s.get("name"),
                        "x": list(x or []), "y": y,
                        "source": s.get("source"),
                        "source_quote": s.get("source_quote")})
                else:  # line (and fallback for unknown kinds)
                    line = ax.errorbar(pos, y, yerr=yerr, capsize=2,
                                       label=s.get("name"), color=color,
                                       marker="o", markersize=3,
                                       elinewidth=0.8, capthick=0.8)
                    try:
                        line[0].set_gid("p%d-s%d" % (pi, si))
                    except Exception:
                        pass
                    mapping["series"].append({
                        "panel": pi, "kind": kind, "name": s.get("name"),
                        "x": list(x or []), "y": y,
                        "source": s.get("source"),
                        "source_quote": s.get("source_quote")})
            if cat:
                labels = xvals or (series[0].get("x") if series else [])
                labels = labels or []
                ax.set_xticks(range(len(labels)))
                rot = panel.get("x_rotation")
                if rot is None:
                    # auto: many categories or long labels overlap by
                    # default on narrow journal columns
                    longest = max((len(str(v)) for v in labels),
                                  default=0)
                    rot = 30 if (len(labels) > 6 or longest > 8) else 0
                if rot:
                    ax.set_xticklabels(labels, rotation=rot,
                                       ha="right")
                else:
                    ax.set_xticklabels(labels)

        # axes, legend, panel label
        xspec, yspec = panel.get("x") or {}, panel.get("y") or {}
        if xspec.get("label"):
            ax.set_xlabel(xspec["label"])
        if yspec.get("label"):
            ax.set_ylabel(yspec["label"])
        if yspec.get("scale") in ("log", "symlog"):
            ax.set_yscale(yspec["scale"])
        if yspec.get("lim"):
            yl = [fnum(v) for v in yspec["lim"]]
            if len(yl) == 2 and not any(math.isnan(v) for v in yl):
                ax.set_ylim(*yl)
            else:
                warnings.append("panel %d: invalid y.lim ignored" % pi)
        if xspec.get("lim") and not cat:
            xl = [fnum(v) for v in xspec["lim"]]
            if len(xl) == 2 and not any(math.isnan(v) for v in xl):
                ax.set_xlim(*xl)
            else:
                warnings.append("panel %d: invalid x.lim ignored" % pi)
        if panel.get("title"):
            ax.set_title(panel["title"])
        if style.get("grid"):
            ax.grid(True, linewidth=0.3, alpha=0.5)
        for si_g, spine in enumerate(["top", "right"]):
            ax.spines[spine].set_visible(False)
        leg = panel.get("legend") or {}
        named = [s for s in series if s.get("name")]
        if leg.get("show", True) and named and kind != "heatmap":
            ax.legend(loc=leg.get("loc", "best"),
                      frameon=leg.get("frame", False))
        if panel.get("label"):
            ax.text(-0.18, 1.06, panel["label"], transform=ax.transAxes,
                    fontsize=base_size + 2, fontweight="bold",
                    va="top", ha="left")

        # significance brackets
        if panel.get("significance") and ymax_seen > float("-inf"):
            span = (ymax_seen - ymin_seen) or abs(ymax_seen) or 1.0
            ycur = ymax_seen
            for sig in panel["significance"]:
                ycur = significance_bracket(ax, sig, cat_pos, ycur, span,
                                            warnings, base_size)
            if not yspec.get("lim"):
                ax.set_ylim(top=ycur + 0.14 * span)

    for pi in range(len(panels), nrow * ncol):
        axes.flat[pi].axis("off")
    if spec.get("title"):
        fig.suptitle(spec["title"], fontsize=base_size + 1)

    # ---- export ----
    os.makedirs(outdir, exist_ok=True)
    export = spec.get("export") or {}
    formats = export.get("formats") or ["svg", "pdf", "png"]
    dpi = int(fnum_or(export.get("dpi"), 300))
    transparent = bool(export.get("transparent", False))
    written = {}
    for fmt in formats:
        path = os.path.join(outdir, "%s.%s" % (figure_id, fmt))
        try:
            fig.savefig(path, dpi=dpi, transparent=transparent,
                        bbox_inches="tight")
            written[fmt] = {"path": path, "bytes": file_bytes(path),
                            "sha256": sha256_file(path)}
        except Exception as exc:
            warnings.append("export %s failed: %s" % (fmt, exc))
    plt.close(fig)

    map_path = os.path.join(outdir, "%s.mapping.json" % figure_id)
    write_json(map_path, mapping)
    caption_path = None
    try:
        caption_path = write_caption(spec, outdir, figure_id)
    except Exception as exc:
        warnings.append("caption draft not written: %s" % exc)
    report = {
        "figure_id": figure_id,
        "created": now_iso(),
        "size_mm": [w_mm, h_mm],
        "dpi": dpi,
        "color_space": "RGBA" if transparent else "RGB",
        "transparent": transparent,
        "svg_text_editable": True,
        "reproducibility_note": (
            "PNG bytes are byte-identical across runs of the same spec; "
            "SVG/PDF bytes differ only in dc:date / CreationDate "
            "metadata. Content-level repeat consistency is captured by "
            "fingerprint_sha256 in the check report."),
        "font": font_info,
        "style": style,
        "formats": written,
        "mapping_file": map_path,
        "caption_draft": caption_path,
        "elapsed_seconds": round(time.time() - t0, 2),
        "warnings": warnings,
    }
    rep_path = os.path.join(outdir, "%s.export_report.json" % figure_id)
    write_json(rep_path, report)
    eprint("[render] %s: %d panels -> %s (%s)" % (
        figure_id, len(panels), ", ".join(sorted(written)), outdir))
    return 0, report


def main(argv):
    spec = outdir = None
    for i, a in enumerate(argv):
        if a == "--spec" and i + 1 < len(argv):
            spec = argv[i + 1]
        elif a == "--outdir" and i + 1 < len(argv):
            outdir = argv[i + 1]
    if not (spec and outdir):
        eprint("usage: python chart_render.py --spec spec.json "
               "--outdir /app/output")
        return 2
    try:
        code, _rep = render(spec, outdir)
    except ImportError as exc:
        eprint("[render] FATAL missing dependency: %s -- record this "
               "honestly in result.json, do not fabricate a figure" % exc)
        return 3
    except Exception as exc:
        import traceback
        traceback.print_exc()
        eprint("[render] FATAL %s: %s -- fix the spec and re-run" %
               (type(exc).__name__, exc))
        return 3
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv))
