# Local document reader & search — private by design

Point this tool at a messy folder of documents — PDFs, scans, photos, Excel
sheets, Word files, PowerPoints, CSVs, JSON — and it reads everything **on your
own computer**, finds the numbers (with their units), part numbers, materials
and standards inside, and lets you ask questions like:

```
ocr ask "torque over 40 Nm"
ocr ask "diameter between 8 and 12 mm"
ocr ask "show iso standards"
```

**Nothing ever leaves your machine.** No cloud, no AI service, no account, no
internet needed. You can switch Wi-Fi off and it works exactly the same — that
is the simplest way to prove it to yourself.

---

## What it actually does

```
your files  ──►  read text        (PDFs, scans and photos are OCR'd locally)
            ──►  pull out facts   (numbers + units, part numbers, materials, standards)
            ──►  store            (PostgreSQL database on your machine)
            ──►  ask              (search by words, by values, by identifiers)
```

The clever part: every measurement is converted to one common unit behind the
scenes. Ask for *"torque over 40 Nm"* and you also get the document that says
`35 lb-ft`, because the tool knows that's 47.45 N·m. Pressures written in
`psi`, `bar` and `kPa` all become comparable. Same for inches/mm, °F/°C,
lb/kg, and so on.

A real answer, pulled from a spreadsheet, a PowerPoint table and a text spec
in one go:

```
$ ocr ask "torque over 40 Nm"
[torque ≥ 40 nm]  4 results
  doc  4  motors.xlsx        45 Nm    = 45    N·m
  doc  1  bracket_spec.txt   35 lb-ft = 47.45 N·m
  doc  6  review_deck.pptx   65 Nm    = 65    N·m
  doc  4  motors.xlsx        72 Nm    = 72    N·m
```

## Is it really private?

- Every step is a normal program running locally: the OCR engine (Tesseract),
  the PDF reader (Poppler), the database (PostgreSQL on your machine).
- There is **no AI model and no internet connection anywhere in the pipeline** —
  extraction is done with explicit, inspectable pattern rules, so every result
  can be traced to the exact text it came from.
- To verify: turn off Wi-Fi/unplug ethernet and use it. Everything works.
- Internet is needed exactly once — to *install* the standard tools. Running,
  ingesting and querying never use the network.
- Extra protection: keep the disk encrypted (macOS FileVault, Windows
  BitLocker, Linux LUKS) so the database is also protected at rest.

### What ends up in the database — and what never does

Someone reading the database sees the *facts* in your documents, but cannot
reconstruct the documents themselves — in particular, not a drawing or
schematic.

| Stored | Never stored |
|---|---|
| text snippets, numbers + units | the files themselves (never copied or moved) |
| which file and page each fact came from | pixels, images, graphics, drawing geometry |
| coarse page region per snippet (one of 9 zones, e.g. "bottom-right") | exact positions/coordinates of anything |
| which snippets sat **next to** which (an adjacency list: right-of / below / near) | lines, symbols, shapes of a schematic — OCR extracts text only, and temporary page images are deleted immediately |

So you can always answer *"this value was on page 3 of file X, right of label
V-12, near 'ball valve'"* — but plotting the database back into the original
diagram is not possible: there are no coordinates to plot.

Three levels, set with the `OCR_GEOMETRY` environment variable:

| Mode | Keeps | Use when |
|---|---|---|
| `zone` *(default)* | zones + adjacency graph, no coordinates | you want connection questions answerable, drawing unreconstructable |
| `none` | no layout at all (text, values, pages only) | maximum caution; `ocr near` is disabled |
| `full` | exact text-box coordinates too | the database itself is trusted and you want precise layout |

## What it can read

| You have | It does |
|---|---|
| PDF with selectable text | reads the exact text (no OCR errors at all) |
| Scanned PDF / scan / photo / screenshot (`.png .jpg .tiff` …) | OCR, fully local |
| Excel (`.xlsx .xlsm .xls`) and CSV/TSV | reads every sheet; understands units in column headers — `Torque (Nm)` over a column of numbers works |
| Word (`.docx`), PowerPoint (`.pptx`) | reads paragraphs and tables |
| JSON | reads nested data; understands units in key names like `pressure_kpa` |
| Plain text (`.txt .md .log`) | reads directly |
| Anything else (`.dwg`, `.zip`, …) | safely ignored and counted, never crashes the run |

A corrupted file just prints one `[!]` error line and the rest of the folder
continues.

---

## One-time setup

