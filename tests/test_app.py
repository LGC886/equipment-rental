import os
import sys
import tempfile
import threading
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent.parent))
os.environ["SECRET_KEY"] = "test-key"

import db
import rules
from app import app
from init_db import fill_sample_data

PASSWORD = "test-password"
CAMERA = 1
ARDUINO = 7


def day(offset):
    return (rules.today() + timedelta(days=offset)).isoformat()


class RentalTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        path = self.folder.name + "/test.db"
        app.config.update(TESTING=False, DB_PATH=path)
        self.conn = db.connect(path)
        db.create_tables(self.conn)
        fill_sample_data(self.conn, PASSWORD, PASSWORD)
        self.admin = self.login("admin")
        self.student = self.login("student1")
        self.overdue_student = self.login("student2")
        self.other = app.test_client()
        self.other.post("/api/signup",
                        json={"username": "other", "name": "박학생", "password": PASSWORD})

    def tearDown(self):
        self.conn.close()
        self.folder.cleanup()

    def login(self, username):
        client = app.test_client()
        res = client.post("/api/login", json={"username": username, "password": PASSWORD})
        self.assertEqual(res.status_code, 200)
        return client

    def request(self, client, start=0, end=2, equipment=CAMERA, purpose="수업 촬영"):
        return client.post("/api/rentals", json={
            "equipment_id": equipment, "start_date": day(start),
            "end_date": day(end), "purpose": purpose})

    def act(self, client, rental_id, action, **data):
        return client.post(f"/api/rentals/{rental_id}/{action}", json=data)

    def rental_status(self, rental_id):
        return self.conn.execute(
            "SELECT status FROM rentals WHERE id = ?", (rental_id,)).fetchone()[0]

    def equipment_status(self, equipment_id=CAMERA):
        return self.conn.execute(
            "SELECT status FROM equipment WHERE id = ?", (equipment_id,)).fetchone()[0]

    def count(self, table):
        return self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    # ----- 정상 처리 -----

    def test_full_flow(self):
        """신청 -> 승인 -> 대여 -> 반납, 장비 상태와 이력도 함께 바뀐다."""
        rental_id = self.request(self.student).get_json()["id"]
        self.assertEqual(self.act(self.admin, rental_id, "approve").status_code, 200)
        self.assertEqual(self.equipment_status(), "AVAILABLE")
        self.assertEqual(self.act(self.admin, rental_id, "checkout").status_code, 200)
        self.assertEqual(self.equipment_status(), "RENTED")
        self.assertEqual(self.act(self.admin, rental_id, "return").status_code, 200)
        self.assertEqual(self.equipment_status(), "AVAILABLE")
        logs = self.student.get(f"/api/rentals/{rental_id}/logs").get_json()
        self.assertEqual([log["to_status"] for log in logs],
                         ["REQUESTED", "APPROVED", "RENTED", "RETURNED"])

    # ----- 인증·권한 -----

    def test_password_is_hashed(self):
        row = self.conn.execute("SELECT password_hash FROM users WHERE username = 'other'").fetchone()
        self.assertNotIn(PASSWORD, row[0])

    def test_login_required(self):
        guest = app.test_client()
        self.assertEqual(guest.get("/api/equipment").status_code, 401)
        self.assertEqual(self.request(guest).status_code, 401)

    def test_wrong_password(self):
        res = app.test_client().post("/api/login", json={"username": "admin", "password": "wrong"})
        self.assertEqual(res.status_code, 401)

    def test_signup_cannot_choose_admin(self):
        res = app.test_client().post("/api/signup", json={
            "username": "bad", "name": "공격", "password": PASSWORD, "role": "admin"})
        self.assertEqual(res.get_json()["role"], "student")

    def test_signup_duplicate_username(self):
        res = app.test_client().post("/api/signup", json={
            "username": "student1", "name": "중복", "password": PASSWORD})
        self.assertEqual(res.status_code, 409)

    def test_student_cannot_do_admin_work(self):
        rental_id = self.request(self.student).get_json()["id"]
        for action in ["approve", "reject", "checkout", "return"]:
            self.assertEqual(self.act(self.student, rental_id, action).status_code, 403)
        self.assertEqual(self.rental_status(rental_id), "REQUESTED")
        res = self.student.post("/api/equipment", json={"name": "a", "category": "b"})
        self.assertEqual(res.status_code, 403)

    def test_cannot_touch_others_rental(self):
        rental_id = self.request(self.student).get_json()["id"]
        self.assertEqual(self.act(self.other, rental_id, "cancel").status_code, 403)
        self.assertEqual(self.other.get(f"/api/rentals/{rental_id}/logs").status_code, 403)
        self.assertEqual(self.other.get("/api/rentals").get_json(), [])
        self.assertEqual(self.rental_status(rental_id), "REQUESTED")

    # ----- 입력 오류 -----

    def test_invalid_input(self):
        before = self.count("rentals")
        self.assertEqual(self.request(self.student, purpose=" ").status_code, 400)
        self.assertEqual(self.request(self.student, start=-1).status_code, 400)
        self.assertEqual(self.request(self.student, start=3, end=2).status_code, 400)
        self.assertEqual(self.request(self.student, start=0, end=14).status_code, 400)
        self.assertEqual(self.request(self.student, equipment=999).status_code, 404)
        self.assertEqual(self.request(self.student, equipment="1").status_code, 400)
        self.assertEqual(self.student.post("/api/rentals", data="abc").status_code, 400)
        self.assertEqual(self.count("rentals"), before)

    def test_max_14_days_is_allowed(self):
        self.assertEqual(self.request(self.student, start=0, end=13).status_code, 201)

    # ----- 상태 -----

    def test_finished_rental_cannot_change(self):
        rental_id = self.request(self.student).get_json()["id"]
        self.assertEqual(self.act(self.student, rental_id, "cancel").status_code, 200)
        for action in ["approve", "checkout", "return"]:
            self.assertEqual(self.act(self.admin, rental_id, action).status_code, 409)
        self.assertEqual(self.act(self.student, rental_id, "cancel").status_code, 409)
        self.assertEqual(self.rental_status(rental_id), "CANCELED")

    def test_cannot_cancel_after_checkout(self):
        rental_id = self.request(self.student).get_json()["id"]
        self.act(self.admin, rental_id, "approve")
        self.act(self.admin, rental_id, "checkout")
        self.assertEqual(self.act(self.student, rental_id, "cancel").status_code, 409)
        self.assertEqual(self.rental_status(rental_id), "RENTED")

    def test_reject_needs_reason(self):
        rental_id = self.request(self.student).get_json()["id"]
        self.assertEqual(self.act(self.admin, rental_id, "reject").status_code, 400)
        self.assertEqual(self.act(self.admin, rental_id, "reject", reason="점검 예정").status_code, 200)
        self.assertEqual(self.student.get("/api/rentals").get_json()[0]["reject_reason"], "점검 예정")

    def test_checkout_only_in_period(self):
        rental_id = self.request(self.student, start=2, end=3).get_json()["id"]
        self.act(self.admin, rental_id, "approve")
        self.assertEqual(self.act(self.admin, rental_id, "checkout").status_code, 409)
        self.assertEqual(self.equipment_status(), "AVAILABLE")

    # ----- 기간 중복·중복 요청 -----

    def test_overlap_approval_is_rejected(self):
        """두 학생이 겹치는 기간을 신청하면 하나만 승인된다."""
        first = self.request(self.student, 0, 3).get_json()["id"]
        second = self.request(self.other, 3, 5).get_json()["id"]
        self.assertEqual(self.act(self.admin, first, "approve").status_code, 200)
        self.assertEqual(self.act(self.admin, second, "approve").status_code, 409)
        self.assertEqual(self.rental_status(second), "REQUESTED")

    def test_next_day_is_not_overlap(self):
        first = self.request(self.student, 0, 3).get_json()["id"]
        second = self.request(self.other, 4, 5).get_json()["id"]
        self.assertEqual(self.act(self.admin, first, "approve").status_code, 200)
        self.assertEqual(self.act(self.admin, second, "approve").status_code, 200)

    def test_same_request_twice(self):
        before = self.count("rentals")
        self.assertEqual(self.request(self.student).status_code, 201)
        self.assertEqual(self.request(self.student).status_code, 409)
        self.assertEqual(self.count("rentals"), before + 1)

    def test_approve_twice(self):
        rental_id = self.request(self.student).get_json()["id"]
        self.act(self.admin, rental_id, "approve")
        logs = self.count("rental_logs")
        self.assertEqual(self.act(self.admin, rental_id, "approve").status_code, 409)
        self.assertEqual(self.count("rental_logs"), logs)

    def test_simultaneous_requests(self):
        """같은 신청 8개를 동시에 보내도 하나만 저장된다."""
        clients = [self.login("student1") for _ in range(8)]
        before = self.count("rentals")
        barrier = threading.Barrier(8)
        codes = []

        def send(client):
            barrier.wait()
            codes.append(self.request(client).status_code)

        threads = [threading.Thread(target=send, args=(c,)) for c in clients]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(codes), [201] + [409] * 7)
        self.assertEqual(self.count("rentals"), before + 1)

    # ----- 연체 -----

    def test_overdue_student_cannot_request(self):
        res = self.request(self.overdue_student)
        self.assertEqual(res.status_code, 409)
        self.assertIn("연체", res.get_json()["error"])
        self.act(self.admin, 1, "return")
        self.assertEqual(self.request(self.overdue_student).status_code, 201)

    def test_checkout_waits_for_overdue_equipment(self):
        """예약이 승인됐어도 앞사람이 반납하지 않으면 전달할 수 없다."""
        rental_id = self.request(self.student, equipment=ARDUINO).get_json()["id"]
        self.act(self.admin, rental_id, "approve")
        self.assertEqual(self.act(self.admin, rental_id, "checkout").status_code, 409)
        self.act(self.admin, 1, "return")
        self.assertEqual(self.act(self.admin, rental_id, "checkout").status_code, 200)

    # ----- 처리 도중 오류 -----

    def test_rollback_when_log_fails(self):
        """마지막 단계(이력 저장)가 실패하면 앞의 변경도 모두 취소된다."""
        rental_id = self.request(self.student).get_json()["id"]
        self.act(self.admin, rental_id, "approve")
        app.logger.disabled = True
        with patch("rules.add_log", side_effect=RuntimeError("이력 저장 실패")):
            self.assertEqual(self.act(self.admin, rental_id, "checkout").status_code, 500)
        app.logger.disabled = False
        self.assertEqual(self.rental_status(rental_id), "APPROVED")
        self.assertEqual(self.equipment_status(), "AVAILABLE")
        self.assertEqual(self.act(self.admin, rental_id, "checkout").status_code, 200)

    # ----- 장비 관리 -----

    def test_equipment_crud(self):
        data = {"name": "태블릿", "category": "실습", "description": ""}
        new_id = self.admin.post("/api/equipment", json=data).get_json()["id"]
        data["name"] = "갤럭시 탭"
        self.assertEqual(self.admin.put(f"/api/equipment/{new_id}", json=data).status_code, 200)
        names = [e["name"] for e in self.student.get("/api/equipment").get_json()]
        self.assertIn("갤럭시 탭", names)
        res = self.admin.delete(f"/api/equipment/{new_id}")
        self.assertEqual(res.get_json()["result"], "deleted")

    def test_used_equipment_is_deactivated(self):
        """진행 중이면 삭제 거절, 기록만 남았으면 사용 중지로 처리한다."""
        rental_id = self.request(self.student).get_json()["id"]
        self.assertEqual(self.admin.delete(f"/api/equipment/{CAMERA}").status_code, 409)
        self.act(self.student, rental_id, "cancel")
        res = self.admin.delete(f"/api/equipment/{CAMERA}")
        self.assertEqual(res.get_json()["result"], "deactivated")
        self.assertEqual(self.request(self.student).status_code, 409)
        self.assertEqual(self.admin.post(f"/api/equipment/{CAMERA}/activate").status_code, 200)
        self.assertEqual(self.request(self.student).status_code, 201)


if __name__ == "__main__":
    unittest.main()
