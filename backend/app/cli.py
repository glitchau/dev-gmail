"""One-off admin commands: `python -m app.cli <command>` (in a container: `docker compose exec app
python -m app.cli <command>`, or `docker exec` with the container's name).

create-admin     the one admin account (asks for the username and password)
reset-password   set a new password for the admin
reset-totp       remove the authenticator, so the next sign-in sets it up again
generate-key     print a new ENCRYPTION_KEY
"""

import argparse
import getpass
import sys

from sqlalchemy import func, select

from app.db import get_sessionmaker
from app.models import AdminUser
from app.security.crypto import new_key
from app.security.passwords import hash_password, password_problem
from app.security.sessions import end_other_sessions


def _ask_password(username: str) -> str:
    while True:
        first = getpass.getpass("Password (at least 12 characters): ")
        problem = password_problem(first, username)
        if problem:
            print(problem)
            continue
        if getpass.getpass("Again: ") != first:
            print("They don't match.")
            continue
        return first


def create_admin(username: str | None) -> int:
    with get_sessionmaker()() as db:
        if db.scalar(select(func.count()).select_from(AdminUser)):
            print("An admin account already exists (one only). Use reset-password instead.")
            return 1
        username = (username or input("Username: ")).strip().lower()
        if not username or len(username) > 64:
            print("A username of 1 to 64 characters, please.")
            return 1
        db.add(AdminUser(username=username, password_hash=hash_password(_ask_password(username))))
        db.commit()
    print(f"Created {username}. Sign in on the website: it sets up the authenticator first.")
    return 0


def _the_admin(db) -> AdminUser | None:
    user = db.scalar(select(AdminUser).order_by(AdminUser.id))
    if user is None:
        print("No admin account yet: create-admin.")
    return user


def reset_password() -> int:
    with get_sessionmaker()() as db:
        user = _the_admin(db)
        if user is None:
            return 1
        user.password_hash = hash_password(_ask_password(user.username))
        end_other_sessions(db, user, keep=None)
        db.commit()
    print("Password changed; every session was signed out.")
    return 0


def reset_totp() -> int:
    with get_sessionmaker()() as db:
        user = _the_admin(db)
        if user is None:
            return 1
        user.totp_secret_enc = None
        user.totp_enabled_at = None
        user.totp_last_step = None
        end_other_sessions(db, user, keep=None)
        db.commit()
    print("Authenticator removed; the next sign-in sets up a new one.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create-admin", help="create the admin account")
    create.add_argument("--username")
    sub.add_parser("reset-password", help="set a new admin password")
    sub.add_parser("reset-totp", help="remove the admin's authenticator")
    sub.add_parser("generate-key", help="print a new ENCRYPTION_KEY")
    args = parser.parse_args(argv)

    if args.command == "generate-key":
        print(new_key())
        return 0
    if args.command == "create-admin":
        return create_admin(args.username)
    if args.command == "reset-password":
        return reset_password()
    return reset_totp()


if __name__ == "__main__":
    sys.exit(main())
