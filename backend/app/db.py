from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session

from .config import settings


class Base(DeclarativeBase):
    pass


def _engine(url: str) -> Engine:
    return create_engine(url, pool_pre_ping=True, pool_size=10, max_overflow=20,
                         connect_args={"connect_timeout": 3})


@lru_cache
def engine() -> Engine:
    return _engine(settings().database_url)


@lru_cache
def read_engine() -> Engine:
    url = settings().radius_read_database_url
    return _engine(url) if url else engine()


def get_db() -> Iterator[Session]:
    with Session(engine()) as db:
        yield db
