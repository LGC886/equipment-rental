const $ = (selector) => document.querySelector(selector);

const STATUS = {
  REQUESTED: "신청", APPROVED: "승인", RENTED: "대여 중",
  RETURNED: "반납 완료", CANCELED: "취소", REJECTED: "거절",
};
const DONE = {
  approve: "승인했습니다.", checkout: "장비를 전달했습니다.",
  return: "반납을 확인했습니다.", cancel: "신청을 취소했습니다.",
};

let user = null;
let signupMode = false;
let rentals = [];
let selectedId = null; // 대화상자에서 다루는 장비 또는 신청의 id

// ---------- 공통 ----------

// 서버에 JSON 을 보내고 받는다. 실패하면 서버가 알려 준 이유를 오류로 던진다.
async function api(method, url, body) {
  const options = { method, headers: {} };
  if (body) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(url, options);
  } catch {
    throw new Error("서버에 연결할 수 없습니다. 잠시 후 다시 시도해주세요.");
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (response.status === 401 && user) {
      user = null;
      showPage("login");
    }
    throw new Error(data.error || "요청을 처리하지 못했습니다.");
  }
  return data;
}

let messageTimer;
function showMessage(text, bad = false) {
  const box = $("#message");
  box.textContent = text;
  box.className = bad ? "bad" : "";
  box.hidden = false;
  clearTimeout(messageTimer);
  messageTimer = setTimeout(() => { box.hidden = true; }, 5000);
}

// textContent 로 넣기 때문에 사용자가 입력한 HTML 이 실행되지 않는다.
function make(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}

function makeButton(text, className, onClick) {
  const button = make("button", className, text);
  button.type = "button";
  button.addEventListener("click", async () => {
    button.disabled = true; // 연속 클릭 방지 (최종 중복 검사는 서버가 한다)
    try {
      await onClick();
    } catch (error) {
      showMessage(error.message, true);
    }
    button.disabled = false;
  });
  return button;
}

// 폼 제출: 실패 이유를 폼 안에 보여 준다.
function onSubmit(form, work) {
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = form.querySelector("[type=submit]");
    form.querySelector(".error").textContent = "";
    button.disabled = true;
    try {
      await work(Object.fromEntries(new FormData(form)));
    } catch (error) {
      form.querySelector(".error").textContent = error.message;
    }
    button.disabled = false;
  });
}

function openDialog(selector, values = {}) {
  const dialog = $(selector);
  const form = dialog.querySelector("form");
  if (form) {
    form.reset();
    form.querySelector(".error").textContent = "";
    for (const key in values) form.elements[key].value = values[key];
  }
  dialog.showModal();
}

// 한국 날짜 기준 YYYY-MM-DD
function dayText(offset) {
  const time = new Date(Date.now() + offset * 24 * 60 * 60 * 1000);
  return new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Seoul" }).format(time);
}

async function showPage(name) {
  for (const page of ["login", "equipment", "rentals"]) {
    $("#page-" + page).hidden = page !== name;
  }
  for (const button of document.querySelectorAll("#nav button")) {
    button.classList.toggle("on", button.dataset.page === name);
  }
  $("#nav").hidden = $("#user-box").hidden = !user;
  try {
    if (name === "equipment") await loadEquipment();
    if (name === "rentals") await loadRentals();
  } catch (error) {
    showMessage(error.message, true);
  }
}

// ---------- 로그인 ----------

function start(loggedInUser) {
  user = loggedInUser;
  const admin = user.role === "admin";
  $("#user-name").textContent = user.name + (admin ? " (담당자)" : "");
  $("#rentals-tab").textContent = $("#rentals-title").textContent = admin ? "대여 관리" : "내 대여";
  $("#add-equipment").hidden = !admin;
  $("#status-filter").value = "";
  showPage(admin ? "rentals" : "equipment");
}

