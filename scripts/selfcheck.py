#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Self-check regression suite for the source-bound sci-figure skill.

Runs the real pipeline (extract -> render -> validate -> svg_edit) on
synthetic fixtures in a temp directory and asserts:

  PASS cases
    1. CSV-backed grouped bar chart renders and validates clean
  NEGATIVE cases (each must be DETECTED with exit code 1)
    2. one spec value disagrees with the source CSV
    3. source_quote not present in the parsed text
    4. y-axis label missing
    5. legend shown with an unnamed series
    6. CJK label with a font forced to DejaVu Sans (no CJK glyphs)
    7. duplicate series names
  SVG edit
    8. replace_text edits the target and preserves other text nodes
    9. edit touching 0 nodes is an error

Exit code 0 only when every expectation holds.
"""
import json
import math
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import eprint, write_json, write_text, read_text
import chart_render
import chart_validate
import svg_edit

CSV_FIXTURE = "group,t0,t1,t2,t0_sd,t1_sd,t2_sd\n" \
              "WT,1.00,1.42,2.10,0.08,0.11,0.15\n" \
              "KO,1.00,0.87,0.55,0.06,0.09,0.07\n"


def base_spec(outdir):
    return {
        "figure_id": "selfcheck_fig",
        "title": "Selfcheck fixture",
        "size": {"width_mm": 89, "height_mm": 65},
        "style": "default",
        "font": {"cjk": True},
        "panels": [{
            "label": "A", "kind": "bar",
            "x": {"label": "Time (h)", "values": ["t0", "t1", "t2"]},
            "y": {"label": "Expression (fold)"},
            "legend": {"show": True},
            "series": [
                {"name": "WT", "y": [1.00, 1.42, 2.10],
                 "yerr": [0.08, 0.11, 0.15], "error_meaning": "SD, n=3",
                 "source": {"file": "fixture.csv",
                            "y_column": None, "rows": [1]}},
                {"name": "KO", "y": [1.00, 0.87, 0.55],
                 "yerr": [0.06, 0.09, 0.07], "error_meaning": "SD, n=3",
                 "source": {"file": "fixture.csv", "rows": [2]}},
            ],
        }],
        "export": {"formats": ["svg", "pdf", "png"], "dpi": 300},
    }


def wide_spec(csv_name):
    """Spec whose series read per-timepoint columns from the CSV."""
    spec = {
        "figure_id": "selfcheck_fig",
        "size": {"width_mm": 89, "height_mm": 65},
        "style": "default",
        "panels": [{
            "kind": "bar",
            "x": {"label": "Group", "values": ["WT", "KO"]},
            "y": {"label": "Level at t2 (a.u.)"},
            "legend": {"show": False},
            "series": [{
                "name": "t2", "y": [2.10, 0.55],
                "source": {"file": csv_name, "y_column": "t2",
                           "rows": [1, 2]},
            }],
        }],
        "export": {"formats": ["svg", "png"], "dpi": 150},
    }
    return spec


def run_case(name, tmp, spec, expect_validate_code, mutate=None,
             csv_name="fixture.csv"):
    cdir = os.path.join(tmp, name)
    os.makedirs(cdir, exist_ok=True)
    inp = os.path.join(cdir, "input")
    out = os.path.join(cdir, "output")
    parsed = os.path.join(cdir, "parsed")
    for d in (inp, out, parsed):
        os.makedirs(d, exist_ok=True)
    write_text(os.path.join(inp, csv_name), CSV_FIXTURE)
    write_text(os.path.join(parsed, "paper.txt"),
               "Some paper text. The t2 level doubled in WT (2.10-fold).")
    if mutate:
        spec = mutate(spec)
    spec_path = os.path.join(cdir, "spec.json")
    write_json(spec_path, spec)
    rc_render, _ = chart_render.render(spec_path, out)
    rc_val, rep = chart_validate.validate(spec_path, inp, parsed, out)
    ok_render = (rc_render == 0)
    ok_val = (rc_val == expect_validate_code)
    eprint("[selfcheck] %-28s render=%s validate=%s expected=%s -> %s"
           % (name, rc_render, rc_val, expect_validate_code,
              "OK" if (ok_render and ok_val) else "FAIL"))
    return ok_render and ok_val, rep


def main(_argv):
    tmp = tempfile.mkdtemp(prefix="scifig_selfcheck_")
    results = []

    ok, _ = run_case("01_pass_wide_columns", tmp,
                     wide_spec("fixture.csv"), 0)
    results.append(("pass: CSV-backed bar validates clean", ok))

    def m_bad_value(spec):
        spec["panels"][0]["series"][0]["y"] = [2.20, 0.55]
        return spec
    ok, rep = run_case("02_bad_value", tmp, wide_spec("fixture.csv"), 1,
                       mutate=m_bad_value)
    results.append(("detect: spec value != source CSV", ok and any(
        "value mismatch" in e for e in rep.get("errors", []))))

    def m_quote(spec):
        s = spec["panels"][0]["series"][0]
        s["source"] = None
        s["source_quote"] = "this sentence is not in the paper"
        return spec
    ok, rep = run_case("03_bad_quote", tmp, wide_spec("fixture.csv"), 1,
                       mutate=m_quote)
    results.append(("detect: source_quote absent from parsed text",
                    ok and any("source_quote NOT found" in e
                               for e in rep.get("errors", []))))

    def m_no_ylabel(spec):
        spec["panels"][0]["y"]["label"] = ""
        return spec
    ok, _ = run_case("04_no_ylabel", tmp, wide_spec("fixture.csv"), 1,
                     mutate=m_no_ylabel)
    results.append(("detect: missing y-axis label", ok))

    def m_unnamed(spec):
        p = spec["panels"][0]
        p["legend"] = {"show": True}
        p["series"].append({"y": [1.0, 0.9],
                            "source": {"file": "fixture.csv",
                                       "y_column": "t1", "rows": [1, 2]}})
        return spec
    ok, rep = run_case("05_unnamed_series", tmp,
                       wide_spec("fixture.csv"), 1, mutate=m_unnamed)
    results.append(("detect: legend with unnamed series", ok))

    def m_cjk_dejavu(spec):
        spec["font"] = {"cjk": True, "prefer": ["DejaVu Sans"],
                        "pin": True}
        spec["panels"][0]["y"]["label"] = "表达量 (TPM)"
        return spec
    ok, rep = run_case("06_cjk_tofu", tmp, wide_spec("fixture.csv"), 1,
                       mutate=m_cjk_dejavu)
    results.append(("detect: CJK label without glyph coverage",
                    ok and any("lacks glyphs" in e
                               for e in rep.get("errors", []))))

    def m_dup_names(spec):
        p = spec["panels"][0]
        p["legend"] = {"show": True}
        p["series"].append({"name": "t2", "y": [1.0, 0.87],
                            "source": {"file": "fixture.csv",
                                       "y_column": "t1", "rows": [1, 2]}})
        return spec
    ok, rep = run_case("07_dup_names", tmp, wide_spec("fixture.csv"), 1,
                       mutate=m_dup_names)
    results.append(("detect: duplicate series names", ok))

    # --- heatmap z-matrix fidelity ---
    def heat_spec(csv_name, wrong=False):
        return {
            "figure_id": "selfcheck_hm",
            "size": {"width_mm": 70, "height_mm": 60},
            "panels": [{
                "kind": "heatmap",
                "x_labels": ["t0", "t1", "t2"],
                "y_labels": ["WT", "KO"],
                "z": [[1.00, 1.42, 2.10],
                      [1.00, 0.87, 0.56 if wrong else 0.55]],
                "z_label": "level (a.u.)",
                "series": [{"source": {"file": csv_name,
                                       "z_columns": ["t0", "t1", "t2"],
                                       "rows": [1, 2]}}],
            }],
            "export": {"formats": ["svg", "png"], "dpi": 150},
        }
    ok, _ = run_case("08_hm_pass", tmp, heat_spec("fixture.csv"), 0)
    results.append(("pass: heatmap z matches source columns", ok))
    ok, rep = run_case("09_hm_bad", tmp, heat_spec("fixture.csv",
                                                   wrong=True), 1)
    results.append(("detect: heatmap z cell mismatch", ok and any(
        "z[" in e and "mismatch" in e for e in rep.get("errors", []))))

    # --- SVG edit preservation ---
    edir = os.path.join(tmp, "svg_edit")
    os.makedirs(edir, exist_ok=True)
    svg_src = os.path.join(edir, "mini.svg")
    write_text(svg_src,
               '<svg xmlns="http://www.w3.org/2000/svg" width="100" '
               'height="50"><text id="t1" x="5" y="20">CTRL</text>'
               '<text id="t2" x="5" y="40">KO</text>'
               '<rect id="r1" width="30" height="8" fill="#56B4E9"/>'
               '</svg>')
    write_json(os.path.join(edir, "edits.json"),
               [{"op": "replace_text", "old": "CTRL", "new": "Control"},
                {"op": "set_attr", "target_id": "r1", "attr": "fill",
                 "value": "#D55E00"}])
    rc = svg_edit.main(["--source", svg_src,
                        "--edits", os.path.join(edir, "edits.json"),
                        "--outdir", edir])
    edited = read_text(os.path.join(edir, "mini.edited.svg"))
    ok8 = (rc == 0 and "Control" in edited and "KO" in edited
           and "#D55E00" in edited)
    results.append(("svg_edit: replace preserves other text", ok8))

    write_json(os.path.join(edir, "edits_bad.json"),
               [{"op": "replace_text", "old": "NO_SUCH_TEXT",
                 "new": "x"}])
    rc9 = svg_edit.main(["--source", svg_src,
                         "--edits", os.path.join(edir, "edits_bad.json"),
                         "--outdir", edir])
    results.append(("svg_edit: zero-node edit flagged", rc9 == 1))

    # set_attr must patch the inline style attribute (matplotlib SVG
    # style="fill:..." wins over a plain fill attribute)
    svg_style = os.path.join(edir, "styled.svg")
    write_text(svg_style,
               '<svg xmlns="http://www.w3.org/2000/svg" width="10" '
               'height="10"><g id="p0-s1-b2"><path d="M 0 0 L 1 1" '
               'style="fill: #56b4e9; stroke: #000000"/></g></svg>')
    write_json(os.path.join(edir, "edits_style.json"),
               [{"op": "set_attr", "target_id": "p0-s1-b2",
                 "attr": "fill", "value": "#D55E00"}])
    rc10 = svg_edit.main(["--source", svg_style,
                          "--edits", os.path.join(edir,
                                                  "edits_style.json"),
                          "--outdir", edir])
    styled = read_text(os.path.join(edir, "styled.edited.svg"))
    ok10 = (rc10 == 0 and "#D55E00" in styled
            and "#56b4e9" not in styled)
    results.append(("svg_edit: set_attr patches inline style", ok10))

    # replace_text with normalized characters (ligature + unicode minus
    # in the SVG, plain ASCII in the edit) must still land, with correct
    # span alignment even when a ligature precedes the match
    svg_norm = os.path.join(edir, "lig.svg")
    write_text(svg_norm,
               '<svg xmlns="http://www.w3.org/2000/svg" width="10" '
               'height="10"><text x="1" y="1">aﬂux change −5.2 kJ'
               '</text></svg>')
    write_json(os.path.join(edir, "edits_norm.json"),
               [{"op": "replace_text", "old": "aflux change -5.2 kJ",
                 "new": "aflux change -6.0 kJ"}])
    rc11 = svg_edit.main(["--source", svg_norm,
                          "--edits", os.path.join(edir,
                                                  "edits_norm.json"),
                          "--outdir", edir])
    normed = read_text(os.path.join(edir, "lig.edited.svg"))
    results.append(("svg_edit: ligature/unicode-minus tolerant replace",
                    rc11 == 0 and "aflux change -6.0 kJ" in normed
                    and "−" not in normed))

    # GBK-encoded source CSV must still validate (Chinese-lab exports)
    gdir = os.path.join(tmp, "gbk")
    for d in (os.path.join(gdir, "input"), os.path.join(gdir, "output"),
              os.path.join(gdir, "parsed")):
        os.makedirs(d, exist_ok=True)
    with open(os.path.join(gdir, "input", "gbk.csv"), "w",
              encoding="gb18030") as f:
        f.write("组别,均值\n处理组,2.10\n对照组,0.55\n")
    gspec = {
        "figure_id": "gbk_fig",
        "size": {"width_mm": 70, "height_mm": 55},
        "panels": [{
            "kind": "bar",
            "x": {"label": "组别", "values": ["处理组", "对照组"]},
            "y": {"label": "均值 (a.u.)"},
            "legend": {"show": False},
            "series": [{"name": "v", "y": [2.10, 0.55],
                        "source": {"file": "gbk.csv",
                                   "y_column": "均值", "rows": [1, 2]}}],
        }],
        "export": {"formats": ["svg", "png"], "dpi": 150},
    }
    write_json(os.path.join(gdir, "spec.json"), gspec)
    rc_r, _ = chart_render.render(os.path.join(gdir, "spec.json"),
                                  os.path.join(gdir, "output"))
    rc_v, _rep = chart_validate.validate(
        os.path.join(gdir, "spec.json"), os.path.join(gdir, "input"),
        os.path.join(gdir, "parsed"), os.path.join(gdir, "output"))
    results.append(("pass: GBK-encoded CSV validates",
                    rc_r == 0 and rc_v == 0))

    # unicode-minus/ligature in PDF text must still match a plain quote
    qdir = os.path.join(tmp, "lig")
    for d in (os.path.join(qdir, "input"), os.path.join(qdir, "output"),
              os.path.join(qdir, "parsed")):
        os.makedirs(d, exist_ok=True)
    write_text(os.path.join(qdir, "input", "d.csv"),
               "g,v\nA,1.5\n")
    write_text(os.path.join(qdir, "parsed", "paper.txt"),
               "The change was −12.5 % with ﬁnal yield 80.1.")
    qspec = {
        "figure_id": "q_fig",
        "size": {"width_mm": 60, "height_mm": 50},
        "panels": [{
            "kind": "bar",
            "x": {"label": "g", "values": ["A"]},
            "y": {"label": "v (%)"},
            "legend": {"show": False},
            "series": [{"name": "v", "y": [1.5],
                        "source": {"file": "d.csv", "y_column": "v",
                                   "rows": [1]},
                        "source_quote": "change was -12.5 % with final "
                                        "yield 80.1"}],
        }],
        "export": {"formats": ["svg", "png"], "dpi": 150},
    }
    write_json(os.path.join(qdir, "spec.json"), qspec)
    rc_r2, _ = chart_render.render(os.path.join(qdir, "spec.json"),
                                   os.path.join(qdir, "output"))
    rc_v2, _ = chart_validate.validate(
        os.path.join(qdir, "spec.json"), os.path.join(qdir, "input"),
        os.path.join(qdir, "parsed"), os.path.join(qdir, "output"))
    results.append(("pass: unicode minus + ligature quote normalized",
                    rc_r2 == 0 and rc_v2 == 0))

    # scale: 500-row series must render and validate without issues
    sdir = os.path.join(tmp, "scale")
    for d in (os.path.join(sdir, "input"), os.path.join(sdir, "output"),
              os.path.join(sdir, "parsed")):
        os.makedirs(d, exist_ok=True)
    n = 500
    with open(os.path.join(sdir, "input", "big.csv"), "w",
              encoding="utf-8") as f:
        f.write("t,signal\n")
        for i in range(n):
            f.write("%d,%.6f\n" % (i, math.sin(i / 25.0) + i * 0.002))
    sspec = {
        "figure_id": "big_fig",
        "size": {"width_mm": 120, "height_mm": 65},
        "panels": [{
            "kind": "line",
            "x": {"label": "t (s)"},
            "y": {"label": "signal (mV)"},
            "legend": {"show": False},
            "series": [{
                "name": "s",
                "x": list(range(n)),
                "y": [round(math.sin(i / 25.0) + i * 0.002, 6)
                      for i in range(n)],
                "source": {"file": "big.csv", "x_column": "t",
                           "y_column": "signal"},
            }],
        }],
        "export": {"formats": ["svg", "png"], "dpi": 150},
    }
    write_json(os.path.join(sdir, "spec.json"), sspec)
    rc_r3, _ = chart_render.render(os.path.join(sdir, "spec.json"),
                                   os.path.join(sdir, "output"))
    rc_v3, _ = chart_validate.validate(
        os.path.join(sdir, "spec.json"), os.path.join(sdir, "input"),
        os.path.join(sdir, "parsed"), os.path.join(sdir, "output"))
    results.append(("pass: 500-point series renders and validates",
                    rc_r3 == 0 and rc_v3 == 0))

    # repeat-run consistency: same spec twice -> identical PNG bytes and
    # identical content fingerprint
    d1, d2 = os.path.join(sdir, "run1"), os.path.join(sdir, "run2")
    chart_render.render(os.path.join(sdir, "spec.json"), d1)
    chart_render.render(os.path.join(sdir, "spec.json"), d2)
    rc_a, rep_a = chart_validate.validate(
        os.path.join(sdir, "spec.json"), os.path.join(sdir, "input"),
        os.path.join(sdir, "parsed"), d1)
    rc_b, rep_b = chart_validate.validate(
        os.path.join(sdir, "spec.json"), os.path.join(sdir, "input"),
        os.path.join(sdir, "parsed"), d2)
    import hashlib as _hl
    def _h(p):
        return _hl.sha256(open(p, "rb").read()).hexdigest()
    png_same = _h(os.path.join(d1, "big_fig.png")) == \
        _h(os.path.join(d2, "big_fig.png"))
    fp_same = (rep_a.get("fingerprint_sha256")
               == rep_b.get("fingerprint_sha256"))
    results.append(("pass: repeat run -> identical PNG + fingerprint",
                    rc_a == 0 and rc_b == 0 and png_same and fp_same))

    # long categorical labels: auto-rotation must not break render/validate
    ldir = os.path.join(tmp, "longlab")
    for d in (os.path.join(ldir, "input"), os.path.join(ldir, "output"),
              os.path.join(ldir, "parsed")):
        os.makedirs(d, exist_ok=True)
    cats = ["long_treatment_alpha", "long_treatment_beta",
            "long_treatment_gamma", "long_treatment_delta",
            "long_treatment_eps", "long_treatment_zeta",
            "long_treatment_eta"]
    with open(os.path.join(ldir, "input", "long.csv"), "w",
              encoding="utf-8") as f:
        f.write("group,val\n")
        for i, c in enumerate(cats):
            f.write("%s,%.2f\n" % (c, 1.0 + i * 0.5))
    lspec = {
        "figure_id": "long_fig",
        "size": {"width_mm": 89, "height_mm": 60},
        "panels": [{
            "kind": "bar",
            "x": {"label": "Group", "values": cats},
            "y": {"label": "Value (a.u.)"},
            "legend": {"show": False},
            "series": [{"name": "v",
                        "y": [1.0 + i * 0.5 for i in range(7)],
                        "source": {"file": "long.csv",
                                   "y_column": "val"}}],
        }],
        "export": {"formats": ["svg", "png"], "dpi": 150},
    }
    write_json(os.path.join(ldir, "spec.json"), lspec)
    rc_r4, _ = chart_render.render(os.path.join(ldir, "spec.json"),
                                   os.path.join(ldir, "output"))
    rc_v4, _ = chart_validate.validate(
        os.path.join(ldir, "spec.json"), os.path.join(ldir, "input"),
        os.path.join(ldir, "parsed"), os.path.join(ldir, "output"))
    results.append(("pass: 7 long category labels render+validate",
                    rc_r4 == 0 and rc_v4 == 0))

    # malformed spec JSON (fence + comment + trailing comma) must parse
    mdir = os.path.join(tmp, "malformed")
    for d in (os.path.join(mdir, "input"), os.path.join(mdir, "output"),
              os.path.join(mdir, "parsed")):
        os.makedirs(d, exist_ok=True)
    write_text(os.path.join(mdir, "input", "d.csv"), "g,v\nA,12.5%\n")
    write_text(os.path.join(mdir, "spec.json"), """```json
{
  "figure_id": "m_fig",   // identifier
  "size": {"width_mm": 60, "height_mm": 50},
  "panels": [{
    "kind": "bar",
    "x": {"label": "g", "values": ["A"]},
    "y": {"label": "v (%)"},
    "legend": {"show": false},
    "series": [{"name": "v", "y": [12.5],
                "source": {"file": "d.csv", "y_column": "v",
                           "rows": [1]},}],
  }],
  "export": {"formats": ["svg", "png"], "dpi": 150},
}
```""")
    rc_r5, _ = chart_render.render(os.path.join(mdir, "spec.json"),
                                   os.path.join(mdir, "output"))
    rc_v5, rep5 = chart_validate.validate(
        os.path.join(mdir, "spec.json"), os.path.join(mdir, "input"),
        os.path.join(mdir, "parsed"), os.path.join(mdir, "output"))
    results.append(("pass: fenced/commented/trailing-comma spec parses",
                    rc_r5 == 0 and rc_v5 == 0))

    # caption draft exists and records the error-bar meaning
    cap = os.path.join(mdir, "output", "m_fig.caption.md")
    cap_text = read_text(cap)
    results.append(("pass: caption draft generated with sources",
                    "data: d.csv" in cap_text))

    # hard check: explicit y.lim silently clipping data must be an error
    def m_clip(spec):
        spec["panels"][0]["y"]["lim"] = [0, 1.5]  # 2.10 gets clipped
        return spec
    ok, rep = run_case("10_lim_clip", tmp, wide_spec("fixture.csv"), 1,
                       mutate=m_clip)
    results.append(("detect: y.lim clips data", ok and any(
        "silently clipped" in e for e in rep.get("errors", []))))

    # hard check: duplicate x categories
    def m_dupcat(spec):
        spec["panels"][0]["x"]["values"] = ["WT", "WT"]
        return spec
    ok, rep = run_case("11_dup_cat", tmp, wide_spec("fixture.csv"), 1,
                       mutate=m_dupcat)
    results.append(("detect: duplicate x categories", ok and any(
        "duplicate x categories" in e for e in rep.get("errors", []))))

    # hard check: significance bracket referencing an unknown category
    def m_badsig(spec):
        spec["panels"][0]["significance"] = [
            {"between": ["WT", "NO_SUCH_GROUP"], "mark": "*",
             "p": 0.03}]
        return spec
    ok, rep = run_case("12_bad_sig_ref", tmp, wide_spec("fixture.csv"),
                       1, mutate=m_badsig)
    results.append(("detect: significance references unknown category",
                    ok and any("unknown category" in e
                               for e in rep.get("errors", []))))

    # entity traceability: invented series name produces a warning
    def m_entity(spec):
        spec["panels"][0]["series"][0]["name"] = "Zzz9q"
        return spec
    ok, rep = run_case("13_entity_warn", tmp, wide_spec("fixture.csv"),
                       0, mutate=m_entity)
    results.append(("warn: invented entity name flagged", ok and any(
        "not found verbatim" in w for w in rep.get("warnings", []))))

    shutil.rmtree(tmp, ignore_errors=True)
    eprint("=" * 60)
    failed = [name for name, ok in results if not ok]
    for name, ok in results:
        eprint("%s %s" % ("PASS" if ok else "FAIL", name))
    eprint("selfcheck: %d/%d expectations met"
           % (len(results) - len(failed), len(results)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
