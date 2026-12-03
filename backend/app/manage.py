import argparse
import sys
from getpass import getpass
from pathlib import Path

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.v1.routes.password_reset import issue_reset
from app.api.v1.schemas import AdministratorCreate
from app.core.accounts import ensure_email_available
from app.core.config import get_settings
from app.core.security import PASSWORD_HASHER
from app.db.models import Account, ActivityLog
from app.db.session import get_engine


def create_admin(login_id: str, name: str, email: str) -> None:
    if not sys.stdin.isatty():
        raise SystemExit("Run this command in an interactive terminal.")
    password = getpass("Administrator password (12 characters minimum): ")
    if password != getpass("Confirm password: "):
        raise SystemExit("Passwords do not match.")
    try:
        fields = AdministratorCreate(full_name=name, login_id=login_id, email=email, password=password)
    except ValidationError as error:
        for issue in error.errors(include_input=False):
            print(f"{issue['loc'][0]}: {issue['msg']}")
        raise SystemExit(2) from None

    with Session(get_engine()) as db, db.begin():
        db.execute(text("SELECT pg_advisory_xact_lock(1760194023)"))
        if db.scalar(select(Account.id).where(Account.role == "administrator").limit(1)):
            raise SystemExit("An administrator already exists.")
        try:
            ensure_email_available(db, str(fields.email))
        except HTTPException as error:
            raise SystemExit(error.detail) from None
        db.add(Account(login_id=fields.login_id.upper(), full_name=fields.full_name,
                       email=str(fields.email), password_hash=PASSWORD_HASHER.hash(password),
                       role="administrator", active=True))
        try:
            db.flush()
        except IntegrityError as error:
            if getattr(error.orig, "sqlstate", None) != "23505":
                raise
            raise SystemExit("This sign-in ID is already in use.") from None
    print("Administrator created. Sign in using your email address.")


def make_reset_link(login_id: str) -> None:
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise SystemExit("Run password recovery in a private interactive terminal.")
    base_url = get_settings().reset_public_url
    if not base_url:
        raise SystemExit("Set RESET_PUBLIC_URL before generating a link.")
    with Session(get_engine()) as db, db.begin():
        account = db.scalar(select(Account).where(Account.login_id == login_id.strip().upper(),
                                                  Account.active.is_(True)).with_for_update())
        if not account:
            raise SystemExit("No active account matches that sign-in ID.")
        link = issue_reset(db, account, base_url)
        db.add(ActivityLog(action="account.operator_reset_issued", entity_type="account", entity_id=account.id))
    print("Private, single-use link. Verify the recipient before sharing it. This link expires in 20 minutes.")
    print(link)


def main() -> None:
    parser = argparse.ArgumentParser(description="Manage P & P Associates database setup.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init-db", help="Apply pending database migrations.")
    admin = commands.add_parser("create-admin", help="Create the first administrator.")
    admin.add_argument("--id", required=True)
    admin.add_argument("--name", required=True)
    admin.add_argument("--email", required=True)
    reset = commands.add_parser("reset-link", help="Generate a single-use recovery link for a verified account holder.")
    reset.add_argument("--id", required=True)
    args = parser.parse_args()

    if args.command == "init-db":
        from alembic import command
        from alembic.config import Config

        command.upgrade(Config(str(Path(__file__).resolve().parents[1] / "alembic.ini")), "head")
        print("Database tables are ready.")
    elif args.command == "reset-link":
        make_reset_link(args.id)
    else:
        create_admin(args.id, args.name, args.email)


if __name__ == "__main__":
    main()
