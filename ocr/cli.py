import argparse

import psycopg

from . import config, db, extract, ingest, query

EXAMPLES = """examples:
  ocr check                              verify everything is installed
  ocr ingest ~/Documents/specs           read every supported file in a folder
  ocr ask "torque over 40 Nm"            numbers compare across units (lb-ft too)
  ocr ask "diameter between 8 and 12 mm"
  ocr id 6061 --kind material            every doc mentioning a material
  ocr near "V-12"                        what sat next to that label on the page
  ocr search "relief valve"              plain keyword search
  ocr ls                                 list everything ingested
  ocr doc 12                             everything extracted from one file
  ocr export measurements                CSV you can open in Excel
"""


def _t(s, n=70):
    s = ("" if s is None else str(s)).replace("\n", " ").strip()
    return s if len(s) <= n else s[:n - 1] + "…"


def cmd_init(a):
    db.init_db()
    print("schema ready")


def cmd_ingest(a):
    counts, ignored = {}, {}
    for p in a.paths:
        results, ign = ingest.ingest_path(p, reingest=a.reingest)
        for k, v in ign.items():
            ignored[k] = ignored.get(k, 0) + v
        for r in results:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
            if r["status"] == "ingested":
                print(f"[+] doc {r['document_id']:>4}  {_t(r['path'], 50):50}  "
                      f"{r['source']:<9} {r['pages']}p  {r['measurements']}m {r['identifiers']}id")
            elif r["status"] == "skipped":
                print(f"[=] doc {r['document_id']:>4}  {_t(r['path'], 50):50}  (already ingested)")
            else:
                print(f"[!] {'':>8}  {_t(r['path'], 50):50}  ERROR: {_t(r.get('error', ''), 60)}")
    line = (f"\n{counts.get('ingested', 0)} ingested, {counts.get('skipped', 0)} skipped, "
            f"{counts.get('error', 0)} errors")
    if ignored:
        line += "  (ignored unsupported: " + ", ".join(
            f"{k} ×{v}" for k, v in sorted(ignored.items())) + ")"
    print(line)
    if counts.get("ingested"):
        print('try:  ocr ask "torque over 40 Nm"   |   ocr ls   |   ocr stats')


def cmd_search(a):
    mode, rows = query.search_text(a.query, a.limit)
    if not rows:
        print("no matches")
        return
    print(f"{len(rows)} results ({mode}):")
    for r in rows:
        print(f"  doc {r[0]:>4}  {_t(r[1], 30):30}  {_t(r[4], 64)}")


def cmd_spec(a):
    si_min = si_max = None
    note = ""
    if a.unit:
        if a.min is not None:
            c = extract.convert(a.min, a.unit)
            si_min = c[0] if c else a.min
        if a.max is not None:
            c = extract.convert(a.max, a.unit)
            si_max = c[0] if c else a.max
    else:
        si_min, si_max = a.min, a.max
        if a.min is not None or a.max is not None:
            note = f"  (bounds in {extract.CANON.get(a.kind, 'SI')})"
    rows = query.spec_query(a.kind, si_min, si_max, a.limit)
    print(f"{len(rows)} {a.kind} measurements{note}:")
    for r in rows:  # id, file, kind, value_num, unit, si_value, si_unit, raw, context
        print(f"  doc {r[0]:>4}  {_t(r[1], 26):26}  {r[7]:>14} = {r[5]:.4g} {r[6]:<5} | {_t(r[8], 34)}")


def cmd_id(a):
    rows = query.id_query(a.value, a.kind, a.limit)
    print(f"{len(rows)} matches:")
    for r in rows:  # id, file, kind, value, context, score
        print(f"  doc {r[0]:>4}  {_t(r[1], 26):26}  {r[2]:<14} {_t(r[3], 22):22} | {_t(r[4], 28)}")


def cmd_ask(a):
    spec = extract.parse_ask(a.query)
    if spec and spec["mode"] == "spec":
        rows = query.spec_query(spec["kind"], spec.get("si_min"), spec.get("si_max"), a.limit)
        print(f"[{spec['kind']} {spec.get('hint', '')}]  {len(rows)} results")
        for r in rows:
            print(f"  doc {r[0]:>4}  {_t(r[1], 26):26}  {r[7]:>14} = {r[5]:.4g} {r[6]:<5} | {_t(r[8], 30)}")
    elif spec and spec["mode"] == "id":
        rows = query.id_query(spec.get("value", ""), spec["kind"], a.limit)
        print(f"[{spec['kind']}]  {len(rows)} results")
        for r in rows:
            print(f"  doc {r[0]:>4}  {_t(r[1], 26):26}  {r[2]:<12} {_t(r[3], 26)}")
    else:
        print("[full-text search]")
        cmd_search(a)


