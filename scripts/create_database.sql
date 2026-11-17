-- Development databases on this PC's PostgreSQL. Run as the postgres superuser:
--   psql -U postgres -h localhost -v pw="'<password>'" -f scripts/create_database.sql
-- (scripts/setup_database.ps1 does this, and writes .env). The login owns its two databases and
-- nothing else: no superuser, no CREATEDB.
CREATE ROLE dev_gmail LOGIN PASSWORD :pw;
CREATE DATABASE dev_gmail OWNER dev_gmail;
CREATE DATABASE dev_gmail_test OWNER dev_gmail;
