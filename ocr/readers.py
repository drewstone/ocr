"""File -> (source, pages) for every supported format. Pages carry unit-bearing
text so the shared extractor (ocr/extract.py) handles all formats uniformly.

All readers are local and offline. Structured formats (xlsx/xls/csv/tsv/json/
pptx/docx) are parsed; pdf/image/plain-text are delegated to ocrtext
(OCR / PDF text layer)."""

import csv
import json

from . import ocrtext, tables

IMAGE_EXTS = ocrtext.IMAGE_EXTS
PLAIN_EXTS = {".txt", ".md", ".log"}
EXCEL_EXTS = {".xlsx", ".xlsm", ".xls"}
SUPPORTED = ({".pdf", ".csv", ".tsv", ".json", ".pptx", ".docx"}
             | IMAGE_EXTS | PLAIN_EXTS | EXCEL_EXTS)


def _page(no, text, source):
    return {"page_no": no, "text": text, "blocks": [], "source": source}


def _read_xlsx(path):
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True)  # data_only: values, not formulas
    pages = []
    for i, ws in enumerate(wb.worksheets):
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        text = tables.table_to_text(rows)
        if text.strip():
            pages.append(_page(i + 1, f"[sheet: {ws.title}]\n{text}", "excel"))
    wb.close()
    return "excel", pages or [_page(1, "", "excel")]


def _read_xls(path):
    import xlrd
    book = xlrd.open_workbook(path)
    pages = []
    for i in range(book.nsheets):
        sh = book.sheet_by_index(i)
        rows = [[sh.cell_value(r, c) for c in range(sh.ncols)] for r in range(sh.nrows)]
        text = tables.table_to_text(rows)
        if text.strip():
            pages.append(_page(i + 1, f"[sheet: {sh.name}]\n{text}", "excel"))
    return "excel", pages or [_page(1, "", "excel")]


def _read_excel(path):
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        return _read_xlsx(path)
    try:
        return _read_xls(path)
    except Exception:
        return _read_xlsx(path)  # some .xls files are actually xlsx in disguise


def _read_csv(path):
    with open(path, newline="", encoding="utf-8", errors="replace") as f:
        if path.suffix.lower() == ".tsv":
            dialect = csv.excel_tab
        else:
            sample = f.read(4096)
            f.seek(0)
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
            except csv.Error:
                dialect = csv.excel
        rows = list(csv.reader(f, dialect))
    return "csv", [_page(1, tables.table_to_text(rows), "csv")]


def _read_json(path):
    data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    text = tables.kv_to_text(tables.flatten_kv(data))
    return "json", [_page(1, text, "json")]


def _read_pptx(path):
    from pptx import Presentation
    prs = Presentation(str(path))
    pages = []
    for i, slide in enumerate(prs.slides):
        chunks = []
        for shape in slide.shapes:
            if shape.has_text_frame and shape.text_frame.text.strip():
                chunks.append(shape.text_frame.text)
            if shape.has_table:
                rows = [[c.text for c in row.cells] for row in shape.table.rows]
                chunks.append(tables.table_to_text(rows))
        text = "\n".join(c for c in chunks if c.strip())
        if text.strip():
            pages.append(_page(i + 1, text, "pptx"))
    return "pptx", pages or [_page(1, "", "pptx")]


def _read_docx(path):
    import docx
    d = docx.Document(str(path))
    chunks = [p.text for p in d.paragraphs if p.text.strip()]
    for t in d.tables:
        rows = [[c.text for c in row.cells] for row in t.rows]
        text = tables.table_to_text(rows)
        if text.strip():
            chunks.append(text)
    return "docx", [_page(1, "\n".join(chunks), "docx")]


def read_file(path):
    ext = path.suffix.lower()
    if ext == ".pdf" or ext in IMAGE_EXTS or ext in PLAIN_EXTS:
        return ocrtext.extract_document_text(path)
    if ext in EXCEL_EXTS:
        return _read_excel(path)
    if ext in (".csv", ".tsv"):
        return _read_csv(path)
    if ext == ".json":
        return _read_json(path)
    if ext == ".pptx":
        return _read_pptx(path)
    if ext == ".docx":
        return _read_docx(path)
    raise ValueError(f"unsupported file type: {ext}")
