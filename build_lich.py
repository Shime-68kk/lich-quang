#!/usr/bin/env python3
"""
Đọc /home/quang/dieu khien iphone/jarvis/su-kien.json
Sinh ra:
  - index.html (trang lịch siêu gọn cho iPhone, hỗ trợ ghim màn hình chính)
  - lich.ics   (file lịch chuẩn iCalendar cho app Lịch iPhone, tự báo chuông khi máy tính tắt)
  - manifest.json

Quy tắc lọc (theo yêu cầu anh Quang 15/12/2026):
  - BỎ lịch ôn thi (loai == "on thi"), nhắc ăn uống, sự kiện cá nhân/quá khứ.
  - GIỮ lịch dạy (day hoc / day), lịch thi (thi), và mốc việc quan trọng 1 lần sắp tới.
  - Lịch thi: tạo 2 nhắc nhở trong .ics:
      1) 08:00 ngày hôm trước ("Mai thi [môn] lúc [giờ]")
      2) 1 tiếng trước giờ thi (VALARM -PT1H)
  - 27/12/2026: chuông nói luôn cần mang gì. iPhone chỉ hiện TÊN sự kiện khi kêu, nên tiếng chuông chuyển sang một mục nhỏ
    "🎒 19:00 Quốc Trung: laptop, sạc…" kêu đúng giờ cũ (không thêm tiếng chuông nào). Bảng đồ: MANG_GI. Buổi đã hủy: không chuông.
  - Ẩn SĐT/thông tin riêng tư khi xuất lên GitHub Pages.
"""

import json
import os
import re
import hashlib
from datetime import datetime, date, time, timedelta, timezone

VN_TZ = timezone(timedelta(hours=7))
PAST_DAYS = 14  # hiện cả 14 ngày trước để xem lại buổi đã dạy/đã hủy
SOURCE_JSON = "/home/quang/dieu khien iphone/jarvis/su-kien.json"
OUT_DIR = os.path.dirname(os.path.abspath(__file__))
GITHUB_USER = "Shime-68kk"
REPO_NAME = "lich-quang"
WEBCAL_URL = f"webcal://{GITHUB_USER.lower()}.github.io/{REPO_NAME}/lich.ics"
HTTPS_ICS_URL = f"https://{GITHUB_USER.lower()}.github.io/{REPO_NAME}/lich.ics"

MANG_GI = "/home/quang/claude-tu-xa/funix/cong-cu/giasu/du-lieu/mang-gi.json"
MANG_DAYS = 45  # chỉ tách mục 🎒 cho chừng này ngày tới; xa hơn thì chuông nằm ở buổi chính như cũ

THU_VN = ["Thứ 2", "Thứ 3", "Thứ 4", "Thứ 5", "Thứ 6", "Thứ 7", "Chủ nhật"]


def clean_text(s: str) -> str:
    if not s:
        return ""
    # Remove phone numbers (10-11 digits) for public privacy
    s = re.sub(r"\b0\d{8,10}\b", "[SĐT]", s)
    return s.strip()


def short_location(loc: str) -> str:
    if not loc:
        return ""
    loc = clean_text(loc)
    if "Online" in loc or "online" in loc or "Zoom" in loc or "Meet" in loc:
        if "1Study" in loc:
            return "Online (1Study)"
        if "FUNiX" in loc or "Zoom" in loc:
            return "Online (Zoom)"
        return "Online"
    return loc


def parse_hhmm(s: str):
    if not s or ":" not in s:
        return None
    try:
        h, m = s.strip().split(":")[:2]
        return int(h), int(m)
    except Exception:
        return None


