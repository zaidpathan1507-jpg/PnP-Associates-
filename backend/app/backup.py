"""Operator-only PostgreSQL backup and recovery commands."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import psycopg
from psycopg.conninfo import make_conninfo
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

from app.core.config import get_settings

OPTIONS = {
    "sslmode": "PGSSLMODE", "sslrootcert": "PGSSLROOTCERT", "sslcert": "PGSSLCERT", "sslkey": "PGSSLKEY",
    "channel_binding": "PGCHANNELBINDING", "connect_timeout": "PGCONNECT_TIMEOUT",
    "sslnegotiation": "PGSSLNEGOTIATION", "target_session_attrs": "PGTARGETSESSIONATTRS",
}
CONNECTION_KEYS = {"PGHOST", "PGHOSTADDR", "PGPORT", "PGUSER", "PGDATABASE", "PGPASSWORD",
                   "PGSERVICE", "PGSERVICEFILE", "PGOPTIONS", *OPTIONS.values()}


def database_url(raw):
    try:
        url = make_url(raw)
    except ArgumentError:
        raise ValueError("Set a valid PostgreSQL connection URL.") from None
    if url.get_backend_name() != "postgresql" or not url.database or any(key not in OPTIONS for key in url.query):
        raise ValueError("Set a PostgreSQL connection URL with a database name and supported connection options.")
    return url.set(host=url.host or "localhost", port=url.port or 5432)


def executable(name):
    if override := os.getenv("PP_PG_BIN"):
        path = Path(override) / (f"{name}.exe" if os.name == "nt" else name)
        result = str(path.resolve()) if path.is_file() else None
    else:
        result = shutil.which(name)
    if not result:
        raise ValueError(f"{name} was not found. Set PP_PG_BIN or install the PostgreSQL client tools.")
    return result


def postgres(command, url, *args):
    environment = {key: value for key, value in os.environ.items() if key not in CONNECTION_KEYS}
    for key, value in {
        "PGHOST": url.host, "PGPORT": url.port, "PGUSER": url.username, "PGDATABASE": url.database,
        "PGPASSWORD": url.password, **{OPTIONS[key]: value for key, value in url.query.items()},
    }.items():
        if value is not None:
            environment[key] = str(value)
    # Explicit database name avoids inheriting a database chosen by PostgreSQL client configuration.
    subprocess.run([executable(command), "--no-password", *args], env=environment, check=True)


def backup(url, destination: Path):
    if destination.exists():
        raise ValueError("The destination already exists.")
    if not destination.parent.is_dir():
        raise ValueError("Create the destination directory with restricted access first.")
    with tempfile.NamedTemporaryFile(dir=destination.parent, suffix=".partial", delete=False) as pending:
        temporary = Path(pending.name)
    try:
        postgres("pg_dump", url, "--format=custom", "--no-owner", "--no-privileges", "--file", str(temporary))
        postgres("pg_restore", url, "--list", str(temporary), "--file", os.devnull)
        # Publish an already complete archive without replacing an existing backup.
        os.link(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def restore(app_url, target, source: Path):
    if target.database.casefold() == app_url.database.casefold():
        raise ValueError("Choose a new recovery database with a different name from the application's database.")
    if not source.is_file():
        raise ValueError("Backup archive not found.")
    parameters = dict(dbname=target.database, host=target.host, port=target.port, user=target.username,
                      password=target.password, **target.query)
    with psycopg.connect(**{key: value for key, value in parameters.items() if value is not None}) as connection:
        if connection.execute("""
            SELECT EXISTS (
                SELECT 1 FROM pg_namespace WHERE left(nspname, 3) <> 'pg_'
                    AND nspname NOT IN ('public', 'information_schema')
                UNION ALL
                SELECT 1 FROM pg_class WHERE relnamespace = 'public'::regnamespace
                UNION ALL
                SELECT 1 FROM pg_proc WHERE pronamespace = 'public'::regnamespace
                UNION ALL
                SELECT 1 FROM pg_type WHERE typnamespace = 'public'::regnamespace
            )
        """).fetchone()[0]:
            raise ValueError("The target database is not empty. Restore into a newly created database.")
    postgres("pg_restore", target, "--single-transaction", "--exit-on-error", "--no-owner", "--no-privileges",
             "--dbname", make_conninfo(dbname=target.database), str(source))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest="operation", required=True)
    subcommands.add_parser("backup").add_argument("destination", type=Path)
    subcommands.add_parser("restore").add_argument("source", type=Path)
    args = parser.parse_args()
    try:
        live = database_url(get_settings().database_url)
        if args.operation == "backup":
            backup(live, args.destination.resolve())
        else:
            url = os.getenv("POSTGRES_RESTORE_URL")
            if not url:
                raise ValueError("Set POSTGRES_RESTORE_URL for the empty recovery database.")
            restore(live, database_url(url), args.source.resolve())
    except (OSError, psycopg.Error, subprocess.CalledProcessError):
        parser.exit(1, "Database operation failed. Check credentials, tool versions and filesystem access.\n")
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    print("Backup archive created." if args.operation == "backup" else "Database restored to the recovery target.")


if __name__ == "__main__":
    main()
