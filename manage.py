"""Manage user accounts from the command line.

Examples:
    python3 manage.py list-users
    python3 manage.py create-user alice --role admin
    python3 manage.py reset-password alice

Useful when nobody can sign in, for example if the only admin forgot
their password. Passwords are typed in hidden, never passed as arguments
(arguments end up in your shell history).
"""

import argparse
import getpass
import sys

from backend.auth import ROLES, Auth
from backend.db import Database, ValidationError


def ask_password():
    first = getpass.getpass("New password: ")
    if first != getpass.getpass("Repeat it:    "):
        sys.exit("The two passwords did not match.")
    return first


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", help="Path to the SQLite database file")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list-users", help="Show all accounts")
    create = commands.add_parser("create-user", help="Add an account")
    create.add_argument("username")
    create.add_argument("--role", choices=ROLES, default="viewer")
    create.add_argument("--name", help="Display name (defaults to the username)")
    reset = commands.add_parser("reset-password", help="Set a new password and reactivate")
    reset.add_argument("username")
    args = parser.parse_args()

    db = Database(args.db) if args.db else Database()
    auth = Auth(db)
    try:
        if args.command == "list-users":
            users = auth.list_users()
            if not users:
                print("No accounts yet. Create one with: python3 manage.py create-user NAME --role admin")
            for u in users:
                status = "active" if u["active"] else "deactivated"
                print(f"{u['username']:<20} {u['role']:<7} {status:<12} last sign-in: {u['last_login'] or 'never'}")
        elif args.command == "create-user":
            user = auth.create_user({"username": args.username, "display_name": args.name,
                                     "role": args.role, "password": ask_password()})
            auth.log(None, "manage.py", "Added user", f"{user['username']} ({user['role']}) from the command line")
            print(f"Created {user['username']} ({user['role']}).")
        elif args.command == "reset-password":
            match = [u for u in auth.list_users() if u["username"].lower() == args.username.lower()]
            if not match:
                sys.exit(f"No user called {args.username}.")
            user = match[0]
            # Act as a pseudo-admin so the "can't change yourself" rule doesn't apply.
            auth.update_user(user["id"], {"password": ask_password(), "active": True}, actor={"id": None})
            auth.log(None, "manage.py", "Updated user", f"{user['username']}: password reset from the command line")
            print(f"Password reset for {user['username']}; the account is active and signed out everywhere.")
    except ValidationError as exc:
        sys.exit(f"Error: {exc}")


if __name__ == "__main__":
    main()
