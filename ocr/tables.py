"""Turn tabular / key-value data into unit-bearing text.

The measurement extractor needs `number unit` adjacency, but in spreadsheets,
slides and JSON the unit usually lives somewhere else:

  column header   Model | Max Torque (Nm)        -> 45 in a cell below
  key name        {"torque_nm": 45}
  label cell      Max inlet pressure (bar) | 16
  unit column     Burst pressure | 250 | psi

These helpers detect each shape and render the value as `<label>: <value> <unit>`
so the shared extractor (and its SI normalization) works on every format with no
special cases downstream.

Fail-closed: when the layout is ambiguous the value is emitted WITHOUT a unit
rather than risking a wrong-unit attribution on engineering data.
"""

import re

from . import extract

_NUM_RE = re.compile(r"^[-+]?\d+(?:\.\d+)?$|^\d+\s*/\s*\d+$")


def _clean_num(s):
    return str(s).strip().replace(",", "")  # "1,250" -> "1250"


def _num(s):
    return bool(_NUM_RE.match(_clean_num(s)))


def header_unit(label):
    """Best unit found in a column header / key, as a recognized spelling, or None.
    Prefers a parenthesized unit; ignores bare single letters (avoids an 'A' or
    'V' *column name* being read as amperes/volts)."""
    if not label:
        return None
    m = re.search(r"[\(\[\{]\s*([^)\]\}]+?)\s*[\)\]\}]", label)
    if m:
        u = extract.resolve_unit(m.group(1).strip())
        if u:
            return u
    found = None
    for tok in re.split(r"[\s,;:/|]+", label):
        if not tok or (len(tok) == 1 and tok.isalpha()):
            continue
        u = extract.resolve_unit(tok)
        if u:
            found = u  # keep the last resolvable token (trailing-unit convention)
    return found


def row_to_text(header, row):
    parts = []
    for i, val in enumerate(row):
        sval = "" if val is None else str(val).strip()
        if not sval:
            continue
        label = header[i].strip() if i < len(header) and header[i] else ""
        unit = header_unit(label)
        if unit and _num(sval):
            v = _clean_num(sval)
            parts.append(f"{label}: {v} {unit}" if label else f"{v} {unit}")
        else:
            parts.append(f"{label}: {sval}" if label else sval)
    return " | ".join(parts)


def _kv_line(cells):
    if len(cells) == 1:
        return cells[0]
    if len(cells) == 2:
        label, val = cells
        unit = header_unit(label)
        if unit and _num(val):
            return f"{label}: {_clean_num(val)} {unit}"
        return f"{label}: {val}"
    if len(cells) == 3 and _num(cells[1]):
        unit = extract.resolve_unit(cells[2])
        if unit:
            return f"{cells[0]}: {_clean_num(cells[1])} {unit}"
    return " | ".join(cells)


def table_to_text(rows):
    """Flatten rows (list of lists) into FTS-friendly, unit-bearing text.

    Header-style tables (first row is all names) inject the header unit into
    each cell. Key-value sheets are detected when the first row already
    contains a bare number — headers are names, data rows have values."""
    norm = []
    for r in rows or []:
        norm.append([("" if c is None else str(c)).strip() for c in r])
    norm = [r for r in norm if any(r)]
    if not norm:
        return ""

    lines = []
    while norm and sum(1 for c in norm[0] if c) == 1:  # leading title/section rows
        lines.append(next(c for c in norm[0] if c))
        norm = norm[1:]
    if not norm:
        return "\n".join(lines)

    header = norm[0]
    if any(_num(c) for c in header if c):
        for r in norm:  # first row is already data -> key-value sheet
            lines.append(_kv_line([c for c in r if c]))
    else:
        lines.append(" | ".join(c for c in header if c))
        for r in norm[1:]:
            cells = [c for c in r if c]
            lines.append(cells[0] if len(cells) == 1 else row_to_text(header, r))
    return "\n".join(ln for ln in lines if ln and ln.strip())


def flatten_kv(obj, prefix=""):
    """Flatten nested dict/list JSON into [(dotted_path, scalar)] pairs."""
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            out += flatten_kv(v, f"{prefix}.{k}" if prefix else str(k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out += flatten_kv(v, f"{prefix}[{i}]")
    else:
        out.append((prefix, obj))
    return out


def kv_to_text(pairs):
    """Render flattened key/value pairs, injecting a unit sniffed from the key."""
    lines = []
    for key, val in pairs:
        sval = "" if val is None else str(val)
        if not sval.strip():
            continue
        label = key.replace("_", " ").replace(".", " ").replace("[", " ").replace("]", " ")
        unit = header_unit(label)
        if unit and _num(sval):
            lines.append(f"{key}: {_clean_num(sval)} {unit}")
        else:
            lines.append(f"{key}: {sval}")
    return "\n".join(lines)
