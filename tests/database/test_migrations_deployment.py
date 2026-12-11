"""Deployment guard regressions; no production endpoint is used."""

import os
import unittest
from uuid import uuid4

from tools.database.migrations import deployment_options, deploy, load_migrations


class DeploymentOptionsTest(unittest.TestCase):
    def setUp(self):
        self.env = dict(PGHOST="db.example.test", PGPORT="5432", PGDATABASE="archive",
                        PGUSER="migration_login", PGPASSWORD="synthetic-only")

    def test_explicit_tls_and_role(self):
        options = deployment_options(self.env)
        self.assertEqual(options["sslmode"], "verify-full")
        self.assertEqual(options["sslrootcert"], "system")
        self.assertEqual(options["host"], self.env["PGHOST"])
        self.assertEqual(options["dbname"], self.env["PGDATABASE"])
        self.assertEqual(options["user"], self.env["PGUSER"])
        self.assertEqual(options["port"], 5432)
        self.assertTrue(options["autocommit"])
        self.assertIn("role=archive_migration", options["options"])
        self.assertIn("search_path=archive_internal,pg_catalog", options["options"])

    def test_missing_and_invalid_target(self):
        for name in self.env:
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    deployment_options(dict(self.env, **{name: ""}))
        for host in ("/tmp", "a,b", "a b"):
            with self.subTest(host=host), self.assertRaises(ValueError):
                deployment_options(dict(self.env, PGHOST=host))
        for port in ("0", "65536", "not-a-port"):
            with self.subTest(port=port), self.assertRaises(ValueError):
                deployment_options(dict(self.env, PGPORT=port))


@unittest.skipUnless(os.getenv("ARCHIVE_TEST_MIGRATION_DSN"),
                     "PostgreSQL migration service not configured")
class DeploymentDatabaseTest(unittest.TestCase):
    def test_checked_role_schema_and_repeated_release(self):
        import psycopg
        from psycopg import sql

        login = "deployment_" + uuid4().hex
        identifier = sql.Identifier(login)
        with psycopg.connect(os.environ["ARCHIVE_TEST_MIGRATION_DSN"],
                             autocommit=True) as connection:
            database = connection.info.dbname
            connection.execute("CREATE ROLE archive_migration NOLOGIN")
            try:
                connection.execute(sql.SQL("CREATE ROLE {} LOGIN NOINHERIT").format(identifier))
                try:
                    connection.execute(sql.SQL("GRANT archive_migration TO {}").format(identifier))
                    connection.execute("CREATE SCHEMA archive_internal AUTHORIZATION archive_migration")
                    try:
                        connection.execute(sql.SQL("SET SESSION AUTHORIZATION {}").format(identifier))
                        connection.execute("SET ROLE archive_migration")
                        connection.execute("SET search_path TO archive_internal, pg_catalog")
                        with self.assertRaises(ValueError):
                            deploy(connection, database + "_wrong", login)
                        with self.assertRaises(ValueError):
                            deploy(connection, database, login + "_wrong")
                        connection.execute("SET search_path TO public, pg_catalog")
                        with self.assertRaises(ValueError):
                            deploy(connection, database, login)
                        connection.execute("SET search_path TO archive_internal, pg_catalog")
                        self.assertIsNone(connection.execute(
                            "SELECT to_regclass('archive_internal.archive_schema_migrations')"
                        ).fetchone()[0])
                        # A failed guard never invokes the migration writer.
                        connection.execute("RESET ROLE")
                        with self.assertRaises(ValueError):
                            deploy(connection, database, login)
                        connection.execute("SET ROLE archive_migration")
                        self.assertEqual(deploy(connection, database, login),
                                         [item.version for item in load_migrations()])
                        self.assertEqual(deploy(connection, database, login), [])
                    finally:
                        connection.execute("RESET ROLE")
                        connection.execute("RESET SESSION AUTHORIZATION")
                        connection.execute("DROP SCHEMA archive_internal CASCADE")
                finally:
                    connection.execute(sql.SQL("DROP ROLE {}").format(identifier))
            finally:
                connection.execute("DROP ROLE archive_migration")
