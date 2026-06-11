"""Deterministic extraction of mechanical-spec keys from text. No ML.

Two kinds of keys:
  * measurements  -- physical quantities, normalized to a canonical SI unit so a
                     query bound in ANY unit can be compared across documents
                     (e.g. "torque > 50 Nm" also matches values written in lb-ft).
  * identifiers   -- standards, materials, thread designations, part/drawing/rev.

Unit matching is CASE-SENSITIVE on purpose: SI prefixes are case-significant
(mm vs Mm, mW vs MW, mPa vs MPa). Everything here is regex + lookup tables, so
results are explainable and run fully offline.
"""

import re

# ---------------------------------------------------------------------------
# Unit tables.  spelling -> (kind, si_unit, factor)   where value_si = value*factor
# Temperature is affine and handled separately (see _TEMP / _to_si).
# ---------------------------------------------------------------------------
_MULT_UNITS = {}


def _add(kind, si_unit, mapping):
    for spell, factor in mapping.items():
        _MULT_UNITS[spell] = (kind, si_unit, factor)


_add("length", "mm", {
    "mm": 1.0, "millimetre": 1.0, "millimeter": 1.0,
    "cm": 10.0, "centimetre": 10.0, "centimeter": 10.0,
    "m": 1000.0, "metre": 1000.0, "meter": 1000.0,
    "um": 0.001, "µm": 0.001, "micron": 0.001, "micrometre": 0.001, "micrometer": 0.001,
    "in": 25.4, "in.": 25.4, "inch": 25.4, "inches": 25.4, '"': 25.4,
    "ft": 304.8, "feet": 304.8, "foot": 304.8,
    "mil": 0.0254, "thou": 0.0254,
})
_add("torque", "N·m", {
    "Nm": 1.0, "N·m": 1.0, "N-m": 1.0, "N.m": 1.0,
    "mNm": 1e-3, "cNm": 1e-2, "Nmm": 1e-3,
    "kgf·m": 9.80665, "kgfm": 9.80665, "kgf-m": 9.80665,
    "kgf·cm": 0.0980665, "kgfcm": 0.0980665, "kgf-cm": 0.0980665,
    "lb-ft": 1.355818, "lbf-ft": 1.355818, "ft-lb": 1.355818, "ft-lbf": 1.355818, "ftlb": 1.355818,
    "lb-in": 0.1129848, "lbf-in": 0.1129848, "in-lb": 0.1129848, "inlb": 0.1129848,
})
_add("pressure", "kPa", {
    "Pa": 0.001, "kPa": 1.0, "MPa": 1000.0, "GPa": 1e6, "hPa": 0.1,
    "mbar": 0.1, "bar": 100.0,
    "psi": 6.894757, "PSI": 6.894757, "psia": 6.894757, "psig": 6.894757, "ksi": 6894.757,
    "atm": 101.325, "Torr": 0.1333224, "mmHg": 0.1333224,
    "N/mm²": 1000.0, "N/mm2": 1000.0, "kgf/cm²": 98.0665, "kgf/cm2": 98.0665,
})
_add("mass", "g", {
    "g": 1.0, "gram": 1.0, "grams": 1.0, "kg": 1000.0, "mg": 0.001,
    "lb": 453.592, "lbs": 453.592, "pound": 453.592, "pounds": 453.592,
    "oz": 28.3495, "tonne": 1e6,
})
_add("force", "N", {
    "N": 1.0, "kN": 1000.0, "MN": 1e6, "mN": 0.001,
    "kgf": 9.80665, "lbf": 4.448222,
})
_add("angle", "deg", {
    "°": 1.0, "deg": 1.0, "degree": 1.0, "degrees": 1.0,
    "rad": 57.29578, "radian": 57.29578, "radians": 57.29578,
    "arcmin": 1 / 60.0, "arcsec": 1 / 3600.0,
})
_add("power", "W", {"W": 1.0, "kW": 1000.0, "MW": 1e6, "mW": 0.001, "hp": 745.6999, "HP": 745.6999})
_add("voltage", "V", {"V": 1.0, "kV": 1000.0, "mV": 0.001, "µV": 1e-6, "uV": 1e-6})
_add("current", "A", {"A": 1.0, "mA": 0.001, "kA": 1000.0, "µA": 1e-6, "uA": 1e-6})
_add("frequency", "Hz", {"Hz": 1.0, "kHz": 1000.0, "MHz": 1e6, "GHz": 1e9})
_add("speed", "rpm", {"rpm": 1.0, "RPM": 1.0, "r/min": 1.0})
_add("flow", "L/min", {"L/min": 1.0, "l/min": 1.0, "lpm": 1.0, "GPM": 3.78541, "gpm": 3.78541, "mL/min": 0.001})
_add("capacitance", "F", {"F": 1.0, "mF": 1e-3, "µF": 1e-6, "uF": 1e-6, "nF": 1e-9, "pF": 1e-12})
_add("volume", "L", {
    "L": 1.0, "l": 1.0, "mL": 0.001, "ml": 0.001, "cL": 0.01, "cl": 0.01,
    "liter": 1.0, "litre": 1.0, "liters": 1.0, "litres": 1.0,
    "m³": 1000.0, "m3": 1000.0, "cm³": 0.001, "cm3": 0.001, "cc": 0.001,
    "gal": 3.785412, "gallon": 3.785412, "gallons": 3.785412,
    "in³": 0.0163871, "in3": 0.0163871, "ft³": 28.31685, "ft3": 28.31685,
})