function setSignupMode(on) {
  signupMode = on;
  $("#login-title").textContent = $("#login-submit").textContent = on ? "회원가입" : "로그인";
  $("#login-switch").textContent = on ? "계정이 있다면 로그인" : "처음이라면 회원가입";
  $("#name-field").hidden = !on;
  $("#name-field input").required = on;
  $("#login-form .error").textContent = "";
}

$("#login-switch").addEventListener("click", () => setSignupMode(!signupMode));

onSubmit($("#login-form"), async (data) => {
  const result = await api("POST", signupMode ? "/api/signup" : "/api/login", data);
  $("#login-form").reset();
  setSignupMode(false);
  start(result);
});

$("#logout").addEventListener("click", async () => {
  try {
    await api("POST", "/api/logout");
    user = null;
    showPage("login");
  } catch (error) {
    showMessage(error.message, true);
  }
});

// ---------- 장비 ----------

async function loadEquipment() {
  const items = await api("GET", "/api/equipment");
  $("#equipment-list").replaceChildren(...items.map(makeEquipmentCard));
  if (items.length === 0) {
    $("#equipment-list").append(make("p", "empty", "등록된 장비가 없습니다."));
  }
}

function makeEquipmentCard(item) {
  const card = make("article", "card");
  let state = { AVAILABLE: "보관 중", RENTED: "대여 중", INACTIVE: "사용 중지" }[item.status];
  // 예약 기간은 끝났는데 아직 돌아오지 않은 장비
  const today = dayText(0);
  const inPeriod = item.booked.some((b) => b.start_date <= today && today <= b.end_date);
  if (item.status === "RENTED" && !inPeriod) state = "반납이 늦어지고 있음";
  card.append(make("h3", "", item.name));
  card.append(make("p", "info", `${item.category}, ${state}`));
  card.append(make("p", "info", item.description));

  const days = make("div", "days");
  let busyCount = 0;
  for (let i = 0; i < 14; i++) {
    const day = dayText(i);
    const busy = item.booked.some((b) => b.start_date <= day && day <= b.end_date);
    if (busy) busyCount++;
    const cell = make("span", busy ? "busy" : "");
    cell.title = `${day} ${busy ? "예약됨" : "비어 있음"}`;
    days.append(cell);
  }
  days.setAttribute("role", "img");
  days.setAttribute("aria-label", `앞으로 14일 중 ${busyCount}일 예약됨`);
  const labels = make("div", "day-labels");
  labels.append(make("span", "", "오늘"), make("span", "", dayText(13).slice(5).replace("-", "/")));
  card.append(days, labels);

  const buttons = make("div", "buttons");
  if (user.role === "student") {
    buttons.append(makeButton("대여 신청", "", () => {
      selectedId = item.id;
      $("#rental-target").textContent = item.name;
      openDialog("#rental-dialog", { start_date: dayText(0), end_date: dayText(2) });
    }));
  } else {
    buttons.append(makeButton("수정", "plain", () => {
      selectedId = item.id;
      $("#equipment-dialog-title").textContent = "장비 수정";
      openDialog("#equipment-dialog", {
        name: item.name, category: item.category, description: item.description,
      });
    }));
    if (item.status === "INACTIVE") {
      buttons.append(makeButton("다시 사용", "plain", async () => {
        await api("POST", `/api/equipment/${item.id}/activate`);
        showMessage("다시 사용할 수 있게 했습니다.");
        await loadEquipment();
      }));
    } else {
      buttons.append(makeButton("삭제", "danger", async () => {
        if (!confirm(`'${item.name}' 장비를 삭제할까요?`)) return;
        const { result } = await api("DELETE", `/api/equipment/${item.id}`);
        showMessage(result === "deleted"
          ? "삭제했습니다."
          : "대여 기록이 있어 삭제하지 않고 사용 중지로 바꿨습니다.");
        await loadEquipment();
      }));
    }
  }
  card.append(buttons);
  return card;
}

$("#add-equipment").addEventListener("click", () => {
  selectedId = null;
  $("#equipment-dialog-title").textContent = "장비 등록";
  openDialog("#equipment-dialog");
});

