"""Provision Metabase application storage explicitly; never reset existing credentials."""
import sys
from pathlib import Path

import psycopg2
from psycopg2 import sql
from dotenv import dotenv_values
from contextlib import closing

ROLE = "metabase_app_user"
DATABASE = "metabase_app"


def provision():
    config = dotenv_values(Path(__file__).resolve().parents[1] / ".env", interpolate=False)
    for name in ("POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB", "METABASE_APP_PASSWORD"):
        if not config.get(name):
            raise RuntimeError(f"Missing configuration: {name}")
    password = config["METABASE_APP_PASSWORD"]
    admin = config["POSTGRES_USER"]
    if not password or admin == ROLE or config.get("POSTGRES_DB") == DATABASE:
        raise RuntimeError("Invalid application database configuration")
    endpoint = dict(host=config.get("POSTGRES_HOST", "localhost"),
                    port=config.get("POSTGRES_PORT", "5432"), connect_timeout=10)
    try:
        conn = psycopg2.connect(**endpoint, dbname="postgres", user=admin,
                                password=config["POSTGRES_PASSWORD"])
    except psycopg2.OperationalError:
        raise RuntimeError("Administrator connection failed; check endpoint and credentials") from None
    try:
        conn.autocommit = True
        with conn.cursor() as cur:
            # Serialize cooperating provisioning processes across autocommit statements.
            cur.execute("SELECT pg_try_advisory_lock(621834, 1)")
            if not cur.fetchone()[0]:
                raise RuntimeError("Another provisioning process holds the lock")
            cur.execute("SELECT rolcanlogin, rolsuper, rolcreatedb, rolcreaterole, "
                        "rolreplication, rolbypassrls FROM pg_roles WHERE rolname=%s", (ROLE,))
            attributes = cur.fetchone()
            if attributes is None:
                cur.execute("SET password_encryption = 'scram-sha-256'")
                cur.execute(sql.SQL("CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB "
                                    "NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD %s")
                            .format(sql.Identifier(ROLE)), (password,))
            elif attributes != (True, False, False, False, False, False):
                raise RuntimeError("Existing application role has unexpected attributes")
            cur.execute("SELECT 1 FROM pg_auth_members m JOIN pg_roles r "
                        "ON r.oid=m.member WHERE r.rolname=%s", (ROLE,))
            if cur.fetchone():
                raise RuntimeError("Unexpected application role membership")
            cur.execute("SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname=%s",
                        (DATABASE,))
            owner = cur.fetchone()
            if owner is None:
                cur.execute(sql.SQL("CREATE DATABASE {} OWNER {}")
                            .format(sql.Identifier(DATABASE), sql.Identifier(ROLE)))
            elif owner[0] != ROLE:
                raise RuntimeError("Existing application database has unexpected owner")
            # Authenticate before modifying existing database permissions.
            try:
                app = psycopg2.connect(**endpoint, dbname=DATABASE, user=ROLE,
                                       password=password)
            except psycopg2.OperationalError:
                raise RuntimeError("Application connection failed; check existing role password") from None
            with closing(app):
                with app.cursor() as check:
                    check.execute("SELECT current_user, current_database()")
                    if check.fetchone() != (ROLE, DATABASE):
                        raise RuntimeError("Unexpected application connection identity")
                    check.execute("SELECT has_schema_privilege(current_user, 'public', 'CREATE')")
                    if not check.fetchone()[0]:
                        raise RuntimeError("Application role cannot create tables")
                    check.execute("SELECT count(*) FROM pg_tables WHERE schemaname='public' "
                                  "AND tableowner <> current_user")
                    if check.fetchone()[0]:
                        raise RuntimeError("Unexpected application table ownership")
            cur.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC")
                        .format(sql.Identifier(DATABASE)))
            cur.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}")
                        .format(sql.Identifier(DATABASE), sql.Identifier(ROLE)))
    finally:
        conn.close()
    print("Metabase application database provisioning and validation passed.")


if __name__ == "__main__":
    try:
        provision()
    except RuntimeError as exc:
        print(f"Provisioning failed: {exc}", file=sys.stderr)
        sys.exit(1)
    except Exception as exc:
        # Do not print SQL or connection strings that may contain credentials.
        print(f"Provisioning failed ({type(exc).__name__}). Check configuration and role/database state.",
              file=sys.stderr)
        sys.exit(1)
