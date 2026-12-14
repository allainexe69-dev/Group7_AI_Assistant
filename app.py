import os
import json
import sqlite3
import calendar
import re
from datetime import datetime, date, time, timedelta
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components
from dotenv import load_dotenv
from openai import OpenAI

APP_DIR = Path(__file__).parent
DB_PATH = APP_DIR / "assistant.db"
load_dotenv(APP_DIR / ".env")
LEVELS = ["Kém", "Yếu", "Trung bình", "Khá", "Giỏi", "Xuất sắc"]

st.set_page_config(page_title="Smart Virtual Assistant", page_icon="📚", layout="wide")


CONFLICT = "Dữ liệu nhập mâu thuẫn, xin hãy nhập lại!"
WEEKDAYS = ["Thứ 2", "Thứ 3", "Thứ 4", "Thứ 5", "Thứ 6", "Thứ 7", "Chủ nhật"]
week_calendar = components.declare_component("week_calendar", path=str(APP_DIR / "calendar_component"))


def show_calendar(events, tasks, key, editable=False, focus=None):
    now = datetime.now().isoformat(timespec="minutes")
    return week_calendar(
        events=events, editable=editable, now=now, focus=focus or now[:10], key=key, default=None,
        tasks=[{"id": t["id"], "title": t["title"]} for t in tasks],
        deadlines=[{"title": t["title"], "at": t["deadline"], "done": t["progress"] == 100} for t in tasks])


