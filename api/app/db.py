from contextlib import contextmanager

import pymysql
from pymysql.cursors import DictCursor

from . import config


def connect(autocommit: bool = True):
    return pymysql.connect(
        host=config.DB_HOST,
        port=config.DB_PORT,
        user=config.DB_USER,
        password=config.DB_PASS,
        database=config.DB_NAME,
        charset="utf8mb4",
        cursorclass=DictCursor,
        autocommit=autocommit,
    )


def rows(sql: str, params=()):
    """Run one statement: SELECTs return rows, writes return insertId/affectedRows."""
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            if cursor.description:
                return cursor.fetchall()
            return {"insertId": cursor.lastrowid, "affectedRows": cursor.rowcount}
    finally:
        connection.close()


@contextmanager
def transaction():
    connection = connect(autocommit=False)
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
