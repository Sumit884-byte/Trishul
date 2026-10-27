-- Source 2: the MITRE CWE catalog (cwe-api.mitre.org), a Lightning REST table.
-- The setup script fills {{TRISHUL_CWE_IDS}} from CATALOG_CWE in
-- apps/api/trishul/evidence.py, the CWE entries Trishul's rules map to.

CREATE LIGHTNING DATABASE TRISHUL_CWE DESCRIBE BY "MITRE CWE weaknesses that Trishul review rules map to";

CREATE LIGHTNING REST TABLE weakness_raw FROM TRISHUL_CWE REQUEST(
    endpoint "https://cwe-api.mitre.org/api/v1/cwe/weakness/{{TRISHUL_CWE_IDS}}",
    method "get",
    response_type "json",
    http_encoding "URLENCODED"
) HEADER (
    user-agent "{{ZETARIS_USER_AGENT}}"
) BODY ();

CREATE SCHEMASTORE CONTAINER trishul;

CREATE OR REPLACE SCHEMASTORE VIEW cwe_weaknesses WITH CONTAINER trishul AS
SELECT CAST(w.`ID` AS INT) AS cwe_id,
       w.`Name` AS cwe_name,
       w.`Abstraction` AS abstraction,
       w.`LikelihoodOfExploit` AS likelihood_of_exploit
FROM trishul_cwe.weakness_raw
LATERAL VIEW explode(`Weaknesses`) AS w;
