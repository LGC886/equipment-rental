"""DB 를 만들고 예시 데이터를 넣는다.

python init_db.py          DB 가 없을 때만 새로 만든다.
python init_db.py --reset  기존 DB 를 지우고 다시 만든다.
"""
import os
import sys
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv
from werkzeug.security import generate_password_hash

import db
import rules

EQUIPMENT = [
    ("캐논 EOS R50 카메라", "촬영", "18-45mm 렌즈, 배터리 1개, 64GB 메모리 카드 포함"),
    ("맨프로토 삼각대", "촬영", "최대 높이 165cm"),
    ("로지텍 C920 웹캠", "촬영", "USB 연결, 1080p"),
    ("엡손 빔프로젝터", "발표", "HDMI 케이블과 리모컨 포함"),
    ("무선 마이크 세트", "발표", "송신기 2개, 수신기 1개"),
    ("라즈베리파이 5 키트", "실습", "8GB 보드, 전원 어댑터, 케이스 포함"),
    ("아두이노 우노 키트", "실습", "브레드보드, 센서 10종 포함"),
]


def fill_sample_data(conn, admin_password, student_password):
    users = [
        ("admin", "학과 담당자", admin_password, "admin"),
        ("student1", "김학생", student_password, "student"),
        ("student2", "이연체", student_password, "student"),
    ]
    for username, name, password, role in users:
        conn.execute(
            "INSERT INTO users (username, name, password_hash, role) VALUES (?, ?, ?, ?)",
            (username, name, generate_password_hash(password), role),
        )
    conn.executemany(
        "INSERT INTO equipment (name, category, description) VALUES (?, ?, ?)", EQUIPMENT
    )
    # 연체 규칙을 바로 확인할 수 있도록 student2 는 연체 상태로 시작한다.
    start = (rules.today() - timedelta(days=10)).isoformat()
    end = (rules.today() - timedelta(days=3)).isoformat()
    conn.execute(
        """INSERT INTO rentals (equipment_id, user_id, start_date, end_date, purpose,
                                status, created_at)
           VALUES (7, 3, ?, ?, '임베디드 실습', 'RENTED', ?)""",
        (start, end, start + " 10:00:00"),
    )
    conn.execute("UPDATE equipment SET status = 'RENTED' WHERE id = 7")
    steps = [(3, None, "REQUESTED"), (1, "REQUESTED", "APPROVED"), (1, "APPROVED", "RENTED")]
    for actor, before, after in steps:
        conn.execute(
            """INSERT INTO rental_logs (rental_id, actor_id, from_status, to_status, created_at)
               VALUES (1, ?, ?, ?, ?)""",
            (actor, before, after, start + " 10:00:00"),
        )


def main():
    load_dotenv(db.BASE_DIR / ".env")
    admin_password = os.environ.get("ADMIN_PASSWORD", "")
    student_password = os.environ.get("STUDENT_PASSWORD", "")
    if len(admin_password) < 8 or len(student_password) < 8:
        sys.exit(".env 의 ADMIN_PASSWORD 와 STUDENT_PASSWORD 를 8자 이상으로 정해주세요.")
    path = Path(db.BASE_DIR / (os.environ.get("DB_PATH") or "rental.db"))
    if path.exists():
        if "--reset" not in sys.argv:
            sys.exit("DB 가 이미 있습니다. 지우고 다시 만들려면 --reset 을 붙이세요.")
        path.unlink()
    conn = db.connect(path)
    db.create_tables(conn)
    with db.transaction(conn):
        fill_sample_data(conn, admin_password, student_password)
    conn.close()
    print("DB 준비 완료:", path)


if __name__ == "__main__":
    main()