# Temperature: affine, value_si expressed in °C.
_TEMP = {"°C", "°c", "degC", "°F", "°f", "degF", "K", "Kelvin"}

# kind -> canonical SI unit, for help text and "bounds assumed in ..." notes.
CANON = {}
for _u, (_k, _su, _f) in _MULT_UNITS.items():
    CANON.setdefault(_k, _su)
CANON["temperature"] = "°C"

_ALL_UNITS = sorted(set(_MULT_UNITS) | _TEMP, key=len, reverse=True)  # longest-first
_UNIT_ALT = "|".join(re.escape(u) for u in _ALL_UNITS)
_NUM = r"[-+]?\d+(?:\.\d+)?|\d+\s*/\s*\d+"

# Trailing "/" is rejected so an unknown compound ("22 N/mm" spring rate) is
# skipped entirely rather than mis-stored as its prefix unit ("22 N"). Known
# compounds (L/min, N/mm²...) still match: the alternation is longest-first.
# number [tolerance] unit  -- optional Ø/⌀ prefix flags a diameter.
_MEAS = re.compile(
    r"(?<![\w.])(?P<pre>[Ø⌀]\s*)?(?P<num>" + _NUM + r")"
    r"\s*(?P<tol>(?:±|\+/-)\s*\d+(?:\.\d+)?)?"
    r"\s*(?P<unit>" + _UNIT_ALT + r")(?![A-Za-z0-9²³/])"
)
# explicit ranges:  "10 to 20 mm"
_RANGE = re.compile(
    r"(?<![\w.])(?P<pre>[Ø⌀]\s*)?(?P<a>" + _NUM + r")\s*(?:to|thru|–|—|…|\.\.\.)\s*"
    r"(?P<b>" + _NUM + r")\s*(?P<unit>" + _UNIT_ALT + r")(?![A-Za-z0-9²³/])"
)


def _to_float(s):
    s = s.strip()
    if "/" in s:
        a, b = s.split("/")
        return float(a) / float(b)
    return float(s)


def _unit_info(unit):
    if unit in _TEMP:
        return ("temperature", "°C", None)
    return _MULT_UNITS.get(unit)


def _to_si(unit, value):
    if unit in _TEMP:
        u = unit.lower()
        if u in ("°f", "degf"):
            return (value - 32.0) * 5.0 / 9.0
        if u in ("k", "kelvin"):
            return value - 273.15
        return value  # °C
    info = _MULT_UNITS.get(unit)
    return value * info[2] if info else value


