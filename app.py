import os
import re
import uuid
from typing import Dict, List
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
import uvicorn

app = FastAPI(title="Окуу Соту — Сот Залы жана Каармандар Тренажери")

USERS = {
    "teacher": {"password": "1234", "name": "Айгүл Мугалим (Көзөмөлдөөчү / Сот)", "role_type": "teacher"},
    "student1": {"password": "1111", "name": "Бектур", "role_type": "student"},
    "student2": {"password": "2222", "name": "Адина", "role_type": "student"},
    "student3": {"password": "3333", "name": "Нурсултан", "role_type": "student"},
}

rooms: Dict[str, dict] = {}


class ConnectionManager:
    def __init__(self):
        self.connections: Dict[str, List[WebSocket]] = {}

    async def connect(self, room_id: str, ws: WebSocket):
        await ws.accept()
        self.connections.setdefault(room_id, []).append(ws)

    def disconnect(self, room_id: str, ws: WebSocket):
        if room_id in self.connections and ws in self.connections[room_id]:
            self.connections[room_id].remove(ws)

    async def broadcast(self, room_id: str, data: dict):
        for ws in list(self.connections.get(room_id, [])):
            try:
                await ws.send_json(data)
            except Exception:
                self.disconnect(room_id, ws)


manager = ConnectionManager()


def analyze_facts(text: str, facts: List[str]) -> dict:
    t_low = text.lower()
    used = []
    missed = []
    stop_words = {
        "жана", "менен", "үчүн", "бар", "жок", "болду", "деп",
        "бул", "ал", "да", "же", "боюнча", "эмес", "бир", "кылган"
    }

    for idx, fact in enumerate(facts):
        clean = fact.strip()
        if not clean:
            continue
        words = [
            w for w in re.findall(r"[а-яөүңa-z0-9]{3,}", clean.lower())
            if w not in stop_words
        ]
        if not words:
            continue
        matched = sum(1 for w in words if w in t_low)
        if matched >= 2 or (len(words) == 1 and matched == 1) or (matched / len(words) >= 0.35):
            used.append({"num": idx + 1, "fact": clean})
        else:
            missed.append({"num": idx + 1, "fact": clean})

    return {"used": used, "missed": missed}


def generate_ai_draft(participant: dict, room: dict) -> str:
    role = participant["role"]
    name = participant["name"]
    arg = participant["argument"]
    used = participant["used_facts"]
    missed = participant["missed_facts"]

    used_str = ", ".join(f"#{u['num']}" for u in used) if used else "бир да факт белгиленген эмес"
    missed_str = ", ".join(f"#{m['num']} ({m['fact']})" for m in missed) if missed else "баары эске алынган"

    if role == "advocate":
        if len(missed) == 0 and len(arg) >= 35:
            status_note = "Актоо жүйөсү бекем: негизги фактылар толук тартылган."
        elif len(used) >= 1:
            status_note = "Актоо жүйөсү жарым-жартылай: айрым фактылар колдонулду, бирок актоону бекемдөө үчүн кошумча далил керек."
        else:
            status_note = "Актоо жүйөсү алсыз: иштеги фактыларга таянуу жетишсиз, актап чыгуу кыйын."
        return (
            f"[ИИ-Анализ | Адвокат {name}] {status_note} "
            f"Колдонулган фактылар: {used_str}. "
            f"Көңүл бурулбай калган фактылар: {missed_str}."
        )

    if role == "prosecutor":
        return (
            f"[ИИ-Анализ | Прокурор {name}] Айыптоо позициясы боюнча: "
            f"Колдонулган фактылар: {used_str}. "
            f"Текшерүүнү талап кылган жагдайлар: {missed_str}."
        )

    if role == "defendant":
        return (
            f"[ИИ-Анализ | Айыпталуучу {name}] Көрсөтмө боюнча: "
            f"Белгиленген фактылар: {used_str}. "
            f"Тактоону талап кылган жагдайлар: {missed_str}."
        )

    if role == "witness":
        return (
            f"[ИИ-Анализ | Күбө {name}] Күбөнүн көрсөтмөсү боюнча: "
            f"Эске алынган фактылар: {used_str}. "
            f"Кошумча суралуучу фактылар: {missed_str}."
        )

    return (
        f"[ИИ-Анализ | Сот {name}] Чыгарылган өкүм/чечим боюнча: "
        f"Эске алынган фактылар: {used_str}. "
        f"Толук каралышы керек болгон фактылар: {missed_str}."
    )


