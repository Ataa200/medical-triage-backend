from contextlib import contextmanager
from mysql.connector import pooling
from config import Config

_pool = None


def _get_pool():
    global _pool
    if _pool is None:
        pool_kwargs = {
            "pool_name": "triage_pool",
            "pool_size": min(Config.DB_POOL_SIZE, 32),
            "host": Config.DB_HOST,
            "port": Config.DB_PORT,
            "user": Config.DB_USER,
            "password": Config.DB_PASSWORD,
            "database": Config.DB_NAME,
            "charset": "utf8mb4",
            "autocommit": True,
        }

        if Config.ssl_required():
            if Config.DB_SSL_CA:
                pool_kwargs["ssl_ca"] = Config.DB_SSL_CA
                pool_kwargs["ssl_verify_cert"] = True
            else:
                pool_kwargs["ssl_disabled"] = False
        else:
            pool_kwargs["ssl_disabled"] = True

        try:
            _pool = pooling.MySQLConnectionPool(**pool_kwargs)
        except TypeError:
            # fallback في حال لم يدعم إصدار الموصل معامل ssl_verify_cert داخل pooling
            pool_kwargs.pop("ssl_verify_cert", None)
            _pool = pooling.MySQLConnectionPool(**pool_kwargs)

    return _pool


@contextmanager
def get_conn():
    conn = _get_pool().get_connection()
    try:
        yield conn
    finally:
        conn.close()


def query_all(sql, params=None):
    with get_conn() as conn:
        cur = conn.cursor(dictionary=True)
        try:
            cur.execute(sql, params or ())
            return cur.fetchall()
        finally:
            cur.close()


def query_one(sql, params=None):
    with get_conn() as conn:
        cur = conn.cursor(dictionary=True)
        try:
            cur.execute(sql, params or ())
            return cur.fetchone()
        finally:
            cur.close()


def execute(sql, params=None):
    with get_conn() as conn:
        cur = conn.cursor(dictionary=True)
        try:
            cur.execute(sql, params or ())
            return cur.lastrowid, cur.rowcount
        finally:
            cur.close()


@contextmanager
def transaction():
    with get_conn() as conn:
        conn.start_transaction()
        cur = conn.cursor(dictionary=True)
        try:
            yield cur
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            cur.close()