def _context(text, start, span=48):
    pre = text[max(0, start - span):start]
    return re.sub(r"\s+", " ", pre).strip()[-span:]


def _is_diameter(text, start, has_pre):
    if has_pre:
        return True
    # Look back to the start of the line (bounded), ignoring dot-leader fillers
    # like "Hole diameter ........ 0.500 in" so the label is still detected.
    line_start = text.rfind("\n", 0, start) + 1
    pre = text[max(line_start, start - 60):start].lower().replace(".", " ")
    return any(w in pre for w in ("dia", "bore", "ø", "⌀"))


def extract_measurements(text, page_no):
    if not text:
        return []
    out, spans = [], []
    for m in _RANGE.finditer(text):
        info = _unit_info(m.group("unit"))
        if not info:
            continue
        kind, si_unit, _ = info
        unit = m.group("unit")
        a, b = _to_float(m.group("a")), _to_float(m.group("b"))
        if kind == "length" and _is_diameter(text, m.start(), bool(m.group("pre"))):
            kind = "diameter"
        out.append({"page_no": page_no, "kind": kind, "value_num": a, "value_max": b,
                    "unit": unit, "si_value": _to_si(unit, a), "si_unit": si_unit,
                    "raw": m.group(0).strip(), "context": _context(text, m.start())})
        spans.append((m.start(), m.end()))

    for m in _MEAS.finditer(text):
        if any(s <= m.start() < e for s, e in spans):
            continue
        info = _unit_info(m.group("unit"))
        if not info:
            continue
        kind, si_unit, _ = info
        unit = m.group("unit")
        v = _to_float(m.group("num"))
        if kind == "length" and _is_diameter(text, m.start(), bool(m.group("pre"))):
            kind = "diameter"
        vmax = None
        if m.group("tol"):
            t = re.search(r"\d+(?:\.\d+)?", m.group("tol"))
            if t:
                vmax = v + float(t.group())
        out.append({"page_no": page_no, "kind": kind, "value_num": v, "value_max": vmax,
                    "unit": unit, "si_value": _to_si(unit, v), "si_unit": si_unit,
                    "raw": m.group(0).strip(), "context": _context(text, m.start())})
    return out


# ---------------------------------------------------------------------------
# Identifiers
# ---------------------------------------------------------------------------
_STD = re.compile(
    r"\b(?:ISO|IEC|ASTM|ASME|ANSI|DIN|EN|BS|JIS|SAE|AISI|UNS|MIL-STD|MIL|UL|API|NEMA|AWS|GB|GOST)"
    r"[\s-]?[A-Z]?\d[\w./-]*")
_MAT = re.compile(
    r"\b(?:SS\s?3\d{2}L?|AISI\s?\d{3,4}|3(?:04|10|16|21|47)L?|6061(?:-T\d)?|7075(?:-T\d)?|"
    r"2024(?:-T\d)?|5052|6063|Ti-?6Al-?4V|A36|A572|4140|4340|1018|1045|12L14|C360|"
    r"Inconel\s?\d{3}|Hastelloy\s?[A-Z]?\d*|PTFE|PEEK|Delrin|POM|UHMW)\b")
_MAT_WORD = re.compile(r"\b(?:stainless steel|carbon steel|alumin(?:i)?um|titanium|brass|bronze|nylon|HDPE|PVC|ABS)\b", re.I)
_THREAD = re.compile(
    r"\b(?:M\d+(?:\.\d+)?(?:\s?[x×]\s?\d+(?:\.\d+)?)?|(?:#\d+|\d+/\d+|\d+)\s?-\s?\d+\s?"
    r"(?:UNC|UNF|UNEF|UN|NPT|NPTF|BSPP|BSP|ACME))\b")
