# 학과 장비 대여

학생이 학과 장비를 기간을 정해 신청하고, 담당자가 승인·전달·반납을 확인하는 웹서비스입니다.

웹서비스설계 한국어 분반 Term Project / 로관진 (202428867) / 개인

- 접속 주소: http://s.jedutools.io:53174
- 테스트 계정 비밀번호: LMS 제출란 참고

## 사용 기술

- 서버: Python 3.10 이상, Flask, Gunicorn
- 데이터베이스: SQLite (외래 키, CHECK 제약, 트랜잭션 사용)
- 화면: HTML, CSS, JavaScript (프레임워크 없음)
- 테스트: Python unittest

## 파일 구성

| 파일 | 역할 |
| --- | --- |
| `app.py` | API 주소, 로그인·권한 확인, 입력값 확인 |
| `rules.py` | 대여 업무 규칙과 상태 변경 |
| `db.py` | DB 연결과 트랜잭션 |
| `schema.sql` | 테이블 정의 |
| `init_db.py` | DB 초기화와 예시 데이터 |
| `static/` | 화면 |
| `tests/test_app.py` | 자동화 테스트 |
| `deploy/` | JCloud 설치 스크립트와 systemd 설정 |

## 업무 규칙

```
신청 --(담당자 승인)--> 승인 --(담당자 전달)--> 대여 중 --(담당자 반납 확인)--> 반납 완료
신청 --(담당자 거절)--> 거절
신청, 승인 --(본인 취소)--> 취소
```

| 행동 | 실행 주체 | 조건 |
| --- | --- | --- |
| 신청 | 학생 | 오늘 이후 시작, 최대 14일, 승인된 대여와 겹치지 않음, 연체 없음, 같은 신청 없음 |
| 승인 | 담당자 | 신청 상태, 승인된 대여와 겹치지 않음, 기간이 지나지 않음, 신청자에게 연체 없음 |
| 거절 | 담당자 | 신청 상태, 거절 이유 입력 |
| 전달 | 담당자 | 승인 상태, 오늘이 대여 기간 안, 장비가 보관 중 |
| 반납 확인 | 담당자 | 대여 중 상태 |
| 취소 | 신청한 본인 | 신청 또는 승인 상태 |

반납 완료·취소·거절은 종료 상태이며 더 바꿀 수 없습니다.
대여 기록이 있는 장비는 기록을 지키기 위해 삭제하지 않고 사용 중지로 바꿉니다.

## 로컬에서 실행

```bash
python3 -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env            # Windows: copy .env.example .env
# .env 를 열어 값을 채운다
python init_db.py
python app.py
```

브라우저에서 http://localhost:8080 에 접속합니다.

## 환경변수 (.env)

| 이름 | 설명 |
| --- | --- |
| `SECRET_KEY` | 로그인 세션 쿠키 서명에 쓰는 비밀키 |
| `DB_PATH` | SQLite 파일 이름 (기본값 `rental.db`) |
| `ADMIN_PASSWORD` | `admin` 계정의 비밀번호, 8자 이상 |
| `STUDENT_PASSWORD` | `student1`, `student2` 계정의 비밀번호, 8자 이상 |

## DB 초기화와 예시 데이터

```bash
python init_db.py           # DB 가 없을 때 새로 만든다
python init_db.py --reset   # 기존 데이터를 모두 지우고 다시 만든다
```

장비 7개와 계정 3개가 만들어집니다. `student2` 는 연체 규칙을 확인할 수 있도록 연체 상태로 시작합니다.

## 테스트

```bash
python -m unittest discover tests -v
```

테스트는 임시 DB 를 사용하므로 `.env` 와 `rental.db` 가 없어도 실행되고, 실제 데이터를 바꾸지 않습니다.

## JCloud 배포

Ubuntu 인스턴스에 SSH 로 접속한 뒤 실행합니다.

```bash
git clone https://github.com/LGC886/equipment-rental.git equipment-rental
cd equipment-rental
bash deploy/setup.sh 8080
```

라이브러리 설치, `.env` 생성, DB 초기화, systemd 등록을 한 번에 합니다.
외부에서는 JCloud 가 내부 포트에 연결해 준 주소로 접속합니다. 내부 IP 가 `10.0.N.M` 이면 8080 포트의 주소는 `http://s.jedutools.io:5NMMM` 입니다.

```bash
sudo systemctl status equipment-rental    # 상태 확인
sudo journalctl -u equipment-rental -n 50 # 오류 기록 확인
git pull && sudo systemctl restart equipment-rental  # 새 코드 반영
```

## 주요 API

| 메서드와 주소 | 권한 | 역할 |
| --- | --- | --- |
| `POST /api/signup`, `/api/login`, `/api/logout` | 누구나 | 회원가입, 로그인, 로그아웃 |
| `GET /api/equipment` | 로그인 | 장비와 예약 기간 조회 |
| `POST /api/equipment` | 담당자 | 장비 등록 |
| `PUT /api/equipment/<id>` | 담당자 | 장비 수정 |
| `DELETE /api/equipment/<id>` | 담당자 | 장비 삭제 또는 사용 중지 |
| `POST /api/equipment/<id>/activate` | 담당자 | 사용 중지 해제 |
| `GET /api/rentals` | 로그인 | 학생은 본인 대여, 담당자는 전체 조회 |
| `POST /api/rentals` | 학생 | 대여 신청 |
| `POST /api/rentals/<id>/approve`, `reject`, `checkout`, `return` | 담당자 | 승인, 거절, 전달, 반납 확인 |
| `POST /api/rentals/<id>/cancel` | 신청한 본인 | 취소 |
| `GET /api/rentals/<id>/logs` | 본인, 담당자 | 처리 이력 조회 |

## 제한사항

- HTTP 로 배포하므로 통신이 암호화되지 않습니다.
- 로그인 실패 횟수를 제한하지 않습니다.
- 승인 후 찾아가지 않은 대여는 자동으로 취소되지 않습니다.

## AI 활용

코드와 테스트의 초안 작성에 Claude 를 활용했습니다. 자세한 내용은 `docs/report.pdf` 에 정리합니다.
