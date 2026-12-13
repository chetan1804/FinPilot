"""Make an existing user an admin (or remove it with --revoke).

The admin Usage page shows LLM calls and cost across all users. In production the seeded demo
users are never admins (ADR-0027), so promote your own account after signing up::

    python -m app.scripts.make_admin you@example.com
"""

from __future__ import annotations

import argparse
import asyncio

from app.core.settings import get_settings
from app.db.session import Database
from app.repositories.users import UserRepository


async def set_admin(db: Database, email: str, admin: bool) -> bool:
    """Returns False if there is no user with that email."""
    async with db.session() as s:
        user = await UserRepository(s).by_email(email)
        if user is None:
            return False
        user.is_admin = admin
    return True


async def run(email: str, admin: bool) -> None:
    db = Database(get_settings())
    try:
        if not await set_admin(db, email, admin):
            raise SystemExit(f"no user with email {email}")
    finally:
        await db.dispose()
    print(f"{email}: admin={admin}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("email")
    parser.add_argument("--revoke", action="store_true", help="remove admin instead")
    args = parser.parse_args()
    asyncio.run(run(args.email, not args.revoke))


if __name__ == "__main__":
    main()