def build_error_analysis(participant: dict, room: dict) -> dict:
    role = participant["role"]
    verdict = participant["verdict"]
    arg = participant.get("argument", "").strip()
    used = participant.get("used_facts", [])
    missed = participant.get("missed_facts", [])

    if verdict == "Актап чыкты":
        return {
            "failed": False,
            "headline": "Ийгиликтүү актады",
            "points": ["Негизги фактылар туура колдонулуп, жактоо позициясы далилденди."],
        }

    points = []
    if len(arg) < 35:
        points.append("Аргумент өтө кыска — укуктук негиздөө толук ачылган эмес.")
    if not used:
        points.append("Бир дагы конкреттүү факт келтирилген эмес.")
    for m in missed:
        points.append(f"#{m['num']} факт эске алынбай калды: «{m['fact']}».")
    if role == "advocate" and verdict in ("Актап чыга алган жок", "Жарым-жартылай актады"):
        points.append("Актоо үчүн фактылардын зыян келтирбегенин же күнөөнү жокко чыгарган жагдайды логикалык байланыштыруу жетпей калды.")

    if not points:
        points.append("Жүйө толук такталган жок.")

    return {
        "failed": True,
        "headline": f"Жыйынтык: «{verdict}» — Кемчиликтер талданды",
        "points": points,
    }


def get_room_state(room: dict) -> dict:
    participants = []
    for p in room["participants"].values():
        p_copy = dict(p)
        p_copy["error_analysis"] = build_error_analysis(p_copy, room)
        participants.append(p_copy)

    ranked = sorted(participants, key=lambda x: (-x["score"], -len(x["used_facts"]), x["name"]))
    return {
        "id": room["id"],
        "title": room["title"],
        "scenario": room["scenario"],
        "charge": room["charge"],
        "facts": room["facts"],
        "participants": ranked,
        "messages": room.get("messages", []),
    }


