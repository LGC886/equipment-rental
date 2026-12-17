import os
import sqlite3
import sys
from functools import wraps

from dotenv import load_dotenv
from flask import Flask, g, jsonify, request, session
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

import db
import rules
from rules import RuleError

load_dotenv(db.BASE_DIR / ".env")

app = Flask(__name__, static_folder="static", static_url_path="")
if not os.environ.get("SECRET_KEY"):
    sys.exit("SECRET_KEY 가 없습니다. .env.example 을 .env 로 복사하고 값을 채워주세요.")
app.config.update(
    SECRET_KEY=os.environ["SECRET_KEY"],
    DB_PATH=str(db.BASE_DIR / (os.environ.get("DB_PATH") or "rental.db")),
    # 쿠키는 포트를 구분하지 않는다. JCloud 는 여러 서비스가 같은 IP 를 쓰므로
    # 기본 이름(session)을 쓰면 다른 서비스의 쿠키와 서로 덮어쓴다.
    SESSION_COOKIE_NAME="rental_session",
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)


# ---------- 공통 ----------

def get_db():
    if "conn" not in g:
        g.conn = db.connect(app.config["DB_PATH"])
    return g.conn


@app.teardown_appcontext
def close_db(error):
    conn = g.pop("conn", None)
    if conn is not None:
        conn.close()


def current_user():
    """세션에 있는 id 로 DB 에서 사용자를 다시 조회한다."""
    if "user_id" not in session:
        return None
    return get_db().execute(
        "SELECT id, username, name, role FROM users WHERE id = ?", (session["user_id"],)
    ).fetchone()


