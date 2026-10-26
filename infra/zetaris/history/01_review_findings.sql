-- Past review findings. The Trishul API appends a row for every finding it
-- reports when TRISHUL_HISTORY_DSN points here; Zetaris reads the table as the
-- TRISHUL_HISTORY datasource.
CREATE TABLE IF NOT EXISTS review_findings (
    id BIGSERIAL PRIMARY KEY,
    review_id TEXT NOT NULL,
    reviewed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    repository TEXT NOT NULL,
    source TEXT NOT NULL,
    file TEXT NOT NULL,
    line INTEGER NOT NULL,
    severity TEXT NOT NULL,
    category TEXT NOT NULL,
    title TEXT NOT NULL,
    agent TEXT NOT NULL DEFAULT '',
    cwe_id INTEGER
);

CREATE INDEX IF NOT EXISTS review_findings_cwe ON review_findings (cwe_id);
CREATE INDEX IF NOT EXISTS review_findings_title ON review_findings (title);
