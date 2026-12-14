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
    parser = argparse.ArgumentParser(description="NexPath data retention maintenance")
    parser.add_argument("command", choices=["purge-expired-sessions"])
    parser.add_argument("--dry-run", action="store_true", help="Count eligible sessions without deleting them")
    args = parser.parse_args()
    count = purge_expired_sessions(dry_run=args.dry_run)
    action = "would delete" if args.dry_run else "deleted"
    print(f"{action} {count} expired session(s)")


if __name__ == "__main__":
    main()
