#!/usr/bin/env python3
"""Manage the accounts of an Open Notebook installation from the terminal.

Run from the repository root with the same environment the API uses
(SURREAL_URL, SURREAL_USER, SURREAL_PASSWORD, ...):

    uv run python scripts/login.py set       # create an admin, or reset a forgotten
                                             # password (the account becomes an admin)
    uv run python scripts/login.py status    # the accounts and their second steps
    uv run python scripts/login.py remove    # delete every account: no login again
    uv run python scripts/login.py passkeys-off --username NAME
                                             # lost the passkey device or the app:
                                             # that account signs in with the password

`set` asks for the username and the password; the password is never taken
from the command line, where the shell history and the process list would
keep it. For automation: `--username NAME --password-stdin`.

Whoever can run this can already read the database, so it asks for no
current password. The account is signed out everywhere. A running API follows
within a few seconds. See docs/5-CONFIGURATION/security.md.
"""

import argparse
import asyncio
import getpass
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv

load_dotenv()

ENVIRONMENT_NOTE = (
    "Note: OPEN_NOTEBOOK_PASSWORD is set in the configuration. While it is, "
    "that password is the login and the one stored in the database is ignored. "
    "Remove it (and OPEN_NOTEBOOK_USERNAME) and restart to use this login."
)


def _read_credentials(args: argparse.Namespace) -> tuple[str, str]:
    from api.auth_login import check_new_password, clean_username

    if args.password_stdin:
        if not args.username:
            raise SystemExit("--password-stdin needs --username")
        return clean_username(args.username), check_new_password(
            sys.stdin.readline().rstrip("\r\n"), clean_username(args.username)
        )
    if not sys.stdin.isatty():
        raise SystemExit(
            "No terminal to ask on. Use --username NAME --password-stdin, or "
            "run this in a terminal."
        )
    username = clean_username(args.username or input("Username: "))
    while True:
        password = getpass.getpass("Password: ")
        try:
            check_new_password(password, username)
        except Exception as e:
            print(e)
            continue
        if getpass.getpass("Password again: ") == password:
            return username, password
        print("The two passwords differ. Try again.")


async def _run(args: argparse.Namespace) -> int:
    from api import auth_login, auth_passkeys, users
    from open_notebook.exceptions import OpenNotebookError

    try:
        if args.command == "status":
            config = await auth_login.get_login_config(fresh=True)
            stored = await auth_login.load_stored_login()
            if config.source == auth_login.SOURCE_NONE:
                print("No login is set: anyone who can reach the app can use it.")
            elif config.source == auth_login.SOURCE_DATABASE:
                print(f"Login required. {config.users} account(s):")
                for user in await users.list_users():
                    passkeys = await auth_passkeys.list_passkeys(user.id)
                    steps = []
                    if passkeys:
                        steps.append(f"{len(passkeys)} passkey(s)")
                    if user.totp_enabled:
                        steps.append("authenticator app")
                    if steps:
                        codes = await auth_passkeys.recovery_codes_left(user.id)
                        steps.append(f"{codes} recovery code(s) left")
                    state = "disabled" if user.disabled else user.role
                    print(
                        f"  - {user.username} ({state}); second step: "
                        f"{', '.join(steps) if steps else 'off'}"
                    )
            else:
                print("Login required, set with OPEN_NOTEBOOK_PASSWORD.")
                if stored is not None:
                    print(ENVIRONMENT_NOTE)
            return 0

        if args.command == "set":
            username, password = _read_credentials(args)
            existed = await users.find_by_username(username) is not None
            await auth_login.set_login(username, password)
            print(
                f"Admin account {username} {'reset' if existed else 'created'}. "
                "It was signed out everywhere."
            )
            if auth_login.environment_login() is not None:
                print(ENVIRONMENT_NOTE)
            return 0

        if args.command == "remove":
            if not args.yes:
                if not sys.stdin.isatty():
                    raise SystemExit("Pass --yes to remove the login unattended.")
                answer = input(
                    "Remove the login? The app will open without asking. [y/N] "
                )
                if answer.strip().lower() not in ("y", "yes"):
                    print("Nothing changed.")
                    return 1
            existed = await auth_login.remove_login()
            auth_login.ensure_setup_code()
            print(
                "Every account was removed." if existed else "There were no accounts."
            )
            if auth_login.environment_login() is not None:
                print(ENVIRONMENT_NOTE)
            return 0

        if args.command == "passkeys-off":
            name = args.username
            if not name and sys.stdin.isatty():
                name = input("Username: ")
            if not name:
                raise SystemExit("Name the account: --username NAME")
            account = await users.find_by_username(name)
            if account is None:
                raise SystemExit(f"There is no account named {name}.")
            if not args.yes:
                if not sys.stdin.isatty():
                    raise SystemExit("Pass --yes to remove the passkeys unattended.")
                answer = input(
                    f"Remove every passkey, the authenticator app and the "
                    f"recovery codes of {account.username}? Signing in will take "
                    "the password alone. [y/N] "
                )
                if answer.strip().lower() not in ("y", "yes"):
                    print("Nothing changed.")
                    return 1
            removed = await auth_passkeys.remove_all(account.id)
            print(
                f"Removed {removed} passkey(s), the app and the recovery codes of "
                f"{account.username}. It was signed out everywhere; the password "
                "alone signs in now."
            )
            return 0
    except OpenNotebookError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2
    return 2


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    set_parser = commands.add_parser(
        "set", help="create an admin account, or reset one's password"
    )
    set_parser.add_argument("--username", help="asked for when omitted")
    set_parser.add_argument(
        "--password-stdin",
        action="store_true",
        help="read the password from standard input instead of asking",
    )
    commands.add_parser("status", help="list the accounts")
    remove_parser = commands.add_parser(
        "remove", help="delete every account: turn the login off"
    )
    remove_parser.add_argument("--yes", action="store_true", help="do not ask")
    passkeys_parser = commands.add_parser(
        "passkeys-off",
        help="remove an account's second step: sign in with the password alone",
    )
    passkeys_parser.add_argument("--username", help="the account")
    passkeys_parser.add_argument("--yes", action="store_true", help="do not ask")
    return asyncio.run(_run(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