def infer_duration_minutes(ev: dict) -> int:
    st = parse_hhmm(ev.get("gio", ""))
    kt = parse_hhmm(ev.get("ket_thuc", ""))
    if st and kt:
        d = (kt[0] * 60 + kt[1]) - (st[0] * 60 + st[1])
        if d > 0:
            return d
    if st:
        for m in re.finditer(r"(\d{1,2}):(\d{2})\s*[–-]\s*(\d{1,2}):(\d{2})", ev.get("ghi_chu", "")):
            h1, m1, h2, m2 = map(int, m.groups())
            if (h1, m1) == st and 0 < (h2 * 60 + m2) - (h1 * 60 + m1) <= 600:
                return (h2 * 60 + m2) - (h1 * 60 + m1)
    loai = ev.get("loai", "")
    ten = ev.get("ten", "")
    ghi_chu = ev.get("ghi_chu", "")
    text = f"{ten} {ghi_chu}".lower()
    if loai == "thi":
        return 90
    if "1,5" in text or "1.5" in text or "90p" in text or "90 phút" in text:
        return 90
    if "60 phút" in text or "60p" in text or "1study" in text or "funix" in text:
        if "1,5h" in text or "1.5h" in text:
            return 90
        return 60
    if loai in ("day hoc", "day"):
        # Check explicit range like 18:30–20:00 or 16:00-18:00
        m = re.search(r"(\d{1,2}):(\d{2})\s*[–-]\s*(\d{1,2}):(\d{2})", ghi_chu)
        if m:
            h1, m1, h2, m2 = map(int, m.groups())
            diff = (h2 * 60 + m2) - (h1 * 60 + m1)
            if 30 <= diff <= 240:
                return diff
        return 120
    return 30


def bang_mang_gi() -> list:
    try:
        with open(MANG_GI, encoding="utf-8") as f:
            return [(re.compile(x["mau"], re.I), x["do"]) for x in json.load(f)["luat"]]
    except Exception as e:  # hỏng bảng thì lịch vẫn ra bình thường, chuông để ở buổi chính
        print(f"CẢNH BÁO: không đọc được bảng mang gì ({e}), chuông để như cũ")
        return []


def mang_gi(ev: dict, cat: str, ngay: str, luat: list) -> str:
    """Đồ cần mang của một buổi (cùng cách tính với giasu/lich.mjs). Buổi ghi riêng "mang" thì theo đó."""
    r = ev.get("mang")
    rieng = r if isinstance(r, str) else (r or {}).get(ngay)
    if rieng:
        return clean_text(rieng)
    if cat not in ("day", "thi"):
        return ""
    s = f"{cat} | {ev.get('ten') or ''} | {ev.get('dia_diem') or ''} | {ev.get('dung_cu') or ''}".lower()
    return next((do for mau, do in luat if mau.search(s)), "")


def ten_ngan(ev: dict) -> str:
    """"Dạy Quốc Trung (Toán 5)" → "Quốc Trung"; "THI X (phòng 403-A2)" → "thi X, phòng 403-A2"."""
    t = re.sub(r"\s*\([^)]*\)", "", ev["title"]).strip()
    if ev["cat"] == "thi":
        p = re.search(r"\(phòng ([^)]+)\)", ev["title"], re.I)
        return "thi " + re.sub(r"^thi\s+", "", t, flags=re.I) + (f", phòng {p.group(1)}" if p else "")
    if re.match(r"dạy thử", t, re.I):
        return "dạy thử" + t[7:]
    return re.sub(r"^dạy\s+", "", t, flags=re.I)


def short_note(ev: dict) -> str:
    loai = ev.get("loai", "")
    ghi_chu = ev.get("ghi_chu", "")
    if loai == "thi":
        return ""
    if not ghi_chu:
        return ""
    # Take only the first short clause, clean privacy
    first = clean_text(ghi_chu.split(".")[0])
    if len(first) > 90:
        first = first[:87] + "…"
    return first


