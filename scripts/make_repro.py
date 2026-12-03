#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Assemble reproducibility.json - the "anyone can rerun this" record.

The rubric asks: can source data VERSION, field mapping, plotting steps,
export parameters and manual edits let an independent reviewer reproduce
the same figure? This script freezes all of that into one JSON:

* input file inventory with sha256 (= source data version);
* spec file hashes (= the declarative plotting script);
* the exact command sequence used (same $SK paths as SKILL.md);
* environment summary (env.json from env_probe.py);
* output artifact hashes + content fingerprints (from check reports);
* manual change log entries if /app/work/manual_edits.json exists
  (the agent records every hand edit there - see SKILL.md).

Run AFTER rendering/validation, BEFORE build_result.py, and pass the
resulting file via --include to build_result.py.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import eprint, now_iso, read_json, sha256_file, write_json

HASH_EXT = None  # hash everything under /input regardless of type


def hash_tree(root):
    out = []
    for r, _dirs, files in os.walk(root):
        for fn in sorted(files):
            p = os.path.join(r, fn)
            out.append({
                "file": os.path.relpath(p, root).replace("\\", "/"),
                "bytes": os.path.getsize(p),
                "sha256": sha256_file(p),
            })
    return out


def main(argv):
    inp = work = outdir = None
    for i, a in enumerate(argv):
        if a == "--input" and i + 1 < len(argv):
            inp = argv[i + 1]
        elif a == "--work" and i + 1 < len(argv):
            work = argv[i + 1]
        elif a == "--outdir" and i + 1 < len(argv):
            outdir = argv[i + 1]
    inp = inp or "/input"
    work = work or "/app/work"
    outdir = outdir or "/app/output"

    specs = []
    if os.path.isdir(work):
        for fn in sorted(os.listdir(work)):
            if fn.startswith("spec") and fn.endswith(".json"):
                p = os.path.join(work, fn)
                specs.append({"file": "work/%s" % fn,
                              "sha256": sha256_file(p)})

    outputs = []
    fingerprints = {}
    if os.path.isdir(outdir):
        for fn in sorted(os.listdir(outdir)):
            p = os.path.join(outdir, fn)
            if not os.path.isfile(p):
                continue
            outputs.append({"file": fn, "bytes": os.path.getsize(p),
                            "sha256": sha256_file(p)})
            if fn.endswith(".check_report.json"):
                rep = read_json(p, default={}) or {}
                if rep.get("fingerprint_sha256"):
                    fingerprints[rep.get("figure_id", fn)] = \
                        rep["fingerprint_sha256"]

    def read_if_exists(path):
        return read_json(path, default=None) if os.path.isfile(path) \
            else None

    env = read_if_exists(os.path.join(work, "env.json"))
    manual = read_if_exists(os.path.join(work, "manual_edits.json"))

    repro = {
        "created": now_iso(),
        "purpose": "independent-rerun record: data version -> spec -> "
                   "commands -> environment -> output hashes",
        "input_files": hash_tree(inp),
        "spec_files": specs,
        "commands": [
            "python $SK/scripts/env_probe.py --out /app/work/env.json",
            "python $SK/scripts/extract_case.py --input /input "
            "--work /app/work --output /app/output",
            "python $SK/scripts/chart_render.py --spec "
            "/app/work/spec_<figure_id>.json --outdir /app/output",
            "python $SK/scripts/chart_validate.py --spec "
            "/app/work/spec_<figure_id>.json --input /input --parsed "
            "/app/work/parsed --outdir /app/output",
            "python $SK/scripts/make_repro.py --input /input --work "
            "/app/work --outdir /app/output",
            "python $SK/scripts/build_result.py --case /input/case.json "
            "--answers /app/work/answers.json --outdir /app/output "
            "--include <artifacts>",
        ],
        "environment": ({
            "python": env.get("python"),
            "matplotlib": (env.get("modules") or {}).get("matplotlib"),
            "pandas": (env.get("modules") or {}).get("pandas"),
            "fonts": (env.get("fonts") or {}).get("chain"),
        } if env else "env.json missing - run env_probe.py first"),
        "outputs": outputs,
        "content_fingerprints": fingerprints,
        "manual_edits": manual if manual else
        "none recorded (work/manual_edits.json absent)",
        "repeat_consistency_note":
        "same spec + same inputs -> identical fingerprint_sha256 and "
        "identical PNG bytes; SVG/PDF bytes differ only in embedded "
        "dc:date/CreationDate metadata.",
    }
    os.makedirs(outdir, exist_ok=True)
    out_path = os.path.join(outdir, "reproducibility.json")
    write_json(out_path, repro)
    eprint("[repro] inputs=%d specs=%d outputs=%d fingerprints=%d -> %s"
           % (len(repro["input_files"]), len(specs), len(outputs),
              len(fingerprints), out_path))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
