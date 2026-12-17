"""대여 업무 규칙. 화면(static)이 아니라 서버의 이 파일이 최종 검사를 한다."""
from datetime import date, datetime, timedelta, timezone

MAX_DAYS = 14
KST = timezone(timedelta(hours=9))

# (행동) -> (실행 전 상태, 실행 후 상태)
TRANSITIONS = {
    "approve": (["REQUESTED"], "APPROVED"),
    "reject": (["REQUESTED"], "REJECTED"),
    "cancel": (["REQUESTED", "APPROVED"], "CANCELED"),
    "checkout": (["APPROVED"], "RENTED"),
    "return": (["RENTED"], "RETURNED"),
}

STATUS_NAMES = {
    "REQUESTED": "신청",
    "APPROVED": "승인",
    "RENTED": "대여 중",
    "RETURNED": "반납 완료",
    "CANCELED": "취소",
    "REJECTED": "거절",
}


class RuleError(Exception):
    """규칙에 어긋난 요청. 이유와 HTTP 상태 코드를 함께 가진다."""

    def __init__(self, message, code=409):
        super().__init__(message)
        self.message = message
        self.code = code


def today():
    # 서버 시간대가 UTC 여도 한국 날짜로 계산한다.
    return datetime.now(KST).date()


def now_text():
    return datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S")


def check_period(start_text, end_text):
    try:
        start = date.fromisoformat(start_text)
        end = date.fromisoformat(end_text)
    except (TypeError, ValueError):
        raise RuleError("날짜를 YYYY-MM-DD 형식으로 입력해주세요.", 400)
    if start < today():
        raise RuleError("시작일은 오늘보다 빠를 수 없습니다.", 400)
    if end < start:
        raise RuleError("반납 예정일은 시작일보다 빠를 수 없습니다.", 400)
    if (end - start).days + 1 > MAX_DAYS:
        raise RuleError(f"대여 기간은 최대 {MAX_DAYS}일입니다.", 400)
    return start.isoformat(), end.isoformat()


def get_rental(conn, rental_id):
    rental = conn.execute("SELECT * FROM rentals WHERE id = ?", (rental_id,)).fetchone()
    if rental is None:
        raise RuleError("대여 신청을 찾을 수 없습니다.", 404)
    return rental


def get_equipment(conn, equipment_id):
    item = conn.execute("SELECT * FROM equipment WHERE id = ?", (equipment_id,)).fetchone()
    if item is None:
        raise RuleError("장비를 찾을 수 없습니다.", 404)
    return item


def check_no_overlap(conn, equipment_id, start, end):
    """두 기간이 겹치는 조건: 기존 시작일 <= 새 종료일 AND 기존 종료일 >= 새 시작일"""
    row = conn.execute(
        """SELECT start_date, end_date FROM rentals
           WHERE equipment_id = ? AND status IN ('APPROVED', 'RENTED')
             AND start_date <= ? AND end_date >= ?""",
        (equipment_id, end, start),
    ).fetchone()
    if row:
        raise RuleError(
            f"이미 승인된 대여({row['start_date']} ~ {row['end_date']})와 기간이 겹칩니다."
        )


def check_not_overdue(conn, user_id):
    row = conn.execute(
        "SELECT id FROM rentals WHERE user_id = ? AND status = 'RENTED' AND end_date < ?",
        (user_id, today().isoformat()),
    ).fetchone()
    if row:
        raise RuleError("연체 중인 장비를 반납한 뒤 신청할 수 있습니다.")


def check_not_duplicated(conn, user_id, equipment_id, start, end):
    row = conn.execute(
        """SELECT id FROM rentals
           WHERE user_id = ? AND equipment_id = ?
             AND status IN ('REQUESTED', 'APPROVED', 'RENTED')
             AND start_date <= ? AND end_date >= ?""",
        (user_id, equipment_id, end, start),
    ).fetchone()
    if row:
        raise RuleError("같은 장비를 겹치는 기간에 이미 신청했습니다.")


def add_log(conn, rental_id, actor_id, before, after):
    conn.execute(
        """INSERT INTO rental_logs (rental_id, actor_id, from_status, to_status, created_at)
           VALUES (?, ?, ?, ?, ?)""",
        (rental_id, actor_id, before, after, now_text()),
    )