def expand_events(items: list, today: date, horizon_days: int = 35):
    occurrences = []
    end_date = today + timedelta(days=horizon_days)
    luat = bang_mang_gi()

    for ev in items:
        loai = (ev.get("loai") or "").strip().lower()
        ten = clean_text(ev.get("ten") or "")
        if not ten:
            continue

        # Strictly exclude study-prep (on thi), meals, personal/dating/travel
        if loai in ("on thi", "an uong", "hen ho", "di chuyen", "su kien", "bao cao", "thuyet trinh", "phong van", "hop", ""):
            continue
        if ten.lower().startswith("ôn ") or "báo cáo tiến độ ôn thi" in ten.lower():
            continue
        # Exclude recurring weekly feedback reminders from main calendar (handled automatically)
        if loai == "viec" and ev.get("lap") == "hang_tuan":
            continue

        hhmm = parse_hhmm(ev.get("gio", ""))
        if not hhmm:
            continue
        hour, minute = hhmm
        dur = infer_duration_minutes(ev)
        loc = short_location(ev.get("dia_diem", ""))
        note = short_note(ev)

        if loai in ("day hoc", "day"):
            cat = "day"
        elif loai == "thi":
            cat = "thi"
        elif loai == "viec":
            cat = "viec"
        elif loai in ("hoc", "hoc truong"):
            cat = "hoc"
        else:
            continue

        lap = ev.get("lap", "")
        if lap == "hang_tuan":
            thus = set(ev.get("thu") or [])
            nghi = set(ev.get("nghi") or [])
            tu_ngay = ev.get("tu_ngay") or ""
            den_ngay = ev.get("den_ngay") or ""

            cur = today - timedelta(days=PAST_DAYS)
            while cur <= end_date:
                ds = cur.isoformat()
                huy = ds in nghi
                if huy and cat in ("thi", "hoc"):
                    cur += timedelta(days=1); continue
                if cur.weekday() in thus:
                    if (not tu_ngay or ds >= tu_ngay) and (not den_ngay or ds <= den_ngay):
                        occurrences.append({
                            "date": ds,
                            "start": f"{hour:02d}:{minute:02d}",
                            "end": (datetime.combine(cur, time(hour, minute)) + timedelta(minutes=dur)).strftime("%H:%M"),
                            "dur": dur,
                            "title": ten,
                            "huy": huy,
                            "cat": cat,
                            "loc": loc,
                            "note": ("Buổi này đã hủy/nghỉ. " + note) if huy else note,
                            "mang": mang_gi(ev, cat, ds, luat),
                        })
                cur += timedelta(days=1)
        else:
            ngay = ev.get("ngay") or ""
            if not ngay:
                continue
            try:
                d = date.fromisoformat(ngay)
            except ValueError:
                continue
            if d < today - timedelta(days=PAST_DAYS):
                continue
            # Keep all future exams regardless of horizon; other events within 60 days
            if cat not in ("thi", "hoc") and d > today + timedelta(days=60):
                continue
            occurrences.append({
                "date": ngay,
                "start": f"{hour:02d}:{minute:02d}",
                "end": (datetime.combine(d, time(hour, minute)) + timedelta(minutes=dur)).strftime("%H:%M"),
                "dur": dur,
                "title": ten,
                "huy": bool(ev.get("huy")),
                "cat": cat,
                "loc": loc,
                "note": note,
                "mang": mang_gi(ev, cat, ngay, luat),
            })

    # 28/12 anh dặn: bỏ hẳn buổi hủy sắp tới (trung tâm nghỉ, lớp không nhận); buổi hủy đã qua vẫn giữ để đối chiếu
    occurrences = [o for o in occurrences if not (o["huy"] and o["date"] >= today.isoformat())]
    # Sort chronologically
    occurrences.sort(key=lambda x: (x["date"], x["start"], x["title"]))
    return occurrences


def ics_escape(s: str) -> str:
    return (
        s.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\n", "\\n")
    )


def make_uid(seed: str) -> str:
    h = hashlib.sha1(seed.encode("utf-8")).hexdigest()[:16]
    return f"{h}@lich-quang.local"


