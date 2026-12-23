"""ตรวจการส่งผลตรวจตามช่วงกะ แล้วแจ้งเตือนเข้า LINE

ใช้ร่วมกันสองที่:
  1) app.py   - เธรดเบื้องหลังในแอป Streamlit (ตรวจทุก 30 วินาทีเมื่อแอปตื่นอยู่)
  2) shift_alert_job.py - รันจาก GitHub Actions ตามเวลา (ทำงานแม้แอปหลับ)

ไฟล์นี้ห้าม import streamlit เพื่อให้รันนอกแอปได้
ทั้งสองที่อาจทำงานพร้อมกัน จึงต้อง "จองสิทธิ์" แต่ละช่วงแบบ atomic ก่อนส่ง (ดู _claim_window)
"""
from datetime import datetime, timedelta, timezone

try:
    import requests
except ImportError:
    requests = None

try:
    from pymongo.errors import DuplicateKeyError
except ImportError:  # ให้ทดสอบได้โดยไม่ต้องมี pymongo
    class DuplicateKeyError(Exception):
        pass

TZ_TH = timezone(timedelta(hours=7))

SHIFT_WINDOWS = {  # กะ: (ชื่อกะ, เวลาเริ่มช่วงส่งผลตรวจ, เวลาสิ้นสุดช่วงส่งผลตรวจ)
    "1": ("กะ 1 (เช้า)", "08:00", "10:00"),
    "2": ("กะ 2 (บ่าย)", "14:00", "16:00"),
    "3": ("กะ 3 (ดึก)", "23:00", "00:59"),  # ข้ามเที่ยงคืน: ตรวจได้ถึง 00:59 ของวันถัดไป ยังนับเป็นรอบของวันที่เริ่มกะ
}
INSPECTION_DAY_ROLLOVER = timedelta(hours=1)  # ผลตรวจ 00:00-00:59 นับเป็นของวันก่อนหน้า (กะดึก รอบ 3)
WEEKDAY_TH = ["จันทร์", "อังคาร", "พุธ", "พฤหัสบดี", "ศุกร์", "เสาร์", "อาทิตย์"]
SHIFT_ALERT_LATE_LIMIT_SEC = 3 * 3600  # ตรวจช้ากว่าสิ้นสุดช่วงเกินนี้ จะไม่ย้อนส่งแจ้งเตือนเก่า (แต่บันทึกว่าข้าม)
SHIFT_CHECK_DELAY_SEC = 30  # รอหลังสิ้นสุดช่วงเล็กน้อย เผื่อผลตรวจที่ส่งวินาทีสุดท้าย


def inspection_day(now):
    """วันที่ของรอบตรวจ: ก่อน 01:00 ยังนับเป็นวันก่อนหน้า"""
    return (now - INSPECTION_DAY_ROLLOVER).strftime("%Y-%m-%d")


