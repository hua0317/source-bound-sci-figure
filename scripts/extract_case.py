#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 1 - inventory the case inputs and extract machine-readable material.

What it does (one command):

* walks /input (or --input) and classifies every file: case.json, task.md,
  tabular data (.csv/.tsv/.txt/.xlsx), PDF (primary source papers), vector
  figures (.svg/.eps), raster images, Office files;
* extracts PDF text (pdftotext -layout, then PyMuPDF, then pypdf) into
  work/parsed/<name>.txt with <!-- pN --> page markers, and renders up to
  --max-pages PDF pages to PNG (pdftoppm) so the agent can *see* the figure
  that must be redrawn;
* profiles every table: delimiter, header, row count, column names, numeric
  ratio, first rows -> work/parsed/data_profile.json plus a readable
  work/parsed/<name>.txt preview;
* writes an HONEST STUB /app/output/result.json immediately (all
  output_contract fields null, status partial) so a budget-exhausted run
  still leaves a compliant deliverable;
* writes work/workorder.json: detected materials, guessed task mode
  (chart | edit | mixed), and the contract fields the agent must fill.

Stdlib core; PDF backends and pandas are optional and degrade with
warnings instead of failing.
"""
import csv
import json
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import eprint, file_bytes, now_iso, read_json, read_text, \
    write_json, write_text

TABLE_EXT = {".csv", ".tsv"}
DATA_EXT = {".json", ".xlsx", ".xls"}
PDF_EXT = {".pdf"}
VECTOR_EXT = {".svg", ".eps"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".gif"}
OFFICE_EXT = {".pptx", ".docx", ".ppt", ".doc"}
MAX_RENDER_PAGES = 12
PREVIEW_ROWS = 10


def which(tool):
    return shutil.which(tool)


def run(cmd, timeout=120):
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except Exception as exc:
        return -1, b"", str(exc).encode("utf-8", "replace")


def classify(path):
    ext = os.path.splitext(path)[1].lower()
    base = os.path.basename(path).lower()
    if base == "case.json":
        return "case"
    if base == "task.md":
        return "task"
    if ext in TABLE_EXT:
        return "table"
    if ext in DATA_EXT:
        return "data"
    if ext in PDF_EXT:
        return "pdf"
    if ext in VECTOR_EXT:
        return "vector"
    if ext in IMAGE_EXT:
        return "image"
    if ext in OFFICE_EXT:
        return "office"
    if ext in {".md", ".txt"}:
        return "text"
    return "other"


def add_page_markers(text):
    pages = text.split("\f")
    out = []
    for i, pg in enumerate(pages, start=1):
        pg = pg.strip("\n")
        if pg.strip():
            out.append("<!-- p%d -->\n%s" % (i, pg))
    return "\n\n".join(out), len(pages)


def extract_pdf(path, out_txt, warnings):
    """Return (text, npages, backend)."""
    if which("pdftotext"):
        rc, out, err = run([which("pdftotext"), "-layout", "-enc", "UTF-8",
                            path, "-"])
        if rc == 0 and out.strip():
            text = out.decode("utf-8", "replace")
            marked, npages = add_page_markers(text)
            write_text(out_txt, marked)
            return marked, npages, "pdftotext"
        warnings.append("pdftotext failed on %s: %s"
                        % (os.path.basename(path),
                           err.decode("utf-8", "replace")[:200]))
    try:
        import fitz  # PyMuPDF
        doc = fitz.open(path)
        parts = []
        for i, page in enumerate(doc, start=1):
            parts.append("<!-- p%d -->\n%s" % (i, page.get_text()))
        text = "\n\n".join(parts)
        write_text(out_txt, text)
        return text, len(doc), "pymupdf"
    except Exception as exc:
        warnings.append("PyMuPDF unavailable/failed on %s: %s"
                        % (os.path.basename(path), exc))
    try:
        from pypdf import PdfReader
        reader = PdfReader(path)
        parts = []
        for i, page in enumerate(reader.pages, start=1):
            parts.append("<!-- p%d -->\n%s" % (i, page.extract_text() or ""))
        text = "\n\n".join(parts)
        write_text(out_txt, text)
        return text, len(reader.pages), "pypdf"
    except Exception as exc:
        warnings.append("pypdf unavailable/failed on %s: %s"
                        % (os.path.basename(path), exc))
    warnings.append("NO PDF text backend succeeded for %s; if the PDF is a "
                    "scan, use the OCR tool listed in "
                    "environment/resources.yaml" % os.path.basename(path))
    return "", 0, None


def pdf_page_count(path):
    """Page count via pdfinfo (works even when text extraction fails)."""
    if which("pdfinfo"):
        rc, out, _err = run([which("pdfinfo"), path])
        if rc == 0:
            m = re.search(r"^Pages:\s*(\d+)", out.decode("utf-8",
                                                         "replace"), re.M)
            if m:
                return int(m.group(1))
    return 0


def render_pdf_pages(path, pages_dir, npages, warnings, max_pages):
    if not which("pdftoppm"):
        warnings.append("pdftoppm not found; no page previews rendered "
                        "(visual check of source figures not possible)")
        return []
    limit = max(1, min(npages or 1, max_pages))
    prefix = os.path.join(pages_dir, os.path.splitext(
        os.path.basename(path))[0])
    rc, out, err = run([which("pdftoppm"), "-png", "-r", "150",
                        "-f", "1", "-l", str(limit), path, prefix],
                       timeout=300)
    if rc != 0:
        warnings.append("pdftoppm failed on %s: %s"
                        % (os.path.basename(path),
                           err.decode("utf-8", "replace")[:200]))
        return []
    made = [os.path.join(pages_dir, f) for f in sorted(os.listdir(pages_dir))
            if f.startswith(os.path.basename(prefix))]
    return made


CAPTION_RE = re.compile(
    r"^\s*((?:(?:Fig(?:ure)?\.?\s*S?\d+\s*[\.:。])"
    r"|(?:图\s*S?\d+\s*[\.:、．。]?\s*[一-鿿])).{0,300})",
    re.M | re.I)


def extract_captions(text):
    caps = []
    for m in CAPTION_RE.finditer(text or ""):
        cap = re.sub(r"\s+", " ", m.group(1)).strip()
        if len(cap) > 12 and cap not in caps:
            caps.append(cap)
    return caps[:40]


def sniff_delimiter(sample):
    try:
        return csv.Sniffer().sniff(sample, delimiters=",\t;|").delimiter
    except Exception:
        if "\t" in sample:
            return "\t"
        return ","


def read_text_any(path):
    """UTF-8 (with/without BOM) first, then GB18030 for Chinese-lab data."""
    for enc in ("utf-8-sig", "gb18030"):
        try:
            with open(path, "r", encoding=enc) as f:
                return f.read()
        except (UnicodeDecodeError, UnicodeError):
            continue
        except Exception:
            return ""
    return ""


def profile_table(path, preview_txt, warnings):
    text = read_text_any(path)
    if not text.strip():
        warnings.append("empty or unreadable table file: %s"
                        % os.path.basename(path))
        return {"file": path, "empty": True}
    delim = sniff_delimiter(text[:4096])
    rows = [r for r in csv.reader(text.splitlines(), delimiter=delim)
            if any(c.strip() for c in r)]
    header = rows[0] if rows else []
    body = rows[1:]
    ncol = len(header)
    numeric = []
    for ci in range(ncol):
        vals = [r[ci] for r in body if ci < len(r) and r[ci].strip()]
        ok = 0
        for v in vals[:200]:
            try:
                float(v)
                ok += 1
            except ValueError:
                pass
        numeric.append(round(ok / max(1, min(len(vals), 200)), 2))
    preview = [delim.join(header)] + [delim.join(r) for r in
                                      body[:PREVIEW_ROWS - 1]]
    write_text(preview_txt, "\n".join(preview))
    return {
        "file": path,
        "delimiter": {"\t": "TAB"}.get(delim, delim),
        "header": header,
        "n_data_rows": len(body),
        "n_columns": ncol,
        "numeric_ratio_by_column": numeric,
        "preview_file": preview_txt,
    }


def profile_xlsx(path, parsed_dir, warnings):
    try:
        import pandas as pd
        xl = pd.ExcelFile(path)
        sheets = {}
        for name in xl.sheet_names:
            df = xl.parse(name)
            sheets[name] = {"columns": [str(c) for c in df.columns],
                            "n_rows": int(df.shape[0])}
            prev = os.path.join(
                parsed_dir, "%s__%s.txt" % (
                    os.path.splitext(os.path.basename(path))[0],
                    re.sub(r"[^A-Za-z0-9_-]", "_", name)))
            write_text(prev, df.head(PREVIEW_ROWS).to_csv(
                sep="\t", index=False))
            sheets[name]["preview_file"] = prev
        return {"file": path, "sheets": sheets}
    except Exception as exc:
        warnings.append("cannot parse xlsx %s (install pandas+openpyxl): %s"
                        % (os.path.basename(path), exc))
        return {"file": path, "error": str(exc)[:200]}


def guess_mode(materials, task_text):
    kinds = {m["role"] for m in materials}
    t = (task_text or "").lower()
    wants_edit = any(k in t for k in
                     ["编辑", "edit", "修改", "revise", "annotate", "标注"])
    has_vector = bool(kinds & {"vector", "office"})
    has_data = bool(kinds & {"table", "data", "pdf"})
    if has_vector and wants_edit and has_data:
        return "mixed"
    if has_vector and wants_edit:
        return "edit"
    if has_data:
        return "chart"
    return "unknown"


def main(argv):
    inp = work = output = None
    max_pages = MAX_RENDER_PAGES
    for i, a in enumerate(argv):
        if a == "--input" and i + 1 < len(argv):
            inp = argv[i + 1]
        elif a == "--work" and i + 1 < len(argv):
            work = argv[i + 1]
        elif a == "--output" and i + 1 < len(argv):
            output = argv[i + 1]
        elif a == "--max-pages" and i + 1 < len(argv):
            try:
                max_pages = int(argv[i + 1])
            except ValueError:
                pass
    inp = inp or "/input"
    work = work or "/app/work"
    output = output or "/app/output"
    parsed = os.path.join(work, "parsed")
    pages_dir = os.path.join(parsed, "pages")
    os.makedirs(parsed, exist_ok=True)
    os.makedirs(pages_dir, exist_ok=True)
    os.makedirs(output, exist_ok=True)

    # environment capability probe is folded in: env.json + advice are
    # always written so the agent does not need a separate command
    env_advice = []
    try:
        import env_probe
        env_info = env_probe.probe(os.path.join(work, "env.json"))
        env_advice = env_info.get("advice") or []
    except Exception as exc:
        env_advice = ["env probe failed: %s" % exc]

    case_path = os.path.join(inp, "case.json")
    task_path = os.path.join(inp, "task.md")
    case = read_json(case_path, default={}) or {}
    task_text = read_text(task_path, default="")
    case_id = (case.get("case_id") or case.get("id")
               or case.get("caseId") or "unknown_case")

    warnings = []
    materials = []
    for root, _dirs, files in os.walk(inp):
        for fn in sorted(files):
            p = os.path.join(root, fn)
            role = classify(p)
            materials.append({"file": p, "role": role,
                              "bytes": file_bytes(p)})

    profiles = []
    pdf_texts = []
    page_images = []
    vectors = []
    for m in materials:
        p, role = m["file"], m["role"]
        base = os.path.splitext(os.path.basename(p))[0]
        safe = re.sub(r"[^A-Za-z0-9_-]", "_", base)
        if role == "pdf":
            out_txt = os.path.join(parsed, safe + ".txt")
            text, npages, backend = extract_pdf(p, out_txt, warnings)
            if not npages:
                # scanned PDF or failed text layer: still get the page
                # count so previews can be rendered for OCR / visual read
                npages = pdf_page_count(p)
            caps = extract_captions(text)
            m["pdf"] = {"text_file": out_txt if text else None,
                        "pages": npages, "backend": backend,
                        "figure_captions": caps}
            if caps:
                m["pdf"]["figure_captions"] = caps
            if text:
                pdf_texts.append(out_txt)
            if npages:
                imgs = render_pdf_pages(p, pages_dir, npages, warnings,
                                        max_pages)
                page_images.extend(imgs)
                m["pdf"]["page_previews"] = imgs
        elif role == "table":
            prev = os.path.join(parsed, safe + ".txt")
            prof = profile_table(p, prev, warnings)
            profiles.append(prof)
            m["table_profile"] = {k: prof[k] for k in
                                  ("header", "n_data_rows", "n_columns")
                                  if k in prof}
        elif role == "data" and p.lower().endswith((".xlsx", ".xls")):
            prof = profile_xlsx(p, parsed, warnings)
            profiles.append(prof)
            m["xlsx_profile"] = prof.get("sheets") or prof.get("error")
        elif role == "vector":
            content = read_text(p, default="")
            vectors.append({"file": p,
                            "n_text_elements": content.count("<text"),
                            "n_elements": len(re.findall(r"<[a-zA-Z]",
                                                         content)),
                            "editable_text": "<text" in content})
            m["vector_profile"] = vectors[-1]

    # Honest stub result.json FIRST (budget safety net). Never clobber an
    # existing answers/result file when extract is re-run later in the flow.
    answers_stub = os.path.join(work, "answers.json")
    if not os.path.isfile(answers_stub):
        stub = {
            "status": "partial",
            "result": {},
            "evidence": [],
            "sources": [m["file"] for m in materials],
            "uncertainties": ["stub written by extract_case.py before any "
                              "figure was produced; finish the workflow "
                              "and re-run build_result.py"],
            "human_confirm": [],
            "notes": "pipeline started %s" % now_iso(),
        }
        write_json(answers_stub, stub)
    if not os.path.isfile(os.path.join(output, "result.json")):
        try:
            import build_result
            build_result.build(case_path, answers_stub, output)
        except Exception as exc:
            warnings.append("stub result.json not written: %s" % exc)

    workorder = {
        "case_id": case_id,
        "created": now_iso(),
        "mode_guess": guess_mode(materials, task_text),
        "task_file": task_path,
        "materials": materials,
        "pdf_texts": pdf_texts,
        "page_previews": page_images,
        "data_profiles": profiles,
        "vector_sources": vectors,
        "contract_fields": _contract_fields(case),
        "next_steps": [
            "read task.md and this summary; decide chart/edit/mixed",
            "read data previews and PDF text; transcribe values ONLY from "
            "real sources into a chart spec (see templates/"
            "chart_spec.example.json), every series needs source columns "
            "or a verbatim source_quote",
            "render: python scripts/chart_render.py --spec <spec.json> "
            "--outdir /app/output",
            "validate (hard gate): python scripts/chart_validate.py "
            "--spec <spec.json> --input /input --parsed %s "
            "--outdir /app/output" % parsed,
            "for edit tasks: python scripts/svg_edit.py --source <in.svg> "
            "--edits <edits.json> --outdir /app/output",
            "assemble: python scripts/build_result.py --case /input/"
            "case.json --answers /app/work/answers.json "
            "--outdir /app/output --include <artifacts...>",
        ],
        "warnings": warnings,
    }
    write_json(os.path.join(work, "workorder.json"), workorder)
    write_json(os.path.join(parsed, "data_profile.json"),
               {"tables": profiles})
    summary = {
        "case_id": case_id,
        "n_materials": len(materials),
        "materials": materials,
        "pdf_texts": pdf_texts,
        "page_previews": page_images,
        "data_profiles": profiles,
        "vector_sources": vectors,
        "mode_guess": workorder["mode_guess"],
        "env_file": os.path.join(work, "env.json"),
        "env_advice": env_advice,
        "warnings": warnings,
    }
    write_json(os.path.join(parsed, "summary.json"), summary)
    eprint("[extract] case=%s materials=%d pdfs=%d tables=%d vectors=%d "
           "warnings=%d mode=%s"
           % (case_id, len(materials), len(pdf_texts), len(profiles),
              len(vectors), len(warnings), workorder["mode_guess"]))
    return 0


def _contract_fields(case):
    oc = case.get("output_contract") or case.get("output-contract") or {}
    if isinstance(oc, dict):
        return list(oc.keys())
    if isinstance(oc, list):
        out = []
        for item in oc:
            if isinstance(item, str):
                out.append(item)
            elif isinstance(item, dict):
                out.append(item.get("name") or item.get("field")
                           or item.get("key") or str(item))
        return [f for f in out if f]
    if isinstance(oc, str):
        return [oc]
    return []


if __name__ == "__main__":
    sys.exit(main(sys.argv))
