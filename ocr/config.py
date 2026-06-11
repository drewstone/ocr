import os
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
SCHEMA = BASE / "schema.sql"

# Local socket connection to a local Postgres. Override for a remote/secured DB:
#   OCR_DSN="postgresql://user:pass@host:5432/ocr"
DSN = os.environ.get("OCR_DSN", "dbname=ocr")

# OCR engine: "tesseract" (default, cross-platform system binary) or
# "rapidocr" (optional: pip install rapidocr-onnxruntime; better on scans).
OCR_ENGINE = os.environ.get("OCR_ENGINE", "tesseract")
TESSERACT_PSM = os.environ.get("OCR_TESS_PSM", "6")
TESSERACT_LANG = os.environ.get("OCR_TESS_LANG", "eng")

RASTER_DPI = int(os.environ.get("OCR_DPI", "300"))

# Repair common OCR character confusions in units ("5.5 KW" -> "5.5 kW",
# "27.6 Ib" -> "27.6 lb"). Applies ONLY to OCR output, never to PDF text
# layers or structured files. Disable with OCR_UNIT_FIX=0.
OCR_UNIT_FIX = os.environ.get("OCR_UNIT_FIX", "1") != "0"

# How much page layout the database keeps (see ocr/spatial.py):
#   zone (default) — 3x3 page zone + adjacency graph; raw coordinates discarded,
#                    so the source drawing cannot be re-plotted from the DB.
#   full           — also store exact text-box coordinates.
#   none           — store no layout at all (no zones, no adjacency).
OCR_GEOMETRY = os.environ.get("OCR_GEOMETRY", "zone")
if OCR_GEOMETRY not in ("zone", "full", "none"):
    OCR_GEOMETRY = "zone"

# If a PDF page's embedded text layer has fewer than this many characters,
# treat the page as scanned and OCR it instead of trusting the (empty) layer.
PDF_TEXT_MIN_CHARS = 40
