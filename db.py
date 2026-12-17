import sqlite3
from contextlib import contextmanager
from pathlib import Path

BASE_DIR = Path(__file__).parent


def connect(path):
    # isolation_level=None: 트랜잭션 시작과 끝을 코드에서 직접 정한다.
    conn = sqlite3.connect(path, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def create_tables(conn):
    conn.executescript((BASE_DIR / "schema.sql").read_text(encoding="utf-8"))


@contextmanager
def transaction(conn):
    """블록 전체가 성공하면 COMMIT, 중간에 오류가 나면 ROLLBACK 한다.

    BEGIN IMMEDIATE 는 시작할 때 쓰기 잠금을 얻는다. 그래서 두 요청이
    동시에 들어와도 '검사 -> 저장' 과정이 하나씩 차례로 실행된다.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")