def cmd_doc(a):
    d, meas, idents = query.doc_detail(a.id)
    if not d:
        print("no such doc — see ids with: ocr ls")
        return
    print(f"doc {d[0]}: {d[1]}")
    print(f"  type={d[2]}  part={d[3]}  dwg={d[4]}  rev={d[5]}  pages={d[7]}  source={d[8]}")
    if d[6]:
        print(f"  title: {_t(d[6], 80)}")
    if idents:
        print("  identifiers:")
        for k in sorted({i[0] for i in idents}):
            vals = ", ".join(sorted({i[1] for i in idents if i[0] == k}))
            print(f"    {k:14} {_t(vals, 90)}")
    if meas:
        print("  measurements:")
        for m in meas:  # kind, value_num, unit, si_value, si_unit, raw, context, page_no
            print(f"    {m[0]:12} {m[5]:>16}  -> {m[3]:.4g} {m[4]:<5} | {_t(m[6], 30)}")


def cmd_near(a):
    hits = query.near_query(a.text, a.doc, a.limit)
    if not hits:
        print("no matching text blocks — layout is captured for images, scans and PDFs "
              "(not spreadsheets), and only when OCR_GEOMETRY is not 'none'")
        return
    for h in hits:
        where = f" ({h['zone']})" if h["zone"] else ""
        print(f"doc {h['doc']:>4}  {_t(h['file'], 32)}  p{h['page']}  «{_t(h['anchor'], 40)}»{where}")
        if not h["neighbors"]:
            print("      (no neighbors on this page)")
        for nb in h["neighbors"]:
            print(f"      {nb['direction']:<6} {_t(nb['text'], 56):56} [{nb['bucket']}]")


def cmd_ls(a):
    rows = query.list_docs()
    if not rows:
        print("no documents yet — add some with:  ocr ingest <file-or-folder>")
        return
    for r in rows:  # id, filename, doc_type, part_number, page_count, source, date
        part = f"  part={r[3]}" if r[3] else ""
        print(f"  doc {r[0]:>4}  {_t(r[1], 38):38}  {r[2] or '':<13} {r[4]}p  {r[5]:<9} {r[6]}{part}")
    print(f"\n{len(rows)} documents — details with: ocr doc <id>")


def cmd_stats(a):
    docs, meas, idents, by_kind = query.stats()
    print(f"{docs} documents, {meas} measurements, {idents} identifiers")
    for k, c in by_kind:
        print(f"  {k:14} {c}")


def cmd_export(a):
    import csv
    out = a.out or f"{a.what}.csv"
    cols, rows = query.export_rows(a.what)
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        w.writerows(rows)
    print(f"wrote {len(rows)} rows to {out} (opens in Excel / Numbers / LibreOffice)")


def cmd_check(a):
    import importlib
    import shutil

    ok = True

    def row(good, name, fix=""):
        nonlocal ok
        if good:
            print(f"  [ok] {name}")
        else:
            ok = False
            print(f"  [!!] {name}\n       fix: {fix}")

    print("system tools")
    row(bool(shutil.which("tesseract")), "tesseract — reads images & scans",
        "brew install tesseract | apt install tesseract-ocr | choco install tesseract")
    pop = "brew install poppler | apt install poppler-utils | choco install poppler"
    row(bool(shutil.which("pdftotext")), "pdftotext — reads PDFs", pop)
    row(bool(shutil.which("pdftoppm")), "pdftoppm — handles scanned PDFs", pop)

    print("python packages")
    for mod, label in [("psycopg", "psycopg — database driver"),
                       ("openpyxl", "openpyxl — Excel .xlsx"),
                       ("xlrd", "xlrd — old Excel .xls"),
                       ("pptx", "python-pptx — PowerPoint"),
                       ("docx", "python-docx — Word")]:
        try:
            importlib.import_module(mod)
            row(True, label)
        except Exception:
            row(False, label, "./.venv/bin/pip install -r requirements.txt   (Windows: .venv\\Scripts\\pip)")
    if config.OCR_ENGINE == "rapidocr":
        try:
            importlib.import_module("rapidocr_onnxruntime")
            row(True, "rapidocr (OCR_ENGINE=rapidocr)")
        except Exception:
            row(False, "rapidocr (OCR_ENGINE=rapidocr)", "pip install rapidocr-onnxruntime")

    print("privacy")
    geo = {"zone": "page zones + adjacency graph only (no coordinates, no images)",
           "full": "exact text coordinates kept (OCR_GEOMETRY=full)",
           "none": "no layout stored at all (OCR_GEOMETRY=none)"}[config.OCR_GEOMETRY]
    row(True, f"layout storage: {geo}")
    row(True, "stored: text, values, page numbers — never pixels, drawings, or copies of files")

    print("database")
    try:
        with db.connect() as c:
            n = c.execute("SELECT count(*) FROM documents").fetchone()[0]
        row(True, f"PostgreSQL connected — {n} documents stored")
    except Exception as e:
        msg = str(e).splitlines()[0]
        if "does not exist" in msg and "database" in msg:
            row(False, "database 'ocr' is missing", "createdb ocr   then:   ocr init")
        elif "documents" in msg:
            row(False, "tables not created yet", "ocr init")
        else:
            row(False, "cannot reach PostgreSQL — is it running?", f"start it, then retry  ({msg})")

    print()
    if ok:
        print("everything looks good — try:  ocr ingest <folder>")
    else:
        print("fix the [!!] lines above, then run `ocr check` again")
        raise SystemExit(1)


