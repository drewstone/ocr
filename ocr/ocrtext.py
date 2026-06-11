"""Turn a file into per-page text + positioned line blocks, fully locally and
cross-platform (Windows/Linux/macOS). No cloud, no AI service.

Strategy (accuracy-first):
  PDF   -> try the embedded text layer per page (pdftotext: exact, no OCR error).
           Only pages whose layer is empty/sparse are rasterized and OCR'd.
  image -> Tesseract (default) or RapidOCR if OCR_ENGINE=rapidocr.
  text  -> read directly.
"""

import glob
import os
import re
import shutil
import subprocess
import tempfile

from . import config

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".gif"}
TEXT_EXTS = {".txt", ".md", ".log"}

# Common OCR character confusions in units, repaired ONLY in OCR output (never
# in PDF text layers or structured files) and only directly after a number, so
# "5.5 KW" -> "5.5 kW" and "27.6 Ib" -> "27.6 lb" while prose stays untouched.
# Ambiguous tokens (PA, MA, MV...) are deliberately left out: a missing unit is
# recoverable, a wrong one is not.
_OCR_UNIT_ALIASES = {
    "KW": "kW", "NM": "Nm", "MM": "mm", "KG": "kg", "Kg": "kg", "KN": "kN",
    "KV": "kV", "MPA": "MPa", "KPA": "kPa", "GPA": "GPa",
    "HZ": "Hz", "KHZ": "kHz", "MHZ": "MHz", "GHZ": "GHz",
    "Ib": "lb", "IB": "lb", "Ibs": "lbs", "Ibf": "lbf",
}
_ALIAS_RE = re.compile(
    r"(\d\s?)(" + "|".join(sorted(_OCR_UNIT_ALIASES, key=len, reverse=True)) + r")\b")


def _fix_ocr_units(text):
    if not config.OCR_UNIT_FIX or not text:
        return text
    return _ALIAS_RE.sub(lambda m: m.group(1) + _OCR_UNIT_ALIASES[m.group(2)], text)


def _parse_tesseract_tsv(tsv):
    """Group Tesseract TSV word rows into line blocks with normalized boxes."""
    rows = tsv.splitlines()
    if not rows:
        return [], ""
    header = rows[0].split("\t")
    col = {h: i for i, h in enumerate(header)}
    need = ("level", "block_num", "par_num", "line_num", "left", "top",
            "width", "height", "conf", "text")
    if not all(k in col for k in need):
        return [], ""

    page_w = page_h = None
    groups, order = {}, []
    for r in rows[1:]:
        c = r.split("\t")
        if len(c) <= col["text"]:
            continue
        level = c[col["level"]]
        if level == "1":  # page row carries full image dimensions
            page_w, page_h = float(c[col["width"]]), float(c[col["height"]])
            continue
        if level != "5":  # 5 == word
            continue
        word = c[col["text"]]
        if not word.strip():
            continue
        key = (c[col["block_num"]], c[col["par_num"]], c[col["line_num"]])
        l, t = float(c[col["left"]]), float(c[col["top"]])
        w, h = float(c[col["width"]]), float(c[col["height"]])
        conf = float(c[col["conf"]])
        g = groups.get(key)
        if g is None:
            g = {"words": [], "l": l, "t": t, "r": l + w, "b": t + h, "confs": []}
            groups[key] = g
            order.append(key)
        g["words"].append(word)
        g["l"], g["t"] = min(g["l"], l), min(g["t"], t)
        g["r"], g["b"] = max(g["r"], l + w), max(g["b"], t + h)
        if conf >= 0:
            g["confs"].append(conf)

    blocks, lines = [], []
    for key in order:
        g = groups[key]
        line = " ".join(g["words"])
        lines.append(line)
        if page_w and page_h:
            blocks.append({
                "text": line,
                "conf": (sum(g["confs"]) / len(g["confs"]) / 100.0) if g["confs"] else 0.0,
                "x": g["l"] / page_w, "y": g["t"] / page_h,
                "w": (g["r"] - g["l"]) / page_w, "h": (g["b"] - g["t"]) / page_h,
            })
        else:
            blocks.append({"text": line, "conf": 0.0, "x": 0, "y": 0, "w": 0, "h": 0})
    return blocks, "\n".join(lines)


SPARSE_BLOCKS = 12  # fewer lines than this -> page is probably a drawing


def _tesseract_pass(image_path, psm):
    base = ["tesseract", image_path, "stdout", "--psm", psm, "-l", config.TESSERACT_LANG]
    out = subprocess.run(base + ["tsv"], capture_output=True, text=True)
    return _parse_tesseract_tsv(out.stdout)


def _tesseract(image_path):
    if not shutil.which("tesseract"):
        return {"text": "", "blocks": [], "source": "none"}
    blocks, text = _tesseract_pass(image_path, config.TESSERACT_PSM)
    # Drawings/schematics have scattered callouts that block-layout mode (psm 6)
    # under-reads; sparse-text mode (psm 11) finds them. Retry and keep the richer.
    if config.TESSERACT_PSM != "11" and len(blocks) < SPARSE_BLOCKS:
        b2, t2 = _tesseract_pass(image_path, "11")
        if len(b2) > len(blocks):
            blocks, text = b2, t2
    if text.strip():
        text = _fix_ocr_units(text)
        for b in blocks:
            b["text"] = _fix_ocr_units(b["text"])
        return {"text": text, "blocks": blocks, "source": "tesseract"}
    out2 = subprocess.run(["tesseract", image_path, "stdout", "--psm", config.TESSERACT_PSM,
                           "-l", config.TESSERACT_LANG], capture_output=True, text=True)
    return {"text": _fix_ocr_units(out2.stdout), "blocks": [], "source": "tesseract"}