HTML_PAGE = """<!DOCTYPE html>
<html lang="ky">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Окуу Соту — Сот Залы жана Каармандар Тренажери</title>
  <style>
    body { font-family: Arial, sans-serif; margin: 0; padding: 18px; background: #121624; color: #f4f7ff; min-height: 100vh; }
    .container { max-width: 1220px; margin: 0 auto; }
    .card { background: #1b2238; border: 1px solid #3c4d85; border-radius: 16px; padding: 20px; margin-bottom: 18px; box-shadow: 0 10px 25px rgba(0,0,0,0.3); }
    .welcome-card { max-width: 480px; margin: 40px auto; background: #ffffff; color: #1b223c; border-radius: 22px; padding: 28px; text-align: center; }
    .choice-btn { width: 100%; text-align: left; background: #f4f6ff; color: #1b223c; border: 2px solid #d5dcf7; border-radius: 14px; padding: 16px; margin-bottom: 14px; cursor: pointer; font-size: 16px; }
    .choice-btn:hover { border-color: #4c6ef5; background: #ebf0ff; }
    h1, h2, h3 { margin-top: 0; color: #ffd23f; }
    .welcome-card h2 { color: #2b3a8f; }
    input, textarea, select, button { width: 100%; box-sizing: border-box; padding: 10px 12px; border-radius: 9px; font-size: 15px; margin-bottom: 10px; }
    input, textarea, select { background: #0f1322; color: #fff; border: 1px solid #495ca3; }
    button { background: #48e084; color: #0c1912; font-weight: bold; border: none; cursor: pointer; }
    button.blue { background: #54daff; color: #0c1922; }
    button.warn { background: #ffd23f; color: #1a1606; }
    .case-box { background: #101526; border-left: 4px solid #ffd23f; padding: 14px; border-radius: 8px; margin-bottom: 14px; }

    .court-hall {
      background: linear-gradient(180deg, #2b1f17 0%, #1a2136 52%, #2b2016 100%);
      border: 2px solid #8a6a44;
      border-radius: 18px;
      padding: 18px;
      margin-bottom: 16px;
    }
    .court-header-bar {
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 10px;
      background: rgba(15, 19, 34, 0.85);
      border: 1px solid #695338;
      border-radius: 12px;
      padding: 10px 14px;
      margin-bottom: 16px;
    }
    .emblem-badge {
      display: inline-flex;
      align-items: center;
      gap: 8px;
      background: #241b12;
      border: 1px solid #ffd23f;
      color: #ffd23f;
      padding: 6px 12px;
      border-radius: 999px;
      font-weight: bold;
      font-size: 13px;
    }
    .bench-row {
      display: flex;
      justify-content: center;
      margin-bottom: 16px;
    }
    .sides-row {
      display: grid;
      grid-template-columns: repeat(2, 1fr);
      gap: 14px;
      margin-bottom: 14px;
    }
    .lower-row {
      display: grid;
      grid-template-columns: repeat(2, 1fr);
      gap: 14px;
    }
    @media (max-width: 820px) {
      .sides-row, .lower-row, .grid-3, .profile-layout { grid-template-columns: 1fr; }
    }

    .character-card {
      background: rgba(16, 21, 38, 0.92);
      border: 2px solid #485999;
      border-radius: 14px;
      padding: 12px;
      min-width: 260px;
      max-width: 520px;
      width: 100%;
      transition: transform 0.2s ease, border-color 0.2s ease;
    }
    .bench-row .character-card {
      border-color: #ffd23f;
      background: rgba(36, 27, 16, 0.94);
    }
    .character-card.active-role {
      border-color: #48e084;
      box-shadow: 0 0 16px rgba(72, 224, 132, 0.22);
    }
    .character-card.is-me {
      outline: 2px solid #54daff;
    }
    .char-top {
      display: flex;
      align-items: center;
      gap: 12px;
    }
    .char-avatar-box {
      width: 64px;
      height: 72px;
      flex-shrink: 0;
      background: #0d111f;
      border: 1px solid #586cb3;
      border-radius: 12px;
      display: flex;
      align-items: center;
      justify-content: center;
    }
    .char-role-title { font-weight: bold; color: #ffd23f; font-size: 15px; }
    .char-name { font-size: 14px; color: #ffffff; margin-top: 3px; }
    .char-sub { font-size: 12px; color: #a8b7e8; margin-top: 2px; }
    .speech-bubble {
      margin-top: 10px;
      background: #1a2442;
      border-left: 3px solid #54daff;
      border-radius: 8px;
      padding: 8px 10px;
      font-size: 13px;
      color: #eef4ff;
    }

    .profile-layout {
      display: grid;
      grid-template-columns: 1.15fr 0.85fr;
      gap: 16px;
    }
    .feed-box {
      background: #101526;
      border: 1px solid #394a82;
      border-radius: 12px;
      padding: 12px;
      max-height: 360px;
      overflow-y: auto;
    }
    .msg-item {
      background: #18203a;
      border: 1px solid #35467d;
      border-radius: 10px;
      padding: 10px;
      margin-bottom: 10px;
    }
    .msg-item.mine {
      border-color: #48e084;
      background: #152b29;
    }
    .msg-head {
      display: flex;
      justify-content: space-between;
      font-size: 12px;
      color: #9fb2eb;
      margin-bottom: 5px;
    }

    .ai-box { background: #142238; border: 1px solid #54daff; border-radius: 10px; padding: 12px; margin-top: 10px; }
    .approved-box { background: #152e23; border: 2px solid #48e084; border-radius: 12px; padding: 12px; margin-top: 10px; }
    .err-box { background: #331822; border: 1px solid #ff5666; border-radius: 10px; padding: 12px; margin-top: 10px; }
    .chip { display: inline-block; padding: 3px 8px; border-radius: 6px; font-size: 12px; margin: 2px; }
    .chip-ok { background: #1e5c3b; border: 1px solid #48e084; }
    .chip-no { background: #5c202a; border: 1px solid #ff5666; }
    .sub-card { background: #13182d; border: 1px solid #354378; border-radius: 12px; padding: 14px; margin-bottom: 12px; }
    .grid-3 { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; }
    .link-box { background: #0f1322; padding: 10px; border-radius: 8px; color: #54daff; word-break: break-all; }
    table { width: 100%; border-collapse: collapse; }
    th, td { border: 1px solid #37457a; padding: 8px 10px; text-align: left; }
    th { background: #26315c; }
  </style>
</head>
<body>
<div class="container">

  <div id="portal-select" class="welcome-card">
    <h2>Кош келиңиз!</h2>
    <p style="color:#556080;">Окуу соту тренажеруна кирүү үчүн багытты тандаңыз</p>
    <button class="choice-btn" onclick="openLogin('student')">
      <div><b>🎓 Студенттер үчүн</b></div>
      <div style="font-size:13px; color:#4f5b7d; margin-top:4px;">Өз ролуңуздун профилине кирип, башка тараптар менен талкуулаңыз</div>
    </button>
    <button class="choice-btn" onclick="openLogin('teacher')">
      <div><b>👩‍🏫 Мугалимдер үчүн (Көзөмөлдөөчү / Сот)</b></div>
      <div style="font-size:13px; color:#4f5b7d; margin-top:4px;">Сот отурумун көзөмөлдөңүз, ИИ-жоопту бекитиңиз жана баалаңыз</div>
    </button>
  </div>

  <div id="login-screen" class="welcome-card" style="display:none;">
    <h2 id="login-heading">Кирүү</h2>
    <input id="login-user" placeholder="Логин (мис: teacher же student1)" />
    <input id="login-pass" type="password" placeholder="Пароль" />
    <button onclick="doLogin()">Кирүү</button>
    <button class="choice-btn" style="text-align:center; padding:10px; margin-top:4px;" onclick="backToPortal()">← Артка</button>
    <div id="login-error" style="color:#d63347; font-size:14px;"></div>
  </div>

  <div id="teacher-workspace" style="display:none;">
    <div class="card">
      <h2>👩‍🏫 Мугалим (Орто көзөмөлдөөчү / Соттук модератор): Сценарий түзүү</h2>
      <label>Соттук иштин аталышы:</label>
      <input id="t-title" value="Иш №07: Электрондук маалыматты өзгөртүү" />

      <label>Соттук ситуация:</label>
      <textarea id="t-scenario" rows="3">Студент/кызматкер системага кирип, баа/отчет санын оңдогон. Айыптоо тарап уруксатсыз кирүү деп эсептейт, ал эми жактоо тарап зыян болбогонун жана катаны оңдоо максаты болгонун айтат.</textarea>

      <label>Коюлган айып:</label>
      <input id="t-charge" value="Маалыматты өзүм билемдик менен өзгөртүү" />

      <label>Иштеги фактылар (ар бир сап — бир факт):</label>
      <textarea id="t-facts" rows="4">Системадагы башка маалыматтар өчүрүлгөн эмес
Зыян келтирилгени аныкталган эмес
Мурда тартип бузган эмес
Логдо кирүү убактысы жана колдонуучу катталган</textarea>

      <button onclick="createRoom()">🚀 Сот комнатасын ачуу</button>
      <div id="t-link-box" style="display:none; margin-top:10px;">
        <div>Студенттерге жөнөтүлүүчү ссылка:</div>
        <div id="t-share-url" class="link-box"></div>
      </div>
    </div>
  </div>

  <div id="student-workspace" style="display:none;">
    <div id="s-role-card" class="card">
      <h2>Сот залына кирүү жана өз ролуңузду тандоо</h2>
      <div id="s-case-preview" class="case-box"></div>
      <label>Сиз кайсы каармандын профилинде отурасыз?</label>
      <select id="s-role">
        <option value="prosecutor">⚔️ Прокурор (Айыптоочу тарап)</option>
        <option value="advocate">🛡️ Адвокат (Жактоочу тарап)</option>
        <option value="judge">⚖️ Сот (Чечим чыгаруучу)</option>
        <option value="defendant">🧍 Айыпталуучу</option>
        <option value="witness">🗣️ Күбө</option>
      </select>
      <button onclick="joinAsStudent()">Өз профилиме кирүү</button>
    </div>

    <div id="s-profile-card" class="card" style="display:none;">
      <h2 id="s-my-profile-title"></h2>
      <div id="s-case-full" class="case-box"></div>

      <div class="profile-layout">
        <div>
          <label>Сиздин аргументиңиз / көрсөтмөңүз (башка тараптарга барат):</label>
          <textarea id="s-arg-input" rows="4" placeholder="Фактыларга таянып жүйөңүздү же каршы жообуңузду жазыңыз..."></textarea>
          <button class="blue" onclick="submitStudentArg()">📩 Жөнөтүү (Тараптарга барат жана ИИ талдайт)</button>

          <div id="s-my-ai-feedback" class="approved-box" style="display:none;">
            <div><b>🤖 Мугалим бекиткен ИИ-жооп (Сиздин профилиңизге):</b></div>
            <div id="s-my-ai-text" style="margin-top:6px;"></div>
          </div>
        </div>

        <div>
          <h3 style="margin-bottom:8px;">💬 Тараптардын сөздөрү жана аргументтери</h3>
          <div style="font-size:12px; color:#a8b7e8; margin-bottom:8px;">
            Прокурор, адвокат жана башка катышуучулардын жүйөлөрү бири-бирине түз көрүнөт.
          </div>
          <div id="peer-arguments-feed" class="feed-box"></div>
        </div>
      </div>
    </div>
  </div>

  <div id="shared-monitor" class="card" style="display:none;">
    <h2>🏛️ Сот Залы жана Каармандар</h2>
    <div id="courtroom-stage" class="court-hall"></div>

    <div id="teacher-moderation-section" style="display:none;">
      <h2>🧠 Мугалим (Көзөмөлдөөчү): ИИ Модерациясы жана Баалоо</h2>
      <div id="participants-container"></div>
    </div>

    <h3 style="margin-top:20px;">🏆 Катышуучулардын рейтинги</h3>
    <table>
      <thead>
        <tr><th>#</th><th>Катышуучу</th><th>Каарман / Роль</th><th>Колдонулган фактылар</th><th>Упай</th><th>Жыйынтык</th></tr>
      </thead>
      <tbody id="leaderboard-rows"></tbody>
    </table>
  </div>

</div>

<script>
let selectedPortalRole = null;
let currentUser = null;
let roomId = null;
let myParticipantId = null;
let myRole = null;
let ws = null;
let wsReconnectTimer = null;

function renderAvatarSvg(role) {
  if (role === "judge") {
    return `<svg width="54" height="62" viewBox="0 0 60 70">
      <circle cx="30" cy="20" r="11" fill="#f3c69f"/>
      <path d="M18 17 C18 8, 42 8, 42 17" fill="#4b3621"/>
      <rect x="14" y="33" width="32" height="28" rx="6" fill="#1c1f2b" stroke="#ffd23f" stroke-width="2"/>
      <polygon points="30,33 25,43 35,43" fill="#ffffff"/>
      <rect x="42" y="24" width="12" height="4" rx="1" fill="#ffd23f" transform="rotate(-25 42 24)"/>
    </svg>`;
  }
  if (role === "prosecutor") {
    return `<svg width="54" height="62" viewBox="0 0 60 70">
      <circle cx="30" cy="20" r="11" fill="#f1c29b"/>
      <path d="M19 16 C20 9, 40 9, 41 16" fill="#2c231d"/>
      <rect x="14" y="33" width="32" height="28" rx="6" fill="#2b3d6b" stroke="#54daff" stroke-width="2"/>
      <polygon points="30,34 27,42 30,54 33,42" fill="#e04856"/>
    </svg>`;
  }
  if (role === "advocate") {
    return `<svg width="54" height="62" viewBox="0 0 60 70">
      <circle cx="30" cy="20" r="11" fill="#f5cca8"/>
      <path d="M18 18 C18 9, 42 9, 42 18" fill="#5c3d28"/>
      <rect x="14" y="33" width="32" height="28" rx="6" fill="#234e40" stroke="#48e084" stroke-width="2"/>
      <line x1="30" y1="34" x2="30" y2="55" stroke="#ffd23f" stroke-width="3"/>
    </svg>`;
  }
  if (role === "defendant") {
    return `<svg width="54" height="62" viewBox="0 0 60 70">
      <circle cx="30" cy="20" r="11" fill="#efc098"/>
      <path d="M20 15 C22 10, 38 10, 40 15" fill="#3a2e28"/>
      <rect x="15" y="33" width="30" height="28" rx="6" fill="#5c4632" stroke="#d9a773" stroke-width="2"/>
    </svg>`;
  }
  return `<svg width="54" height="62" viewBox="0 0 60 70">
    <circle cx="30" cy="20" r="11" fill="#f3c69f"/>
    <path d="M19 16 C21 9, 39 9, 41 16" fill="#3b2f2f"/>
    <rect x="15" y="33" width="30" height="28" rx="6" fill="#3e3566" stroke="#b79cff" stroke-width="2"/>
  </svg>`;
}

const roleMeta = {
  judge: { label: "⚖️ Сот (Төрага)", seatDesc: "Соттун трибунасы — өкүм/чечим" },
  prosecutor: { label: "⚔️ Прокурор (Айыптоочу)", seatDesc: "Айыптоо столу — айыпты далилдөө" },
  advocate: { label: "🛡️ Адвокат (Жактоочу)", seatDesc: "Жактоо столу — фактылар менен актоо" },
  defendant: { label: "🧍 Айыпталуучу", seatDesc: "Түшүндүрмө берүүчү орун" },
  witness: { label: "🗣️ Күбө", seatDesc: "Күбөлөр орундугу" }
};

function getRoleLabel(role) {
  return (roleMeta[role] && roleMeta[role].label) || role;
}

function openLogin(type) {
  selectedPortalRole = type;
  document.getElementById("portal-select").style.display = "none";
  document.getElementById("login-screen").style.display = "block";
  document.getElementById("login-heading").innerText =
    type === "teacher" ? "Мугалимдин логин/паролу" : "Студенттин логин/паролу";
  document.getElementById("login-error").innerText = "";
}

function backToPortal() {
  document.getElementById("login-screen").style.display = "none";
  document.getElementById("portal-select").style.display = "block";
}

async function doLogin() {
  const username = document.getElementById("login-user").value.trim();
  const password = document.getElementById("login-pass").value.trim();
  const res = await fetch("/api/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password, expected_type: selectedPortalRole })
  });
  const data = await res.json();
  if (!res.ok) {
    document.getElementById("login-error").innerText = data.detail || "Логин же пароль туура эмес";
    return;
  }
  currentUser = data.user;
  document.getElementById("login-screen").style.display = "none";

  const params = new URLSearchParams(window.location.search);
  const urlRoom = params.get("room");

  if (currentUser.role_type === "teacher") {
    document.getElementById("teacher-workspace").style.display = "block";
    document.getElementById("teacher-moderation-section").style.display = "block";
    document.getElementById("shared-monitor").style.display = "block";
    if (urlRoom) {
      roomId = urlRoom;
      connectWS(roomId);
      await refreshRoom();
    }
  } else {
    document.getElementById("student-workspace").style.display = "block";
    document.getElementById("teacher-moderation-section").style.display = "none";
    if (!urlRoom) {
      alert("Студент катары кирүү үчүн мугалим берген ?room=... ссылкасы менен кириңиз!");
      return;
    }
    roomId = urlRoom;
    connectWS(roomId);
    await refreshRoom();
  }
}

async function createRoom() {
  const facts = document.getElementById("t-facts").value.split("\\n").map(s => s.trim()).filter(Boolean);
  const res = await fetch("/api/room/create", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      title: document.getElementById("t-title").value,
      scenario: document.getElementById("t-scenario").value,
      charge: document.getElementById("t-charge").value,
      facts
    })
  });
  const data = await res.json();
  roomId = data.room_id;
  document.getElementById("t-share-url").innerText = `${window.location.origin}/?room=${roomId}`;
  document.getElementById("t-link-box").style.display = "block";
  connectWS(roomId);
  await refreshRoom();
}

async function refreshRoom() {
  if (!roomId) return;
  const res = await fetch(`/api/room/${roomId}`);
  if (!res.ok) return;
  const state = await res.json();
  renderCaseBox("s-case-preview", state);
  renderCaseBox("s-case-full", state);
  renderState(state);
}

function renderCaseBox(elId, state) {
  const el = document.getElementById(elId);
  if (!el) return;
  const factsHtml = (state.facts || []).map((f, i) => `<div>${i + 1}. ${f}</div>`).join("");
  el.innerHTML = `
    <div><b>Иш:</b> ${state.title}</div>
    <div style="margin-top:6px;"><b>Ситуация:</b> ${state.scenario}</div>
    <div style="margin-top:6px;"><b>Айып:</b> ${state.charge}</div>
    <div style="margin-top:6px;"><b>Фактылар:</b><br/>${factsHtml}</div>
  `;
}

function connectWS(rId) {
  if (wsReconnectTimer) clearTimeout(wsReconnectTimer);
  if (ws) {
    ws.onclose = null;
    ws.close();
  }
  const proto = window.location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${window.location.host}/ws/${rId}`);
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.type === "state") renderState(msg.data);
  };
  ws.onclose = () => {
    if (roomId) {
      wsReconnectTimer = setTimeout(() => connectWS(roomId), 2000);
    }
  };
}

async function joinAsStudent() {
  const role = document.getElementById("s-role").value;
  myRole = role;
  const res = await fetch(`/api/room/${roomId}/join`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name: currentUser.name, role })
  });
  const data = await res.json();
  myParticipantId = data.participant_id;
  document.getElementById("s-role-card").style.display = "none";
  document.getElementById("s-profile-card").style.display = "block";
  document.getElementById("shared-monitor").style.display = "block";
  document.getElementById("s-my-profile-title").innerText =
    `Профиль: ${currentUser.name} — ${getRoleLabel(role)}`;
  await refreshRoom();
}

async function submitStudentArg() {
  const argument = document.getElementById("s-arg-input").value.trim();
  if (!argument) { alert("Жүйө жазыңыз!"); return; }
  await fetch(`/api/room/${roomId}/submit`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ participant_id: myParticipantId, argument })
  });
  document.getElementById("s-arg-input").value = "";
  await refreshRoom();
}

async function approveAiResponse(pId) {
  const editedText = document.getElementById(`ai-draft-${pId}`).value;
  await fetch(`/api/room/${roomId}/approve_ai`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ participant_id: pId, approved_text: editedText })
  });
  await refreshRoom();
}

async function gradeStudent(pId) {
  const score = parseInt(document.getElementById(`score-${pId}`).value || "0", 10);
  const verdict = document.getElementById(`verdict-${pId}`).value;
  await fetch(`/api/room/${roomId}/grade`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ participant_id: pId, score, verdict })
  });
  await refreshRoom();
}

function renderCourtroom(participants) {
  const stage = document.getElementById("courtroom-stage");
  if (!stage) return;

  const byRole = (r) => (participants || []).filter(p => p.role === r);

  const renderCharCard = (roleKey) => {
    const meta = roleMeta[roleKey] || { label: roleKey, seatDesc: "" };
    const people = byRole(roleKey);
    const occupied = people.length > 0;
    const isMe = myRole === roleKey;

    const latestSpeech = [...people].reverse().find(p => p.argument);
    const namesText = occupied
      ? people.map(p => p.name).join(", ")
      : "Орун бош (студент күтүлүүдө)";

    const bubbleHtml = latestSpeech
      ? `<div class="speech-bubble"><b>${latestSpeech.name}:</b> «${latestSpeech.argument}»</div>`
      : `<div class="speech-bubble" style="border-left-color:#7d8ec4; color:#b6c4f0;"><i>${meta.seatDesc}</i></div>`;

    return `
      <div class="character-card ${occupied ? "active-role" : ""} ${isMe ? "is-me" : ""}">
        <div class="char-top">
          <div class="char-avatar-box">${renderAvatarSvg(roleKey)}</div>
          <div>
            <div class="char-role-title">${meta.label} ${isMe ? "· СИЗ" : ""}</div>
            <div class="char-name">${namesText}</div>
            <div class="char-sub">${occupied ? "Залда катышууда" : "Бош орун"}</div>
          </div>
        </div>
        ${bubbleHtml}
      </div>
    `;
  };

  stage.innerHTML = `
    <div class="court-header-bar">
      <div class="emblem-badge">⚖️ КЫРГЫЗ РЕСПУБЛИКАСЫ · ОКУУ СОТ ЗАЛЫ</div>
      <div style="font-size:13px; color:#e6dcbf;">Көзөмөлдөөчү: Мугалим / Модератор</div>
    </div>
    <div class="bench-row">
      ${renderCharCard("judge")}
    </div>
    <div class="sides-row">
      ${renderCharCard("prosecutor")}
      ${renderCharCard("advocate")}
    </div>
    <div class="lower-row">
      ${renderCharCard("defendant")}
      ${renderCharCard("witness")}
    </div>
  `;
}

function renderPeerFeed(messages) {
  const feed = document.getElementById("peer-arguments-feed");
  if (!feed) return;
  const list = messages || [];
  if (!list.length) {
    feed.innerHTML = `<div style="color:#96a7dc; font-size:13px;">Азырынча тараптардын сөздөрү жок. Биринчи жүйөнү жазыңыз!</div>`;
    return;
  }
  feed.innerHTML = list.map(m => {
    const isMine = m.participant_id === myParticipantId;
    return `
      <div class="msg-item ${isMine ? "mine" : ""}">
        <div class="msg-head">
          <span><b>${m.sender_name}</b> (${getRoleLabel(m.role)})</span>
          <span>${isMine ? "Сиздин сөз" : "Тараптын жүйөсү"}</span>
        </div>
        <div style="font-size:14px;">${m.text}</div>
      </div>
    `;
  }).join("");
}

function renderState(state) {
  const isTeacher = currentUser && currentUser.role_type === "teacher";
  const participants = state.participants || [];

  renderCourtroom(participants);
  renderPeerFeed(state.messages || []);

  const studentFeedbackBox = document.getElementById("s-my-ai-feedback");
  const studentFeedbackText = document.getElementById("s-my-ai-text");
  if (studentFeedbackBox && studentFeedbackText) {
    const me = participants.find(p => p.id === myParticipantId);
    if (me && me.approved_ai_response) {
      studentFeedbackBox.style.display = "block";
      studentFeedbackText.innerText = me.approved_ai_response;
    } else if (me && me.argument) {
      studentFeedbackBox.style.display = "block";
      studentFeedbackText.innerHTML = "<i>Жообуңуз тараптарга жөнөтүлдү. Мугалим ИИ-талдоону бекиткенде бул жерде көрүнөт.</i>";
    } else {
      studentFeedbackBox.style.display = "none";
    }
  }

  if (isTeacher) {
    const container = document.getElementById("participants-container");
    container.innerHTML = participants.map(p => {
      const usedHtml = (p.used_facts || []).map(u => `<span class="chip chip-ok">✔️ #${u.num} ${u.fact}</span>`).join("");
      const missedHtml = (p.missed_facts || []).map(m => `<span class="chip chip-no">✘ #${m.num} ${m.fact}</span>`).join("");

      let aiModerationHtml = "";
      if (p.ai_draft) {
        aiModerationHtml = `
          <div class="ai-box">
            <div><b>🤖 ИИ долбоору (Мугалим текшерип, студентке жөнөтөт):</b></div>
            <textarea id="ai-draft-${p.id}" rows="3" style="margin-top:6px;">${p.ai_draft}</textarea>
            <button class="warn" onclick="approveAiResponse('${p.id}')">✅ Макулмун / Студентке жөнөтүү</button>
          </div>
        `;
      }

      const approvedHtml = p.approved_ai_response ? `
        <div class="approved-box">
          <div><b>📢 Бекитилген ИИ-жооп (Студентке жетти):</b></div>
          <div style="margin-top:4px;">${p.approved_ai_response}</div>
        </div>
      ` : `<i>ИИ-жооп мугалимдин бекитүүсүн күтүүдө...</i>`;

      const gradeHtml = `
        <div class="grid-3" style="margin-top:10px;">
          <input id="score-${p.id}" type="number" min="0" max="100" value="${p.score}" />
          <select id="verdict-${p.id}">
            <option value="Каралууда" ${p.verdict==="Каралууда"?"selected":""}>Каралууда</option>
            <option value="Актап чыкты" ${p.verdict==="Актап чыкты"?"selected":""}>✅ Актап чыкты</option>
            <option value="Актап чыга алган жок" ${p.verdict==="Актап чыга алган жок"?"selected":""}>❌ Актап чыга алган жок</option>
            <option value="Жарым-жартылай актады" ${p.verdict==="Жарым-жартылай актады"?"selected":""}>⚠️ Жарым-жартылай актады</option>
          </select>
          <button onclick="gradeStudent('${p.id}')">Баалоо</button>
        </div>
      `;

      const err = p.error_analysis || {};
      const errHtml = err.failed ? `
        <div class="err-box">
          <div><b>🔍 Кемчиликтердин анализи:</b> ${err.headline}</div>
          <ul>${(err.points || []).map(pt => `<li>${pt}</li>`).join("")}</ul>
        </div>
      ` : "";

      return `
        <div class="sub-card">
          <div><b>${p.name}</b> — <b>${getRoleLabel(p.role)}</b> | <b>${p.score} упай</b> | <i>${p.verdict}</i></div>
          <div style="margin-top:8px;"><b>Акыркы жүйөсү:</b> ${p.argument || "<i>Азырынча жаза элек</i>"}</div>
          <div style="margin-top:8px;"><b>Колдонулган фактылар:</b><br/>${usedHtml || "<i>Жок</i>"}</div>
          <div style="margin-top:6px;"><b>Түшүп калган фактылар:</b><br/>${missedHtml || "<i>Баары эске алынган</i>"}</div>
          ${approvedHtml}
          ${aiModerationHtml}
          ${errHtml}
          ${gradeHtml}
        </div>
      `;
    }).join("");
  }

  const tbody = document.getElementById("leaderboard-rows");
  tbody.innerHTML = participants.map((p, i) => `
    <tr>
      <td>${i + 1}</td>
      <td>${p.name}</td>
      <td>${getRoleLabel(p.role)}</td>
      <td>${(p.used_facts || []).length} / ${(state.facts || []).length}</td>
      <td><b>${p.score}</b></td>
      <td>${p.verdict}</td>
    </tr>
  `).join("");
}
</script>
</body>
</html>
"""