def capacity_hours(slots, until, work, brk, daily_limit):
    """Số giờ học tối đa còn xếp được từ bây giờ đến thời điểm until."""
    now = datetime.now()
    busy = [(datetime.fromisoformat(x["start_at"]), datetime.fromisoformat(x["end_at"])) for x in get_sessions()]
    total, day = 0, now.date()
    while day <= until.date():
        minutes = 0
        for weekday, start, end in slots:
            if weekday != day.weekday():
                continue
            pieces = [(max(datetime.combine(day, start), now), min(datetime.combine(day, end), until))]
            for a, b in busy:
                pause = timedelta(minutes=brk)
                pieces = [piece for x, y in pieces for piece in ((x, min(y, a - pause)), (max(x, b + pause), y))] \
                    if any(x < b and y > a for x, y in pieces) else pieces
            for x, y in pieces:
                length = max((y - x).total_seconds() / 60, 0)
                full = int((length + brk) // (work + brk))
                minutes += full * work + max(min(length - full * (work + brk), work), 0)
        booked = sum((b - a).total_seconds() / 60 for a, b in busy if a.date() == day)
        total += min(minutes, max(daily_limit * 60 - booked, 0))
        day += timedelta(days=1)
    return total / 60


def infeasible_tasks(tasks, slots, work, brk, daily_limit):
    now, need, bad = datetime.now(), 0, []
    for t in sorted(tasks, key=lambda t: t["deadline"]):
        due = datetime.fromisoformat(t["deadline"])
        if t["progress"] >= 100 or due <= now:
            continue
        planned = sum((datetime.fromisoformat(x["end_at"]) - datetime.fromisoformat(x["start_at"])).total_seconds() / 3600
                      for x in get_sessions() if x["task_id"] == t["id"] and now <= datetime.fromisoformat(x["start_at"]) < due)
        remaining = max(t["estimate_hours"] * (1 - t["progress"] / 100) - planned, 0)
        need += remaining
        if remaining and need > capacity_hours(slots, due, work, brk, daily_limit) + 0.01:
            bad.append(t["title"])
    return bad


def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db() as con:
        con.execute("""
        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            description TEXT,
            deadline TEXT NOT NULL,
            importance TEXT NOT NULL,
            estimate_hours REAL NOT NULL,
            progress INTEGER NOT NULL DEFAULT 0,
            dependency TEXT DEFAULT '',
            status TEXT NOT NULL DEFAULT 'Chưa bắt đầu',
            created_at TEXT NOT NULL
        )
        """)
        # Bổ sung trình độ riêng cho từng công việc; giữ nguyên dữ liệu cũ.
        task_columns = {row[1] for row in con.execute("PRAGMA table_info(tasks)").fetchall()}
        if "learning_level" not in task_columns:
            con.execute("ALTER TABLE tasks ADD COLUMN learning_level TEXT NOT NULL DEFAULT 'Khá'")
        if "actual_hours" not in task_columns:
            con.execute("ALTER TABLE tasks ADD COLUMN actual_hours REAL NOT NULL DEFAULT 0")
        con.execute("""CREATE TABLE IF NOT EXISTS study_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER,
            title TEXT NOT NULL,
            start_at TEXT NOT NULL,
            end_at TEXT NOT NULL,
            notes TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT 'manual',
            FOREIGN KEY(task_id) REFERENCES tasks(id) ON DELETE SET NULL
        )""")
        session_columns = {row[1] for row in con.execute("PRAGMA table_info(study_sessions)").fetchall()}
        if "source" not in session_columns:
            con.execute("ALTER TABLE study_sessions ADD COLUMN source TEXT NOT NULL DEFAULT 'manual'")
        con.execute("""CREATE TABLE IF NOT EXISTS user_profile (
            id INTEGER PRIMARY KEY CHECK (id = 1), learning_level TEXT NOT NULL DEFAULT 'Khá'
        )""")


def get_tasks():
    with db() as con:
        return con.execute("SELECT * FROM tasks ORDER BY deadline").fetchall()


def add_task(title, description, deadline, importance, estimate, progress, dependency, learning_level):
    with db() as con:
        con.execute("""INSERT INTO tasks
        (title, description, deadline, importance, estimate_hours, progress, dependency, learning_level, status, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (title, description, deadline.isoformat(timespec="minutes"), importance,
         estimate, progress, dependency, learning_level, "Hoàn thành" if progress == 100 else ("Đang thực hiện" if progress else "Chưa bắt đầu"),
         datetime.now().isoformat(timespec="seconds")))


def update_task(task_id, progress, status, learning_level, actual_hours):
    if progress == 100:
        status = "Hoàn thành"
    with db() as con:
        con.execute("UPDATE tasks SET progress=?, status=?, learning_level=?, actual_hours=? WHERE id=?",
                    (progress, status, learning_level, actual_hours, task_id))


def delete_task(task_id):
    with db() as con:
        con.execute("DELETE FROM tasks WHERE id=?", (task_id,))


def get_learning_level():
    with db() as con:
        row = con.execute("SELECT learning_level FROM user_profile WHERE id=1").fetchone()
        return row["learning_level"] if row else "Khá"


def save_learning_level(level):
    with db() as con:
        con.execute("INSERT INTO user_profile (id, learning_level) VALUES (1, ?) ON CONFLICT(id) DO UPDATE SET learning_level=excluded.learning_level", (level,))


def get_sessions(start=None, end=None):
    with db() as con:
        if start and end:
            return con.execute("SELECT * FROM study_sessions WHERE start_at < ? AND end_at > ? ORDER BY start_at", (end.isoformat(timespec="minutes"), start.isoformat(timespec="minutes"))).fetchall()
        return con.execute("SELECT * FROM study_sessions ORDER BY start_at").fetchall()


def save_session(session_id, task_id, title, start_at, end_at, notes):
    if end_at <= start_at:
        raise ValueError("Giờ kết thúc phải sau giờ bắt đầu.")
    with db() as con:
        if task_id is not None:
            task_row = con.execute("SELECT deadline FROM tasks WHERE id=?", (task_id,)).fetchone()
            if task_row and end_at > datetime.fromisoformat(task_row["deadline"]):
                raise ValueError("Buổi học kết thúc sau deadline của công việc liên kết.")
        # Không cho phép buổi học đè lên một buổi học khác.
        conflict = con.execute("""SELECT id FROM study_sessions
            WHERE start_at < ? AND end_at > ? AND id != COALESCE(?, -1) LIMIT 1""",
            (end_at.isoformat(timespec="minutes"), start_at.isoformat(timespec="minutes"), session_id)).fetchone()
        if conflict:
            raise ValueError(f"Thời gian bị trùng với buổi học #{conflict['id']}. Hãy chọn khung giờ khác.")
        if session_id is None:
            con.execute("INSERT INTO study_sessions (task_id, title, start_at, end_at, notes, created_at, source) VALUES (?, ?, ?, ?, ?, ?, 'manual')",
                        (task_id, title, start_at.isoformat(timespec="minutes"), end_at.isoformat(timespec="minutes"), notes,
                         datetime.now().isoformat(timespec="seconds")))
        else:
            # Khi người dùng chỉnh sửa lịch AI, chuyển thành lịch thủ công để không bị thay thế ở lần phân tích sau.
            con.execute("UPDATE study_sessions SET task_id=?, title=?, start_at=?, end_at=?, notes=?, source='manual' WHERE id=?",
                        (task_id, title, start_at.isoformat(timespec="minutes"), end_at.isoformat(timespec="minutes"), notes, session_id))


def extract_sessions(text):
    """Tìm lịch trong câu trả lời AI, kể cả khi thiếu thẻ [[CALENDAR_JSON]] hoặc bọc trong ```json."""
    found, decoder = None, json.JSONDecoder()
    for match in re.finditer(r"\{", text or ""):
        try:
            obj, _ = decoder.raw_decode(text[match.start():])
        except ValueError:
            continue
        if isinstance(obj, dict) and isinstance(obj.get("sessions"), list):
            found = obj["sessions"]
    return found


def free_dates(slots, tasks, limit_days=14):
    """Đổi khung rảnh theo thứ thành ngày giờ cụ thể để AI không phải tự tính lịch."""
    now = datetime.now()
    last = max((datetime.fromisoformat(t["deadline"]) for t in tasks), default=now)
    result = []
    for i in range(min((last.date() - now.date()).days + 1, limit_days)):
        day = now.date() + timedelta(days=i)
        for weekday, a, b in slots:
            start = max(datetime.combine(day, a), now)
            end = datetime.combine(day, b)
            if weekday == day.weekday() and start < end:
                result.append(f"{start:%Y-%m-%dT%H:%M} đến {end:%H:%M}")
    return "; ".join(result)


def import_ai_sessions(ai_text, tasks, work_minutes, break_minutes, daily_limit_hours, slots, persist=True):
    """Đọc block JSON lịch AI, kiểm tra deadline/xung đột rồi thay lịch AI cũ."""
    proposed = extract_sessions(ai_text)
    if proposed is None:
        return 0, ["AI chưa trả về block CALENDAR_JSON có cấu trúc. Hãy bấm Analyse lại."], []

    task_map = {int(t["id"]): t for t in tasks}
    # Chỉ các lịch do người dùng tạo/chỉnh sửa mới được coi là lịch cố định.
    manual = list(get_sessions())
    accepted, warnings = [], []
    daily_totals = {}
    for existing in manual:
        a = datetime.fromisoformat(existing["start_at"])
        b = datetime.fromisoformat(existing["end_at"])
        daily_totals[a.date()] = daily_totals.get(a.date(), 0) + (b - a).total_seconds() / 3600
    for item in sorted(proposed, key=lambda x: str(x.get("start_at", ""))):
        try:
            task_id = int(item["task_id"])
            start_at = datetime.fromisoformat(item["start_at"]).replace(tzinfo=None)
            end_at = datetime.fromisoformat(item["end_at"]).replace(tzinfo=None)
            title = str(item.get("title") or task_map[task_id]["title"]).strip()
            notes = str(item.get("notes") or "Buổi học do AI đề xuất")
            if task_id not in task_map or end_at <= start_at:
                raise ValueError("Thiếu công việc hợp lệ hoặc giờ kết thúc không hợp lệ")
            if any(x["start_at"] == start_at.isoformat(timespec="minutes")
                   and x["end_at"] == end_at.isoformat(timespec="minutes") for x in manual):
                continue  # buổi cũ AI chép lại, không đưa vào bảng gợi ý
            if start_at < datetime.now():
                raise ValueError("Thời gian đã qua")
            if not any(wd == start_at.weekday() and start_at.date() == end_at.date()
                       and a <= start_at.time() and end_at.time() <= b for wd, a, b in slots):
                raise ValueError("Nằm ngoài thời gian rảnh")
            deadline = datetime.fromisoformat(task_map[task_id]["deadline"])
            if end_at > deadline:
                raise ValueError("Buổi học kết thúc sau deadline")
            duration_minutes = (end_at - start_at).total_seconds() / 60
            if duration_minutes > work_minutes:
                raise ValueError(f"Buổi học dài hơn giới hạn {work_minutes} phút")
            day_key = start_at.date()
            proposed_daily = daily_totals.get(day_key, 0) + duration_minutes / 60
            if proposed_daily > daily_limit_hours:
                raise ValueError(f"Vượt giới hạn {daily_limit_hours} giờ học trong ngày")
            if any(start_at < datetime.fromisoformat(x["end_at"]) and end_at > datetime.fromisoformat(x["start_at"]) for x in manual):
                raise ValueError("Trùng với buổi học đã có trên Calendar")
            if any(start_at < b and end_at > a for a, b, *_ in accepted):
                raise ValueError("Trùng với một buổi học AI khác")
            previous_same_day = [(datetime.fromisoformat(x["start_at"]), datetime.fromisoformat(x["end_at"]))
                                 for x in manual if datetime.fromisoformat(x["start_at"]).date() == day_key]
            previous_same_day += [(a, b) for a, b, *_ in accepted if a.date() == day_key]
            if break_minutes and any(0 <= (start_at - b).total_seconds() / 60 < break_minutes or
                                     0 <= (a - end_at).total_seconds() / 60 < break_minutes
                                     for a, b in previous_same_day):
                raise ValueError(f"Chưa đủ {break_minutes} phút nghỉ giữa hai buổi")
            daily_totals[day_key] = proposed_daily
            accepted.append((start_at, end_at, task_id, title, notes))
        except Exception as exc:
            warnings.append(f"{item.get('title', 'Buổi học')}: {exc}")

    accepted_rows = [{
        "task_id": task_id, "title": title,
        "start_at": start_at.isoformat(timespec="minutes"),
        "end_at": end_at.isoformat(timespec="minutes"), "notes": notes,
    } for start_at, end_at, task_id, title, notes in accepted]

    existing = {(x["task_id"], x["start_at"], x["end_at"]) for x in manual}
    new_rows = [r for r in accepted_rows if (r["task_id"], r["start_at"], r["end_at"]) not in existing]
    # Chế độ xem trước không ghi dữ liệu vào Calendar.
    if persist:
        with db() as con:
            for item in new_rows:
                con.execute("""INSERT INTO study_sessions
                    (task_id, title, start_at, end_at, notes, created_at, source)
                    VALUES (?, ?, ?, ?, ?, ?, 'ai')""",
                    (item["task_id"], item["title"], item["start_at"], item["end_at"],
                     item["notes"], datetime.now().isoformat(timespec="seconds")))
    return len(new_rows), warnings, accepted_rows


def delete_session(session_id):
    with db() as con:
        con.execute("DELETE FROM study_sessions WHERE id=?", (session_id,))


def ask_ai(client, **kwargs):
    """Nhận câu trả lời dạng streaming để cổng máy chủ không ngắt vì chờ lâu (504)."""
    stream = client.chat.completions.create(stream=True, **kwargs)
    text = "".join(chunk.choices[0].delta.content or "" for chunk in stream if chunk.choices)
    return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()


def get_client():
    key = os.getenv("FITAI_API_KEY", "").strip()
    if not key or key == "put_your_fit_ai_api_key_here":
        return None
    return OpenAI(base_url=os.getenv("FITAI_BASE_URL", "https://api-fit.hcmus.edu.vn/v1"), api_key=key)


def ai_analyse(tasks, free_time, work_minutes, break_minutes, daily_limit_hours):
    client = get_client()
    if client is None:
        raise ValueError("Chưa tìm thấy FITAI_API_KEY trong file .env. Hãy nhập API key theo README.")
    model = os.getenv("FITAI_MODEL", "Qwen-27B")
    payload = [{
        "id": t["id"], "title": t["title"], "description": t["description"],
        "deadline": t["deadline"], "importance": t["importance"],
        "estimated_hours": t["estimate_hours"], "progress_percent": t["progress"],
        "dependency": t["dependency"], "status": t["status"],
        "learning_level_for_this_subject": t["learning_level"]
    } for t in tasks]
    prompt = f"""
Bạn là Smart Virtual Assistant dành cho học sinh, sinh viên.
Mỗi công việc có trình độ tự đánh giá riêng theo môn học, được ghi trong trường learning_level_for_this_subject.
Hãy cá nhân hóa mức độ chia nhỏ nhiệm vụ, giải thích và ước lượng thời gian theo đúng trình độ của từng công việc; không áp dụng một trình độ chung cho tất cả môn. Đây là tự đánh giá tham khảo, không được định kiến hoặc kết luận năng lực chắc chắn. Không tự ý thay đổi deadline hoặc tiến độ.
Chỉ dựa trên dữ liệu được cung cấp; không tự bịa thông tin.
Thời gian rảnh người dùng: {free_time}
Thời lượng một phiên làm việc: {work_minutes} phút; nghỉ giữa phiên: {break_minutes} phút.
Giới hạn tổng thời gian học mỗi ngày: {daily_limit_hours} giờ.

RÀNG BUỘC LỊCH BẮT BUỘC:
- Chỉ xếp buổi học bên trong các khung giờ rảnh người dùng đã ghi; không tự giả định người dùng rảnh.
- Mỗi buổi không dài hơn {work_minutes} phút (có thể ngắn hơn); đặt nghỉ ít nhất {break_minutes} phút giữa hai phiên liên tiếp.
- Tổng thời lượng học trong một ngày không vượt {daily_limit_hours} giờ.
- Không xếp chồng lấn bất kỳ hai buổi học nào; tôn trọng thứ tự phụ thuộc.
- Buổi học phải kết thúc trước hoặc đúng deadline của công việc.
- Nếu không đủ thời gian, không bịa lịch; ghi rõ công việc chưa thể xếp và lý do.
- Dùng ngày giờ ISO 8601 dạng YYYY-MM-DDTHH:MM, theo giờ địa phương người dùng.

Hãy trả lời bằng Markdown tiếng Việt, có các mục:
1. Task Breakdown: chia từng công việc thành các bước nhỏ, kèm thời lượng ước lượng.
2. Priority Ranking: phân loại mỗi việc thành Nhỏ, Trung bình, hoặc Lớn/Khẩn cấp; giải thích dựa trên deadline, quan trọng, khối lượng và tiến độ.
3. Deadline Risk Assessment: nguy cơ Thấp/Trung bình/Cao và lý do; đây là dự đoán, không phải chắc chắn.
4. Schedule Conflict: nêu xung đột hoặc dữ liệu còn thiếu; không giả định thời gian rảnh chưa được cung cấp.
5. Suggested Daily Schedule: đề xuất lịch phù hợp với thời gian rảnh đã nêu.
6. Alternative Plan: phương án thay thế nếu lịch không khả thi.
7. Explanation: giải thích ngắn gọn căn cứ cho các đề xuất.
8. Calendar JSON: ở CUỐI câu trả lời, bắt buộc thêm đúng một block máy đọc được theo mẫu dưới đây. Không đặt JSON trong Markdown code fence. Mỗi phần tử phải có task_id, title, start_at, end_at, notes. task_id phải là ID công việc đầu vào.
[[CALENDAR_JSON]]
{{"sessions":[{{"task_id":1,"title":"Ôn tập Toán","start_at":"2026-12-11T18:00","end_at":"2026-12-11T18:50","notes":"Ôn chương 2"}}]}}
[[/CALENDAR_JSON]]
Nếu không thể xếp buổi nào, dùng {{"sessions":[]}}.

Ràng buộc: tôn trọng deadline và thứ tự phụ thuộc; không xếp hai việc trùng giờ; nếu tổng thời gian không đủ, cảnh báo rõ; người dùng có quyền chỉnh sửa mọi đề xuất; không khẳng định lịch đã đồng bộ sang ứng dụng khác.
Dữ liệu công việc:
{json.dumps(payload, ensure_ascii=False, indent=2)}
"""
    response = ask_ai(
        client,
        model=model,
        messages=[
            {"role": "system", "content": "Bạn là trợ lý lập kế hoạch học tập cẩn thận, trung thực và có cấu trúc."},
            {"role": "user", "content": prompt}
        ], temperature=0.2
    )
    analysis_text = response or "AI không trả về nội dung."

    # Một số model chỉ trả lời phần Markdown và bỏ quên block máy đọc được.
    # Gọi thêm một lượt để tạo riêng JSON lịch, không làm mất phần phân tích ban đầu.
    if not extract_sessions(analysis_text):
        repair_prompt = f"""
Hãy tạo bổ sung dữ liệu thời khóa biểu dạng JSON cho phần phân tích bên dưới.
CHỈ sử dụng công việc và thời gian rảnh được cung cấp. Không tự bịa giờ rảnh.
Nếu không thể xác định được ngày/giờ cụ thể từ khung giờ rảnh hoặc không đủ thông tin,
hãy trả về sessions rỗng thay vì tự đoán.
Mỗi session phải có task_id (ID số trong dữ liệu), title, start_at, end_at, notes.
Ngày giờ dùng YYYY-MM-DDTHH:MM theo giờ địa phương.
Tuân thủ: mỗi phiên tối đa {work_minutes} phút; nghỉ ít nhất {break_minutes} phút;
tổng học mỗi ngày tối đa {daily_limit_hours} giờ; không chồng lấn; không vượt deadline;
tôn trọng phụ thuộc công việc.
Chỉ trả về chính xác block sau, không thêm lời dẫn hay Markdown:
[[CALENDAR_JSON]]
{{"sessions":[{{"task_id":1,"title":"Tên công việc","start_at":"YYYY-MM-DDTHH:MM","end_at":"YYYY-MM-DDTHH:MM","notes":"Ghi chú"}}]}}
[[/CALENDAR_JSON]]
Nếu không có buổi nào hợp lệ, dùng:
[[CALENDAR_JSON]]
{{"sessions":[]}}
[[/CALENDAR_JSON]]

Thời gian rảnh: {free_time}
Danh sách công việc: {json.dumps(payload, ensure_ascii=False)}
Phần phân tích AI vừa tạo:
{analysis_text}
"""
        try:
            repair = ask_ai(
                client,
                model=model,
                messages=[
                    {"role": "system", "content": "Bạn chỉ tạo dữ liệu JSON hợp lệ theo đúng định dạng được yêu cầu."},
                    {"role": "user", "content": repair_prompt}
                ],
                temperature=0
            )
            sessions = extract_sessions(repair)
            if sessions is not None:
                block = json.dumps({"sessions": sessions}, ensure_ascii=False)
                analysis_text = f"{analysis_text.rstrip()}\n\n[[CALENDAR_JSON]]\n{block}\n[[/CALENDAR_JSON]]"
        except Exception as exc:
            st.warning(f"Không tạo lại được lịch: {exc}")

    return analysis_text


def priority_score(t):
    now = datetime.now()
    due = datetime.fromisoformat(t["deadline"])
    hours_left = max((due - now).total_seconds() / 3600, 0)
    remaining = t["estimate_hours"] * (1 - t["progress"] / 100)
    urgency = 30 if hours_left <= 24 else 20 if hours_left <= 72 else 10 if hours_left <= 168 else 0
    importance = {"Cao": 30, "Trung bình": 20, "Thấp": 10}.get(t["importance"], 10)
    workload = 20 if remaining >= 8 else 12 if remaining >= 3 else 5
    return urgency + importance + workload


def bar_chart(title, labels, values, unit, top=None):
    st.markdown(f"**{title}**")
    y = {"field": "y", "type": "quantitative", "title": unit, "axis": {"tickMinStep": 1},
         "scale": {"domain": [0, top or max(values + [4]) + 1]}}
    spec = {
        "data": {"values": [{"x": a, "y": b} for a, b in zip(labels, values)]}, "height": 280,
        "encoding": {"x": {"field": "x", "type": "nominal", "sort": None, "title": None,
                           "axis": {"labelAngle": 0, "labelLimit": 100}}, "y": y},
        "layer": [{"mark": {"type": "bar", "size": 34, "color": "#5b93ad", "tooltip": True}},
                  {"mark": {"type": "text", "dy": -8, "color": "#5b93ad", "clip": False},
                   "encoding": {"text": {"field": "y"}}}]}
    if len(labels) > 10:
        spec["width"] = {"step": 90}
    st.vega_lite_chart(spec=spec, use_container_width=len(labels) <= 10)


init_db()
st.title("📚 Smart Virtual Assistant System")
st.caption("Trợ lý cá nhân phân tích công việc, ưu tiên nhiệm vụ và đề xuất lịch học cho học sinh, sinh viên.")

with st.sidebar:
    st.header("⚙️ Cấu hình")
    st.write("Dữ liệu được lưu trên laptop trong file `assistant.db`.")
    st.caption("AI cần FIT AI API key trong file .env. Nếu chưa có key, các chức năng quản lý và lịch vẫn hoạt động.")

tasks = get_tasks()
tab1, tab2, tab3, tab4 = st.tabs(["📊 Dashboard", "➕ Quản lý công việc", "🤖 AI Assistant", "🗓️ Calendar & Báo cáo"])

with tab1:
    total = len(tasks)
    completed = sum(t["progress"] == 100 for t in tasks)
    overdue = sum(datetime.fromisoformat(t["deadline"]) < datetime.now() and t["progress"] < 100 for t in tasks)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Tổng công việc", total)
    c2.metric("Đã hoàn thành", completed)
    c3.metric("Đang/chưa hoàn thành", total - completed)
    c4.metric("Có nguy cơ quá hạn", overdue)
    st.subheader("Thống kê công việc")
    if tasks:
        now = datetime.now()
        titles = [t["title"] for t in tasks]
        names = [t["title"] if titles.count(t["title"]) == 1 else f"{t['title']} (#{t['id']})" for t in tasks]
        bar_chart("Phần trăm hoàn thành của từng công việc", names, [t["progress"] for t in tasks], "%", 100)
        bar_chart("Số ngày còn khi trước deadline", names,
                  [max((datetime.fromisoformat(t["deadline"]).date() - now.date()).days, 0) for t in tasks], "Ngày")
        counts = dict.fromkeys(["Chưa bắt đầu", "Đang thực hiện", "Đã hoàn thành", "Quá hạn"], 0)
        for t in tasks:
            key = ("Đã hoàn thành" if t["progress"] >= 100 else "Quá hạn" if datetime.fromisoformat(t["deadline"]) < now
                   else "Đang thực hiện" if t["progress"] > 0 else "Chưa bắt đầu")
            counts[key] += 1
        bar_chart("Tình trạng công việc", list(counts), list(counts.values()), "Số công việc")
    st.subheader("Danh sách công việc")
    if tasks:
        for t in tasks:
            with st.container(border=True):
                a, b, c = st.columns([3, 2, 2])
                a.markdown(f"**#{t['id']} – {t['title']}**")
                a.caption(t["description"] or "Không có mô tả")
                b.write(f"Deadline: {t['deadline'].replace('T', ' ')}")
                b.write(f"Quan trọng: {t['importance']}")
                b.write(f"Trình độ môn học: {t['learning_level']}")
                c.write(f"Tiến độ: {t['progress']}%")
                c.progress(t["progress"] / 100)
                effective_status = "Quá hạn" if datetime.fromisoformat(t["deadline"]) < datetime.now() and t["progress"] < 100 else ("Hoàn thành" if t["progress"] == 100 else t["status"])
                c.write(f"Trạng thái: {effective_status}")
                c.write(f"Thời gian thực tế: {t['actual_hours'] or 0:g} giờ")
    else:
        st.info("Chưa có công việc. Hãy thêm công việc ở tab Quản lý công việc.")

with tab2:
    st.subheader("Thêm công việc mới")
    with st.form("add_task_form", clear_on_submit=False):
        title = st.text_input("Tên công việc *", placeholder="Ví dụ: Hoàn thành bài tập Toán")
        description = st.text_area("Mô tả công việc", placeholder="Yêu cầu, nội dung cần hoàn thành...")
        deadline_date = st.date_input("Ngày deadline", value=date.today() + timedelta(days=3))
        deadline_time = st.time_input("Giờ deadline", value=time(23, 59))
        learning_level = st.select_slider(
            "Trình độ của bạn ở môn học/công việc này",
            options=LEVELS,
            value="Khá",
            help="Chọn riêng cho từng môn. Ví dụ: Toán Xuất sắc, Ngữ văn Trung bình."
        )
        st.caption(f"Mức đã chọn: **{learning_level}**")
        importance = st.selectbox("Mức độ quan trọng", ["Cao", "Trung bình", "Thấp"])
        estimate = st.number_input("Thời gian dự kiến (giờ)", min_value=0.25, max_value=200.0, value=2.0, step=0.25)
        progress = st.slider("Tiến độ hiện tại (%)", 0, 100, 0, 5)
        dependency = st.text_input("Công việc cần hoàn thành trước (nếu có)", placeholder="Ví dụ: #2 hoặc tên công việc")
        submitted = st.form_submit_button("Lưu công việc", type="primary")
        if submitted:
            if not title.strip():
                st.error("Bạn cần nhập tên công việc.")
            elif progress < 100 and (datetime.combine(deadline_date, deadline_time) - datetime.now()).total_seconds() / 3600 < estimate * (1 - progress / 100):
                st.error(CONFLICT)
                st.caption("Deadline đã qua hoặc quá gần so với số giờ còn cần làm.")
            else:
                add_task(title.strip(), description.strip(), datetime.combine(deadline_date, deadline_time), importance, estimate, progress, dependency.strip(), learning_level)
                st.success("Đã lưu công việc.")
                st.rerun()
    st.divider()
    st.subheader("Cập nhật tiến độ hoặc xóa công việc")
    tasks = get_tasks()
    if tasks:
        options = {f"#{t['id']} – {t['title']}": t for t in tasks}
        chosen = st.selectbox("Chọn công việc", list(options.keys()))
        selected = options[chosen]
        new_progress = st.slider("Tiến độ mới (%)", 0, 100, int(selected["progress"]), 5, key="edit_progress")
        new_learning_level = st.select_slider(
            "Trình độ hiện tại ở môn học/công việc này",
            options=LEVELS,
            value=selected["learning_level"] if selected["learning_level"] in LEVELS else "Khá",
            key=f"edit_level_{selected['id']}",
            help="Bạn có thể thay đổi mức này khi năng lực môn học thay đổi."
        )
        status_options = ["Chưa bắt đầu", "Đang thực hiện", "Tạm hoãn", "Hoàn thành"]
        default_status = selected["status"] if selected["status"] in status_options else "Chưa bắt đầu"
        new_status = st.selectbox("Trạng thái", status_options, index=status_options.index(default_status))
        new_actual_hours = st.number_input("Thời gian thực tế đã học (giờ)", min_value=0.0, max_value=500.0,
                                            value=float(selected["actual_hours"] or 0), step=0.25,
                                            help="Cập nhật tổng số giờ bạn thực sự đã dành cho công việc này.")
        x, y = st.columns(2)
        if x.button("Cập nhật", type="primary"):
            update_task(selected["id"], new_progress, new_status, new_learning_level, new_actual_hours)
            st.success("Đã cập nhật.")
            st.rerun()
        if y.button("Xóa công việc"):
            delete_task(selected["id"])
            st.warning("Đã xóa công việc.")
            st.rerun()
    else:
        st.info("Chưa có công việc để cập nhật.")

with tab3:
    st.subheader("Phân tích và lập kế hoạch bằng AI")
    st.info("AI sẽ sử dụng trình độ được chọn riêng cho từng công việc/môn học.")
    st.write("Nhập thời gian rảnh và thói quen làm việc, sau đó yêu cầu AI phân tích toàn bộ danh sách.")
    st.markdown("**Thời gian rảnh** (thêm hoặc xoá dòng ngay trên bảng)")
    rows = st.data_editor(
        [{"Thứ": d, "Từ": time(18), "Đến": time(21)} for d in WEEKDAYS[:5]] + [{"Thứ": "Thứ 7", "Từ": time(8), "Đến": time(11)}],
        num_rows="dynamic", use_container_width=True, key="free_slots",
        column_config={"Thứ": st.column_config.SelectboxColumn(options=WEEKDAYS),
                       "Từ": st.column_config.TimeColumn(format="HH:mm"), "Đến": st.column_config.TimeColumn(format="HH:mm")})
    filled = [r for r in rows if r.get("Thứ") and r.get("Từ") is not None and r.get("Đến") is not None]
    slots = [(WEEKDAYS.index(r["Thứ"]), r["Từ"], r["Đến"]) for r in filled]
    p, q, r = st.columns(3)
    work_minutes = p.number_input("Một phiên làm việc (phút)", 15, 180, 50, 5)
    break_minutes = q.number_input("Thời gian nghỉ giữa phiên (phút)", 0, 60, 10, 5)
    daily_limit_hours = r.number_input("Giới hạn học mỗi ngày (giờ)", 1.0, 16.0, 4.0, 0.5)
    st.caption("AI phải tuân thủ giờ rảnh, deadline, thời lượng phiên, giờ nghỉ, giới hạn học/ngày, không trùng lịch và thứ tự công việc phụ thuộc.")

    if st.button("✨ Analyse – Phân tích công việc và đề xuất thời khóa biểu", type="primary", disabled=not bool(get_tasks())):
        for old in ("ai_result", "added_rows"):
            st.session_state.pop(old, None)
        current_tasks = get_tasks()
        bad = infeasible_tasks(current_tasks, slots, int(work_minutes), int(break_minutes), float(daily_limit_hours))
        if not slots or any(b <= a for _, a, b in slots) or bad:
            st.session_state.pop("ai_result", None)
            st.error(CONFLICT)
            if bad:
                st.caption("Không đủ thời gian rảnh trước deadline cho: " + ", ".join(bad))
        else:
            free_time = "; ".join(f"{WEEKDAYS[d]}: {a:%H:%M}-{b:%H:%M}" for d, a, b in slots)
            busy = "; ".join(f"{x['start_at']} đến {x['end_at']}" for x in get_sessions() if x["end_at"] >= datetime.now().isoformat(timespec="minutes")) or "không có"
            free_time += f"\nThời điểm hiện tại: {datetime.now():%Y-%m-%dT%H:%M} (không xếp vào quá khứ). Chỉ trả về buổi MỚI, không liệt kê lại lịch đã có. Đã có lịch, không được trùng: {busy}"
            free_time += f"\nCác khung rảnh theo ngày cụ thể (chỉ xếp trong các khung này): {free_dates(slots, current_tasks)}"
            with st.spinner("AI đang phân tích công việc..."):
                try:
                    st.session_state["ai_result"] = ai_analyse(current_tasks, free_time, work_minutes, break_minutes, daily_limit_hours)
                except Exception as e:
                    st.error(f"Không thể gọi AI: {e}")

    if "ai_result" in st.session_state:
        st.markdown("---")
        st.subheader("Kết quả phân tích")
        edited = st.text_area("Bạn có thể chỉnh sửa kết quả trước khi xuất", value=st.session_state["ai_result"], height=420)
        st.session_state["ai_result"] = edited

        st.subheader("🗓️ Bảng thời khoá biểu gợi ý")
        args = (edited, get_tasks(), int(work_minutes), int(break_minutes), float(daily_limit_hours), slots)
        new_count, preview_warnings, preview_rows = import_ai_sessions(*args, persist=False)
        first = min((r["start_at"] for r in preview_rows), default=None)
        added_rows = st.session_state.get("added_rows")
        if added_rows is not None:
            preview_rows, preview_warnings, new_count = added_rows, [], 0
            first = min(r["start_at"] for r in added_rows)
        show_calendar(preview_rows, get_tasks(), "suggested_calendar", focus=first and first[:10])
        for warning in preview_warnings:
            st.warning(warning)
        if not preview_rows:
            st.warning("Chưa có buổi học hợp lệ để hiển thị.")
        if st.button("Thêm thời khoá biểu gợi ý vào thời khoá biểu chính", type="primary", disabled=new_count == 0):
            added, _, _ = import_ai_sessions(*args, persist=True)
            st.session_state["added_rows"] = preview_rows
            st.session_state["added_message"] = f"Đã thêm {added} buổi học vào thời khoá biểu chính (tab Calendar & Báo cáo)."
            st.session_state["calendar_focus"] = first[:10]
            st.rerun()
        if "added_message" in st.session_state:
            st.success(st.session_state.pop("added_message"))

        st.download_button("⬇️ Accept and Export – Tải báo cáo Markdown", data=edited,
                           file_name=f"smart_assistant_report_{date.today().isoformat()}.md", mime="text/markdown")

with tab4:
    st.subheader("🗓️ Thời khóa biểu tuần")
    st.caption("Bấm ô trống để thêm buổi học. Bấm vào buổi học để sửa hoặc xoá. Kéo để dời giờ/ngày, kéo mép dưới để đổi thời lượng.")
    if "calendar_toast" in st.session_state:
        st.toast(st.session_state.pop("calendar_toast"))
    if "calendar_error" in st.session_state:
        st.error(st.session_state.pop("calendar_error"))
    action = show_calendar([dict(x) for x in get_sessions()], get_tasks(), "main_calendar",
                           editable=True, focus=st.session_state.get("calendar_focus"))
    if action and action["nonce"] != st.session_state.get("calendar_nonce"):
        st.session_state["calendar_nonce"] = action["nonce"]
        try:
            if action["type"] == "delete":
                delete_session(int(action["id"]))
                st.session_state["calendar_toast"] = f"Đã xoá 1 buổi học, còn {len(get_sessions())} buổi."
            else:
                save_session(action.get("id"), action.get("task_id"), action["title"],
                             datetime.fromisoformat(action["start_at"]), datetime.fromisoformat(action["end_at"]),
                             action.get("notes") or "")
        except ValueError as exc:
            st.session_state["calendar_error"] = f"{CONFLICT} ({exc})"
        st.rerun()

    st.divider()
    st.subheader("📌 Thứ tự ưu tiên công việc")
    tasks = get_tasks()
    if tasks:
        ordered = sorted(tasks, key=priority_score, reverse=True)
        for rank, task in enumerate(ordered, 1):
            score = priority_score(task)
            level = "Lớn / Khẩn cấp" if score >= 65 else "Trung bình" if score >= 45 else "Nhỏ"
            st.write(f"{rank}. **{task['title']}** — {level} · Điểm tham khảo: {score} · Deadline: {task['deadline'].replace('T', ' ')} · Tiến độ: {task['progress']}%")
        st.caption("Điểm ưu tiên là quy tắc tham khảo trong ứng dụng, không phải kết luận chắc chắn của AI.")
        st.markdown("**Progress Report**")
        for task in tasks:
            st.write(f"**{task['title']}** — {task['status']} ({task['progress']}%)")
            st.progress(task["progress"] / 100)
        report = ["# Progress Report", f"Ngày tạo: {date.today().isoformat()}", ""]
        for task in tasks:
            report.append(f"- {task['title']}: {task['status']} – {task['progress']}%, deadline {task['deadline']}, dự kiến {task['estimate_hours']} giờ, thực tế {task['actual_hours'] or 0} giờ")
        st.download_button("Tải báo cáo tiến độ (.md)", "\n".join(report), "progress_report.md", "text/markdown")
    else:
        st.info("Thêm công việc để xem thứ tự ưu tiên. Bạn vẫn có thể tạo các buổi học trên Calendar.")
