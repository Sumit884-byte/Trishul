-- Source 1: past Trishul review findings, a Postgres JDBC datasource.
-- {{TRISHUL_HISTORY_JDBC_URL}} defaults to the compose service on the Zetaris
-- network: jdbc:postgresql://trishul-history:5432/trishul

CREATE DATASOURCE TRISHUL_HISTORY DESCRIBE BY "Trishul past review findings" OPTIONS (
    jdbcdriver "org.postgresql.Driver",
    jdbcurl "{{TRISHUL_HISTORY_JDBC_URL}}",
    username "trishul",
    password "{{TRISHUL_HISTORY_PASSWORD}}"
);

REGISTER DATASOURCE TABLES FROM TRISHUL_HISTORY;
