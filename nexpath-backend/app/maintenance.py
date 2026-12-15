"""Small, explicit maintenance commands for operators."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone

from sqlalchemy import delete, func, select

from app.database import SessionLocal
from app.models import AnonymousSession


def purge_expired_sessions(*, dry_run: bool = False) -> int:
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        count = db.scalar(select(func.count()).select_from(AnonymousSession).where(AnonymousSession.expires_at <= now)) or 0
        if not dry_run and count:
            db.execute(delete(AnonymousSession).where(AnonymousSession.expires_at <= now))
            db.commit()
        return int(count)


def main() -> None:
    parser = argparse.ArgumentParser(description="NexPath maintenance and account commands")
    commands = parser.add_subparsers(dest="command", required=True)
    purge = commands.add_parser("purge-expired-sessions", help="Delete expired browser sessions")
    purge.add_argument("--dry-run", action="store_true", help="Count eligible sessions without deleting them")
    account = commands.add_parser("create-account", help="Create or update a login account")
    account.add_argument("--email", required=True)
    account.add_argument("--password", required=True)
    account.add_argument("--name", default="NexPath Student")
    args = parser.parse_args()
    if args.command == "purge-expired-sessions":
        count = purge_expired_sessions(dry_run=args.dry_run)
        action = "would delete" if args.dry_run else "deleted"
        print(f"{action} {count} expired session(s)")
        return
    from app.auth import upsert_account as create_account

    with SessionLocal() as db:
        user = create_account(db, email=args.email, password=args.password, name=args.name)
        print(f"account ready: {user.email} ({user.name})")


if __name__ == "__main__":
    main()
