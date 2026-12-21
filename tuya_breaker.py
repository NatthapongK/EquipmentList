"""อ่านค่าเบรกเกอร์ Tuya WiFi Smart Meter จาก Tuya Cloud แล้วตรวจเวลาเปิด/ปิด แจ้งเตือนเข้า LINE

ใช้ร่วมกันสองที่ (เหมือน shift_alerts.py):
  1) app.py   - หน้า 8.7 แสดงค่า + เธรดเบื้องหลังตรวจเวลาเปิด/ปิด (เมื่อแอปตื่นอยู่)
  2) shift_alert_job.py - GitHub Actions ตรวจแทนตอนแอปหลับ
ไฟล์นี้ห้าม import streamlit และห้ามพิมพ์ค่าลับ (access_secret / token) ออก log
"""
import hashlib
import hmac
import time
from datetime import datetime

from shift_alerts import TZ_TH, DuplicateKeyError, on_duty_techs, send_line_message_obj

try:
    import requests
except ImportError:
    requests = None

DEFAULT_ENDPOINT = "https://openapi-sg.iotbing.com"  # Data Center Singapore (เปลี่ยนได้ใน secrets: endpoint)
BREAKER_NAME = "แอร์ล็อบบี้ส่วนกลาง"  # ชื่อที่แสดงในข้อความ LINE
BREAKER_ON_WATT = 100.0  # กำลังไฟตั้งแต่ค่านี้ขึ้นไป = เปิดใช้งานอยู่
BREAKER_LATE_LIMIT_SEC = 3600  # ตรวจช้ากว่าเวลากำหนดเกินนี้ จะไม่ย้อนส่งแจ้งเตือน (กันแจ้งเตือนข้อมูลเก่า)
BREAKER_CHECKS = {  # เหตุการณ์: (เวลาตรวจ, กะที่รับผิดชอบ, ชื่อกะ, ต้องการให้เปิด?)
    "on": ("10:05", "1", "กะเช้า", True),
    "off": ("22:26", "2", "กะบ่าย", False),
}
EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()
_token_cache = {}  # {access_id: (access_token, หมดอายุ epoch วินาที)} ลดการขอ token ซ้ำ (โควต้า API)


def _sign(cfg, method, path_query, access_token, t_ms):
    """ลายเซ็น HMAC-SHA256 ตามแบบ tuya-connector-python (body ว่าง, ไม่มี header เสริม)"""
    string_to_sign = f"{method}\n{EMPTY_SHA256}\n\n{path_query}"
    message = cfg["access_id"] + access_token + str(t_ms) + string_to_sign
    return hmac.new(cfg["access_secret"].encode("utf8"), message.encode("utf8"), hashlib.sha256).hexdigest().upper()


def _get(cfg, path_query, access_token=""):
    t_ms = int(time.time() * 1000)
    headers = {"client_id": cfg["access_id"], "sign": _sign(cfg, "GET", path_query, access_token, t_ms),
               "sign_method": "HMAC-SHA256", "access_token": access_token, "t": str(t_ms)}
    r = requests.get(cfg.get("endpoint", DEFAULT_ENDPOINT).rstrip("/") + path_query, headers=headers, timeout=8)
    data = r.json()
    if not data.get("success"):
        raise RuntimeError(f"Tuya API error {data.get('code')}: {data.get('msg')}")
    return data["result"]


def _access_token(cfg):
    tok, exp = _token_cache.get(cfg["access_id"], ("", 0))
    if tok and exp - 60 > time.time():
        return tok
    res = _get(cfg, "/v1.0/token?grant_type=1")
    _token_cache[cfg["access_id"]] = (res["access_token"], time.time() + int(res.get("expire_time", 0)))
    return res["access_token"]


def is_configured(cfg):
    return bool(cfg and cfg.get("access_id") and cfg.get("access_secret") and cfg.get("device_id"))


def get_status(cfg):
    """สถานะดิบจาก Tuya: [{"code": ..., "value": ...}, ...]"""
    if requests is None:
        raise RuntimeError("requests not installed")
    return _get(cfg, f"/v1.0/devices/{cfg['device_id']}/status", _access_token(cfg))


