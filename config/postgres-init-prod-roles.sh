#!/usr/bin/env bash
# Alter 3D Print — Production Least-Privilege PostgreSQL Role & DB Initializer (SEC-R10 M1)
# Mounted :ro at /docker-entrypoint-initdb.d/10-init-prod-roles.sh in compose.prod.yaml.
# Safe to re-run idempotently against an existing PostgreSQL 16 cluster.
set -euo pipefail

PG_ADMIN="${POSTGRES_USER:?POSTGRES_USER is required}"
PG_ADMIN_DB="${POSTGRES_DB:-postgres}"
ODOO_USER="${ODOO_DB_USER:?ODOO_DB_USER is required}"
ODOO_PASS="${ODOO_DB_PASSWORD:?ODOO_DB_PASSWORD is required}"
ODOO_DB="${ODOO_PROD_DB:-alter3d_prod}"
EVO_USER="${EVOLUTION_DB_USER:?EVOLUTION_DB_USER is required}"
EVO_PASS="${EVOLUTION_DB_PASSWORD:?EVOLUTION_DB_PASSWORD is required}"
EVO_DB="${EVOLUTION_PROD_DB:-alter3d_evolution}"

valid_ident() {
    [[ "$1" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]]
}

for ident_name in PG_ADMIN ODOO_USER ODOO_DB EVO_USER EVO_DB; do
    val="${!ident_name}"
    if ! valid_ident "$val"; then
        echo "[M1-ERROR] Invalid SQL identifier for ${ident_name}: '${val}'" >&2
        exit 1
    fi
done

if [[ "${ODOO_USER,,}" == "${PG_ADMIN,,}" ]] || [[ "${ODOO_USER,,}" == "postgres" ]]; then
    echo "[M1-ERROR] ODOO_DB_USER ('${ODOO_USER}') must not equal cluster superuser POSTGRES_USER ('${PG_ADMIN}')." >&2
    exit 1
fi
if [[ "${EVO_USER,,}" == "${PG_ADMIN,,}" ]] || [[ "${EVO_USER,,}" == "postgres" ]]; then
    echo "[M1-ERROR] EVOLUTION_DB_USER ('${EVO_USER}') must not equal cluster superuser POSTGRES_USER ('${PG_ADMIN}')." >&2
    exit 1
fi
if [[ "${ODOO_USER,,}" == "${EVO_USER,,}" ]]; then
    echo "[M1-ERROR] ODOO_DB_USER and EVOLUTION_DB_USER must be separate roles." >&2
    exit 1
fi
if [[ "${ODOO_DB,,}" == "${EVO_DB,,}" ]]; then
    echo "[M1-ERROR] ODOO_PROD_DB and EVOLUTION_PROD_DB must be separate databases." >&2
    exit 1
fi

psql -v ON_ERROR_STOP=1 \
    --username "$PG_ADMIN" \
    --dbname "$PG_ADMIN_DB" \
    -v odoo_user="$ODOO_USER" \
    -v odoo_pass="$ODOO_PASS" \
    -v evo_user="$EVO_USER" \
    -v evo_pass="$EVO_PASS" <<'EOSQL'
SELECT format('CREATE ROLE %I LOGIN NOSUPERUSER NOCREATEROLE NOCREATEDB NOREPLICATION NOBYPASSRLS PASSWORD %L', :'odoo_user', :'odoo_pass')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'odoo_user')
\gexec
ALTER ROLE :"odoo_user" WITH LOGIN NOSUPERUSER NOCREATEROLE NOCREATEDB NOREPLICATION NOBYPASSRLS PASSWORD :'odoo_pass';

SELECT format('CREATE ROLE %I LOGIN NOSUPERUSER NOCREATEROLE NOCREATEDB NOREPLICATION NOBYPASSRLS PASSWORD %L', :'evo_user', :'evo_pass')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'evo_user')
\gexec
ALTER ROLE :"evo_user" WITH LOGIN NOSUPERUSER NOCREATEROLE NOCREATEDB NOREPLICATION NOBYPASSRLS PASSWORD :'evo_pass';
EOSQL

psql -v ON_ERROR_STOP=1 \
    --username "$PG_ADMIN" \
    --dbname "$PG_ADMIN_DB" \
    -v odoo_user="$ODOO_USER" \
    -v odoo_db="$ODOO_DB" \
    -v evo_user="$EVO_USER" \
    -v evo_db="$EVO_DB" <<'EOSQL'
SELECT format('CREATE DATABASE %I OWNER %I', :'odoo_db', :'odoo_user')
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = :'odoo_db')
\gexec
ALTER DATABASE :"odoo_db" OWNER TO :"odoo_user";
REVOKE ALL ON DATABASE :"odoo_db" FROM PUBLIC;
REVOKE ALL ON DATABASE :"odoo_db" FROM :"evo_user";
GRANT CONNECT, TEMPORARY ON DATABASE :"odoo_db" TO :"odoo_user";

SELECT format('CREATE DATABASE %I OWNER %I', :'evo_db', :'evo_user')
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = :'evo_db')
\gexec
ALTER DATABASE :"evo_db" OWNER TO :"evo_user";
REVOKE ALL ON DATABASE :"evo_db" FROM PUBLIC;
REVOKE ALL ON DATABASE :"evo_db" FROM :"odoo_user";
GRANT CONNECT, TEMPORARY ON DATABASE :"evo_db" TO :"evo_user";
EOSQL

psql -v ON_ERROR_STOP=1 \
    --username "$PG_ADMIN" \
    --dbname "$ODOO_DB" \
    -v odoo_user="$ODOO_USER" \
    -v evo_user="$EVO_USER" <<'EOSQL'
REVOKE ALL ON SCHEMA public FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM :"evo_user";
ALTER SCHEMA public OWNER TO :"odoo_user";
GRANT ALL ON SCHEMA public TO :"odoo_user";
EOSQL

psql -v ON_ERROR_STOP=1 \
    --username "$PG_ADMIN" \
    --dbname "$EVO_DB" \
    -v odoo_user="$ODOO_USER" \
    -v evo_user="$EVO_USER" <<'EOSQL'
REVOKE ALL ON SCHEMA public FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM :"odoo_user";
ALTER SCHEMA public OWNER TO :"evo_user";
GRANT ALL ON SCHEMA public TO :"evo_user";
EOSQL

echo "[M1-OK] Provisioned isolated NOSUPERUSER roles '${ODOO_USER}' (db=${ODOO_DB}) and '${EVO_USER}' (db=${EVO_DB})."