def login_required(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        g.user = current_user()
        if g.user is None:
            raise RuleError("로그인이 필요합니다.", 401)
        return func(*args, **kwargs)
    return wrapper


def admin_required(func):
    @wraps(func)
    @login_required
    def wrapper(*args, **kwargs):
        if g.user["role"] != "admin":
            raise RuleError("담당자만 할 수 있는 작업입니다.", 403)
        return func(*args, **kwargs)
    return wrapper


def read_json():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise RuleError("JSON 형식으로 요청해주세요.", 400)
    return data


def read_text(data, key, label, max_length, required=True):
    value = data.get(key, "")
    if not isinstance(value, str):
        raise RuleError(f"{label} 값이 올바르지 않습니다.", 400)
    value = value.strip()
    if required and not value:
        raise RuleError(f"{label}을(를) 입력해주세요.", 400)
    if len(value) > max_length:
        raise RuleError(f"{label}은(는) {max_length}자까지 입력할 수 있습니다.", 400)
    return value


@app.errorhandler(RuleError)
def handle_rule_error(error):
    return jsonify(error=error.message), error.code


@app.errorhandler(Exception)
def handle_error(error):
    if isinstance(error, HTTPException):
        return jsonify(error="요청을 처리할 수 없습니다."), error.code
    app.logger.exception("서버 오류")
    return jsonify(error="서버 오류가 발생했습니다. 변경 내용은 저장되지 않았습니다."), 500


@app.get("/")
def index():
    return app.send_static_file("index.html")


# ---------- 회원 ----------

@app.post("/api/signup")
def signup():
    data = read_json()
    username = read_text(data, "username", "아이디", 30)
    name = read_text(data, "name", "이름", 30)
    password = data.get("password")
    if not isinstance(password, str) or not 8 <= len(password) <= 100:
        raise RuleError("비밀번호는 8자 이상 100자 이하로 입력해주세요.", 400)
    conn = get_db()
    try:
        # 역할은 요청 값과 상관없이 항상 student 로 저장한다.
        cursor = conn.execute(
            "INSERT INTO users (username, name, password_hash, role) VALUES (?, ?, ?, 'student')",
            (username, name, generate_password_hash(password)),
        )
    except sqlite3.IntegrityError:
        raise RuleError("이미 사용 중인 아이디입니다.")
    session.clear()
    session["user_id"] = cursor.lastrowid
    return jsonify(dict(current_user())), 201


@app.post("/api/login")
def login():
    data = read_json()
    username = read_text(data, "username", "아이디", 30)
    password = data.get("password")
    user = get_db().execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    if (
        user is None
        or not isinstance(password, str)
        or not check_password_hash(user["password_hash"], password)
    ):
        raise RuleError("아이디 또는 비밀번호가 올바르지 않습니다.", 401)
    session.clear()
    session["user_id"] = user["id"]
    return jsonify(dict(current_user()))


@app.post("/api/logout")
def logout():
    session.clear()
    return jsonify(ok=True)


@app.get("/api/me")
@login_required
def me():
    return jsonify(dict(g.user))


# ---------- 장비 ----------

@app.get("/api/equipment")
@login_required
def list_equipment():
    conn = get_db()
    items = [dict(r) for r in conn.execute("SELECT * FROM equipment ORDER BY id")]
    if g.user["role"] != "admin":
        items = [item for item in items if item["status"] != "INACTIVE"]
    booked = conn.execute(
        """SELECT equipment_id, start_date, end_date FROM rentals
           WHERE status = 'RENTED' OR (status = 'APPROVED' AND end_date >= ?)
           ORDER BY start_date""",
        (rules.today().isoformat(),),
    ).fetchall()
    for item in items:
        item["booked"] = [
            {"start_date": b["start_date"], "end_date": b["end_date"]}
            for b in booked if b["equipment_id"] == item["id"]
        ]
    return jsonify(items)


def read_equipment():
    data = read_json()
    return (
        read_text(data, "name", "장비 이름", 50),
        read_text(data, "category", "분류", 20),
        read_text(data, "description", "설명", 200, required=False),
    )


@app.post("/api/equipment")
@admin_required
def create_equipment():
    cursor = get_db().execute(
        "INSERT INTO equipment (name, category, description) VALUES (?, ?, ?)", read_equipment()
    )
    return jsonify(id=cursor.lastrowid), 201


@app.put("/api/equipment/<int:equipment_id>")
@admin_required
def update_equipment(equipment_id):
    values = read_equipment()
    conn = get_db()
    rules.get_equipment(conn, equipment_id)
    conn.execute(
        "UPDATE equipment SET name = ?, category = ?, description = ? WHERE id = ?",
        (*values, equipment_id),
    )
    return jsonify(ok=True)


@app.delete("/api/equipment/<int:equipment_id>")
@admin_required
def delete_equipment(equipment_id):
    conn = get_db()
    with db.transaction(conn):
        result = rules.remove_equipment(conn, equipment_id)
    return jsonify(result=result)


@app.post("/api/equipment/<int:equipment_id>/activate")
@admin_required
def activate_equipment(equipment_id):
    conn = get_db()
    with db.transaction(conn):
        if rules.get_equipment(conn, equipment_id)["status"] != "INACTIVE":
            raise RuleError("사용 중지된 장비만 다시 사용할 수 있습니다.")
        conn.execute("UPDATE equipment SET status = 'AVAILABLE' WHERE id = ?", (equipment_id,))
    return jsonify(ok=True)


# ---------- 대여 ----------

@app.get("/api/rentals")
@login_required
def list_rentals():
    sql = """SELECT r.*, e.name AS equipment_name, u.name AS user_name, u.username
             FROM rentals r
             JOIN equipment e ON e.id = r.equipment_id
             JOIN users u ON u.id = r.user_id"""
    conn = get_db()
    if g.user["role"] == "admin":
        rows = conn.execute(sql + " ORDER BY r.id DESC")
    else:
        rows = conn.execute(sql + " WHERE r.user_id = ? ORDER BY r.id DESC", (g.user["id"],))
    now = rules.today().isoformat()
    result = []
    for row in rows:
        item = dict(row)
        item["overdue"] = item["status"] == "RENTED" and item["end_date"] < now
        result.append(item)
    return jsonify(result)


@app.post("/api/rentals")
@login_required
def create_rental():
    if g.user["role"] != "student":
        raise RuleError("학생만 대여를 신청할 수 있습니다.", 403)
    data = read_json()
    purpose = read_text(data, "purpose", "사용 목적", 200)
    equipment_id = data.get("equipment_id")
    if type(equipment_id) is not int:
        raise RuleError("장비를 선택해주세요.", 400)
    conn = get_db()
    with db.transaction(conn):
        rental_id = rules.request_rental(
            conn, g.user, equipment_id, data.get("start_date"), data.get("end_date"), purpose
        )
    return jsonify(id=rental_id, status="REQUESTED"), 201


@app.post("/api/rentals/<int:rental_id>/<action>")
@login_required
def change_rental(rental_id, action):
    if action not in rules.TRANSITIONS:
        raise RuleError("지원하지 않는 작업입니다.", 404)
    reason = ""
    if action == "reject":
        reason = read_text(read_json(), "reason", "거절 이유", 200, required=False)
    conn = get_db()
    with db.transaction(conn):
        status = rules.change_status(conn, g.user, rental_id, action, reason)
    return jsonify(id=rental_id, status=status)


@app.get("/api/rentals/<int:rental_id>/logs")
@login_required
def rental_logs(rental_id):
    conn = get_db()
    rental = rules.get_rental(conn, rental_id)
    if g.user["role"] != "admin" and rental["user_id"] != g.user["id"]:
        raise RuleError("본인의 신청만 볼 수 있습니다.", 403)
    rows = conn.execute(
        """SELECT l.from_status, l.to_status, l.created_at, u.name AS actor
           FROM rental_logs l JOIN users u ON u.id = l.actor_id
           WHERE l.rental_id = ? ORDER BY l.id""",
        (rental_id,),
    )
    return jsonify([dict(r) for r in rows])


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8080)
