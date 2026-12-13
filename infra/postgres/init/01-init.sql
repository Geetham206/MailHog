-- Runs once, on first initialisation of the pgdata volume (as the postgres superuser).
-- Creates the platform DB (resolve) and the sandbox DB (collectpro) with their roles.

CREATE ROLE resolve LOGIN PASSWORD 'resolve';
CREATE ROLE collectpro LOGIN PASSWORD 'collectpro';
CREATE ROLE collectpro_ro LOGIN PASSWORD 'collectpro_ro';

CREATE DATABASE resolve OWNER resolve;
CREATE DATABASE collectpro OWNER collectpro;

-- Platform DB: extensions need superuser for pgvector.
\connect resolve
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
GRANT ALL ON SCHEMA public TO resolve;

-- Sandbox DB: the read-only role may connect and use the schema. Table-level SELECT
-- grants (every table except `customers`, plus the masked view `v_customers`) are
-- applied by CollectPro itself after it creates its schema (see collectpro/db.py).
\connect collectpro
GRANT CONNECT ON DATABASE collectpro TO collectpro_ro;
GRANT USAGE ON SCHEMA public TO collectpro_ro;
ALTER ROLE collectpro_ro SET statement_timeout = '5s';
ALTER ROLE collectpro_ro SET default_transaction_read_only = on;
