import hashlib
from pathlib import Path

from . import config, db, extract, readers, spatial

SUPPORTED = readers.SUPPORTED


def _sha256(path):
    h = hashlib.sha256()
    h.update(Path(path).read_bytes())
    return h.hexdigest()


def ingest_file(path, reingest=False):
    path = Path(path).resolve()
    sha = _sha256(path)
    with db.connect() as conn:
        existing = db.doc_by_hash(conn, sha)
        if existing and not reingest:
            return {"path": str(path), "status": "skipped", "document_id": existing}

        db.delete_by_path(conn, str(path))  # path is unique; replace on re-ingest/change
        source, pages = readers.read_file(path)
        full_text = "\n\n".join(p["text"] for p in pages)
        meta = extract.infer_doc_meta(full_text)

        doc_id = db.insert_document(
            conn, path=str(path), sha256=sha, filename=path.name,
            doc_type=meta["doc_type"], part_number=meta["part_number"],
            drawing_number=meta["drawing_number"], revision=meta["revision"],
            title=meta["title"], page_count=len(pages), source=source,
            bytes=path.stat().st_size, full_text=full_text)

        if config.OCR_GEOMETRY != "none":
            for p in pages:
                bl = p.get("blocks") or []
                p["zones"] = [spatial.zone(b) for b in bl]
                p["edges"] = spatial.page_relations(bl)

        db.insert_pages(conn, doc_id, pages)
        db.insert_blocks(conn, doc_id, pages)
        db.insert_relations(conn, doc_id, pages)

        meas, idents = [], []
        for p in pages:
            meas += extract.extract_measurements(p["text"], p["page_no"])
            idents += extract.extract_identifiers(p["text"], p["page_no"])
        db.insert_measurements(conn, doc_id, meas)
        db.insert_identifiers(conn, doc_id, idents)

        conn.commit()
        return {"path": str(path), "status": "ingested", "document_id": doc_id,
                "source": source, "pages": len(pages),
                "measurements": len(meas), "identifiers": len(idents)}


def _is_junk(rel_parts):
    # hidden files/dirs (.DS_Store, .venv) and Office lock files (~$report.xlsx)
    return any(p.startswith(".") or p.startswith("~$") for p in rel_parts)


def ingest_path(target, reingest=False):
    """Ingest a file or a folder (recursive). Returns (results, ignored_ext_counts).
    One bad file never aborts the rest of a messy folder."""
    p = Path(target)
    results, ignored, files = [], {}, []
    if p.is_dir():
        for f in sorted(p.rglob("*")):
            if not f.is_file() or _is_junk(f.relative_to(p).parts):
                continue
            if f.suffix.lower() in SUPPORTED:
                files.append(f)
            else:
                ext = f.suffix.lower() or "(no extension)"
                ignored[ext] = ignored.get(ext, 0) + 1
    elif p.is_file():
        files = [p]
    else:
        results.append({"path": str(p), "status": "error", "error": "no such file or folder"})

    for f in files:
        try:
            results.append(ingest_file(f, reingest))
        except Exception as e:
            results.append({"path": str(f), "status": "error", "error": str(e)})
    return results, ignored
