import psycopg

from . import config  # noqa: F401  (DSN + OCR_GEOMETRY)


def connect():
    return psycopg.connect(config.DSN)


def init_db():
    sql = config.SCHEMA.read_text()
    with connect() as conn:
        conn.execute(sql)
        conn.commit()


def doc_by_hash(conn, sha256):
    row = conn.execute("SELECT id FROM documents WHERE sha256 = %s", (sha256,)).fetchone()
    return row[0] if row else None


def delete_by_path(conn, path):
    conn.execute("DELETE FROM documents WHERE path = %s", (path,))


_DOC_COLS = [
    "path", "sha256", "filename", "doc_type", "part_number", "drawing_number",
    "revision", "title", "page_count", "source", "bytes", "full_text",
]


def insert_document(conn, **fields):
    vals = [fields.get(c) for c in _DOC_COLS]
    q = "INSERT INTO documents ({}) VALUES ({}) RETURNING id".format(
        ", ".join(_DOC_COLS), ", ".join(["%s"] * len(_DOC_COLS)))
    return conn.execute(q, vals).fetchone()[0]


def insert_pages(conn, doc_id, pages):
    rows = [(doc_id, p["page_no"], p["text"]) for p in pages]
    if rows:
        conn.cursor().executemany(
            "INSERT INTO pages (document_id, page_no, text) VALUES (%s, %s, %s)", rows)


def insert_blocks(conn, doc_id, pages):
    """Store text blocks honoring OCR_GEOMETRY: exact boxes only in 'full' mode,
    zone-only by default, nothing spatial in 'none' mode."""
    mode = config.OCR_GEOMETRY
    if mode == "none":
        return
    rows = []
    for p in pages:
        zones = p.get("zones") or []
        for k, b in enumerate(p.get("blocks", [])):
            zone = zones[k] if k < len(zones) else None
            coords = (b["x"], b["y"], b["w"], b["h"]) if mode == "full" else (None, None, None, None)
            rows.append((doc_id, p["page_no"], k, b["text"], zone, *coords, b["conf"]))
    if rows:
        conn.cursor().executemany(
            "INSERT INTO blocks (document_id, page_no, idx, text, zone, x, y, w, h, confidence) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)", rows)


def insert_relations(conn, doc_id, pages):
    rows = [(doc_id, p["page_no"], a, b, rel, bucket)
            for p in pages for (a, b, rel, bucket) in p.get("edges", [])]
    if rows:
        conn.cursor().executemany(
            "INSERT INTO relations (document_id, page_no, a_idx, b_idx, relation, bucket) "
            "VALUES (%s, %s, %s, %s, %s, %s)", rows)


def insert_measurements(conn, doc_id, items):
    rows = [(doc_id, m["page_no"], m["kind"], m["value_num"], m["value_max"],
             m["unit"], m["si_value"], m["si_unit"], m["raw"], m["context"]) for m in items]
    if rows:
        conn.cursor().executemany(
            "INSERT INTO measurements "
            "(document_id, page_no, kind, value_num, value_max, unit, si_value, si_unit, raw, context) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)", rows)


def insert_identifiers(conn, doc_id, items):
    rows = [(doc_id, i["page_no"], i["kind"], i["value"], i["value_norm"],
             i["raw"], i["context"]) for i in items]
    if rows:
        conn.cursor().executemany(
            "INSERT INTO identifiers (document_id, page_no, kind, value, value_norm, raw, context) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s)", rows)