@app.get("/", response_class=HTMLResponse)
def home():
    return HTML_PAGE


@app.post("/api/login")
def login(payload: dict):
    username = payload.get("username", "").strip()
    password = payload.get("password", "").strip()
    expected_type = payload.get("expected_type")
    user = USERS.get(username)
    if not user or user["password"] != password:
        return HTMLResponse(status_code=401, content='{"detail": "Логин же пароль туура эмес"}')
    if expected_type and user["role_type"] != expected_type:
        return HTMLResponse(status_code=403, content='{"detail": "Бул аккаунт башка багытка тиешелүү"}')
    return {"user": {"username": username, "name": user["name"], "role_type": user["role_type"]}}


@app.post("/api/room/create")
async def create_room(payload: dict):
    r_id = str(uuid.uuid4())[:6]
    rooms[r_id] = {
        "id": r_id,
        "title": payload.get("title", "Сот иши"),
        "scenario": payload.get("scenario", ""),
        "charge": payload.get("charge", ""),
        "facts": payload.get("facts", []),
        "participants": {},
        "messages": [],
    }
    return {"room_id": r_id}


@app.get("/api/room/{room_id}")
def get_room(room_id: str):
    room = rooms.get(room_id)
    if not room:
        return HTMLResponse(status_code=404, content="Комната табылган жок")
    return get_room_state(room)


