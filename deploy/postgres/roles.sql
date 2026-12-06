-- Run once as the provisioning administrator in a dedicated, empty database.
-- Role names are cluster-wide; collisions intentionally abort the transaction.
\set ON_ERROR_STOP on
BEGIN;
CREATE ROLE archive_api NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE ROLE archive_ingestion NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE ROLE archive_migration NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE ROLE archive_admin NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;

-- Do not allow anonymous/default database access, temporary objects, or
-- creation of objects in the shared public schema.
SELECT format('REVOKE ALL ON DATABASE %I FROM PUBLIC', current_database()) \gexec
SELECT format('GRANT CONNECT ON DATABASE %I TO archive_api, archive_ingestion, archive_migration, archive_admin', current_database()) \gexec
REVOKE ALL ON SCHEMA public FROM PUBLIC;

-- Only migration owns application schemas. Keep public projections separate
-- from internal storage/import metadata and administrative records.
CREATE SCHEMA archive AUTHORIZATION archive_migration;
CREATE SCHEMA archive_internal AUTHORIZATION archive_migration;
CREATE SCHEMA archive_control AUTHORIZATION archive_migration;
REVOKE ALL ON SCHEMA archive, archive_internal, archive_control FROM PUBLIC;
GRANT USAGE ON SCHEMA archive TO archive_api, archive_ingestion, archive_admin;
GRANT USAGE ON SCHEMA archive_internal TO archive_ingestion, archive_admin;
GRANT USAGE ON SCHEMA archive_control TO archive_admin;

-- Default grants apply only to objects created as the migration owner.
-- PostgreSQL's global default EXECUTE grant on routines must be revoked
-- globally (a per-schema default REVOKE cannot subtract a global grant).
ALTER DEFAULT PRIVILEGES FOR ROLE archive_migration REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
ALTER DEFAULT PRIVILEGES FOR ROLE archive_migration REVOKE USAGE ON TYPES FROM PUBLIC;

ALTER DEFAULT PRIVILEGES FOR ROLE archive_migration IN SCHEMA archive
    GRANT SELECT ON TABLES TO archive_api, archive_admin;
ALTER DEFAULT PRIVILEGES FOR ROLE archive_migration IN SCHEMA archive, archive_internal
    GRANT SELECT, INSERT, UPDATE ON TABLES TO archive_ingestion;
ALTER DEFAULT PRIVILEGES FOR ROLE archive_migration IN SCHEMA archive_internal
    GRANT SELECT ON TABLES TO archive_admin;
ALTER DEFAULT PRIVILEGES FOR ROLE archive_migration IN SCHEMA archive_control
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO archive_admin;
ALTER DEFAULT PRIVILEGES FOR ROLE archive_migration IN SCHEMA archive, archive_internal
    GRANT USAGE ON SEQUENCES TO archive_ingestion;
ALTER DEFAULT PRIVILEGES FOR ROLE archive_migration IN SCHEMA archive_control
    GRANT USAGE ON SEQUENCES TO archive_admin;
ALTER DEFAULT PRIVILEGES FOR ROLE archive_migration IN SCHEMA archive
    GRANT USAGE ON TYPES TO archive_api, archive_ingestion, archive_admin;
ALTER DEFAULT PRIVILEGES FOR ROLE archive_migration IN SCHEMA archive_internal
    GRANT USAGE ON TYPES TO archive_ingestion, archive_admin;
ALTER DEFAULT PRIVILEGES FOR ROLE archive_migration IN SCHEMA archive_control
    GRANT USAGE ON TYPES TO archive_admin;
COMMIT;