onSubmit($("#equipment-dialog form"), async (data) => {
  if (selectedId === null) await api("POST", "/api/equipment", data);
  else await api("PUT", `/api/equipment/${selectedId}`, data);
  $("#equipment-dialog").close();
  showMessage("저장했습니다.");
  await loadEquipment();
});

onSubmit($("#rental-dialog form"), async (data) => {
  await api("POST", "/api/rentals", { ...data, equipment_id: selectedId });
  $("#rental-dialog").close();
  showMessage("신청했습니다. 담당자의 승인을 기다려주세요.");
  showPage("rentals");
});

// ---------- 대여 ----------

async function loadRentals() {
  rentals = await api("GET", "/api/rentals");
  drawRentals();
}

function drawRentals() {
  const filter = $("#status-filter").value;
  const shown = rentals.filter((r) => !filter || r.status === filter);
  $("#rental-list").replaceChildren(...shown.map(makeRentalRow));
  if (shown.length === 0) {
    $("#rental-list").append(make("p", "empty", filter
      ? "이 상태의 대여가 없습니다."
      : "아직 대여 신청이 없습니다."));
  }
}

$("#status-filter").addEventListener("change", drawRentals);

async function changeStatus(rental, action) {
  try {
    await api("POST", `/api/rentals/${rental.id}/${action}`);
    showMessage(DONE[action]);
  } finally {
    await loadRentals(); // 실패해도 서버의 현재 상태를 다시 보여 준다.
  }
}

function makeRentalRow(rental) {
  const row = make("article", "rental");
  row.append(make("div", "status " + (rental.overdue ? "overdue" : rental.status),
    rental.overdue ? "연체" : STATUS[rental.status]));

  const body = make("div");
  const who = user.role === "admin" ? `${rental.user_name}(${rental.username}), ` : "";
  body.append(make("strong", "", rental.equipment_name));
  body.append(make("p", "info", `${rental.start_date} ~ ${rental.end_date}`));
  body.append(make("p", "info", `${who}${rental.purpose}`));
  if (rental.reject_reason) body.append(make("p", "error", `거절 이유: ${rental.reject_reason}`));
  row.append(body);

  const buttons = make("div", "buttons");
  const add = (text, className, action) =>
    buttons.append(makeButton(text, className, () => changeStatus(rental, action)));
  if (user.role === "admin") {
    if (rental.status === "REQUESTED") {
      add("승인", "", "approve");
      buttons.append(makeButton("거절", "danger", () => {
        selectedId = rental.id;
        openDialog("#reject-dialog");
      }));
    }
    if (rental.status === "APPROVED") add("장비 전달", "", "checkout");
    if (rental.status === "RENTED") add("반납 확인", "", "return");
  } else if (["REQUESTED", "APPROVED"].includes(rental.status)) {
    add("신청 취소", "danger", "cancel");
  }
  buttons.append(makeButton("이력", "plain", () => showLogs(rental)));
  row.append(buttons);
  return row;
}

onSubmit($("#reject-dialog form"), async (data) => {
  await api("POST", `/api/rentals/${selectedId}/reject`, data);
  $("#reject-dialog").close();
  showMessage("신청을 거절했습니다.");
  await loadRentals();
});

async function showLogs(rental) {
  const logs = await api("GET", `/api/rentals/${rental.id}/logs`);
  $("#log-list").replaceChildren(...logs.map((log) => {
    const item = make("li", "", log.from_status
      ? `${STATUS[log.from_status]} → ${STATUS[log.to_status]}`
      : STATUS[log.to_status]);
    item.append(make("small", "", `${log.created_at} ${log.actor}`));
    return item;
  }));
  openDialog("#log-dialog");
}

// ---------- 시작 ----------

for (const button of document.querySelectorAll("#nav button")) {
  button.addEventListener("click", () => showPage(button.dataset.page));
}
for (const button of document.querySelectorAll("dialog .close")) {
  button.addEventListener("click", () => button.closest("dialog").close());
}

api("GET", "/api/me").then(start).catch(() => showPage("login"));