def parse_status(status):
    """แปลงค่าดิบเป็นหน่วยจริง (สเกลมาตรฐานของ Tuya: cur_power 0.1 W, cur_current mA, cur_voltage 0.1 V, add_ele 0.01 kWh)
    ถ้าอุปกรณ์ใช้ชื่อ/สเกลอื่น ค่าจะเป็น None ให้ดูตารางค่าดิบในหน้า 8.7"""
    raw = {s.get("code"): s.get("value") for s in status or []}

    def scaled(code, div):
        v = raw.get(code)
        return round(v / div, 3) if isinstance(v, (int, float)) and not isinstance(v, bool) else None

    sw = raw.get("switch", raw.get("switch_1"))
    return {"watt": scaled("cur_power", 10), "amp": scaled("cur_current", 1000), "volt": scaled("cur_voltage", 10),
            "kwh": scaled("add_ele", 100), "switch": sw if isinstance(sw, bool) else None, "raw": raw}


def _claim(db, log_key, day_str, event, at_str, source):
    """จองสิทธิ์ตรวจเหตุการณ์นี้ของวันนั้น (_id ไม่ซ้ำ -> แอปกับ GitHub Actions มีผู้ชนะคนเดียว)"""
    try:
        db.breaker_alert_log.insert_one({"_id": log_key, "date": day_str, "event": event,
                                         "status": "checking", "at": at_str, "source": source})
        return True
    except DuplicateKeyError:
        return False


def run_breaker_checks(db, now, cfg, token, group_id, source="app"):
    """ถึงเวลาตรวจแล้ว: 10:05 ต้อง >= 100 W (เปิด), 22:26 ต้อง < 100 W (ปิด) ไม่ตรง -> แจ้ง LINE ครั้งเดียวต่อวันต่อเหตุการณ์
    คืนรายการ (วันที่, เหตุการณ์, สถานะ) ของที่ตรวจในรอบนี้"""
    if not is_configured(cfg):
        return []
    now = now.astimezone(TZ_TH)
    at_str = now.strftime("%Y-%m-%d %H:%M:%S")
    day_str = now.strftime("%Y-%m-%d")
    done_now = []
    for event, (hm, shift_key, shift_name, want_on) in BREAKER_CHECKS.items():
        due = datetime.strptime(f"{day_str} {hm}", "%Y-%m-%d %H:%M").replace(tzinfo=TZ_TH)
        if now < due:
            continue
        log_key = f"{day_str}|{event}"
        if not _claim(db, log_key, day_str, event, at_str, source):
            continue
        watt, techs = None, []
        try:
            if (now - due).total_seconds() > BREAKER_LATE_LIMIT_SEC:
                status, detail = "skipped_late", "ไม่มีการตรวจภายใน 1 ชม. หลังเวลากำหนด จึงไม่ย้อนส่ง"
            else:
                watt = parse_status(get_status(cfg))["watt"]
                if watt is None:
                    status, detail = "no_data", "อ่านค่ากำลังไฟ (cur_power) ไม่ได้"
                elif (watt >= BREAKER_ON_WATT) == want_on:
                    status, detail = "ok", f"{watt:g} W ตรงตามกำหนด"
                else:
                    status, detail = None, None  # ไม่ตรงเวลา -> ส่ง LINE ด้านล่าง
                    techs = on_duty_techs(db, shift_key, day_str, now.weekday())
        except Exception as e:
            # ยังไม่ได้ส่งอะไร -> ปล่อยสิทธิ์คืน ให้รอบถัดไปลองใหม่ (ไม่เก็บข้อความ error เต็ม กันค่าลับหลุด)
            db.breaker_alert_log.delete_one({"_id": log_key, "status": "checking"})
            done_now.append((day_str, event, f"error:{type(e).__name__}"))
            continue
        names = ", ".join(n for n, _ in techs) or "-"
        if status is None:
            what = "ยังไม่ได้เปิดเบรกเกอร์" if want_on else "ยังไม่ได้ปิดเบรกเกอร์"
            text = (f"⚡ แจ้งเตือนเบรกเกอร์\n{'ยังไม่ได้เปิด' if want_on else 'ยังไม่ได้ปิด'}{BREAKER_NAME} (วันที่ {day_str})\n"
                    f"ผู้รับผิดชอบ: {names}")
            ok, info = send_line_message_obj({"type": "text", "text": text}, token, group_id)
            status, detail = ("alerted" if ok else "send_failed"), f"{what} {watt:g} W · LINE {info}"
        db.breaker_alert_log.update_one({"_id": log_key}, {"$set": {
            "status": status, "detail": detail, "watt": watt, "shift": shift_name, "techs": names, "at": at_str}})
        done_now.append((day_str, event, status))
    return done_now