> **Never used a terminal?** That's fine — every step below is copy-paste.
> - **Open one:** macOS — press ⌘ + space, type `Terminal`, press Enter.
>   Windows — open the Start menu, type `PowerShell`, press Enter.
> - **Run a command:** paste it at the prompt, press Enter, wait for it to finish.
> - **Get into this folder:** type `cd ` (with a trailing space), drag this
>   folder from Finder / File Explorer onto the terminal window, press Enter.

Installing downloads a few standard open-source programs — that is the **only**
time the internet is involved. *Using* the tool never touches the network.

### macOS

```bash
# 1. Install Homebrew if you don't have it (one command, from https://brew.sh)
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"

# 2. Install the three programs and start the database
brew install tesseract poppler postgresql@16
brew services start postgresql@16

# 3. In this folder — sets everything else up and runs a health check
./setup.sh
```

### Ubuntu / Debian

```bash
sudo apt install -y tesseract-ocr poppler-utils postgresql python3-venv
sudo systemctl enable --now postgresql
sudo -u postgres createuser --createdb "$USER"   # one-time: lets your user create databases
./setup.sh
```

### Windows

**Easiest** — if you have [Chocolatey](https://chocolatey.org): in PowerShell
*run as administrator*:

```powershell
choco install tesseract poppler postgresql python -y
```

**Without Chocolatey**, use the normal installers:
[Python](https://www.python.org/downloads/) (tick *"Add python.exe to PATH"*),
[Tesseract](https://github.com/UB-Mannheim/tesseract/wiki),
[PostgreSQL](https://www.postgresql.org/download/windows/) — it asks you to
invent a password for the `postgres` user: **write it down** — and
[Poppler](https://github.com/oschwartz10612/poppler-windows/releases/)
(unzip, add its `Library\bin` folder to PATH).

Then, in PowerShell inside this folder:

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt

# tell the tool how to log in to PostgreSQL (use YOUR password), then
# close + reopen PowerShell and come back to this folder:
setx OCR_DSN "postgresql://postgres:YOUR-PASSWORD@localhost:5432/ocr"

.\ocr.cmd init
.\ocr.cmd check
```

If `init` says the database doesn't exist: open **"SQL Shell (psql)"** from the
Start menu (it came with PostgreSQL), press Enter through the prompts, type
your password, then type `CREATE DATABASE ocr;` and close it. Run
`.\ocr.cmd init` again.

### Last step — everywhere

```
ocr check
```

Every line should say `[ok]`. Any `[!!]` line prints the exact command that
fixes it. (`ocr check` is also the first thing to run whenever something
misbehaves later.)

> **Tip — type plain `ocr` from anywhere:** on macOS/Linux run
> `echo 'export PATH="$HOME/code/ocr/bin:$PATH"' >> ~/.zshrc` then reopen the
> Terminal. Otherwise use `./bin/ocr` from this folder (Windows: `.\ocr.cmd`).

---

## Everyday use — three commands

**1. Feed it documents** (a file, or a whole folder — subfolders included):

```
ocr ingest ~/Documents/specs
```

It prints one line per file and skips anything it has already seen, so you can
re-run it whenever new files arrive.

**2. Ask questions:**

| You type | You get |
|---|---|
| `ocr ask "torque over 40 Nm"` | every doc with a bigger torque — even ones written in lb-ft |
| `ocr ask "diameter between 8 and 12 mm"` | diameters in that range — inches included |
| `ocr ask "temperature under 90 C"` | upper temperature limits below 90 °C |
| `ocr ask "pressure between 5 and 20 bar"` | pressures in range, any unit |
| `ocr ask "show materials"` | every material found (6061-T6, SS316L, 4140 …) |
| `ocr ask "show iso standards"` | every standard found (ISO, DIN, ASTM …) |
| `ocr search "relief valve"` | plain keyword search across all text |
| `ocr id M8 --kind thread` | every doc with an M8 thread |
| `ocr id GP-301` | find a part number (typo-tolerant) |
| `ocr near "V-12"` | what sat next to that label on the page — e.g. `below: ball valve`, `right: 150 psi` |

**3. Look at what it found:**

```
ocr ls            list every document (with its id number)
ocr doc 4         every value extracted from document 4, with units converted
ocr stats         how much is stored
ocr export measurements   write everything to a CSV you can open in Excel
```

`ocr doc` is also your audit tool: each value shows the original text it was
taken from, so you can verify any number against the source document.

## All commands

| Command | What it does |
|---|---|
| `ocr check` | verify everything is installed and working |
| `ocr ingest <path>…` | read files/folders into the database |
| `ocr ask "…"` | plain-language question (values, identifiers, or keywords) |
| `ocr search "…"` | keyword search |
| `ocr spec --kind torque --min 40 --unit Nm` | precise numeric query (`--kind`, `--min`, `--max`, `--unit`) |
| `ocr id <value> [--kind …]` | look up standards / materials / threads / part numbers |
| `ocr near <text> [--doc N]` | page-layout neighbors of a label/value (images, scans, PDFs) |
| `ocr ls` | list ingested documents |
| `ocr doc <id>` | everything extracted from one document |
| `ocr stats` | counts |
| `ocr export measurements\|identifiers\|documents [file.csv]` | CSV export for Excel |
| `ocr init` | (re)create database tables |

Value kinds: `length diameter torque pressure temperature mass force angle
power voltage current frequency speed flow volume capacitance`.

## If something goes wrong

Run `ocr check` first — it diagnoses the usual problems and prints the fix.

| Symptom | Fix |
|---|---|
| `command not found: ocr` | use `./bin/ocr` from this folder, or add it to PATH (tip above) |
| `cannot reach PostgreSQL` | macOS: `brew services start postgresql@16` · Linux: `sudo systemctl start postgresql` · Windows: start the PostgreSQL service |
| `database "ocr" is missing` | `createdb ocr` then `ocr init` |
| A file shows `[!]` ERROR | that one file is unreadable/corrupted; everything else still ingested |
| A scan found few values | see reading-quality notes below |

## How good is the reading?

- **PDFs with real text** are exact — no OCR involved.
- **Scans and photos** go through OCR. Clean, flat, well-lit pages at around
  300 DPI work best. The tool also auto-repairs the classic OCR unit mix-ups
  (`KW`→`kW`, `Ib`→`lb`) — only in scanned text, never in real text.
- **Drawings and schematics** are detected automatically (sparse pages are
  re-read in Tesseract's scattered-text mode), so callouts like `V-12`,
  `150 psi`, `DWG-9001` are captured with their page zone and neighbors.
  The drawing itself — lines, symbols, shapes — never enters the database.
  Line crossings can OCR as small junk tokens ("ZN", "C="); they're harmless
  noise in `near` output, not leaked geometry.
- **Photos/screenshots of spreadsheets** are searchable as text. Numbers get
  units only when the unit is visible next to the number — if the unit only
  exists in a column header of a *picture*, the tool deliberately does not
  guess. (In real Excel/CSV files, column-header units work fully.)
- A value is only stored when a number and a recognized unit appear together;
  ambiguous cases are left out rather than guessed. Missing is recoverable,
  wrong is not.
- For difficult scans there is a second, fully-local OCR engine:
  `pip install rapidocr-onnxruntime`, then `OCR_ENGINE=rapidocr ocr ingest …`

---

## For engineers

**Pipeline.** `readers.py` turns any format into per-page, unit-bearing text
(spreadsheets/JSON get header/key units injected next to values — see
`tables.py`); `ocrtext.py` handles PDF-text-layer vs OCR per page and emits
positioned line blocks for both (Tesseract TSV / `pdftotext -bbox-layout`);
`spatial.py` converts those boxes into 3×3 zones + an adjacency graph
(`relations` table) and the boxes are then discarded by default;
`extract.py` is the deterministic extractor (unit tables + regex, everything
normalized to a canonical SI unit per kind); `schema.sql` has the Postgres
schema (FTS via generated `tsvector`, `pg_trgm` fuzzy matching, indexed
`measurements(kind, si_value)`).

**Config (env vars).** `OCR_DSN` (default `dbname=ocr`),
`OCR_ENGINE=tesseract|rapidocr`, `OCR_GEOMETRY=zone|full|none` (layout storage,
see privacy section), `OCR_DPI` (default 300), `OCR_TESS_LANG`, `OCR_TESS_PSM`,
`OCR_UNIT_FIX=0` to disable OCR unit repair.

**Extending.**
- New units/spellings: `_add(...)` tables in [ocr/extract.py](ocr/extract.py).
- New standards/materials/threads: `_STD` / `_MAT` / `_THREAD` regexes there.
- Schema/indexes: [schema.sql](schema.sql) — idempotent, re-run `ocr init`.

**Design choices.** Case-sensitive unit matching (mm ≠ Mm, mW ≠ MW) with an
explicit, number-adjacent alias pass for OCR text only. Table readers
fail closed: ambiguous layout → value stored without a unit rather than a
guessed one. Original files are hashed (sha256) for change detection; re-ingest
replaces by path. Dependencies are deliberately minimal and local-only.