def build_ics(occurrences: list, now: datetime) -> str:
    dtstamp = now.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Lich Quang//Auto Schedule//VI",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:Lịch Dạy & Thi (Quang)",
        "X-WR-TIMEZONE:Asia/Ho_Chi_Minh",
        "REFRESH-INTERVAL;VALUE=DURATION:PT1H",
        "X-PUBLISHED-TTL:PT1H",
        "BEGIN:VTIMEZONE",
        "TZID:Asia/Ho_Chi_Minh",
        "BEGIN:STANDARD",
        "DTSTART:19700101T000000",
        "TZOFFSETFROM:+0700",
        "TZOFFSETTO:+0700",
        "TZNAME:+07",
        "END:STANDARD",
        "END:VTIMEZONE",
    ]

    for ev in occurrences:
        # App Lịch iPhone vẫn vẽ STATUS:CANCELLED như lớp thường (28/12) nên buổi hủy không đưa vào .ics; web vẫn gạch mờ
        if ev.get("huy"):
            continue
        d = date.fromisoformat(ev["date"])
        h, m = map(int, ev["start"].split(":"))
        dt_start = datetime(d.year, d.month, d.day, h, m)
        dt_end = dt_start + timedelta(minutes=ev["dur"])

        s_str = dt_start.strftime("%Y%m%dT%H%M%S")
        e_str = dt_end.strftime("%Y%m%dT%H%M%S")
        uid = make_uid(f"{ev['date']}|{ev['start']}|{ev['title']}")

        lines.extend([
            "BEGIN:VEVENT",
            f"UID:{uid}",
            f"DTSTAMP:{dtstamp}",
            f"DTSTART;TZID=Asia/Ho_Chi_Minh:{s_str}",
            f"DTEND;TZID=Asia/Ho_Chi_Minh:{e_str}",
            f"SUMMARY:{ics_escape(ev['title'])}",
        ])
        if ev.get("huy"):
            lines.append("STATUS:CANCELLED")
        if ev["loc"]:
            lines.append(f"LOCATION:{ics_escape(ev['loc'])}")
        if ev["note"]:
            lines.append(f"DESCRIPTION:{ics_escape(ev['note'])}")

        lead = 60 if ev["cat"] == "thi" else 30 if "Online" in ev["loc"] else 45
        tach = bool(ev.get("mang")) and not ev.get("huy") and now.date() <= d <= now.date() + timedelta(days=MANG_DAYS)
        if ev.get("huy") or tach:
            pass  # đã hủy thì im; có mục 🎒 thì chuông nằm ở mục đó
        elif ev["cat"] == "thi":
            # Alarm 1: 1 hour before exam
            lines.extend([
                "BEGIN:VALARM",
                "ACTION:DISPLAY",
                f"DESCRIPTION:{ics_escape('Còn 1 tiếng nữa: ' + ev['title'])}",
                "TRIGGER:-PT1H",
                "END:VALARM",
            ])
        elif ev["cat"] == "day":
            lines.extend([
                "BEGIN:VALARM",
                "ACTION:DISPLAY",
                f"DESCRIPTION:{ics_escape(f'Sắp dạy ({lead}p): ' + ev['title'])}",
                f"TRIGGER:-PT{lead}M",
                "END:VALARM",
            ])
        else:
            lines.extend([
                "BEGIN:VALARM",
                "ACTION:DISPLAY",
                f"DESCRIPTION:{ics_escape(ev['title'])}",
                "TRIGGER:-PT15M",
                "END:VALARM",
            ])

        lines.append("END:VEVENT")

        if tach:  # kêu đúng lúc chuông cũ: mục bắt đầu sau đó 5 phút, chuông trước 5 phút (cùng kiểu chuông đang dùng)
            m_start = dt_start - timedelta(minutes=lead - 5)
            m_title = f"🎒 {ev['start']} {ten_ngan(ev)}: {ev['mang']}"
            m_uid = make_uid(f"MANG|{ev['date']}|{ev['start']}|{ev['title']}")
            lines.extend([
                "BEGIN:VEVENT",
                f"UID:{m_uid}",
                f"DTSTAMP:{dtstamp}",
                f"DTSTART;TZID=Asia/Ho_Chi_Minh:{m_start.strftime('%Y%m%dT%H%M%S')}",
                f"DTEND;TZID=Asia/Ho_Chi_Minh:{(m_start + timedelta(minutes=5)).strftime('%Y%m%dT%H%M%S')}",
                f"SUMMARY:{ics_escape(m_title)}",
                "BEGIN:VALARM",
                "ACTION:DISPLAY",
                f"DESCRIPTION:{ics_escape(m_title)}",
                "TRIGGER:-PT5M",
                "END:VALARM",
                "END:VEVENT",
            ])

        # Extra day-before reminder event at 08:00 for exams!
        if ev["cat"] == "thi" and not ev.get("huy"):
            prev_day = d - timedelta(days=1)
            rem_start = datetime(prev_day.year, prev_day.month, prev_day.day, 8, 0)
            rem_end = rem_start + timedelta(minutes=30)
            mon = re.sub(r"^THI\s+", "", ev["title"], flags=re.IGNORECASE)
            rem_title = f"Nhắc thi: Mai {ev['start']} thi {mon}" + (f", soạn {ev['mang']}" if ev.get("mang") else "")
            rem_uid = make_uid(f"REM|{ev['date']}|{ev['title']}")
            lines.extend([
                "BEGIN:VEVENT",
                f"UID:{rem_uid}",
                f"DTSTAMP:{dtstamp}",
                f"DTSTART;TZID=Asia/Ho_Chi_Minh:{rem_start.strftime('%Y%m%dT%H%M%S')}",
                f"DTEND;TZID=Asia/Ho_Chi_Minh:{rem_end.strftime('%Y%m%dT%H%M%S')}",
                f"SUMMARY:{ics_escape(rem_title)}",
                "BEGIN:VALARM",
                "ACTION:DISPLAY",
                f"DESCRIPTION:{ics_escape(rem_title)}",
                "TRIGGER:PT0M",
                "END:VALARM",
                "END:VEVENT",
            ])

    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def build_html(occurrences: list, now: datetime) -> str:
    updated_str = now.strftime("%H:%M · %d/%m/%Y")
    data_json = json.dumps([{k: v for k, v in e.items() if k != "mang"} for e in occurrences], ensure_ascii=False)

    return f"""<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="apple-mobile-web-app-title" content="Lịch Quang">
<link rel="manifest" href="manifest.json">
<title>Lịch Dạy & Thi — Quang</title>
<style>
  :root {{
    --bg: #0f172a;
    --card: #1e293b;
    --border: #334155;
    --text: #f8fafc;
    --muted: #94a3b8;
    --day: #38bdf8;
    --thi: #f43f5e;
    --viec: #f59e0b;
    --ok: #22c55e;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Segoe UI", Roboto, sans-serif;
    background: var(--bg);
    color: var(--text);
    padding: 16px 14px 48px;
    max-width: 560px;
    margin: 0 auto;
    line-height: 1.45;
  }}
  header {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 14px;
  }}
  h1 {{ font-size: 20px; font-weight: 700; letter-spacing: -0.3px; }}
  .updated {{ font-size: 12px; color: var(--muted); }}
  .btn-sub {{
    display: block;
    width: 100%;
    text-align: center;
    background: #2563eb;
    color: #fff;
    text-decoration: none;
    font-weight: 600;
    font-size: 14px;
    padding: 11px 14px;
    border-radius: 12px;
    margin-bottom: 16px;
  }}
  .btn-sub:active {{ opacity: 0.85; }}
  .alert-exam {{
    background: rgba(244, 63, 94, 0.16);
    border: 1px solid rgba(244, 63, 94, 0.55);
    border-radius: 12px;
    padding: 11px 13px;
    margin-bottom: 14px;
    font-size: 14px;
  }}
  .alert-exam strong {{ color: #fda4af; }}
  .tabs {{
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 6px;
    background: var(--card);
    padding: 4px;
    border-radius: 12px;
    margin-bottom: 14px;
  }}
  .tab {{
    background: transparent;
    border: none;
    color: var(--muted);
    font-weight: 600;
    font-size: 13px;
    padding: 8px 6px;
    border-radius: 9px;
    cursor: pointer;
  }}
  .tab.active {{
    background: #334155;
    color: #fff;
  }}
  .day-group {{ margin-bottom: 16px; }}
  .day-header {{
    font-size: 13px;
    font-weight: 700;
    color: var(--muted);
    text-transform: uppercase;
    letter-spacing: 0.4px;
    margin-bottom: 8px;
    display: flex;
    justify-content: space-between;
  }}
  .day-header.is-today {{ color: var(--day); }}
  .card {{
    background: var(--card);
    border: 1px solid var(--border);
    border-left: 4px solid var(--day);
    border-radius: 12px;
    padding: 11px 13px;
    margin-bottom: 8px;
  }}
  .card.thi {{ border-left-color: var(--thi); background: rgba(244, 63, 94, 0.08); }}
  .card.viec {{ border-left-color: var(--viec); }}
  .card.past {{ opacity: 0.48; }}
  .row-top {{
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    gap: 8px;
  }}
  .time {{
    font-size: 15px;
    font-weight: 700;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }}
  .badge {{
    font-size: 11px;
    font-weight: 600;
    padding: 2px 7px;
    border-radius: 999px;
    background: rgba(56, 189, 248, 0.16);
    color: var(--day);
    white-space: nowrap;
  }}
  .badge.thi {{ background: rgba(244, 63, 94, 0.2); color: #fda4af; }}
  .badge.viec {{ background: rgba(245, 158, 11, 0.2); color: #fcd34d; }}
  .title {{ font-size: 15px; font-weight: 600; margin-top: 3px; }}
  .meta {{ font-size: 12.5px; color: var(--muted); margin-top: 3px; }}
  .empty {{
    text-align: center;
    color: var(--muted);
    padding: 28px 12px;
    background: var(--card);
    border-radius: 12px;
    font-size: 14px;
  }}
  footer {{
    margin-top: 20px;
    text-align: center;
    font-size: 12px;
    color: var(--muted);
  }}
  footer a {{ color: var(--day); text-decoration: none; }}
</style>
</head>
<body>
  <header>
    <div>
      <h1>Lịch Dạy &amp; Thi</h1>
      <div class="updated">Đồng bộ: {updated_str}</div>
    </div>
  </header>

  <a class="btn-sub" href="{WEBCAL_URL}">🔔 Đăng ký Lịch iPhone (tự báo chuông)</a>

  <div id="exam-banner"></div>

  <div class="tabs">
    <button class="tab active" data-tab="today">Hôm nay</button>
    <button class="tab" data-tab="week">7 ngày tới</button>
    <button class="tab" data-tab="exams">Lịch thi</button>
  </div>

  <div id="content"></div>

  <footer>
    Ghim trang này ra màn hình chính iPhone để xem 1 chạm ·
    <a href="{HTTPS_ICS_URL}">Tải file .ics</a>
  </footer>

<script>
const EVENTS = {data_json};
const THU = ["Chủ nhật", "Thứ 2", "Thứ 3", "Thứ 4", "Thứ 5", "Thứ 6", "Thứ 7"];

function vnNow() {{
  const now = new Date();
  const utc = now.getTime() + now.getTimezoneOffset() * 60000;
  return new Date(utc + 7 * 3600000);
}}

function fmtDateISO(d) {{
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${{y}}-${{m}}-${{day}}`;
}}

function fmtDateVN(iso) {{
  const [y, m, d] = iso.split("-").map(Number);
  const dt = new Date(y, m - 1, d);
  return `${{THU[dt.getDay()]}}, ${{String(d).padStart(2,"0")}}/${{String(m).padStart(2,"0")}}`;
}}

function daysDiff(isoA, isoB) {{
  const a = new Date(isoA + "T00:00:00");
  const b = new Date(isoB + "T00:00:00");
  return Math.round((b - a) / 86400000);
}}

function esc(s) {{
  return (s || "").replace(/[&<>"']/g, c => ({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}}[c]));
}}

function renderCard(ev, todayISO, nowHHMM) {{
  const isPast = ev.date < todayISO || (ev.date === todayISO && ev.end < nowHHMM);
  const badgeLabel = ev.cat === "thi" ? "Lịch thi" : (ev.cat === "viec" ? "Việc" : (ev.loc || "Dạy"));
  return `
    <div class="card ${{ev.cat}} ${{isPast ? "past" : ""}}">
      <div class="row-top">
        <span class="time">${{ev.start}} – ${{ev.end}}</span>
        <span class="badge ${{ev.cat}}">${{esc(badgeLabel)}}</span>
      </div>
      <div class="title">${{esc(ev.title)}}</div>
      ${{ev.note ? `<div class="meta">${{esc(ev.note)}}</div>` : ""}}
    </div>
  `;
}}

function renderBanner(todayISO) {{
  const banner = document.getElementById("exam-banner");
  const upcoming = EVENTS.filter(e => e.cat === "thi" && daysDiff(todayISO, e.date) >= 0 && daysDiff(todayISO, e.date) <= 1);
  if (!upcoming.length) {{ banner.innerHTML = ""; return; }}
  banner.innerHTML = upcoming.map(e => {{
    const diff = daysDiff(todayISO, e.date);
    const prefix = diff === 0 ? "HÔM NAY THI" : "MAI THI";
    return `<div class="alert-exam"><strong>⚠️ ${{prefix}} (${{e.start}}):</strong> ${{esc(e.title)}}</div>`;
  }}).join("");
}}

function render(tab) {{
  const now = vnNow();
  const todayISO = fmtDateISO(now);
  const nowHHMM = String(now.getHours()).padStart(2,"0") + ":" + String(now.getMinutes()).padStart(2,"0");
  renderBanner(todayISO);

  const box = document.getElementById("content");
  if (tab === "today") {{
    const list = EVENTS.filter(e => e.date === todayISO);
    if (!list.length) {{
      box.innerHTML = `<div class="empty">Hôm nay (${{fmtDateVN(todayISO)}}) không có lịch dạy hay lịch thi.</div>`;
      return;
    }}
    box.innerHTML = `
      <div class="day-group">
        <div class="day-header is-today"><span>Hôm nay · ${{fmtDateVN(todayISO)}}</span><span>${{list.length}} mục</span></div>
        ${{list.map(e => renderCard(e, todayISO, nowHHMM)).join("")}}
      </div>
    `;
    return;
  }}

  if (tab === "week") {{
    const list = EVENTS.filter(e => {{
      const diff = daysDiff(todayISO, e.date);
      return diff >= 0 && diff <= 6;
    }});
    if (!list.length) {{
      box.innerHTML = `<div class="empty">7 ngày tới chưa có lịch nào.</div>`;
      return;
    }}
    const groups = {{}};
    for (const e of list) (groups[e.date] = groups[e.date] || []).push(e);
    box.innerHTML = Object.keys(groups).sort().map(d => {{
      const isT = d === todayISO;
      return `
        <div class="day-group">
          <div class="day-header ${{isT ? "is-today" : ""}}">
            <span>${{isT ? "Hôm nay · " : ""}}${{fmtDateVN(d)}}</span>
            <span>${{groups[d].length}} mục</span>
          </div>
          ${{groups[d].map(e => renderCard(e, todayISO, nowHHMM)).join("")}}
        </div>
      `;
    }}).join("");
    return;
  }}

  if (tab === "exams") {{
    const exams = EVENTS.filter(e => e.cat === "thi" && e.date >= todayISO);
    if (!exams.length) {{
      box.innerHTML = `<div class="empty">Không có lịch thi sắp tới.</div>`;
      return;
    }}
    box.innerHTML = exams.map(e => {{
      const diff = daysDiff(todayISO, e.date);
      const tag = diff === 0 ? "Hôm nay" : (diff === 1 ? "Ngày mai" : `Còn ${{diff}} ngày`);
      return `
        <div class="card thi">
          <div class="row-top">
            <span class="time">${{fmtDateVN(e.date)}} · ${{e.start}}</span>
            <span class="badge thi">${{tag}}</span>
          </div>
          <div class="title">${{esc(e.title)}}</div>
          <div class="meta">Nhắc tự động trên iPhone: 08:00 ngày hôm trước &amp; trước 1 tiếng</div>
        </div>
      `;
    }}).join("");
  }}
}}

document.querySelectorAll(".tab").forEach(btn => {{
  btn.addEventListener("click", () => {{
    document.querySelectorAll(".tab").forEach(b => b.classList.remove("active"));
    btn.classList.add("active");
    render(btn.dataset.tab);
  }});
}});

render("today");
</script>
</body>
</html>
"""