_RAPIDOCR = None


def _rapidocr(image_path):
    global _RAPIDOCR
    try:
        if _RAPIDOCR is None:
            from rapidocr_onnxruntime import RapidOCR
            _RAPIDOCR = RapidOCR()
        result, _ = _RAPIDOCR(image_path)
        if not result:
            return {"text": "", "blocks": [], "source": "rapidocr"}
        text = _fix_ocr_units("\n".join(line[1] for line in result))
        return {"text": text, "blocks": [], "source": "rapidocr"}
    except Exception:
        return None  # signal caller to fall back


def ocr_image(image_path):
    """Return {'text', 'blocks', 'source'} for one image."""
    if config.OCR_ENGINE == "rapidocr":
        r = _rapidocr(image_path)
        if r is not None and r["text"].strip():
            return r
    return _tesseract(image_path)


def _pdf_page_count(path):
    if shutil.which("pdfinfo"):
        out = subprocess.run(["pdfinfo", str(path)], capture_output=True, text=True)
        for ln in out.stdout.splitlines():
            if ln.startswith("Pages:"):
                return int(ln.split(":")[1].strip())
    return 0


def _rasterize_and_ocr(path, page_no):
    tmp = tempfile.mkdtemp(prefix="ocr_")
    try:
        pref = os.path.join(tmp, "p")
        subprocess.run(["pdftoppm", "-png", "-r", str(config.RASTER_DPI),
                        "-f", str(page_no), "-l", str(page_no), str(path), pref], check=True)
        files = sorted(glob.glob(pref + "*"))
        if not files:
            return {"text": "", "blocks": [], "source": "none"}
        return ocr_image(files[0])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _pdf_text_blocks(path):
    """Positioned text lines from the PDF text layer (pdftotext -bbox-layout),
    normalized 0..1 top-left like the OCR blocks. {page_no: [block, ...]}."""
    if not shutil.which("pdftotext"):
        return {}
    out = subprocess.run(["pdftotext", "-bbox-layout", str(path), "-"],
                         capture_output=True, text=True)
    if out.returncode != 0 or not out.stdout.strip():
        return {}
    import xml.etree.ElementTree as ET
    try:
        root = ET.fromstring(out.stdout)
    except ET.ParseError:
        return {}

    def tag(e):
        return e.tag.rsplit("}", 1)[-1]

    pages, pno = {}, 0
    for page in (e for e in root.iter() if tag(e) == "page"):
        pno += 1
        try:
            pw, ph = float(page.get("width")), float(page.get("height"))
        except (TypeError, ValueError):
            continue
        if not pw or not ph:
            continue
        blocks = []
        for line in (e for e in page.iter() if tag(e) == "line"):
            words = [(w.text or "").strip() for w in line.iter() if tag(w) == "word"]
            text = " ".join(w for w in words if w)
            if not text:
                continue
            try:
                x0, y0, x1, y1 = (float(line.get(k)) for k in ("xMin", "yMin", "xMax", "yMax"))
            except (TypeError, ValueError):
                continue
            blocks.append({"text": text, "conf": 1.0, "x": x0 / pw, "y": y0 / ph,
                           "w": (x1 - x0) / pw, "h": (y1 - y0) / ph})
        pages[pno] = blocks
    return pages


def _pdf_pages(path):
    text_pages = []
    if shutil.which("pdftotext"):
        out = subprocess.run(["pdftotext", "-layout", str(path), "-"],
                             capture_output=True, text=True)
        if out.returncode == 0:
            text_pages = out.stdout.split("\f")
            if text_pages and text_pages[-1].strip() == "":
                text_pages = text_pages[:-1]

    bbox = _pdf_text_blocks(path)
    n = len(text_pages) or _pdf_page_count(path)
    pages = []
    for i in range(n):
        layer = text_pages[i] if i < len(text_pages) else ""
        if len(layer.strip()) >= config.PDF_TEXT_MIN_CHARS:
            pages.append({"page_no": i + 1, "text": layer,
                          "blocks": bbox.get(i + 1, []), "source": "pdf_text"})
        else:
            r = _rasterize_and_ocr(path, i + 1)
            pages.append({"page_no": i + 1, "text": r["text"],
                          "blocks": r["blocks"], "source": r["source"]})
    return pages


def extract_document_text(path):
    """Return (source, pages) where pages = [{page_no, text, blocks, source}]."""
    ext = path.suffix.lower()
    if ext == ".pdf":
        pages = _pdf_pages(path)
    elif ext in IMAGE_EXTS:
        r = ocr_image(str(path))
        pages = [{"page_no": 1, "text": r["text"], "blocks": r["blocks"], "source": r["source"]}]
    elif ext in TEXT_EXTS:
        pages = [{"page_no": 1, "text": path.read_text(errors="replace"),
                  "blocks": [], "source": "text"}]
    else:
        raise ValueError(f"unsupported file type: {ext}")

    srcs = {p["source"] for p in pages if p.get("source")}
    source = next(iter(srcs)) if len(srcs) == 1 else "mixed"
    return source, pages
