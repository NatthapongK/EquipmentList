"""ตรวจแจ้งเตือนการส่งผลตรวจตามกะ จากนอกแอป (GitHub Actions เรียกทุก 10 นาที)

ทำงานแม้แอป Streamlit หลับอยู่ และกันส่งซ้ำกับเธรดในแอปด้วยการจองสิทธิ์ใน shift_alerts
ต้องตั้งค่า secrets ใน GitHub: MONGO_URI, LINE_TOKEN, LINE_GROUP_ID
ตรวจเบรกเกอร์ (10:05 เปิด / 22:26 ปิด) ด้วยเมื่อตั้ง TUYA_ACCESS_ID, TUYA_ACCESS_SECRET, TUYA_DEVICE_ID (TUYA_ENDPOINT ไม่บังคับ)
log ของ repo สาธารณะเปิดให้ทุกคนอ่าน -> พิมพ์เฉพาะวันที่ กะ และสถานะ ห้ามพิมพ์ชื่อช่างหรือค่าลับ
"""
import os
import sys
from datetime import datetime

import pymongo

import pump_idle_alerts
import shift_alerts
import tuya_breaker

FAIL_STATUSES = {"send_failed"}


def main():
    uri = os.environ.get("MONGO_URI", "")
    token = os.environ.get("LINE_TOKEN", "")
    group_id = os.environ.get("LINE_GROUP_ID", "")
    if not (uri and token and group_id):
        # ยังไม่ได้ตั้ง secrets -> ไม่ถือว่าล้มเหลว จะได้ไม่มีอีเมลแจ้งทุก 10 นาที
        print("Shift alert job is not configured (MONGO_URI, LINE_TOKEN, LINE_GROUP_ID). Skipping.")
        return 0
    try:
        client = pymongo.MongoClient(uri, serverSelectionTimeoutMS=15000)
        db = client["inventory_pro"]  # ชื่อเดียวกับใน app.py
        done = shift_alerts.run_shift_checks(db, datetime.now(shift_alerts.TZ_TH), token, group_id,
                                             source="github-actions")
    except Exception as e:
        print(f"Shift alert check failed: {type(e).__name__}")  # ไม่พิมพ์ข้อความเต็ม กันข้อมูลการเชื่อมต่อหลุด
        return 1
    for day_str, key, status in done:
        print(f"{day_str} shift {key}: {status}")
    tuya_cfg = {k: os.environ.get(f"TUYA_{k.upper()}", "") for k in ("access_id", "access_secret", "device_id", "endpoint")}
    tuya_cfg = {k: v for k, v in tuya_cfg.items() if v}
    try:
        breaker_done = tuya_breaker.run_breaker_checks(db, datetime.now(shift_alerts.TZ_TH), tuya_cfg, token, group_id,
                                                       source="github-actions")
    except Exception as e:
        print(f"Breaker check failed: {type(e).__name__}")
        return 1
    for day_str, event, status in breaker_done:
        print(f"{day_str} breaker {event}: {status}")
    try:
        idle_done = pump_idle_alerts.run_pump_idle_checks(db, datetime.now(shift_alerts.TZ_TH), token, group_id,
                                                          source="github-actions")
    except Exception as e:
        print(f"Pump idle check failed: {type(e).__name__}")
        return 1
    for site, status in idle_done:
        print(f"pump idle {site}: {status}")
    done = done + breaker_done + [("", site, status) for site, status in idle_done]
    if not done:
        print("Nothing due.")
    # คืนค่าล้มเหลวเมื่อส่ง LINE ไม่สำเร็จ ให้ GitHub ส่งอีเมลแจ้งเจ้าของ repo
    return 1 if any(s in FAIL_STATUSES for _, _, s in done) else 0


if __name__ == "__main__":
    sys.exit(main())
