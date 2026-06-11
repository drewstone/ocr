-- Postgres schema for the local OCR / mechanical-spec store.
-- Idempotent: safe to run on init and re-init.

CREATE EXTENSION IF NOT EXISTS pg_trgm;   -- fuzzy / typo-tolerant matching

CREATE TABLE IF NOT EXISTS documents (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    path           text UNIQUE NOT NULL,
    sha256         text NOT NULL,
    filename       text NOT NULL,
    doc_type       text,            -- inferred: datasheet | drawing | specification | document
    part_number    text,
    drawing_number text,
    revision       text,
    title          text,
    page_count     int,
    source         text,            -- pdf_text | vision | tesseract | text | mixed
    bytes          bigint,
    full_text      text,
    -- generated FTS column: no trigger to maintain, always in sync.
    tsv            tsvector GENERATED ALWAYS AS (to_tsvector('english', coalesce(full_text,''))) STORED,
    ingested_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS documents_tsv_idx   ON documents USING gin(tsv);
CREATE INDEX IF NOT EXISTS documents_trgm_idx  ON documents USING gin(full_text gin_trgm_ops);
CREATE INDEX IF NOT EXISTS documents_part_idx  ON documents(part_number);
CREATE INDEX IF NOT EXISTS documents_rev_idx   ON documents(revision);

CREATE TABLE IF NOT EXISTS pages (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id bigint NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page_no     int NOT NULL,
    text        text,
    tsv         tsvector GENERATED ALWAYS AS (to_tsvector('english', coalesce(text,''))) STORED,
    UNIQUE(document_id, page_no)
);
CREATE INDEX IF NOT EXISTS pages_tsv_idx ON pages USING gin(tsv);

-- Positioned text lines (Tesseract TSV for images/scans, pdftotext bbox for
-- PDF text layers). Coordinates are normalized 0..1, origin TOP-LEFT — but by
-- default (OCR_GEOMETRY=zone) x/y/w/h are NULL: only the coarse 3x3 `zone`
-- and the `relations` graph below are kept, so the database can answer
-- adjacency questions without containing enough geometry to re-plot the
-- source drawing. OCR_GEOMETRY=full stores exact boxes; =none stores neither.
CREATE TABLE IF NOT EXISTS blocks (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id bigint NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page_no     int NOT NULL,
    idx         int,             -- reading-order index within the page
    text        text,
    zone        text,            -- 'top-left' .. 'bottom-right' (3x3)
    x real, y real, w real, h real,
    confidence  real
);
CREATE INDEX IF NOT EXISTS blocks_doc_idx ON blocks(document_id, page_no);
CREATE UNIQUE INDEX IF NOT EXISTS blocks_doc_page_idx_uq ON blocks(document_id, page_no, idx);
CREATE INDEX IF NOT EXISTS blocks_text_trgm_idx ON blocks USING gin(text gin_trgm_ops);
ALTER TABLE blocks ADD COLUMN IF NOT EXISTS idx int;
ALTER TABLE blocks ADD COLUMN IF NOT EXISTS zone text;

-- The layout graph: which text blocks sat next to which on the page.
-- relation semantics: block b_idx <relation> block a_idx, relation in
-- right_of | below | near (near is symmetric); bucket in adjacent | close.
CREATE TABLE IF NOT EXISTS relations (
    document_id bigint NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page_no     int NOT NULL,
    a_idx       int NOT NULL,
    b_idx       int NOT NULL,
    relation    text NOT NULL,
    bucket      text
);
CREATE INDEX IF NOT EXISTS relations_doc_idx ON relations(document_id, page_no);

-- The heart of value-based querying. Every physical quantity is normalized to
-- a canonical SI unit (si_value/si_unit) so a query bound in any unit can be
-- compared across documents.
CREATE TABLE IF NOT EXISTS measurements (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id bigint NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page_no     int,
    kind        text NOT NULL,   -- length|diameter|torque|pressure|temperature|mass|force|angle|power|voltage|current|frequency|speed|flow|capacitance
    value_num   double precision,
    value_max   double precision, -- upper bound for ranges / tolerance bands
    unit        text,             -- as written in the document
    si_value    double precision, -- value_num normalized to si_unit
    si_unit     text,
    raw         text NOT NULL,    -- exact matched substring
    context     text              -- preceding text (usually the parameter label)
);
CREATE INDEX IF NOT EXISTS meas_kind_idx     ON measurements(kind);
CREATE INDEX IF NOT EXISTS meas_kind_si_idx  ON measurements(kind, si_value);
CREATE INDEX IF NOT EXISTS meas_doc_idx      ON measurements(document_id);
CREATE INDEX IF NOT EXISTS meas_ctx_trgm_idx ON measurements USING gin(context gin_trgm_ops);

-- Non-numeric keys: standards, materials, thread designations, part/drawing/rev.
CREATE TABLE IF NOT EXISTS identifiers (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id bigint NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page_no     int,
    kind        text NOT NULL,   -- standard|material|thread|part_number|drawing_number|revision
    value       text NOT NULL,
    value_norm  text,            -- upper/stripped for matching
    raw         text,
    context     text
);
CREATE INDEX IF NOT EXISTS ident_kind_val_idx  ON identifiers(kind, value_norm);
CREATE INDEX IF NOT EXISTS ident_doc_idx       ON identifiers(document_id);
CREATE INDEX IF NOT EXISTS ident_val_trgm_idx  ON identifiers USING gin(value_norm gin_trgm_ops);
