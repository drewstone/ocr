#!/usr/bin/env bash
# One-time setup (Linux/macOS). Windows: see README.
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"

echo "==> Python venv + deps"
python3 -m venv .venv
./.venv/bin/pip install -q -U pip
./.venv/bin/pip install -q -r requirements.txt

echo "==> Checking system OCR/PDF tools"
for t in tesseract pdftoppm pdftotext; do
  if command -v "$t" >/dev/null 2>&1; then echo "    ok: $t"; else echo "    MISSING: $t (see README)"; fi
done

echo "==> Postgres database 'ocr'"
if [ -z "${OCR_DSN:-}" ] && command -v pg_isready >/dev/null 2>&1 && ! pg_isready -q 2>/dev/null; then
  echo "    PostgreSQL is installed but not running. Start it, then re-run ./setup.sh:"
  echo "      macOS:  brew services start postgresql@16"
  echo "      Linux:  sudo systemctl start postgresql"
  exit 1
fi
if command -v createdb >/dev/null 2>&1; then
  err="$(createdb ocr 2>&1)" && echo "    created db 'ocr'" || {
    case "$err" in
      *"already exists"*) echo "    db 'ocr' already exists (ok)" ;;
      *"role"*"does not exist"*)
        echo "    your user has no PostgreSQL role yet (normal on Linux). Run:"
        echo "      sudo -u postgres createuser --createdb \"$USER\""
        echo "    then re-run ./setup.sh"
        exit 1 ;;
      *) echo "    $err"; exit 1 ;;
    esac
  }
else
  echo "    NOTE: createdb not found; set OCR_DSN to your Postgres and create the DB manually"
fi

echo "==> Schema"
./.venv/bin/python -m ocr.cli init

chmod +x bin/ocr

echo "==> Health check"
./bin/ocr check || true

echo
echo "Optional, to type plain 'ocr' from anywhere:"
echo "  echo 'export PATH=\"$DIR/bin:\$PATH\"' >> ~/.zshrc && source ~/.zshrc"
echo
echo "Ready. Examples:"
echo "  ./bin/ocr ingest /path/to/specs/"
echo "  ./bin/ocr ask \"torque over 40 Nm\""
echo "  ./bin/ocr ls"