def window_bounds(day_str, s_hm, e_hm):
    """ช่วงส่งผลตรวจของกะในวันนั้น (เริ่ม, สิ้นสุด) เป็นสตริง ถ้าเวลาสิ้นสุดน้อยกว่าเวลาเริ่ม = สิ้นสุดวันถัดไป"""
    end_day = day_str if e_hm >= s_hm else (datetime.strptime(day_str, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
    return f"{day_str} {s_hm}:00", f"{end_day} {e_hm}:59"


def get_roster_on(db, date_str):
    """ตารางกะที่ใช้ได้ ณ วันที่กำหนด: {username: {"shift": "1"|"2"|"3"|"", "off": 0-6|None}} ใช้รายการล่าสุดที่ effective_from <= วันนั้น"""
    roster = {}
    for d in db.tech_roster.find({"effective_from": {"$lte": date_str}}, {"_id": 0}).sort([("effective_from", -1), ("set_at", -1)]):
        u = d.get("username")
        if u and u not in roster:
            roster[u] = {"shift": d.get("shift", ""), "off": d.get("off_weekday")}
    return roster


def send_line_message_obj(msg_obj, token, group_id):
    """ส่ง push เข้า LINE: msg_obj เป็น dict ข้อความเดียว หรือ list ของข้อความ (สูงสุด 5 ข้อความต่อครั้ง)"""
    if requests is None or not token or not group_id:
        return False, "Missing LINE Token or Group ID"
    try:
        msgs = msg_obj if isinstance(msg_obj, list) else [msg_obj]
        r = requests.post("https://api.line.me/v2/bot/message/push",
                          headers={"Content-Type": "application/json; charset=UTF-8", "Authorization": f"Bearer {token}"},
                          json={"to": group_id, "messages": msgs}, timeout=8)
        return (200 <= r.status_code < 300), f"HTTP {r.status_code}"
    except Exception as e:
        return False, str(e)


def notify_shift_alert(label, s_hm, e_hm, today, techs, token, group_id, title="⚠️ แจ้งเตือนการส่งผลตรวจ"):
    """ส่งแจ้งเตือน 2 ทาง: (1) ข้อความเข้ากลุ่มระบุชื่อช่างกะนั้น (2) ข้อความส่วนตัวถึงช่างแต่ละคนที่มี userId
    techs = [(ชื่อแสดง, userId หรือ '')] คืน (สถานะ, สรุปผล)"""
    head = f"{label} ช่วง {s_hm}-{e_hm} น. ยังไม่มีการส่งผลตรวจ (วันที่ {today})"
    names = ", ".join(n for n, _ in techs)
    ok_g, info_g = send_line_message_obj({"type": "text", "text": f"{title}\n{head}\nผู้รับผิดชอบกะนี้: {names}"}, token, group_id)
    private_text = f"{title}\n{head}\nกรุณาตรวจสอบและส่งผลตรวจในระบบ"
    sent, problems = 0, []
    for name, uid in techs:
        if not uid:
            problems.append(f"{name} (ยังไม่มี userId)")
            continue
        ok_p, info_p = send_line_message_obj({"type": "text", "text": private_text}, token, uid)
        if ok_p:
            sent += 1
        else:
            problems.append(f"{name} (ส่งไม่สำเร็จ {info_p})")
    summary = f"กลุ่ม: {info_g} · ส่งส่วนตัว {sent}/{len(techs)} คน"
    if problems:
        summary += " · ไม่ได้ส่ง: " + "; ".join(problems)
    return ("alerted" if ok_g else "send_failed"), summary


# รหัสกะรายวันจากไฟล์ Excel -> กะของระบบแจ้งเตือน ("1" เช้า, "2" บ่าย, "3" ดึก) รหัสอื่น (off, ลา, นข ...) = ไม่อยู่กะ
DAILY_CODE_SHIFTS = {
    "1": ("1",),        # 08-17
    "2": ("1",),        # 09-18 นับเป็นกะเช้า
    "5": ("2",),        # 14-23
    "6": ("3",),        # 23-08
    "ช-บ": ("1", "2"),  # OT 08-23
    "บ-ด": ("2", "3"),  # OT 14-08
}


def on_duty_techs(db, shift_key, date_str, weekday):
    """ช่างที่อยู่กะนี้ในวันนั้น (ไม่รวมคนที่หยุดประจำสัปดาห์วันนั้น) พร้อมข้อมูลไลน์
    ถ้าวันนั้นมีตารางกะรายวัน (นำเข้าจาก Excel) ใช้ตารางนั้น ไม่งั้นใช้ตารางกะแบบรอบ (tech_roster)"""
    info = {d["username"]: d for d in db.tech_users.find({}, {"_id": 0, "username": 1, "line_name": 1, "line_user_id": 1})}
    daily = list(db.tech_daily_roster.find({"date": date_str}, {"_id": 0, "username": 1, "code": 1}))
    if daily:
        users = sorted(d["username"] for d in daily if shift_key in DAILY_CODE_SHIFTS.get(d.get("code"), ()))
        return [(info[u].get("line_name") or u, info[u].get("line_user_id") or "") for u in users if u in info]
    roster = get_roster_on(db, date_str)
    out = []
    for u in sorted(roster):
        r = roster[u]
        if r["shift"] == shift_key and r["off"] != weekday and u in info:
            out.append((info[u].get("line_name") or u, info[u].get("line_user_id") or ""))
    return out


def _claim_window(db, log_key, day_str, shift_key, at_str, source):
    """จองสิทธิ์ตรวจช่วงนี้ก่อนส่งอะไรออกไป คืน True ถ้าเราได้สิทธิ์ (ไม่มีใครตรวจช่วงนี้มาก่อน)
    ใช้ _id = log_key เพราะ MongoDB บังคับ _id ไม่ซ้ำเสมอ -> ต่อให้แอปกับ GitHub Actions ตรวจพร้อมกัน ก็มีผู้ชนะคนเดียว"""
    if db.shift_alert_log.find_one({"key": log_key}, {"_id": 1}):
        return False  # มีบันทึกแล้ว (รวมบันทึกรูปแบบเก่าที่ _id เป็น ObjectId)
    try:
        db.shift_alert_log.insert_one({"_id": log_key, "key": log_key, "date": day_str, "shift": shift_key,
                                       "status": "checking", "detail": "กำลังตรวจ", "at": at_str, "source": source})
        return True
    except DuplicateKeyError:
        return False  # อีกที่หนึ่งจองไปก่อนแล้ว


def run_shift_checks(db, now, token, group_id, source="app"):
    """ตรวจทุกช่วงส่งผลตรวจ: ถึงเวลาสิ้นสุดแล้วยังไม่มีผลตรวจ -> แจ้งช่างกะนั้นเข้ากลุ่มไลน์ (ครั้งเดียวต่อช่วง)
    ตรวจทั้งเมื่อวานและวันนี้ เพราะช่วงกะดึก (จบ 00:59 วันถัดไป) จะถึงเวลาตรวจหลังเที่ยงคืน (กลายเป็นวันถัดไปแล้ว)
    คืนรายการ (วันที่, กะ, สถานะ) ของช่วงที่ตรวจในรอบนี้"""
    now = now.astimezone(TZ_TH)
    at_str = now.strftime("%Y-%m-%d %H:%M:%S")
    done_now = []
    for day_offset in (1, 0):  # 1 = เมื่อวาน, 0 = วันนี้
        day = now - timedelta(days=day_offset)
        day_str = day.strftime("%Y-%m-%d")
        weekday = day.weekday()
        for key, (label, s_hm, e_hm) in SHIFT_WINDOWS.items():
            start_s, end_s = window_bounds(day_str, s_hm, e_hm)
            end_dt = datetime.strptime(end_s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=TZ_TH)
            if now < end_dt + timedelta(seconds=SHIFT_CHECK_DELAY_SEC):
                continue  # ยังไม่ถึงเวลาตรวจ
            log_key = f"{day_str}|{key}"
            if not _claim_window(db, log_key, day_str, key, at_str, source):
                continue  # ตรวจช่วงนี้ไปแล้ว หรือมีอีกที่กำลังตรวจอยู่
            try:
                too_late = (now - end_dt).total_seconds() > SHIFT_ALERT_LATE_LIMIT_SEC
                if too_late:
                    # เดิมช่วงของเมื่อวานที่เลยกำหนดจะถูกข้ามเงียบ ๆ ไม่มีบันทึก ตอนนี้บันทึกไว้ให้เห็นว่าพลาด
                    status, detail = "skipped_late", "ไม่มีการตรวจภายใน 3 ชม. หลังสิ้นสุดช่วง (ระบบหลับหรือหยุดทำงาน) จึงไม่ย้อนส่ง"
                elif db.inspections.count_documents({"inspection_date": {"$gte": start_s, "$lte": end_s}}):
                    status, detail = "ok", "มีการส่งผลตรวจในช่วงเวลาแล้ว"
                else:
                    tagged = on_duty_techs(db, key, day_str, weekday)
                    if not tagged:
                        status, detail = "no_duty", "ไม่มีช่างประจำกะนี้ในวันนี้ (หรือหยุดประจำสัปดาห์)"
                    else:
                        status, detail = None, None  # ส่งด้านล่าง นอก try นี้
            except Exception:
                # ยังไม่ได้ส่งอะไร -> ปล่อยสิทธิ์คืน ให้รอบถัดไปลองใหม่
                db.shift_alert_log.delete_one({"_id": log_key, "status": "checking"})
                raise
            if status is None:
                # ส่งแล้วต้องไม่ปล่อยสิทธิ์คืน ไม่งั้นรอบถัดไปจะส่งซ้ำ ถ้าบันทึกผลไม่สำเร็จ แถวจะค้างสถานะ checking ให้เห็น
                status, detail = notify_shift_alert(label, s_hm, e_hm, day_str, tagged, token, group_id)
            db.shift_alert_log.update_one({"_id": log_key}, {"$set": {"status": status, "detail": detail, "at": at_str}})
            done_now.append((day_str, key, status))
    return done_now
