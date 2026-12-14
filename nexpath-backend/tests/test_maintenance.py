from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.maintenance import purge_expired_sessions
from app.models import AnonymousSession, Base
from app.security import hash_token


def test_expiry_purge_supports_dry_run_and_deletes_expired_rows(monkeypatch) -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as db:
        db.add(AnonymousSession(
            token_hash=hash_token("a" * 64),
            created_at=datetime.now(timezone.utc) - timedelta(days=91),
            expires_at=datetime.now(timezone.utc) - timedelta(days=1),
        ))
        db.commit()
    monkeypatch.setattr("app.maintenance.SessionLocal", factory)
    assert purge_expired_sessions(dry_run=True) == 1
    with factory() as db:
        assert db.scalar(select(AnonymousSession)) is not None
    assert purge_expired_sessions() == 1
    with factory() as db:
        assert db.scalar(select(AnonymousSession)) is None
    engine.dispose()