NHAN = {"day": "Dạy học", "thi": "Thi", "hoc": "Đi học", "viec": "Việc"}


def build_json(occurrences: list, now: datetime) -> dict:
    """Dữ liệu lịch cho app khác đọc (vd. yeuLT/LPN). Mỗi việc một dòng, giờ VN, không gộp.
    ban=False: chỉ là nhắc việc giấy tờ, không tính là bận."""
    ds = []
    for e in occurrences:
        if e["cat"] == "day":
            src = ((e.get("loc") or "") + " " + e["title"]).lower()
            if re.search(r"online|zoom|1study|funix", src):
                nhan = "Dạy học (online)"
            elif e.get("loc"):
                nhan = "Dạy học (offline)"
            else:
                nhan = "Dạy học"
        elif e["cat"] in ("thi", "hoc"):
            nhan = re.sub(r"^(THI|Thi|Học)\s*", "", e["title"]).strip()
            nhan = f"{NHAN[e['cat']]}: {nhan}" if nhan else NHAN[e["cat"]]
        else:
            nhan = NHAN["viec"]
        ds.append({
            "ngay": e["date"], "bat_dau": e["start"], "ket_thuc": e["end"],
            "loai": e["cat"], "nhan": nhan, "tieu_de": e["title"],
            "dia_diem": e.get("loc", ""), "ghi_chu": e.get("note", ""), "ban": e["cat"] != "viec" and not e.get("huy"),
            "huy": bool(e.get("huy")),
        })
    return {"cap_nhat": now.isoformat(timespec="minutes"), "mui_gio": "Asia/Ho_Chi_Minh",
            "ghi_chu": "loai: day|thi|hoc|viec. Mỗi dòng là một việc riêng; app tự xếp cạnh nhau nếu trùng giờ. huy=true: buổi đã hủy (vẽ gạch/mờ, ban=false → tính là RẢNH khi tìm giờ cùng rảnh).",
            "su_kien": ds}