_PART = re.compile(r"(?:P/?N|Part\s*(?:No\.?|Number|#)?)\s*[:#]?\s*([A-Z0-9][A-Z0-9_./-]{2,})", re.I)
_DWG = re.compile(r"(?:Drawing|DWG|Dwg)\.?\s*(?:No\.?|#)?\s*[:#]?\s*([A-Z0-9][A-Z0-9_./-]{2,})", re.I)
# standalone drawing ids on schematics/title blocks: "DWG-9001", "dwg_7440"
_DWG_TOKEN = re.compile(r"\b(DWG[-_ ]?\d[\w.-]*)\b", re.I)
_REV = re.compile(r"\bRev(?:ision)?\.?\s*[:#]?\s*([A-Z0-9]{1,4})\b", re.I)


def extract_identifiers(text, page_no):
    if not text:
        return []
    out, seen = [], set()

    def add(kind, value, raw, start):
        v = value.strip().rstrip(".,;:")
        norm = v.upper()
        key = (kind, norm)
        if not v or key in seen:
            return
        seen.add(key)
        out.append({"page_no": page_no, "kind": kind, "value": v, "value_norm": norm,
                    "raw": raw.strip(), "context": _context(text, start)})

    for m in _STD.finditer(text):
        add("standard", m.group(0), m.group(0), m.start())
    for m in _MAT.finditer(text):
        add("material", m.group(0), m.group(0), m.start())
    for m in _MAT_WORD.finditer(text):
        add("material", m.group(0), m.group(0), m.start())
    for m in _THREAD.finditer(text):
        add("thread", m.group(0), m.group(0), m.start())
    for m in _PART.finditer(text):
        add("part_number", m.group(1), m.group(0), m.start())
    for m in _DWG.finditer(text):
        add("drawing_number", m.group(1), m.group(0), m.start())
    for m in _DWG_TOKEN.finditer(text):
        add("drawing_number", m.group(1), m.group(0), m.start())
    for m in _REV.finditer(text):
        add("revision", m.group(1), m.group(0), m.start())
    return out


def _first(rx, text):
    m = rx.search(text)
    return m.group(1).strip() if m else None


def infer_doc_meta(text):
    head = text[:1500].lower()
    title = ""
    for ln in text.splitlines():
        s = ln.strip()
        if len(s) >= 3 and not s.startswith("[sheet:"):
            title = s[:120]
            break
    if "datasheet" in head or "data sheet" in head:
        dt = "datasheet"
    elif "drawing" in head or "dwg" in head:
        dt = "drawing"
    elif "specification" in head or "spec." in head or "specs" in head:
        dt = "specification"
    else:
        dt = "document"
    return {"part_number": _first(_PART, text),
            "drawing_number": _first(_DWG, text) or _first(_DWG_TOKEN, text),
            "revision": _first(_REV, text), "title": title, "doc_type": dt}


# ---------------------------------------------------------------------------
# Public conversion + heuristic query parsing (the no-LLM "natural language")
# ---------------------------------------------------------------------------
_CI_UNITS = None
_UNIT_RESOLVE = None


def resolve_unit(token):
    """Map a unit token (any case) to a spelling the extractor recognizes, or None.
    Used by table/JSON readers to inject a header/key unit next to a bare cell value."""
    global _UNIT_RESOLVE
    if _UNIT_RESOLVE is None:
        _UNIT_RESOLVE = {u.lower(): u for u in _MULT_UNITS}
        _UNIT_RESOLVE.update({u.lower(): u for u in _TEMP})
    t = (token or "").strip()
    if t in _MULT_UNITS or t in _TEMP:
        return t
    return _UNIT_RESOLVE.get(t.lower())


def convert(value, unit):
    """Convert (value, unit-as-typed) to SI. Returns (si_value, kind, si_unit) or None.
    Falls back to case-insensitive unit lookup for CLI convenience."""
    global _CI_UNITS
    info = _unit_info(unit)
    if info:
        return (_to_si(unit, value), info[0], info[1])
    if _CI_UNITS is None:
        _CI_UNITS = {u.lower(): u for u in _MULT_UNITS}  # last spelling wins; fine for convenience
    canon = _CI_UNITS.get(unit.lower())
    if canon:
        info = _MULT_UNITS[canon]
        return (value * info[2], info[0], info[1])
    return None


