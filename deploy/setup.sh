#!/bin/bash
# JCloud(Ubuntu) 서버에서 한 번 실행하는 설치 스크립트
# 사용법: bash deploy/setup.sh [포트]     (기본 포트 8080)
set -e
cd "$(dirname "$0")/.."
APP_DIR=$(pwd)
PORT=${1:-8080}

echo "1/5 필요한 프로그램 설치"
# 새 인스턴스는 첫 부팅 때 자동 업데이트가 돌 수 있어, 끝날 때까지 최대 5분 기다린다.
sudo apt-get -o DPkg::Lock::Timeout=300 update -q
sudo DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=300 install -y -q python3-venv

echo "2/5 파이썬 라이브러리 설치"
python3 -m venv venv
venv/bin/pip install -q -r requirements.txt

if [ ! -f .env ]; then
  echo "3/5 .env 생성"
  (
    umask 077
    venv/bin/python - > .env <<'PY'
import secrets
print("SECRET_KEY=" + secrets.token_hex(32))
print("DB_PATH=rental.db")
print("ADMIN_PASSWORD=" + secrets.token_hex(5))
print("STUDENT_PASSWORD=" + secrets.token_hex(5))
PY
  )
else
  echo "3/5 기존 .env 사용"
fi

if [ ! -f rental.db ]; then
  echo "4/5 DB 생성"
  venv/bin/python init_db.py
else
  echo "4/5 기존 DB 사용"
fi

echo "5/5 서비스 등록 (서버를 재부팅해도 자동 실행)"
sed -e "s|__DIR__|$APP_DIR|g" -e "s|__USER__|$(whoami)|g" -e "s|__PORT__|$PORT|g" \
  deploy/equipment-rental.service | sudo tee /etc/systemd/system/equipment-rental.service > /dev/null
sudo systemctl daemon-reload
sudo systemctl enable -q equipment-rental
sudo systemctl restart equipment-rental
sleep 2
systemctl is-active equipment-rental
echo "내부 포트 $PORT 에서 실행 중입니다. 테스트 계정(admin, student1, student2) 비밀번호:"
grep PASSWORD .env
