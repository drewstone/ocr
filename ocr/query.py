from . import db


def search_text(q, limit=20):
    """Full-text search (ranked, stemmed). Falls back to substring match."""
    with db.connect() as c:
        rows = c.execute(
            """
            SELECT d.id, d.filename, d.part_number,
                   ts_rank(d.tsv, plainto_tsquery('english', %s)) AS rank,
                   ts_headline('english', d.full_text, plainto_tsquery('english', %s),
                       'MaxFragments=2, MinWords=3, MaxWords=14, StartSel=«, StopSel=»') AS snippet
            FROM documents d
            WHERE d.tsv @@ plainto_tsquery('english', %s)
            ORDER BY rank DESC
            LIMIT %s
            """, (q, q, q, limit)).fetchall()
        if rows:
            return "fts", rows
        rows = c.execute(
            """
            SELECT id, filename, part_number, 0.0, substring(full_text FROM 1 FOR 160)
            FROM documents WHERE full_text ILIKE %s LIMIT %s
            """, (f"%{q}%", limit)).fetchall()
        return "ilike", rows


def spec_query(kind, si_min=None, si_max=None, limit=50):
    """Numeric range query over normalized measurements (compares in SI)."""
    cond, args = ["m.kind = %s"], [kind]
    if si_min is not None:
        cond.append("m.si_value >= %s")
        args.append(si_min)
    if si_max is not None:
        cond.append("m.si_value <= %s")
        args.append(si_max)
    args.append(limit)
    with db.connect() as c:
        return c.execute(
            f"""
            SELECT d.id, d.filename, m.kind, m.value_num, m.unit,
                   m.si_value, m.si_unit, m.raw, m.context
            FROM measurements m JOIN documents d ON d.id = m.document_id
            WHERE {' AND '.join(cond)}
            ORDER BY m.si_value
            LIMIT %s
            """, args).fetchall()


def id_query(value, kind=None, limit=50):
    """Identifier lookup with fuzzy (trigram) ranking."""
    needle = value.upper()
    like = f"%{needle}%"
    with db.connect() as c:
        if kind and needle:
            return c.execute(
                """
                SELECT d.id, d.filename, i.kind, i.value, i.context,
                       similarity(i.value_norm, %s) AS s
                FROM identifiers i JOIN documents d ON d.id = i.document_id
                WHERE i.kind = %s AND i.value_norm ILIKE %s
                ORDER BY s DESC LIMIT %s
                """, (needle, kind, like, limit)).fetchall()
        if kind:
            return c.execute(
                """
                SELECT d.id, d.filename, i.kind, i.value, i.context, 1.0
                FROM identifiers i JOIN documents d ON d.id = i.document_id
                WHERE i.kind = %s ORDER BY i.value_norm LIMIT %s
                """, (kind, limit)).fetchall()
        return c.execute(
            """
            SELECT d.id, d.filename, i.kind, i.value, i.context,
                   similarity(i.value_norm, %s) AS s
            FROM identifiers i JOIN documents d ON d.id = i.document_id
            WHERE i.value_norm ILIKE %s
            ORDER BY s DESC LIMIT %s
            """, (needle, like, limit)).fetchall()


def doc_detail(doc_id):
    with db.connect() as c:
        d = c.execute(
            """SELECT id, filename, doc_type, part_number, drawing_number, revision,
                      title, page_count, source, ingested_at
               FROM documents WHERE id = %s""", (doc_id,)).fetchone()
        if not d:
            return None, [], []
        meas = c.execute(
            """SELECT kind, value_num, unit, si_value, si_unit, raw, context, page_no
               FROM measurements WHERE document_id = %s ORDER BY kind, si_value""",
            (doc_id,)).fetchall()
        idents = c.execute(
            """SELECT kind, value, context, page_no
               FROM identifiers WHERE document_id = %s ORDER BY kind, value""",
            (doc_id,)).fetchall()
        return d, meas, idents


_INVERSE = {"right_of": "left_of", "below": "above", "near": "near"}
_DIRECTION = {"right_of": "right", "left_of": "left", "below": "below",
              "above": "above", "near": "near"}


def near_query(text, doc_id=None, limit=40):
    """Layout-graph lookup: find blocks matching `text`, return what sat next to
    them on the page. Works for OCR'd images/scans and text-layer PDFs."""
    like = f"%{text}%"
    cond = "WHERE b.text ILIKE %s AND b.idx IS NOT NULL"
    args = [like]
    if doc_id:
        cond += " AND b.document_id = %s"
        args.append(doc_id)
    out = []
    with db.connect() as c:
        anchors = c.execute(
            f"""SELECT b.document_id, d.filename, b.page_no, b.idx, b.text, b.zone
                FROM blocks b JOIN documents d ON d.id = b.document_id
                {cond} ORDER BY length(b.text) LIMIT 6""", args).fetchall()
        for docid, fn, pno, idx, btext, bzone in anchors:
            nbs = c.execute(
                """SELECT r.relation, r.bucket, r.a_idx, nb.text, nb.zone
                   FROM relations r
                   JOIN blocks nb ON nb.document_id = r.document_id
                        AND nb.page_no = r.page_no
                        AND nb.idx = CASE WHEN r.a_idx = %s THEN r.b_idx ELSE r.a_idx END
                   WHERE r.document_id = %s AND r.page_no = %s
                         AND (r.a_idx = %s OR r.b_idx = %s)
                   ORDER BY r.bucket, r.relation LIMIT %s""",
                (idx, docid, pno, idx, idx, limit)).fetchall()
            neighbors = []
            for rel, bucket, a_idx, ntext, nzone in nbs:
                rel = rel if a_idx == idx else _INVERSE.get(rel, rel)
                neighbors.append({"direction": _DIRECTION.get(rel, rel), "bucket": bucket,
                                  "text": ntext, "zone": nzone})
            out.append({"doc": docid, "file": fn, "page": pno, "anchor": btext,
                        "zone": bzone, "neighbors": neighbors})
    return out


def list_docs():
    with db.connect() as c:
        return c.execute(
            """SELECT id, filename, doc_type, part_number, page_count, source,
                      to_char(ingested_at, 'YYYY-MM-DD')
               FROM documents ORDER BY id""").fetchall()


def stats():
    with db.connect() as c:
        docs = c.execute("SELECT count(*) FROM documents").fetchone()[0]
        meas = c.execute("SELECT count(*) FROM measurements").fetchone()[0]
        idents = c.execute("SELECT count(*) FROM identifiers").fetchone()[0]
        by_kind = c.execute(
            "SELECT kind, count(*) FROM measurements GROUP BY kind ORDER BY 2 DESC").fetchall()
        return docs, meas, idents, by_kind


_EXPORTS = {
    "documents": """SELECT id, filename, path, doc_type, part_number, drawing_number,
                           revision, page_count, source, ingested_at
                    FROM documents ORDER BY id""",
    "measurements": """SELECT d.filename, m.page_no, m.kind, m.value_num, m.value_max,
                              m.unit, m.si_value, m.si_unit, m.raw, m.context
                       FROM measurements m JOIN documents d ON d.id = m.document_id
                       ORDER BY d.filename, m.kind, m.si_value""",
    "identifiers": """SELECT d.filename, i.page_no, i.kind, i.value, i.context
                      FROM identifiers i JOIN documents d ON d.id = i.document_id
                      ORDER BY d.filename, i.kind, i.value""",
}


def export_rows(what):
    with db.connect() as c:
        cur = c.execute(_EXPORTS[what])
        return [d.name for d in cur.description], cur.fetchall()
