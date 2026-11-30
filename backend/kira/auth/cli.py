"""Account maintenance.

    python -m kira.auth.cli promote <email>

``promote`` gives an existing account the admin role, which manages the shared legal corpus.
"""

import argparse
import asyncio

from kira.constants import UserRole
from kira.db.session import async_session_factory
from kira.deps import identity_repository


async def promote(email: str) -> bool:
    async with async_session_factory() as session:
        return await identity_repository(session).set_role(email.strip(), UserRole.ADMIN.value)


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m kira.auth.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("promote", help="give an account the admin role")
    command.add_argument("email")
    args = parser.parse_args()
    if not asyncio.run(promote(args.email)):
        print(f"No active account with email {args.email}")
        raise SystemExit(1)
    print(f"{args.email} is now an admin")


if __name__ == "__main__":
    main()