def build_parser():
    p = argparse.ArgumentParser(
        prog="ocr",
        description="Read documents 100%% locally (no cloud, no AI service), extract the "
                    "numbers/units/part-numbers, store them in PostgreSQL, and query them.",
        epilog=EXAMPLES, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("check", help="verify tools, packages, and database are ready").set_defaults(func=cmd_check)
    sub.add_parser("init", help="create the database tables").set_defaults(func=cmd_init)

    pi = sub.add_parser("ingest", help="read file(s)/folder(s): pdf, images, xlsx/xls, csv/tsv, json, pptx, docx, txt")
    pi.add_argument("paths", nargs="+")
    pi.add_argument("--reingest", action="store_true", help="re-process even if unchanged")
    pi.set_defaults(func=cmd_ingest)

    pa = sub.add_parser("ask", help='plain question, e.g. "torque over 40 Nm" (deterministic, no AI)')
    pa.add_argument("query")
    pa.add_argument("-n", "--limit", type=int, default=50)
    pa.set_defaults(func=cmd_ask)

    ps = sub.add_parser("search", help="keyword search across all document text")
    ps.add_argument("query")
    ps.add_argument("-n", "--limit", type=int, default=20)
    ps.set_defaults(func=cmd_search)

    pc = sub.add_parser("spec", help="numeric range query over extracted measurements")
    pc.add_argument("--kind", required=True,
                    help="torque|length|diameter|pressure|temperature|mass|force|angle|power|"
                         "voltage|current|frequency|speed|flow|capacitance")
    pc.add_argument("--min", type=float)
    pc.add_argument("--max", type=float)
    pc.add_argument("--unit", help="unit of --min/--max (else assumed canonical SI)")
    pc.add_argument("-n", "--limit", type=int, default=50)
    pc.set_defaults(func=cmd_spec)

    pid = sub.add_parser("id", help="look up standards / materials / threads / part numbers")
    pid.add_argument("value")
    pid.add_argument("--kind", help="standard|material|thread|part_number|drawing_number|revision")
    pid.add_argument("-n", "--limit", type=int, default=50)
    pid.set_defaults(func=cmd_id)

    pn = sub.add_parser("near", help='what sat next to a label/value on the page, e.g. ocr near "V-12"')
    pn.add_argument("text")
    pn.add_argument("--doc", type=int, help="restrict to one document id")
    pn.add_argument("-n", "--limit", type=int, default=40)
    pn.set_defaults(func=cmd_near)

    pl = sub.add_parser("ls", help="list every ingested document")
    pl.set_defaults(func=cmd_ls)

    pd = sub.add_parser("doc", help="show everything extracted from one document")
    pd.add_argument("id", type=int)
    pd.set_defaults(func=cmd_doc)

    sub.add_parser("stats", help="counts of what is stored").set_defaults(func=cmd_stats)

    pe = sub.add_parser("export", help="export extracted data to a CSV for Excel")
    pe.add_argument("what", choices=["measurements", "identifiers", "documents"])
    pe.add_argument("out", nargs="?", default=None, help="output file (default <what>.csv)")
    pe.set_defaults(func=cmd_export)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        args.func(args)
    except psycopg.errors.UndefinedTable:
        print("the database exists but its tables don't yet — run:  ocr init")
        raise SystemExit(1)
    except psycopg.OperationalError as e:
        msg = (str(e).strip().splitlines() or ["connection failed"])[0]
        if "does not exist" in msg and "database" in msg:
            print('the "ocr" database hasn\'t been created yet — run:  createdb ocr   then:  ocr init')
        else:
            print(f"cannot reach PostgreSQL — is it running?  ({msg})")
            print("diagnose with:  ocr check")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