def request_rental(conn, user, equipment_id, start_text, end_text, purpose):
    """대여 신청. 트랜잭션 안에서 호출한다."""
    start, end = check_period(start_text, end_text)
    item = get_equipment(conn, equipment_id)
    if item["status"] == "INACTIVE":
        raise RuleError("사용이 중지된 장비입니다.")
    check_not_overdue(conn, user["id"])
    check_not_duplicated(conn, user["id"], equipment_id, start, end)
    check_no_overlap(conn, equipment_id, start, end)
    cursor = conn.execute(
        """INSERT INTO rentals (equipment_id, user_id, start_date, end_date, purpose, created_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (equipment_id, user["id"], start, end, purpose, now_text()),
    )
    add_log(conn, cursor.lastrowid, user["id"], None, "REQUESTED")
    return cursor.lastrowid


def change_status(conn, user, rental_id, action, reason=""):
    """대여 상태 변경. 권한 -> 상태 -> 조건 순서로 검사한 뒤 저장한다."""
    rental = get_rental(conn, rental_id)

    # 1. 권한: 취소는 신청한 본인만, 나머지는 담당자만
    if action == "cancel":
        if rental["user_id"] != user["id"]:
            raise RuleError("본인의 신청만 취소할 수 있습니다.", 403)
    elif user["role"] != "admin":
        raise RuleError("담당자만 할 수 있는 작업입니다.", 403)

    # 2. 상태: 허용된 상태에서만 변경
    allowed, next_status = TRANSITIONS[action]
    if rental["status"] not in allowed:
        raise RuleError(
            f"현재 '{STATUS_NAMES[rental['status']]}' 상태라서 처리할 수 없습니다."
        )

    # 3. 행동별 조건
    now = today().isoformat()
    item = get_equipment(conn, rental["equipment_id"])
    if action == "approve":
        if rental["end_date"] < now:
            raise RuleError("대여 기간이 이미 지난 신청입니다.")
        check_not_overdue(conn, rental["user_id"])
        check_no_overlap(conn, item["id"], rental["start_date"], rental["end_date"])
    if action == "reject" and not reason:
        raise RuleError("거절 이유를 입력해주세요.", 400)
    if action == "checkout":
        if not rental["start_date"] <= now <= rental["end_date"]:
            raise RuleError("대여 기간에만 장비를 전달할 수 있습니다.")
        if item["status"] != "AVAILABLE":
            raise RuleError("장비가 아직 반납되지 않았습니다.")

    # 4. 저장: 신청 상태, 장비 상태, 이력을 함께 바꾼다
    conn.execute(
        "UPDATE rentals SET status = ?, reject_reason = ? WHERE id = ?",
        (next_status, reason if action == "reject" else "", rental_id),
    )
    if action == "checkout":
        conn.execute("UPDATE equipment SET status = 'RENTED' WHERE id = ?", (item["id"],))
    if action == "return":
        conn.execute("UPDATE equipment SET status = 'AVAILABLE' WHERE id = ?", (item["id"],))
    add_log(conn, rental_id, user["id"], rental["status"], next_status)
    return next_status


def remove_equipment(conn, equipment_id):
    """대여 기록이 없으면 삭제, 있으면 기록을 지키기 위해 사용 중지로 바꾼다."""
    get_equipment(conn, equipment_id)
    active = conn.execute(
        """SELECT id FROM rentals WHERE equipment_id = ?
           AND status IN ('REQUESTED', 'APPROVED', 'RENTED')""",
        (equipment_id,),
    ).fetchone()
    if active:
        raise RuleError("진행 중인 신청이나 대여가 있어 삭제할 수 없습니다.")
    used = conn.execute(
        "SELECT id FROM rentals WHERE equipment_id = ?", (equipment_id,)
    ).fetchone()
    if used:
        conn.execute("UPDATE equipment SET status = 'INACTIVE' WHERE id = ?", (equipment_id,))
        return "deactivated"
    conn.execute("DELETE FROM equipment WHERE id = ?", (equipment_id,))
    return "deleted"