def main():
    with open(SOURCE_JSON, "r", encoding="utf-8") as f:
        raw = json.load(f)
    items = raw if isinstance(raw, list) else raw.get("su_kien", [])

    now = datetime.now(VN_TZ)
    today = now.date()
    occurrences = expand_events(items, today, horizon_days=170)

    html = build_html(occurrences, now)
    ics = build_ics(occurrences, now)
    manifest = {
        "name": "Lịch Dạy & Thi — Quang",
        "short_name": "Lịch Quang",
        "start_url": ".",
        "display": "standalone",
        "background_color": "#0f172a",
        "theme_color": "#0f172a",
    }

    with open(os.path.join(OUT_DIR, "index.html"), "w", encoding="utf-8") as f:
        f.write(html)
    with open(os.path.join(OUT_DIR, "lich.ics"), "w", encoding="utf-8", newline="") as f:
        f.write(ics)
    with open(os.path.join(OUT_DIR, "lich.json"), "w", encoding="utf-8") as f:
        json.dump(build_json(occurrences, now), f, ensure_ascii=False, indent=1)
    with open(os.path.join(OUT_DIR, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)

    thi_cnt = sum(1 for e in occurrences if e["cat"] == "thi")
    day_cnt = sum(1 for e in occurrences if e["cat"] == "day")
    viec_cnt = sum(1 for e in occurrences if e["cat"] == "viec")
    print(f"OK: {len(occurrences)} mục (dạy={day_cnt}, thi={thi_cnt}, việc={viec_cnt}) -> index.html & lich.ics")


if __name__ == "__main__":
    main()
