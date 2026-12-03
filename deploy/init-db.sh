#!/bin/sh
set -eu

psql --username "$POSTGRES_USER" --dbname postgres --set ON_ERROR_STOP=1 <<'SQL'
\getenv app_password PP_DB_PASSWORD
CREATE ROLE pp_app LOGIN PASSWORD :'app_password';
CREATE DATABASE pp_associates OWNER pp_app;
REVOKE CONNECT ON DATABASE pp_associates FROM PUBLIC;
SQL
