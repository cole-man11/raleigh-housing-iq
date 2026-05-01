import psycopg2
from psycopg2 import pool
from contextlib import contextmanager

_pool: pool.ThreadedConnectionPool | None = None


def init_pool(dsn: str, minconn: int = 1, maxconn: int = 10) -> None:
    global _pool
    _pool = pool.ThreadedConnectionPool(minconn, maxconn, dsn=dsn)


def get_pool() -> pool.ThreadedConnectionPool:
    if _pool is None:
        raise RuntimeError("Connection pool not initialised — call init_pool() first")
    return _pool


@contextmanager
def get_conn():
    conn = get_pool().getconn()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        get_pool().putconn(conn)


@contextmanager
def get_cursor():
    with get_conn() as conn:
        cur = conn.cursor()
        try:
            yield cur
        finally:
            cur.close()


@contextmanager
def autocommit_cursor():
    """For statements that must run outside a transaction (e.g. REFRESH MATERIALIZED VIEW)."""
    conn = get_pool().getconn()
    conn.autocommit = True
    try:
        cur = conn.cursor()
        try:
            yield cur
        finally:
            cur.close()
    finally:
        conn.autocommit = False
        get_pool().putconn(conn)