@app.post("/api/room/{room_id}/join")
async def join_room(room_id: str, payload: dict):
    room = rooms[room_id]
    p_id = str(uuid.uuid4())[:8]
    room["participants"][p_id] = {
        "id": p_id,
        "name": payload.get("name", "Студент"),
        "role": payload.get("role", "advocate"),
        "argument": "",
        "history": [],
        "used_facts": [],
        "missed_facts": [{"num": i + 1, "fact": f} for i, f in enumerate(room["facts"])],
        "ai_draft": "",
        "approved_ai_response": "",
        "score": 0,
        "verdict": "Каралууда",
    }
    state = get_room_state(room)
    await manager.broadcast(room_id, {"type": "state", "data": state})
    return {"participant_id": p_id}


@app.post("/api/room/{room_id}/submit")
async def submit_argument(room_id: str, payload: dict):
    room = rooms[room_id]
    p = room["participants"][payload["participant_id"]]
    arg = payload.get("argument", "").strip()
    p["argument"] = arg
    p["history"].append(arg)

    room.setdefault("messages", []).append({
        "participant_id": p["id"],
        "sender_name": p["name"],
        "role": p["role"],
        "text": arg,
    })

    fact_res = analyze_facts(" ".join(p["history"]), room["facts"])
    p["used_facts"] = fact_res["used"]
    p["missed_facts"] = fact_res["missed"]

    p["ai_draft"] = generate_ai_draft(p, room)

    await manager.broadcast(room_id, {"type": "state", "data": get_room_state(room)})
    return {"ok": True}


@app.post("/api/room/{room_id}/approve_ai")
async def approve_ai(room_id: str, payload: dict):
    room = rooms[room_id]
    p = room["participants"][payload["participant_id"]]
    p["approved_ai_response"] = payload.get("approved_text", p["ai_draft"])
    p["ai_draft"] = ""
    await manager.broadcast(room_id, {"type": "state", "data": get_room_state(room)})
    return {"ok": True}


@app.post("/api/room/{room_id}/grade")
async def grade_participant(room_id: str, payload: dict):
    room = rooms[room_id]
    p = room["participants"][payload["participant_id"]]
    p["score"] = int(payload.get("score", 0))
    p["verdict"] = payload.get("verdict", "Каралууда")
    await manager.broadcast(room_id, {"type": "state", "data": get_room_state(room)})
    return {"ok": True}


@app.websocket("/ws/{room_id}")
async def ws_endpoint(ws: WebSocket, room_id: str):
    await manager.connect(room_id, ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(room_id, ws)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8001))
    uvicorn.run(app, host="0.0.0.0", port=port)
