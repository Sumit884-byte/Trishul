-- The saved join. Trishul queries this view once per finding, by cwe_id when
-- the finding maps to a CWE entry and by title otherwise.

CREATE OR REPLACE SCHEMASTORE VIEW finding_evidence WITH CONTAINER trishul AS
SELECT h.review_id,
       h.reviewed_at,
       h.repository,
       h.source,
       h.file,
       h.line,
       h.severity,
       h.category,
       h.title,
       h.cwe_id,
       c.cwe_name,
       c.likelihood_of_exploit
FROM trishul_history.review_findings h
LEFT JOIN trishul.cwe_weaknesses c ON h.cwe_id = c.cwe_id;

-- A REST table calls the API on every query. Replacing a view above drops the
-- cache, so this runs last.
CACHE TABLE trishul_cwe.weakness_raw;