_KIND_WORDS = {
    "torque": "torque", "diameter": "diameter", "dia": "diameter", "bore": "diameter",
    "od": "diameter", "i.d": "diameter", "o.d": "diameter",
    "length": "length", "width": "length", "height": "length", "thickness": "length",
    "depth": "length", "radius": "length",
    "pressure": "pressure", "temperature": "temperature", "temp": "temperature",
    "mass": "mass", "weight": "mass", "force": "force", "load": "force", "angle": "angle",
    "power": "power", "voltage": "voltage", "volt": "voltage", "current": "current",
    "amperage": "current", "frequency": "frequency", "speed": "speed", "rpm": "speed",
    "flow": "flow", "capacitance": "capacitance", "volume": "volume", "capacity": "volume",
}
_ID_WORDS = [("iso", "standard"), ("astm", "standard"), ("din", "standard"),
             ("standard", "standard"), ("material", "material"), ("thread", "thread"),
             ("part number", "part_number"), ("revision", "revision")]

_MINS = r"(?:>=|>|over|above|greater than|more than|at least|min(?:imum)?|exceed(?:ing)?)"
_MAXS = r"(?:<=|<|under|below|less than|fewer than|at most|max(?:imum)?|up to|within)"
_UNITTOK = r"[A-Za-zµ°/·²\"'.\-]+"


def _match_kind(ql):
    for word in sorted(_KIND_WORDS, key=len, reverse=True):
        if re.search(r"\b" + re.escape(word) + r"\b", ql):
            return _KIND_WORDS[word]
    return None


def _bound_si(kind, value, unit_tok):
    if unit_tok:
        c = convert(value, unit_tok)
        if c:
            return c[0]
    return value  # assume already in canonical SI for this kind


def parse_ask(q):
    """Best-effort interpretation of a plain query. Returns a dict with mode
    'spec' or 'id', or None to fall back to full-text search. Deterministic."""
    ql = q.lower()
    has_cmp = bool(re.search(_MINS + r"|" + _MAXS + r"|between", ql))

    kind = _match_kind(ql)
    if kind:
        mb = re.search(r"between\s+(" + _NUM + r")\s*(?:and|to|-)\s*(" + _NUM + r")\s*(" + _UNITTOK + r")?", ql)
        if mb:
            a, b = _to_float(mb.group(1)), _to_float(mb.group(2))
            u = mb.group(3)
            lo, hi = sorted((_bound_si(kind, a, u), _bound_si(kind, b, u)))
            return {"mode": "spec", "kind": kind, "si_min": lo, "si_max": hi, "hint": f"{a}–{b}"}
        mn = re.search(_MINS + r"\s+(" + _NUM + r")\s*(" + _UNITTOK + r")?", ql)
        if mn:
            return {"mode": "spec", "kind": kind, "si_min": _bound_si(kind, _to_float(mn.group(1)), mn.group(2)),
                    "si_max": None, "hint": f"≥ {mn.group(1)} {mn.group(2) or ''}".strip()}
        mx = re.search(_MAXS + r"\s+(" + _NUM + r")\s*(" + _UNITTOK + r")?", ql)
        if mx:
            return {"mode": "spec", "kind": kind, "si_min": None,
                    "si_max": _bound_si(kind, _to_float(mx.group(1)), mx.group(2)),
                    "hint": f"≤ {mx.group(1)} {mx.group(2) or ''}".strip()}
        if not has_cmp:
            return {"mode": "spec", "kind": kind, "si_min": None, "si_max": None, "hint": "all"}

    for word, k in _ID_WORDS:
        if word in ql:
            return {"mode": "id", "kind": k, "value": ""}
    return None
