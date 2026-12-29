"""แจ้งเตือนเมื่อปั๊มน้ำ Transfer อาคาร A-D ไม่เดินเลยครบ 1 ชั่วโมง (แยกตึก)

ดูจากข้อมูล CT ราย 5 นาทีใน db.pump_ct (app.py ct_store บันทึก run_s = วินาทีที่ปั๊มเดิน)
ตึกไหนปั๊มทั้ง 2 ตัวมี run_s รวมเป็น 0 ตลอด 1 ชม. -> แจ้งกลุ่ม LINE + ส่วนตัวถึงช่างกะนั้นให้ไปตรวจห้องปั๊ม
แจ้งครั้งเดียวต่อช่วงที่หยุด ปั๊มกลับมาเดินแล้วจึงแจ้งได้อีก

ใช้ร่วมกับ app.py (เธรดเบื้องหลัง) และ shift_alert_job.py (GitHub Actions) จึงห้าม import streamlit
"""
from datetime import date, timedelta

import shift_alerts
from shift_alerts import TZ_TH, DuplicateKeyError

IDLE_WINDOW_MIN = 60     # ไม่เดินเลยนานเท่านี้ (นาที) ถึงแจ้ง
IDLE_MIN_BUCKETS = 11    # ต้องมีข้อมูล CT อย่างน้อยกี่ช่อง 5 นาทีในช่วงนั้น (กันเตือนผิดตอนบอร์ดหลุด/แอปหลับ)
# ช่วงนักศึกษากลับบ้าน ลูกบ้านไม่ค่อยอยู่ ปั๊มหยุดนานเป็นปกติ: งดเตือนถึง 4/1/2570 เริ่มเตือนวันที่ 5/1/2570
IDLE_ALERT_START = date(2027, 1, 5)
IDLE_PUMPS = {"A": ("A1", "A2"), "B": ("B1", "B2"), "C": ("C1", "C2"), "D": ("D1", "D2")}  # ตรงกับ CT_SITES ใน app.py


def current_shift(now):
    """กะที่อยู่เวรตอนนี้ และวันที่ของกะในตารางเวร: 08-13 = กะ 1, 14-22 = กะ 2, 23-07 = กะ 3 (หลังเที่ยงคืนนับเป็นกะของเมื่อวาน)"""
    if 8 <= now.hour < 14:
        return "1", now
    if 14 <= now.hour < 23:
        return "2", now
    return "3", (now - timedelta(days=1)) if now.hour < 8 else now


def _notify_idle(db, site, start, now, token, group_id):
    """ส่งเข้ากลุ่ม (ระบุชื่อช่างกะนี้) และส่งส่วนตัวถึงช่างที่มี userId คืน (สถานะ, สรุปผล)"""
    shift_key, day = current_shift(now)
    techs = shift_alerts.on_duty_techs(db, shift_key, day.strftime("%Y-%m-%d"), day.weekday())
    head = (f"🚱 แจ้งเตือนปั๊มน้ำไม่ทำงาน ห้องปั๊มน้ำอาคาร {site}\n"
            f"ปั๊มตัวที่ 1 และ 2 ไม่เดินเลยตลอด 1 ชั่วโมง ({start.strftime('%H:%M')}-{now.strftime('%H:%M')} น. "
            f"วันที่ {now.strftime('%d/%m/%Y')})")
    ask = "กรุณาไปตรวจสอบห้องปั๊มว่าทุกอย่างปกติดีไหม (ไฟเข้า เบรกเกอร์ ลูกลอย ระดับน้ำ)"
    names = ", ".join(n for n, _ in techs) or "- (ไม่พบช่างประจำกะ)"
    label = shift_alerts.SHIFT_WINDOWS[shift_key][0]
    ok_g, info_g = shift_alerts.send_line_message_obj(
        {"type": "text", "text": f"{head}\nผู้รับผิดชอบ{label}: {names}\n{ask}"}, token, group_id)
    sent = 0
    for _, uid in techs:
        if uid and shift_alerts.send_line_message_obj({"type": "text", "text": f"{head}\n{ask}"}, token, uid)[0]:
            sent += 1
    return ("alerted" if ok_g else "send_failed"), f"กลุ่ม: {info_g} · ส่งส่วนตัว {sent}/{len(techs)} คน"


def run_pump_idle_checks(db, now, token, group_id, source="app"):
    """ตรวจทุกตึก คืนรายการ (ตึก, สถานะ) ของตึกที่ส่งแจ้งเตือนในรอบนี้"""
    now = now.astimezone(TZ_TH)
    if now.date() < IDLE_ALERT_START:
        return []
    start = now - timedelta(minutes=IDLE_WINDOW_MIN)
    # ช่อง 5 นาทีที่เริ่มหลังจุดเริ่มช่วง (ช่องแรกที่ครอบจุดเริ่มอาจมีการเดินก่อนช่วง จึงไม่นับ)
    since = start.strftime("%Y-%m-%d %H:%M")
    pumps = [p for pair in IDLE_PUMPS.values() for p in pair]
    run_s, buckets = {}, {}
    for d in db.pump_ct.find({"pump": {"$in": pumps}, "t": {"$gt": since}}, {"_id": 0, "pump": 1, "t": 1, "run_s": 1}):
        site = d["pump"][0]
        run_s[site] = run_s.get(site, 0) + (d.get("run_s") or 0)
        buckets.setdefault(site, set()).add(d["t"])
    at_str = now.strftime("%Y-%m-%d %H:%M:%S")
    done = []
    for site in IDLE_PUMPS:
        if run_s.get(site, 0) > 0:
            # ปั๊มเดินแล้ว -> เปิดให้แจ้งได้อีกเมื่อหยุดรอบหน้า
            db.pump_idle_alert.update_one({"_id": site, "alerted": True}, {"$set": {"alerted": False, "run_at": at_str}})
            continue
        if len(buckets.get(site, ())) < IDLE_MIN_BUCKETS:
            continue  # ข้อมูลไม่พอ (บอร์ดหลุดหรือแอปไม่ได้รับ MQTT) ไม่ถือว่าปั๊มหยุด
        try:
            # จองสิทธิ์แบบ atomic: ถ้าแจ้งไปแล้ว (alerted=True) upsert จะชน _id เดิม -> DuplicateKeyError
            db.pump_idle_alert.update_one({"_id": site, "alerted": {"$ne": True}},
                                          {"$set": {"alerted": True, "at": at_str, "source": source}}, upsert=True)
        except DuplicateKeyError:
            continue
        status, detail = _notify_idle(db, site, start, now, token, group_id)
        db.pump_idle_alert.update_one({"_id": site}, {"$set": {"status": status, "detail": detail}})
        done.append((site, status))
    return done
