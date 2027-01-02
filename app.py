import streamlit as st
import streamlit.components.v1 as components
import pymongo
import pymongo.operations
import pandas as pd
from datetime import datetime, timezone, timedelta
import base64
import html as _html
import re
import io
import os
import ssl
import time
import json
import hashlib
import secrets
import threading
import gc
import calendar
from concurrent.futures import ThreadPoolExecutor
from PIL import Image, ImageOps
from bson import json_util

try:
    import requests
except ImportError:
    requests = None

try:
    import paho.mqtt.client as mqtt
except ImportError:
    mqtt = None

try:
    import extra_streamlit_components as stx
except ImportError:
    stx = None

# =====================================================================
#  KAVE TOWN SHIFT - CENTRAL ENTERPRISE COMMAND & INVENTORY SYSTEM
#  - Admin: ควบคุมครบทุกส่วน (Inventory, ESP8266 Drawer Servo, Water Pump,
#           Fire Alarm + Relay Reset, Solar จาก Google Sheets)
#  - Tech: เฉพาะระบบตรวจเช็คอุปกรณ์ช่าง/สระว่ายน้ำ เบิกของ และยืม-คืน (ไม่มี MQTT/Drawer/Water/Fire)
# =====================================================================

TZ_TH = timezone(timedelta(hours=7))

def get_now_th():
    return datetime.now(TZ_TH)

def get_now_str(fmt="%Y-%m-%d %H:%M:%S"):
    return get_now_th().strftime(fmt)

st.set_page_config(
    page_title="ระบบจัดการอุปกรณ์-เครื่องมือช่าง & สระว่ายน้ำ",
    page_icon="🛠️",
    layout="wide",
    initial_sidebar_state="expanded"
)

# ส่วนแสดงข้อมูลสดของหน้าแอดมิน: วาดใหม่เฉพาะส่วนนั้นทุก N วินาที (ดู live_fragment)
ADMIN_LIVE_REFRESH_SEC = 10
_st_fragment = getattr(st, "fragment", None)

def live_fragment(fn):
    """ห่อฟังก์ชันแสดงผลให้วาดใหม่เองทุก ADMIN_LIVE_REFRESH_SEC วินาที (เฉพาะส่วนนั้น)"""
    if _st_fragment is None:
        return fn  # Streamlit รุ่นเก่า: แสดงตามปกติ อัปเดตเมื่อผู้ใช้โต้ตอบ
    return _st_fragment(run_every=ADMIN_LIVE_REFRESH_SEC)(fn)

ROLE_ADMIN = "ผู้ออกแบบ/ดูแลระบบ"
ROLE_TECH = "ช่างประจำอาคาร"
ROLE_TECH_SP = "ช่างประจำอาคารพิเศษ"
TECH_ROLES = [ROLE_TECH, ROLE_TECH_SP]

# --- IoT defaults: public topics only. All connection data comes from Streamlit Secrets. ---
DEFAULT_IOT_CONFIG = {
    "mqtt_server": "", "mqtt_port": 8883, "mqtt_user": "", "mqtt_pass": "",
    "topic_servo_cmd": "esp8266/servo", "topic_servo_status": "esp8266/servo/status",
    "topic_water": "Water alarm", "topic_check_clients": "CheckClients",
    "topic_fire": "Firealarm", "topic_fire_relay": "nodemcu/control/relay",
    "topic_fire_status": "esp32/fire/status", "fire_client_id": "ESP32_LINE_RESET_Client",
    "line_token": "", "line_group_id": "",
}
# รายการอุปกรณ์เริ่มต้นทั้งหมด
DEFAULT_INITIAL_ITEMS = [
    ("ปลั๊กโรลElecton", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 2, "ปกติ", "-", None),
    ("สว่านแบตMakita", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 2, "ปกติ", "-", None),
    ("บันได3ขั้น", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 1, "ปกติ", "-", None),
    ("เครื่องตรวจเช็กเต้ารับไฟฟ้า", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 1, "ปกติ", "-", None),
    ("โบลเวอร์เป่าลม", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 1, "ปกติ", "-", None),
    ("ประแจขันน๊อตใต้อ่างอเนกประสงค์ Cotora", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 1, "ปกติ", "-", None),
    ("ปืนทะลวงท่ออัดแรงดัน", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 1, "ปกติ", "-", None),
    ("แคมป์มิเตอร์", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 1, "ปกติ", "-", None),
    ("ไขควงแฉก", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 4, "ปกติ", "-", None),
    ("ไขควงแบน", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 3, "ปกติ", "-", None),
    ("ตลับเมตร", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 3, "ปกติ", "-", None),
    ("ปืนยิงซิลิโคน", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 1, "ปกติ", "-", None),
    ("ปืนยิงPU", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 1, "ปกติ", "-", None),
    ("แปลงทาสี", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 3, "ปกติ", "-", None),
    ("ค้อน", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 1, "ปกติ", "-", None),
    ("ชุดประแจก๊อกแก๊กพร้อมลูกบล็อก 10-24", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 1, "ปกติ", "-", None),
    ("ประแจชุดเบอร์ 8-24", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 1, "ปกติ", "-", None),
    ("คีมตัด", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 1, "ปกติ", "-", None),
    ("คีมปากแหลม", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 1, "ปกติ", "-", None),
    ("คีมรวม", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 1, "ปกติ", "-", None),
    ("อุปกรณ์เปิดฝาท่อFCO Cotora", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 1, "ปกติ", "-", None),
    ("อุปกรณ์ยกฝาท่อ", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 2, "ปกติ", "-", None),
    ("เกียงโป้ว", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 2, "ปกติ", "-", None),
    ("ตะใบขัดไม้", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 3, "ปกติ", "-", None),
    ("คีมล็อคSOLO", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 1, "ปกติ", "-", None),
    ("ถีมล็อคโซ่", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 1, "ปกติ", "-", None),
    ("คีมคอม้าเล็กขนาด30ซม.", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 1, "ปกติ", "-", None),
    ("คีมคอม้าใหญ่ขนาด2นิ้ว", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 1, "ปกติ", "-", None),
    ("ประแจเลื่อน 10นิ้ว", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 1, "ปกติ", "-", None),
    ("ประแจเลื่อน 12นิ้ว", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 1, "ปกติ", "-", None),
    ("ชุดประแจหกเหลี่ยมSolosหุน", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 1, "ปกติ", "-", None),
    ("ชุดประแจหกเหลี่ยมหัวบอลMasterToolหุน", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 1, "ปกติ", "-", None),
    ("พวงประแจหกเหลี่ยมมิลดำ", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 1, "ปกติ", "-", None),
    ("พวงประแจหกเหลี่ยมมิลเงิน", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 1, "ปกติ", "-", None),
    ("เกจวัดลม", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 1, "ปกติ", "-", None),
    ("เลื่อยตัดเหล็ก (Hacksaw)", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 2, "ปกติ", "-", None),
    ("เลื่อยไม้20นิ้ว", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 1, "ปกติ", "-", None),
    ("เครื่องเป่าลมร้อน", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 2, "ปกติ", "-", None),
    ("เครื่องเจียร4นิ้ว(ลูกหมู)", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 1, "ปกติ", "-", None),
    ("สว่านกระแทก", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 1, "ปกติ", "-", None),
    ("ชุดเครื่องมือช่างพื้นฐาน", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 1, "ปกติ", "-", None),
    ("เครื่องวัดอุณภูมิหม้อแปลง", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 1, "ปกติ", "-", None),
    ("ฟิตเทป", "อุปกรณ์ช่าง", "เครื่องมือช่าง", 1, "ปกติ", "-", None),

    # อุปกรณ์ช่างทั่วไป
    ("กาวร้อน", "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป", 1, "ปกติ", "-", None),
    ("เทปพันสายไฟ", "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป", 1, "ปกติ", "-", None),
    ("เทปพันเกลียว", "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป", 6, "ปกติ", "-", None),
    ("เต๋าต่อสายไฟ", "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป", 20, "ปกติ", "-", None),
    ("สเปรย์หล่อลื่นโซแน็กซ์", "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป", 1, "ปกติ", "-", None),
    ("หัวคิว", "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป", 2, "ปกติ", "-", None),
    ("สเปรย์Contact Cleaner WD40", "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป", 1, "ปกติ", "-", None),
    ("กระดาษทรายไม้เบอร์5", "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป", 3, "ปกติ", "-", None),
    ("กระดาษทรายไม้เบอร์1", "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป", 3, "ปกติ", "-", None),
    ("แปรงทองเหลือง", "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป", 1, "ปกติ", "-", None),
    ("สเปย์ลู่วิ่งSilicone Oil", "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป", 2, "ปกติ", "-", None),
    ("สกรูเกลียวปล่อย6x1นิ้ว", "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป", 100, "ปกติ", "-", None),
    ("สกรูปลายสว่านTF", "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป", 100, "ปกติ", "-", None),
    ("สกรูเกลียวปล่อย8x1-1/4นิ้ว", "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป", 20, "ปกติ", "-", None),
    ("สกรูเกลียวปล่อย12x1นิ้ว", "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป", 20, "ปกติ", "-", None),
    ("จารบี", "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป", 1, "ปกติ", "-", None),
    ("หัวสว่านแปรงทองเหลือง", "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป", 1, "ปกติ", "-", None),
    ("ใบตัดเหล็ก", "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป", 7, "ปกติ", "-", None),
    ("ใบเจียรเหล็ก", "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป", 3, "ปกติ", "-", None),
    ("ใบขัดกระดาษทราย", "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป", 2, "ปกติ", "-", None),
    ("ใบตัดอลู", "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป", 2, "ปกติ", "-", None),
    ("ใบตัดปูน", "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป", 1, "ปกติ", "-", None),
    ("ใบเจียรปูน", "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป", 1, "ปกติ", "-", None),

    # หมวดสระว่ายน้ำ
    ("คลอรีนผง 90%", "อุปกรณ์สระว่ายน้ำ", "เคมีภัณฑ์", 3, "ปกติ", "-", None),
    ("สารส้ม", "อุปกรณ์สระว่ายน้ำ", "เคมีภัณฑ์", 4, "ปกติ", "-", None),
    ("โซดาแอช", "อุปกรณ์สระว่ายน้ำ", "เคมีภัณฑ์", 1, "ปกติ", "-", None),
    ("กรดเกลือผง", "อุปกรณ์สระว่ายน้ำ", "เคมีภัณฑ์", 4, "ปกติ", "-", None),
    ("กรดเกลือน้ำ", "อุปกรณ์สระว่ายน้ำ", "เคมีภัณฑ์", 1, "ปกติ", "-", None),
    ("เกลือบริสุทธิ์", "อุปกรณ์สระว่ายน้ำ", "เคมีภัณฑ์", 50, "ปกติ", "-", None),
    ("ตาข่ายตักขยะสระว่ายน้ำ", "อุปกรณ์สระว่ายน้ำ", "เคมีภัณฑ์", 2, "ปกติ", "-", None),
    ("แปรงขัดสระว่ายน้ำ", "อุปกรณ์สระว่ายน้ำ", "เคมีภัณฑ์", 2, "ปกติ", "-", None),
    ("ด้ามจับยาว", "อุปกรณ์สระว่ายน้ำ", "เคมีภัณฑ์", 2, "ปกติ", "-", None),
    ("ด้ามจับสั้น", "อุปกรณ์สระว่ายน้ำ", "เคมีภัณฑ์", 2, "ปกติ", "-", None),
    ("ชุดทดสอบคลอรีนและ PH", "อุปกรณ์สระว่ายน้ำ", "เคมีภัณฑ์", 2, "ปกติ", "-", None),
    ("ขวดน้ำยาคลอรีน", "อุปกรณ์สระว่ายน้ำ", "เคมีภัณฑ์", 3, "ปกติ", "-", None),
    ("ขวดน้ำยาpH", "อุปกรณ์สระว่ายน้ำ", "เคมีภัณฑ์", 3, "ปกติ", "-", None),
    ("สายดูดตะกอนสั้น", "อุปกรณ์สระว่ายน้ำ", "เคมีภัณฑ์", 1, "ปกติ", "-", None),
    ("สายดูดตะกอนยาว", "อุปกรณ์สระว่ายน้ำ", "เคมีภัณฑ์", 1, "ปกติ", "-", None),
    ("หัวดูดตะกอน", "อุปกรณ์สระว่ายน้ำ", "เคมีภัณฑ์", 1, "ปกติ", "-", None),

    # อุปกรณ์ช่างทั่วไป (เพิ่มภายหลังบนเว็บ: ต่อท้ายตามลำดับเดียวกับใน MongoDB)
    ("น้ำยาประสานท่อพีวีซี (PVC Solvent Cement)", "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป", 1, "ปกติ", "-", None),
    ('สกรูไดร์วอลล์ (Drywall Screw) 6x3/4"', "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป", 200, "ปกติ", "-", None),
    ('สกรูไดร์วอลล์ (Drywall Screw) 6x1"', "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป", 25, "ปกติ", "-", None),
    ("พุกผีเสื้อ", "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป", 40, "ปกติ", "-", None),
    ('เคเบิ้ลไทร์ขนาด 4" สีขาว', "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป", 100, "ปกติ", "-", None),
    ('เคเบิ้ลไทร์ขนาด 4" สีดำ', "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป", 100, "ปกติ", "-", None),
    ('เคเบิ้ลไทร์ขนาด 12" สีดำ', "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป", 50, "ปกติ", "-", None),
    ("สีโป๊วไม้ (Wood Filler)", "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป", 1, "ปกติ", "-", None),
    ("น้ำมันสน", "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป", 1, "ปกติ", "-", None),
    ("ทินเนอร์AAA", "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป", 0, "ปกติ", "-", None),
    ('เทปกาวหนังไก่(เทปกาวย่น) 2"', "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป", 2, "ปกติ", "-", None),
    ('เทปกาวหนังไก่(เทปกาวย่น) 1"', "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป", 2, "ปกติ", "-", None),
]

def build_default_docs():
    docs = []
    for idx, i in enumerate(DEFAULT_INITIAL_ITEMS, start=1):
        docs.append({
            "id": idx, "name": i[0], "category": i[1], "subcategory": i[2],
            "quantity": i[3], "orig_quantity": i[3], "status": i[4], "alert_zero": 0, "note": i[5], "image": i[6]
        })
    return docs

# =====================================================================
#  MONGODB INITIALIZATION
# =====================================================================
@st.cache_resource
def init_mongo():
    uri = None
    try:
        uri = st.secrets["mongo"]["uri"]
    except Exception:
        uri = os.environ.get("MONGO_URI", "")

    if not uri:
        st.error("❌ ไม่พบ `st.secrets['mongo']['uri']` กรุณาตั้งค่าใน `.streamlit/secrets.toml`")
        st.stop()

    client = pymongo.MongoClient(uri, maxPoolSize=20, serverSelectionTimeoutMS=8000)
    database = client["inventory_pro"]

    database.items.create_index("id", unique=True)
    database.transactions.create_index("id")
    database.transactions.create_index("borrow_request_id", unique=True, sparse=True)
    database.inspections.create_index("id")
    database.inspections.create_index("submission_key", unique=True, sparse=True)
    database.tech_daily_roster.create_index("date")
    database.inspections.create_index([("category", 1), ("inspection_date", 1)])  # นับรอบตรวจต่อวัน
    database.inspections.create_index("inspection_date")  # ตรวจการส่งผลตามช่วงกะ
    database.defective_items.create_index("id")
    database.defective_items.create_index([("item_id", 1), ("status", 1)])  # เช็คล็อกอุปกรณ์ชำรุด
    database.transactions.create_index([("status", 1), ("id", -1)])  # รายการที่กำลังยืม
    database.requisition_requests.create_index("id")
    database.requisition_requests.create_index([("status", 1), ("id", -1)])  # คำขอรออนุมัติ
    database.requisition_requests.create_index([("tech_name", 1), ("id", -1)])  # ประวัติคำขอของช่าง
    database.tech_users.create_index("username")
    database.settings.create_index("key")
    database.sessions.create_index("token", unique=True)
    # Keep sessions until explicit logout. Remove the former 30-day TTL index if present.
    session_indexes = database.sessions.index_information()
    for index_name, index_info in session_indexes.items():
        if index_info.get("expireAfterSeconds") is not None:
            database.sessions.drop_index(index_name)
    database.sessions.create_index("created")
    database.user_profiles.create_index("username", unique=True)
    database.iot_logs.create_index([("system", 1), ("datetime", -1)])
    database.audit_logs.create_index([("datetime", -1)])
    database.audit_logs.create_index([("actor", 1), ("datetime", -1)])
    # กระแสปั๊มน้ำ (CT): ค่าเฉลี่ยราย 5 นาที เก็บ 40 วัน
    database.pump_ct.create_index([("pump", 1), ("t", 1)], unique=True)
    database.pump_ct.create_index("t")
    database.pump_ct.create_index("d")
    database.pump_ct.create_index("at", expireAfterSeconds=40 * 86400)
    database.pump_ct_alerts.create_index([("at", -1)])

    if database.items.count_documents({}, limit=1) == 0:
        database.items.insert_many(build_default_docs())
        database.counters.update_one({"_id": "items_id"}, {"$set": {"seq": len(DEFAULT_INITIAL_ITEMS)}}, upsert=True)
    else:
        database.items.update_many({"orig_quantity": {"$exists": False}}, [{"$set": {"orig_quantity": "$quantity"}}])

    database.settings.update_one({"key": "low_stock_threshold"}, {"$setOnInsert": {"value": "1"}}, upsert=True)
    database.settings.update_one({"key": "global_daily_quota"}, {"$setOnInsert": {"value": "3"}}, upsert=True)
    return database

db = init_mongo()
def log_audit(action, target, before=None, after=None, detail=""):
    """Record security-relevant changes without storing credentials or images."""
    try:
        db.audit_logs.insert_one({
            "datetime": get_now_str(),
            "actor": st.session_state.get("username", "system"),
            "role": st.session_state.get("role", "-"),
            "action": str(action),
            "target": str(target),
            "before": before,
            "after": after,
            "detail": str(detail)[:500],
        })
        if "get_audit_rows" in globals():
            get_audit_rows.clear()  # ตาราง Audit log (8.5) เห็นรายการใหม่ทันที
    except Exception:
        # Audit failures should be visible in server logs without breaking the user action.
        import logging
        logging.exception("Unable to write audit log")

def save_inspection_once(document):
    """Insert one inspection report per user/category/round/content/minute."""
    identity = {
        "tech_name": document.get("tech_name"),
        "category": document.get("category"),
        "session_num": document.get("session_num"),
        "inspection_minute": str(document.get("inspection_date", ""))[:16],
        "details": document.get("details", ""),
        "changes": document.get("changes", []),
    }
    canonical = json.dumps(identity, sort_keys=True, ensure_ascii=False, default=str)
    document["submission_key"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    try:
        db.inspections.insert_one(document)
        return True
    except pymongo.errors.DuplicateKeyError:
        return False

def get_next_sequence(name):
    counter = db.counters.find_one_and_update(
        {"_id": name}, {"$inc": {"seq": 1}}, upsert=True, return_document=pymongo.ReturnDocument.AFTER)
    return counter["seq"]

# collection ที่สำรอง/กู้คืน (ข้อมูลหลักของเว็บ)
# ไม่สำรองโดยตั้งใจ:
#   - sessions: token ล็อกอิน ถ้ากู้คืนจะทำให้ทุกคนหลุดจากระบบ หรือทำให้ token เก่าที่ออกจากระบบไปแล้วกลับมาใช้ได้
#   - shift_alert_log: ล็อกกันส่งแจ้งเตือนกะซ้ำ ถ้ากู้คืนแล้วรายการของวันนี้หาย LINE อาจแจ้งเตือนซ้ำ
#   - counters: คำนวณใหม่จาก id สูงสุดของแต่ละ collection ตอนกู้คืน (BACKUP_COUNTERS)
BACKUP_COLLECTIONS = [
    "items", "transactions", "inspections", "requisition_requests",
    "tech_users", "user_profiles", "settings", "audit_logs",
    "defective_items", "tech_roster", "iot_logs", "tech_daily_roster", "roster_name_map",
]
# collection ที่ไฟล์สำรองรุ่นแรก (format_version 1) ต้องมี ส่วนที่เพิ่มทีหลังถ้าไม่มีในไฟล์จะไม่แตะข้อมูลเดิม
BACKUP_REQUIRED_COLLECTIONS = [
    "items", "transactions", "inspections", "requisition_requests",
    "tech_users", "user_profiles", "settings", "audit_logs",
]
BACKUP_FORMAT_VERSION = 2
BACKUP_COUNTERS = {
    "items": "items_id",
    "transactions": "transactions_id",
    "inspections": "inspections_id",
    "requisition_requests": "requisition_requests_id",
    "tech_users": "tech_users_id",
    "defective_items": "defective_items_id",
}

def make_database_backup():
    return {
        "app": "equipmentlist",
        "format_version": BACKUP_FORMAT_VERSION,
        "created_at": get_now_str(),
        "collections": {
            name: list(db[name].find({}))
            for name in BACKUP_COLLECTIONS
        },
    }

def validate_database_backup(payload):
    """คืน dict ของ collection ที่มีในไฟล์ (รองรับไฟล์สำรองรุ่นเก่าที่ยังไม่มี collection ใหม่)"""
    if not isinstance(payload, dict) or payload.get("app") != "equipmentlist" or payload.get("format_version") not in (1, BACKUP_FORMAT_VERSION):
        raise ValueError("รูปแบบไฟล์สำรองไม่ถูกต้องหรือไม่รองรับ")
    collections = payload.get("collections")
    if not isinstance(collections, dict) or any(name not in collections for name in BACKUP_REQUIRED_COLLECTIONS):
        raise ValueError("ไฟล์สำรองมีข้อมูลไม่ครบทุกหมวด")
    present = {name: collections[name] for name in BACKUP_COLLECTIONS if name in collections}
    for name, docs in present.items():
        if not isinstance(docs, list) or any(not isinstance(doc, dict) for doc in docs):
            raise ValueError(f"ข้อมูลในหมวด {name} ไม่ถูกต้อง")
    return present

def restore_database_backup(collections):
    """แทนที่เฉพาะ collection ที่มีในไฟล์ ทั้งหมดอยู่ใน transaction เดียว ถ้าพังจะยกเลิกทั้งหมด"""
    with db.client.start_session() as mongo_session:
        with mongo_session.start_transaction():
            for name in BACKUP_COLLECTIONS:
                if name not in collections:
                    continue
                collection = db[name]
                collection.delete_many({}, session=mongo_session)
                docs = collections[name]
                if docs:
                    collection.insert_many(docs, ordered=True, session=mongo_session)

            for collection_name, counter_name in BACKUP_COUNTERS.items():
                if collection_name not in collections:
                    continue
                max_id = max((int(doc.get("id", 0)) for doc in collections[collection_name]), default=0)
                db.counters.update_one(
                    {"_id": counter_name}, {"$max": {"seq": max_id}},
                    upsert=True, session=mongo_session,
                )

@st.cache_data(ttl=30, show_spinner=False)
def get_settings_val(key, default="1"):
    res = db.settings.find_one({"key": key})
    return res["value"] if res else default

def set_settings_val(key, val):
    db.settings.update_one({"key": key}, {"$set": {"value": str(val)}}, upsert=True)
    get_settings_val.clear()

def get_iot_config():
    """Read sensitive IoT configuration from Streamlit Secrets only."""
    cfg = DEFAULT_IOT_CONFIG.copy()
    required = {
        "mqtt_server": "mqtt_server", "mqtt_user": "mqtt_user", "mqtt_pass": "mqtt_pass",
        "line_token": "line_token", "line_group_id": "line_group_id",
    }
    try:
        secret_cfg = st.secrets.get("iot", {})
    except Exception:
        secret_cfg = {}
    for key in required:
        value = secret_cfg.get(key) if hasattr(secret_cfg, "get") else None
        if value not in (None, ""):
            cfg[key] = str(value)
    port = secret_cfg.get("mqtt_port", cfg["mqtt_port"]) if hasattr(secret_cfg, "get") else cfg["mqtt_port"]
    try:
        cfg["mqtt_port"] = int(port)
    except (TypeError, ValueError):
        cfg["mqtt_port"] = 8883
    # Public topic names may be changed in settings; never load credentials from MongoDB.
    for key in ("topic_servo_cmd", "topic_servo_status", "topic_water", "topic_check_clients", "topic_fire", "topic_fire_relay", "topic_fire_status", "fire_client_id"):
        saved = get_settings_val(f"iot_{key}", None)
        if saved not in (None, "None", ""):
            cfg[key] = saved
    return cfg

def get_tuya_config():
    """ค่าเบรกเกอร์ Tuya จาก st.secrets["tuya"] เท่านั้น (access_id, access_secret, device_id, endpoint)"""
    try:
        sec = st.secrets.get("tuya", {})
    except Exception:
        sec = {}
    return {k: str(sec.get(k, "")) for k in ("access_id", "access_secret", "device_id", "endpoint") if sec.get(k)}
# =====================================================================
#  REAL-TIME MQTT & IOT BACKGROUND ENGINE (ADMIN ONLY)
# =====================================================================
def send_line_push(message_text, token=None, group_id=None):
    if requests is None:
        return False, "requests library not installed"
    cfg = get_iot_config()
    tk = token or cfg["line_token"]
    gid = group_id or cfg["line_group_id"]
    if not tk or not gid:
        return False, "Missing LINE Token or Group ID"
    try:
        headers = {
            "Content-Type": "application/json; charset=UTF-8",
            "Authorization": f"Bearer {tk}"
        }
        payload = {
            "to": gid,
            "messages": [{"type": "text", "text": message_text}]
        }
        r = requests.post("https://api.line.me/v2/bot/message/push", headers=headers, json=payload, timeout=6)
        return (200 <= r.status_code < 300), f"HTTP {r.status_code}"
    except Exception as e:
        return False, str(e)

# --- Water Alarm Client v2.5: topic วินิจฉัยการเชื่อมต่อ (retained) ---
WATER_DIAG_TOPIC_PREFIX = "WaterAlarm/diag/"   # WaterAlarm/diag/<ชื่อบอร์ด> : "<สาเหตุ> | RSSI ตอนนี้ <n> dBm | heap <n> | v2.5"
WATER_RSSI_TOPIC_PREFIX = "WaterAlarm/rssi/"   # WaterAlarm/rssi/<ชื่อบอร์ด> : ตัวเลข dBm ทุก 60 วินาที
WATER_DIAG_CAUSE_PREFIXES = (
    "บอร์ดเริ่มใหม่", "รีสตาร์ทเองเพราะ Wi-Fi หลุดนาน", "รีสตาร์ทเองเพราะ MQTT หลุดนาน",
    "Wi-Fi หลุด", "MQTT หลุด", "ต่อใหม่ (ไม่พบสาเหตุ)",
)
WATER_BOARD_KEYS = ("A", "B", "C", "D", "UNDERGROUND")

def water_board_key(board_name):
    """แปลงชื่อบอร์ด (TransferpumpA / Underground pump) เป็นคีย์ภายใน A-D / UNDERGROUND"""
    up = str(board_name).upper().replace(" ", "")
    if "UNDERGROUND" in up:
        return "UNDERGROUND"
    key = up.replace("TRANSFERPUMP", "")
    return key if key in WATER_BOARD_KEYS else None

def parse_water_diag(payload):
    """แยกข้อความ diag เป็น dict: cause, category, rssi_now, heap, version"""
    parts = [p.strip() for p in str(payload).split("|")]
    info = {"cause": parts[0] if parts else "", "rssi_now": None, "heap": None, "version": ""}
    for p in parts[1:]:
        m = re.search(r"RSSI\D*?(-?\d+)", p)
        if m and info["rssi_now"] is None:
            info["rssi_now"] = int(m.group(1))
        elif p.lower().startswith("heap"):
            m = re.search(r"(\d+)", p)
            info["heap"] = int(m.group(1)) if m else None
        elif re.match(r"^v\d", p, re.I):
            info["version"] = p
    info["category"] = next((c for c in WATER_DIAG_CAUSE_PREFIXES if info["cause"].startswith(c)), "อื่นๆ")
    return info

# --- กระแสปั๊มน้ำ 12 ตัว (CT คล้องสาย) : topic แยกจาก "Water alarm" เดิม ---
CT_TOPIC_PREFIX = "WaterAlarm/ct/"  # WaterAlarm/ct/<ชื่อบอร์ด> : {"ct1": 10.8, "ct2": 0.0} (แอมป์) ทุก ~5 วินาที
CT_RUN_AMP = 1.0          # กระแสเกินค่านี้ = ปั๊มกำลังเดิน
CT_STALE_SEC = 60         # ไม่ได้รับค่านานเกินนี้ = ขาดการเชื่อมต่อ
CT_MAX_GAP_SEC = 30       # ช่วงห่างสูงสุดที่นับเป็นชั่วโมงเดิน (กันนับเกินตอนบอร์ดหลุด)
CT_MAINT_HOURS = 3000     # รอบบำรุงรักษาทุก N ชั่วโมงเดิน
# เกณฑ์กระแสต่อชนิดปั๊ม (ต่ำ, สูง, สเกลเกจ) แอมป์ ตามค่าที่วัดจริง
#   tr = Transfer A–D Ebara 5.5 kW (วัดได้ ~9.9-10.2 A): ต่ำ < 5.0, เกิน > 11.0
#   pu = สระใต้ดิน KAP300 (วัดได้ 4.5 A): ต่ำ < 3.2, เกิน > 5.0 (ค่าตั้ง overload 5 A)
#   p8 = สระชั้น 8 อาคาร C KAP200 (วัดได้ 5.2 A): ต่ำ < 3.6, เกิน > 6.5
CT_TYPES = {"tr": (5.0, 11.0, 16.0), "pu": (3.2, 5.0, 10.0), "p8": (3.6, 6.5, 10.0)}
# เกณฑ์เฉพาะตัว (ต่ำ, สูง) ทับค่าของชนิดปั๊ม: สระใต้ดินตัวที่ 2 พันมอเตอร์ใหม่ เดินจริง ~3.3 A, overload 4 A
CT_PUMP_LIMITS = {"P2": (2.3, 4.0)}
# (คีย์บอร์ด, ชื่อจุด, ชนิดปั๊ม, รหัสปั๊ม ct1, รหัสปั๊ม ct2, ชื่อสั้น)
CT_SITES = [
    ("A", "อาคาร A ห้องปั๊มน้ำ", "tr", "A1", "A2", "ปั้มน้ำEBARA"),
    ("B", "อาคาร B ห้องปั๊มน้ำ", "tr", "B1", "B2", "ปั้มน้ำEBARA"),
    ("C", "อาคาร C ห้องปั๊มน้ำ", "tr", "C1", "C2", "ปั้มน้ำEBARA"),
    ("D", "อาคาร D ห้องปั๊มน้ำ", "tr", "D1", "D2", "ปั้มน้ำEBARA"),
    ("UNDERGROUND", "ปั๊มสระว่ายน้ำใต้ดิน", "pu", "P1", "P2", "ปั้มน้ำAquionics KAP300"),
    ("POOL8", "ปั๊มสระว่ายน้ำชั้น 8 อาคาร C", "p8", "S1", "S2", "ปั้มน้ำAquionics KAP200"),
]
CT_PUMPS = {}  # รหัสปั๊ม -> ข้อมูลปั๊ม
for _k, _site, _typ, _p1, _p2, _short in CT_SITES:
    for _ch, _pid in ((1, _p1), (2, _p2)):
        _lo, _hi, _mx = CT_TYPES[_typ]
        _lo, _hi = CT_PUMP_LIMITS.get(_pid, (_lo, _hi))
        CT_PUMPS[_pid] = {"id": _pid, "site_key": _k, "site": _site, "ch": _ch, "lo": _lo, "hi": _hi, "max": _mx,
                          "short": _short, "name": f"{_short} ตัวที่ {_ch}"}

def ct_board_key(board_name):
    """ชื่อบอร์ดใน topic -> คีย์จุด: TransferpumpA / ClientA -> A, Underground pump / ClientP -> UNDERGROUND,
    ชื่อที่มี POOL8 / FLOOR8 / S8 -> POOL8"""
    key = water_board_key(board_name)
    if key:
        return key
    up = str(board_name).upper().replace(" ", "").replace("_", "").replace("-", "")
    rest = up[len("CLIENT"):] if up.startswith("CLIENT") else up
    if rest in ("A", "B", "C", "D"):
        return rest
    if rest in ("P", "UG", "POOLUG", "UNDERGROUND"):
        return "UNDERGROUND"
    if any(x in up for x in ("POOL8", "FLOOR8", "S8")):
        return "POOL8"
    return None

def ct_fault(pump_id, amp):
    """'lo' = กระแสต่ำผิดปกติขณะเดิน, 'hi' = กระแสสูงเกินเกณฑ์, None = ปกติ/หยุด"""
    p = CT_PUMPS[pump_id]
    if amp is None or amp <= CT_RUN_AMP:
        return None
    return "lo" if amp < p["lo"] else "hi" if amp > p["hi"] else None

CT_BACKWASH_HOURS = (4, 9)  # สระใต้ดินล้างย้อนกรอง 04:00-09:00 (เวลาไทย) กระแสต่ำเป็นปกติ: ไม่ส่ง LINE กระแสต่ำช่วงนี้
CT_LO_LINE_RESUME = datetime(2027, 1, 3, tzinfo=TZ_TH)  # งด LINE กระแสต่ำทุกปั๊มจนถึง 3/1/2570 00:00 แล้วกลับมาเตือนเอง
CT_LO_HOLD_SEC = 60  # สระใต้ดิน: ส่ง LINE กระแสต่ำเมื่อต่ำค้างต่อเนื่องครบเวลานี้ (กันค่าตอนปั๊มกำลังเปิด/ปิด)
CT_LINE_COOLDOWN_SEC = 600  # ส่ง LINE ซ้ำของปั๊มเดิมได้หลังผ่าน 10 นาที (กันแจ้งถี่ตอนกระแสแกว่งรอบเกณฑ์)
_ct_line_last = {}           # รหัสปั๊ม -> epoch ที่ส่ง LINE ล่าสุด

def ct_lo_muted(pid, now_ts):
    """ช่วงงดเหตุกระแสต่ำ (ไม่บันทึก pump_ct_alerts และไม่ส่ง LINE): ก่อน CT_LO_LINE_RESUME และสระใต้ดินช่วงล้างย้อน"""
    dt = datetime.fromtimestamp(now_ts, TZ_TH)
    return dt < CT_LO_LINE_RESUME or (CT_PUMPS[pid]["site_key"] == "UNDERGROUND"
                                      and CT_BACKWASH_HOURS[0] <= dt.hour < CT_BACKWASH_HOURS[1])

def ct_alert(pid, kind, amp, now_ts):
    """บันทึกเหตุกระแสผิดปกติลง pump_ct_alerts แล้วแจ้ง LINE (กระแสต่ำช่วงงด: ไม่ทำทั้งสองอย่าง)"""
    if kind == "lo" and ct_lo_muted(pid, now_ts):
        return
    db.pump_ct_alerts.insert_one({"at": datetime.fromtimestamp(now_ts, TZ_TH).strftime("%Y-%m-%d %H:%M:%S"), "pump": pid,
                                  "kind": kind, "amp": round(amp, 2), "ack_by": "", "ack_at": ""})
    ct_notify_line(pid, kind, amp, now_ts)

def ct_notify_line(pid, kind, amp, now_ts):
    """แจ้งกระแสผิดปกติเข้ากลุ่ม LINE (ส่งในเธรดแยก ไม่ให้ MQTT ค้างรอ)"""
    p = CT_PUMPS[pid]
    if now_ts - _ct_line_last.get(pid, 0) < CT_LINE_COOLDOWN_SEC:
        return
    _ct_line_last[pid] = now_ts
    place = f"ห้องปั๊มน้ำอาคาร {p['site_key']}" if p["site_key"] in ("A", "B", "C", "D") else p["site"]
    msg = (f"⚡ แจ้งเตือนกระแสปั๊มน้ำผิดปกติ {place} ปั๊มน้ำตัวที่ {p['ch']}\n"
           f"{'กระแสต่ำผิดปกติ อาจเดินตัวเปล่า (น้ำไม่มา)' if kind == 'lo' else 'กระแสสูงเกินเกณฑ์ อาจโหลดเกิน'}\n"
           f"ตอนนี้ {amp:.1f} A · เกณฑ์ปกติ {p['lo']:.1f}–{p['hi']:.1f} A\n"
           f"เวลา {datetime.fromtimestamp(now_ts, TZ_TH).strftime('%d/%m/%Y %H:%M')} น.")
    threading.Thread(target=send_line_push, args=(msg,), name="ct-line", daemon=True).start()

def ct_store(rows, now_ts):
    """บันทึกค่า CT ลง MongoDB: ค่าเฉลี่ย/สูงสุด/วินาทีที่เดิน ราย 5 นาที + ชั่วโมงเดินสะสม + เหตุกระแสผิดปกติ"""
    dt = datetime.fromtimestamp(now_ts, TZ_TH)
    b = dt.replace(minute=dt.minute - dt.minute % 5, second=0, microsecond=0)
    t = b.strftime("%Y-%m-%d %H:%M")
    ops, rt_ops = [], []
    for pid, amp, run_s, new_fault in rows:
        ops.append(pymongo.UpdateOne({"pump": pid, "t": t},
                                     {"$inc": {"sum": amp, "n": 1, "run_s": run_s}, "$max": {"max": amp},
                                      "$setOnInsert": {"at": b.astimezone(timezone.utc).replace(tzinfo=None),
                                                       "d": b.strftime("%Y-%m-%d")}},
                                     upsert=True))
        if run_s > 0:
            rt_ops.append(pymongo.UpdateOne({"_id": pid}, {"$inc": {"total_s": run_s}}, upsert=True))
        if new_fault and not (new_fault == "lo" and CT_PUMPS[pid]["site_key"] == "UNDERGROUND"):
            ct_alert(pid, new_fault, amp, now_ts)  # สระใต้ดินกระแสต่ำ: รอให้ต่ำค้างก่อน (ดู _on_ct)
    if ops:
        db.pump_ct.bulk_write(ops, ordered=False)
    if rt_ops:
        db.pump_runtime.bulk_write(rt_ops, ordered=False)

# EMQX Cloud Serverless รับได้ไม่เกิน 10 subscription ต่อ client (เกินจะถูกทิ้งเงียบ ๆ) จึงรวมด้วย wildcard
MQTT_MAX_SUBS = 10
MQTT_WILDCARD_SUBS = [
    "esp8266/servo/#",   # esp8266/servo + esp8266/servo/status
    "Water alarm/#",     # Water alarm + Water alarm/status/<บอร์ด>
    "WaterAlarm/#",      # WaterAlarm/diag/#, WaterAlarm/rssi/#, WaterAlarm/ct/#
    "esp32/fire/#",      # esp32/fire/status
]

def mqtt_subscriptions(cfg):
    """รายการ topic ที่ subscribe: wildcard ข้างบน + topic จากการตั้งค่าที่ wildcard ยังไม่ครอบ (ไม่ซ้ำ ไม่เกิน 10)"""
    subs = list(MQTT_WILDCARD_SUBS)
    for key in ("topic_servo_cmd", "topic_servo_status", "topic_water", "topic_check_clients",
                "topic_fire", "topic_fire_relay", "topic_fire_status"):
        t = cfg.get(key)
        if t and not any(mqtt.topic_matches_sub(w, t) for w in subs):
            subs.append(t)
    return subs[:MQTT_MAX_SUBS]

SERVO_AUTO_LOCK_SECONDS = 60 * 60  # เปิดค้างครบ 1 ชั่วโมง ให้สั่งล็อกอัตโนมัติ

class CentralIoTManager:
    def __init__(self):
        self.lock = threading.Lock()
        self.servo_open_since = None   # เวลา (epoch) ที่ลิ้นชักเริ่มเปิด ใช้นับเวลาล็อกอัตโนมัติ
        self.servo_cmd_topic = "esp8266/servo"
        self.fire_status_topic = "esp32/fire/status"
        self.fire_client_id = "ESP32_LINE_RESET_Client"
        self.connected = False
        self.last_connect_err = ""
        self.client = None
        self.stopped = False   # True = ตัวนี้ถูกแทนด้วยตัวใหม่แล้ว ห้ามต่อ MQTT/บันทึกอีก
        self.servo_status = "DOWN"
        self.servo_last_update = "--:--:--"
        self.servo_logs = []
        self.water_status = {
            "A": "NORMAL", "B": "NORMAL", "C": "NORMAL", "D": "NORMAL", "UNDERGROUND": "NORMAL"
        }
        self.water_online = {
            "A": True, "B": True, "C": True, "D": True, "UNDERGROUND": True
        }
        self.water_last_msg = "พร้อมทำงาน (Ready)"
        # ข้อมูลวินิจฉัยการเชื่อมต่อต่อบอร์ด (สาเหตุหลุดล่าสุด, เวลาออฟไลน์, RSSI)
        self.water_diag = {k: {
            "offline_since": None, "last_offline": None, "last_online": None,
            "cause": "", "category": "", "cause_at": None, "cause_retained": False, "diag_raw": "",
            "heap": None, "version": "", "rssi": None, "rssi_at": None, "rssi_retained": False,
        } for k in WATER_BOARD_KEYS}
        self.fire_status = "CLEAR"
        self.fire_location = "- (ระบบปกติ)"
        self.fire_dev_state = "UNKNOWN"   # สถานะที่ ESP32 รายงาน: ONLINE / OFFLINE
        self.fire_dev_last = 0.0          # เวลาที่ได้รับ heartbeat ล่าสุด (epoch)
        self.fire_dev_client = ""         # client_id ที่ ESP32 แจ้งมา
        self.fire_zones = {
            "A": "NORMAL", "B": "NORMAL", "C": "NORMAL", "D": "NORMAL",
            "CLUB": "NORMAL", "LIBRARY": "NORMAL", "ST": "NORMAL", "UNKNOWN": "NORMAL"
        }
        self.raw_mqtt_feed = []
        self.ct_live = {}          # รหัสปั๊ม -> {"amp": แอมป์ล่าสุด, "ts": epoch ที่ได้รับ}
        self.ct_fault_state = {}   # รหัสปั๊ม -> สถานะผิดปกติล่าสุด ('lo'/'hi'/None) ใช้บันทึกเหตุเฉพาะตอนเริ่มผิดปกติ
        self.ct_lo_since = {}      # รหัสปั๊มสระใต้ดิน -> epoch ที่เริ่มกระแสต่ำ (ยังไม่ส่ง LINE)

    def handle_ct(self, topic, msg, retained=False):
        """WaterAlarm/ct/<บอร์ด> : {"ct1": A, "ct2": A} -> ค่าสด + บันทึกลง MongoDB"""
        key = ct_board_key(topic[len(CT_TOPIC_PREFIX):])
        if not key or retained:
            return  # ไม่รู้จักบอร์ด หรือเป็นค่าค้าง (retained) ที่ไม่ใช่ค่าปัจจุบัน
        try:
            data = json.loads(msg)
        except ValueError:
            return
        if not isinstance(data, dict):
            return
        site = next(s for s in CT_SITES if s[0] == key)
        now_ts = time.time()
        rows, lo_held = [], []
        with self.lock:
            for ch, pid in ((1, site[3]), (2, site[4])):
                v = data.get(f"ct{ch}")
                if isinstance(v, bool) or not isinstance(v, (int, float)) or not (0 <= v < 100):
                    continue
                prev = self.ct_live.get(pid)
                run_s = min(now_ts - prev["ts"], CT_MAX_GAP_SEC) if prev and prev["amp"] > CT_RUN_AMP else 0.0
                self.ct_live[pid] = {"amp": float(v), "ts": now_ts}
                fault = ct_fault(pid, float(v))
                new_fault = fault if fault and self.ct_fault_state.get(pid) != fault else None
                self.ct_fault_state[pid] = fault
                rows.append((pid, float(v), run_s, new_fault))
                if key == "UNDERGROUND":
                    # กระแสต่ำต้องค้างต่อเนื่อง CT_LO_HOLD_SEC ขณะปั๊มเดิน จึงส่ง LINE ครั้งเดียวต่อรอบ
                    if fault != "lo":
                        self.ct_lo_since.pop(pid, None)
                    elif new_fault == "lo":
                        self.ct_lo_since[pid] = now_ts
                    elif pid in self.ct_lo_since and now_ts - self.ct_lo_since[pid] >= CT_LO_HOLD_SEC:
                        del self.ct_lo_since[pid]
                        lo_held.append((pid, float(v)))
        if rows:
            ct_store(rows, now_ts)
        for pid, amp in lo_held:
            ct_alert(pid, "lo", amp, now_ts)

    def add_feed(self, topic, msg):
        now_s = get_now_str("%Y-%m-%d %H:%M:%S")
        with self.lock:
            self.raw_mqtt_feed.insert(0, {"datetime": now_s, "topic": topic, "message": msg})
            if len(self.raw_mqtt_feed) > 150:
                self.raw_mqtt_feed.pop()

    def handle_fire_device_status(self, msg):
        """ESP32 ส่งสถานะ JSON เช่น {"client":"ESP32_LINE_RESET_Client","state":"ONLINE"}; รับเฉพาะ client_id ที่ตั้งไว้"""
        try:
            data = json.loads(msg)
            client = str(data.get("client", ""))
            state = str(data.get("state", "")).upper()
        except Exception:
            return  # ข้อความที่อ่านไม่ได้ ไม่นับ
        if client != self.fire_client_id or state not in ("ONLINE", "OFFLINE"):
            return
        with self.lock:
            prev = self.fire_dev_state
            self.fire_dev_state = state
            self.fire_dev_client = client
            self.fire_dev_last = time.time()
        if prev != state:
            self.log_to_db("FIRE_DEVICE", client, state, msg)

    def fire_device_online(self, max_age=90):
        """ออนไลน์ = MQTT เชื่อมต่ออยู่ + ESP32 แจ้ง ONLINE + heartbeat ล่าสุดไม่เกิน max_age วินาที"""
        with self.lock:
            fresh = (time.time() - self.fire_dev_last) <= max_age
            return bool(self.connected and self.fire_dev_state == "ONLINE" and fresh)

    def log_to_db(self, system_name, location, status, raw_msg=""):
        try:
            db.iot_logs.insert_one({
                "datetime": get_now_str("%Y-%m-%d %H:%M:%S"),
                "system": system_name,
                "location": location,
                "status": status,
                "raw": raw_msg
            })
        except Exception:
            pass

    def seed_water_diag_from_db(self):
        """โหลดสาเหตุล่าสุดและเวลาหลุด/ต่อล่าสุดจาก iot_logs (กันข้อมูลหายเมื่อแอปรีสตาร์ท)"""
        try:
            for k in WATER_BOARD_KEYS:
                d = db.iot_logs.find_one({"system": "WATER_DIAG", "location": k}, {"_id": 0}, sort=[("datetime", -1)])
                conn = db.iot_logs.find_one({"system": "WATER_CONN", "location": k}, {"_id": 0}, sort=[("datetime", -1)])
                with self.lock:
                    w = self.water_diag[k]
                    if d:
                        info = parse_water_diag(d.get("raw", ""))
                        w.update({"cause": info["cause"], "category": info["category"], "cause_at": d.get("datetime"),
                                  "diag_raw": d.get("raw", ""), "heap": info["heap"], "version": info["version"]})
                    if conn:
                        if conn.get("status") == "OFFLINE":
                            self.water_online[k] = False  # สถานะล่าสุดที่ทราบก่อนแอปรีสตาร์ท
                            w["offline_since"] = conn.get("datetime")
                            w["last_offline"] = conn.get("datetime")
                        else:
                            w["last_online"] = conn.get("datetime")
                            off = db.iot_logs.find_one({"system": "WATER_CONN", "location": k, "status": "OFFLINE"},
                                                       {"_id": 0, "datetime": 1}, sort=[("datetime", -1)])
                            w["last_offline"] = off.get("datetime") if off else None
        except Exception:
            pass

    def set_water_online(self, key, online, raw_msg=""):
        """อัปเดตสถานะออนไลน์ของบอร์ด และบันทึกเวลาที่หลุด/กลับมา (บันทึก log เฉพาะตอนสถานะเปลี่ยน)"""
        now_s = get_now_str("%Y-%m-%d %H:%M:%S")
        with self.lock:
            prev = self.water_online.get(key, True)
            self.water_online[key] = online
            w = self.water_diag[key]
            changed = prev != online or (not online and not w["offline_since"])
            if online and changed:
                w["offline_since"] = None
                w["last_online"] = now_s
            elif not online and changed:
                w["offline_since"] = now_s
                w["last_offline"] = now_s
        if changed:
            self.log_to_db("WATER_CONN", key, "ONLINE" if online else "OFFLINE", raw_msg)

    def handle_water_diag(self, topic, msg, retained=False):
        """WaterAlarm/diag/<บอร์ด> และ WaterAlarm/rssi/<บอร์ด>"""
        is_diag = topic.startswith(WATER_DIAG_TOPIC_PREFIX)
        board = topic[len(WATER_DIAG_TOPIC_PREFIX if is_diag else WATER_RSSI_TOPIC_PREFIX):]
        key = water_board_key(board)
        if not key or not msg:
            return
        now_s = get_now_str("%Y-%m-%d %H:%M:%S")
        if not is_diag:
            try:
                rssi = int(float(msg))
            except ValueError:
                return
            with self.lock:
                self.water_diag[key].update({"rssi": rssi, "rssi_at": now_s, "rssi_retained": retained})
            return
        info = parse_water_diag(msg)
        with self.lock:
            w = self.water_diag[key]
            is_new = msg != w["diag_raw"]
            if is_new or not w["cause_at"]:
                w.update({"cause": info["cause"], "category": info["category"], "cause_at": now_s,
                          "cause_retained": retained, "diag_raw": msg, "heap": info["heap"], "version": info["version"]})
            if info["rssi_now"] is not None and (w["rssi"] is None or not retained):
                w.update({"rssi": info["rssi_now"], "rssi_at": now_s, "rssi_retained": retained})
        if is_new:
            # retained ที่ได้ซ้ำหลังแอปเชื่อมต่อใหม่จะตรงกับ log ล่าสุด -> ไม่บันทึกซ้ำ
            last = db.iot_logs.find_one({"system": "WATER_DIAG", "location": key}, {"_id": 0, "raw": 1}, sort=[("datetime", -1)])
            if not last or last.get("raw") != msg:
                self.log_to_db("WATER_DIAG", key, info["category"], msg)

    def handle_message(self, topic, payload_str, retained=False):
        msg = payload_str.strip()
        msg_up = msg.upper()
        t_low = topic.lower()
        if topic.startswith(CT_TOPIC_PREFIX):
            # ค่า CT มาทุก ~5 วินาทีจาก 6 บอร์ด ไม่ใส่ใน MQTT Live (8.4) เพื่อไม่ให้ดันข้อความอื่นตกรายการ
            self.handle_ct(topic, msg, retained)
            return
        self.add_feed(topic, msg)

        if topic.startswith(WATER_DIAG_TOPIC_PREFIX) or topic.startswith(WATER_RSSI_TOPIC_PREFIX):
            self.handle_water_diag(topic, msg, retained)
            return

        if topic in ["esp8266/servo", "esp8266/servo/status"]:
            if msg_up in ["UP", "DOWN"]:
                with self.lock:
                    if msg_up == "UP" and self.servo_status != "UP":
                        self.servo_open_since = time.time()   # เพิ่งเปิด -> เริ่มนับ
                    elif msg_up == "DOWN":
                        self.servo_open_since = None          # ล็อกแล้ว -> หยุดนับ
                    self.servo_status = msg_up
                    self.servo_last_update = get_now_str("%H:%M:%S")
                if topic == "esp8266/servo/status":
                    self.log_to_db("SERVO", "Drawer Servo D4", msg_up, msg)
            return

        if t_low == "water alarm" or t_low.startswith("water alarm/status/"):
            with self.lock:
                self.water_last_msg = msg
            if t_low.startswith("water alarm/status/"):
                sub = topic.split("/")[-1].upper()
                key = "UNDERGROUND" if "UNDERGROUND" in sub else sub.replace("TRANSFERPUMP", "").strip()
                if key in self.water_status and msg_up in ["ALARM", "NORMAL"]:
                    # ไม่ใช้ข้อความ Alarm/Normal ตัดสินว่าออนไลน์ (อาจเป็นค่า retained ค้างจากก่อนบอร์ดหลุด)
                    with self.lock:
                        prev = self.water_status[key]
                        self.water_status[key] = msg_up
                    if prev != msg_up:
                        self.log_to_db("WATER", key, msg_up, msg)
                return

            if msg_up == "CHECKCLIENTS" or "CHECK ALARM" in msg_up:
                return

            pumps_map = [
                ("TRANSFERPUMPA", "A"), ("TRANSFERPUMPB", "B"),
                ("TRANSFERPUMPC", "C"), ("TRANSFERPUMPD", "D"),
                ("UNDERGROUND PUMP", "UNDERGROUND")
            ]
            for prefix, k in pumps_map:
                if prefix in msg_up:
                    # ออนไลน์/ออฟไลน์ตัดสินจากข้อความ "<บอร์ด> Online" / "<บอร์ด> Offline" (LWT) เท่านั้น
                    if "OFFLINE" in msg_up:
                        self.set_water_online(k, False, msg)
                    elif "ONLINE" in msg_up:
                        self.set_water_online(k, True, msg)
                    if "OFFLINE" not in msg_up and "ONLINE" not in msg_up:  # Alarm / Normal (flow เดิม)
                        with self.lock:
                            new_st = "NORMAL" if "NORMAL" in msg_up else "ALARM"
                            prev = self.water_status.get(k, "NORMAL")
                            self.water_status[k] = new_st
                            if prev != new_st:
                                self.log_to_db("WATER", k, new_st, msg)
                    break
            return

        if t_low == self.fire_status_topic.lower():
            self.handle_fire_device_status(msg)
            return

        if t_low in ["firealarm", "fire_alarm"] or "firealarm" in t_low:
            if any(w in msg_up for w in ["RESET", "CLEAR", "NORMAL"]) or "สถานะปกติ" in msg:
                with self.lock:
                    self.fire_status = "CLEAR"
                    self.fire_location = "- (ระบบปกติ)"
                    for zk in self.fire_zones:
                        self.fire_zones[zk] = "NORMAL"
                self.log_to_db("FIRE", msg, "CLEAR", msg)
            else:
                with self.lock:
                    self.fire_status = "ALERT"
                    self.fire_location = msg
                    matched = False
                    if any(x in msg_up for x in ["อาคาร A", "BUILDING A", "BLDGA"]):
                        self.fire_zones["A"] = "ALERT"; matched = True
                    if any(x in msg_up for x in ["อาคาร B", "BUILDING B", "BLDGB"]):
                        self.fire_zones["B"] = "ALERT"; matched = True
                    if any(x in msg_up for x in ["อาคาร C", "BUILDING C", "BLDGC"]):
                        self.fire_zones["C"] = "ALERT"; matched = True
                    if any(x in msg_up for x in ["อาคาร D", "BUILDING D", "BLDGD"]):
                        self.fire_zones["D"] = "ALERT"; matched = True
                    if "สโมสร" in msg or "CLUB" in msg_up or "PAVILION" in msg_up:
                        self.fire_zones["CLUB"] = "ALERT"; matched = True
                    if "ห้องสมุด" in msg or "LIBRARY" in msg_up:
                        self.fire_zones["LIBRARY"] = "ALERT"; matched = True
                    if "ST" in msg_up or "บันไดหนีไฟ" in msg:
                        self.fire_zones["ST"] = "ALERT"; matched = True
                    if not matched:
                        self.fire_zones["UNKNOWN"] = "ALERT"
                self.log_to_db("FIRE", msg, "ALERT", msg)

    def connect(self):
        if self.stopped:
            return False
        if mqtt is None:
            self.last_connect_err = "ยังไม่ได้ติดตั้ง paho-mqtt"
            return False
        cfg = get_iot_config()
        self.servo_cmd_topic = cfg["topic_servo_cmd"]
        self.fire_status_topic = cfg.get("topic_fire_status", "esp32/fire/status")
        self.fire_client_id = cfg.get("fire_client_id", "ESP32_LINE_RESET_Client")
        try:
            if self.client:
                try:
                    self.client.loop_stop()
                    self.client.disconnect()
                except Exception:
                    pass

            cid = f"KaveAdminPortal_{secrets.token_hex(4)}"
            try:
                client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION1, client_id=cid)
            except AttributeError:
                client = mqtt.Client(client_id=cid)

            client.username_pw_set(cfg["mqtt_user"], cfg["mqtt_pass"])
            client.tls_set(cert_reqs=ssl.CERT_NONE)
            client.tls_insecure_set(True)

            def on_connect(c, userdata, flags, rc):
                if rc == 0:
                    self.connected = True
                    self.last_connect_err = ""
                    c.subscribe([(t, 0) for t in mqtt_subscriptions(cfg)])
                else:
                    self.connected = False
                    self.last_connect_err = f"MQTT rc={rc}"

            def on_disconnect(c, userdata, rc):
                self.connected = False

            def on_message(c, userdata, msg):
                if self.stopped:
                    return  # ตัวเก่าที่ถูกแทนแล้ว ไม่ต้องบันทึกซ้ำ
                try:
                    payload = msg.payload.decode("utf-8", errors="ignore")
                    self.handle_message(msg.topic, payload, bool(getattr(msg, "retain", False)))
                except Exception:
                    pass

            client.on_connect = on_connect
            client.on_disconnect = on_disconnect
            client.on_message = on_message

            client.connect_async(cfg["mqtt_server"], int(cfg["mqtt_port"]), keepalive=30)
            client.loop_start()
            self.client = client
            return True
        except Exception as e:
            self.connected = False
            self.last_connect_err = str(e)
            return False

    def _auto_lock_loop(self):
        """ตรวจทุก 15 วินาที: ถ้าลิ้นชักเปิดค้างครบเวลาที่กำหนดและออนไลน์อยู่ ให้ส่งคำสั่ง DOWN (ล็อก) อัตโนมัติ"""
        while not self.stopped:
            time.sleep(15)
            try:
                with self.lock:
                    due = (self.servo_status == "UP" and self.servo_open_since is not None
                           and time.time() - self.servo_open_since >= SERVO_AUTO_LOCK_SECONDS)
                if not due or not self.connected:
                    continue  # ยังไม่ครบเวลา หรือออฟไลน์อยู่ (จะลองใหม่รอบถัดไป)
                if self.publish(self.servo_cmd_topic, "DOWN"):  # publish จะอัปเดตสถานะเป็น DOWN เอง
                    self.log_to_db("SERVO", "Auto Lock", "DOWN",
                                   f"AUTO-LOCK: เปิดค้างเกิน {SERVO_AUTO_LOCK_SECONDS // 60} นาที ระบบสั่งล็อกอัตโนมัติ")
            except Exception:
                pass

    def publish(self, topic, payload, retain=False):
        if self.stopped:
            return False
        if not self.client or not self.connected:
            self.connect()
            time.sleep(0.5)
        if self.client:
            try:
                self.client.publish(topic, str(payload), retain=retain)
                self.handle_message(topic, str(payload))
                return True
            except Exception as e:
                self.last_connect_err = str(e)
                return False
        return False

# =====================================================================
#  ตารางกะช่าง + แจ้งเตือนการส่งผลตรวจเข้า LINE กลุ่ม (ทำงานเบื้องหลัง)
# =====================================================================
# ตรรกะทั้งหมดอยู่ใน shift_alerts.py เพื่อให้ GitHub Actions (shift_alert_job.py) ใช้ตรวจแทนได้ตอนแอปหลับ
# หมายเหตุ: เธรดนี้เริ่มครั้งเดียวต่อการบูตแอป แก้โค้ดส่วนนี้แล้วต้อง Reboot แอปจึงจะมีผล
import shift_alerts
import tuya_breaker
import roster_excel
import pump_idle_alerts
from shift_alerts import SHIFT_WINDOWS, WEEKDAY_TH, notify_shift_alert, send_line_message_obj

def get_roster_on(date_str):
    """ตารางกะที่ใช้ได้ ณ วันที่กำหนด (ดู shift_alerts.get_roster_on)"""
    return shift_alerts.get_roster_on(db, date_str)

def on_duty_techs(shift_key, date_str, weekday):
    """ช่างที่อยู่กะนี้ในวันนั้น (ดู shift_alerts.on_duty_techs)"""
    return shift_alerts.on_duty_techs(db, shift_key, date_str, weekday)

def shift_alert_loop(token, group_id, mgr, tuya_cfg=None):
    while not mgr.stopped:  # หยุดเมื่อ manager ตัวนี้ถูกแทนด้วยตัวใหม่ กันแจ้งเตือนซ้ำ
        time.sleep(30)
        try:
            shift_alerts.run_shift_checks(db, get_now_th(), token, group_id, source="app")
        except Exception:
            pass
        try:  # ตรวจเวลาเปิด/ปิดเบรกเกอร์ (10:05 / 22:26)
            tuya_breaker.run_breaker_checks(db, get_now_th(), tuya_cfg, token, group_id, source="app")
        except Exception:
            pass
        try:  # ปั๊ม Transfer อาคาร A-D ไม่เดินเลยครบ 1 ชม. -> แจ้งกลุ่ม + ช่างกะนั้น
            pump_idle_alerts.run_pump_idle_checks(db, get_now_th(), token, group_id, source="app")
        except Exception:
            pass

def _shutdown_old_iot_managers():
    """ปิดตัวรับ MQTT ตัวเก่าที่ยังค้างใน memory (รวมรุ่นก่อนที่ไม่มี stopped) ไม่ให้รับ/บันทึกข้อความซ้ำ"""
    for old in [o for o in gc.get_objects() if type(o).__name__ == "CentralIoTManager"]:
        try:
            old.stopped = True
            # แทนเมธอดบนตัวเก่า กันเธรดเดิมของรุ่นก่อนต่อ MQTT ใหม่หรือบันทึกลง DB อีก
            old.connect = lambda *a, **k: False
            old.publish = lambda *a, **k: False
            old.handle_message = lambda *a, **k: None
            c, old.client, old.connected = old.client, None, False
            if c:
                c.loop_stop()
                c.disconnect()
        except Exception:
            pass

@st.cache_resource
def get_iot_manager(schema_version=""):
    # schema_version เปลี่ยนเมื่อโครงสร้างคลาสเปลี่ยน -> Streamlit สร้าง instance ใหม่ ไม่ใช้ของเก่าที่ค้างใน memory
    # st.cache_resource ไม่ปิดตัวเก่าให้ ถ้าไม่ปิดเองจะมีตัวรับ 2 ตัว และ iot_logs จะมีแถวซ้ำ
    _shutdown_old_iot_managers()

    mgr = CentralIoTManager()
    mgr.seed_water_diag_from_db()
    mgr.connect()
    threading.Thread(target=mgr._auto_lock_loop, name="servo-auto-lock", daemon=True).start()
    _shift_cfg = get_iot_config()
    threading.Thread(target=shift_alert_loop, args=(_shift_cfg["line_token"], _shift_cfg["line_group_id"], mgr, get_tuya_config()),
                     name="shift-alert", daemon=True).start()
    return mgr

iot_mgr = get_iot_manager("water-diag-v1+ct-v1+breaker-v1")

# =====================================================================
def compress_image_to_base64(uploaded_file, max_size=(800, 800), quality=80):
    if uploaded_file is None:
        return None
    try:
        uploaded_file.seek(0)
        img = Image.open(uploaded_file)
        img.draft("RGB", (max_size[0] * 2, max_size[1] * 2))
        img = ImageOps.exif_transpose(img)
        if img.mode != "RGB":
            img = img.convert("RGB")
        img.thumbnail(max_size, Image.Resampling.BILINEAR)
        buffer = io.BytesIO()
        img.save(buffer, format="JPEG", quality=quality)
        return base64.b64encode(buffer.getvalue()).decode("utf-8")
    except Exception:
        uploaded_file.seek(0)
        return base64.b64encode(uploaded_file.read()).decode("utf-8")

def b64_to_bytes(img_base64):
    if not img_base64:
        return None
    try:
        return base64.b64decode(img_base64)
    except Exception:
        return None

@st.cache_resource(ttl=600, show_spinner=False)
def get_image_store():
    store = {}
    for d in db.items.find({"image": {"$nin": [None, ""]}}, {"_id": 0, "id": 1, "image": 1}):
        b = b64_to_bytes(d.get("image"))
        if b:
            store[int(d["id"])] = b
    return store

def get_item_image(item_id):
    return get_image_store().get(int(item_id))

@st.cache_data(ttl=600, max_entries=400, show_spinner=False)
def get_item_thumb(item_id):
    """รูปย่อ ~480px สำหรับหน้าตรวจของช่าง (รูปต้นฉบับใหญ่ทำให้ทุกรายการหน่วงเมื่อกางดู)"""
    raw_b = get_item_image(item_id)
    if not raw_b:
        return None
    try:
        im = Image.open(io.BytesIO(raw_b))
        im.draft("RGB", (960, 960))
        im = ImageOps.exif_transpose(im).convert("RGB")
        im.thumbnail((480, 480), Image.Resampling.BILINEAR)
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=80)
        return buf.getvalue()
    except Exception:
        return raw_b

@st.cache_data(ttl=30, show_spinner=False)
def get_items_df():
    df = pd.DataFrame(list(db.items.find({}, {"_id": 0, "image": 0})))
    if not df.empty:
        df['quantity'] = pd.to_numeric(df['quantity'], errors='coerce').fillna(0).astype(int)
        df['orig_quantity'] = pd.to_numeric(df.get('orig_quantity', df['quantity']), errors='coerce').fillna(0).astype(int)
        df['alert_zero'] = pd.to_numeric(df.get('alert_zero', 0), errors='coerce').fillna(0).astype(int)
        df['note'] = df['note'].fillna("") if 'note' in df.columns else ""
    return df

@st.cache_data(ttl=120, show_spinner=False)
def get_display_name_map():
    return {d["username"]: (d.get("display_name") or "") for d in db.user_profiles.find({}, {"_id": 0, "username": 1, "display_name": 1})}

def get_display_name(username):
    if not username:
        return ""
    return get_display_name_map().get(username) or username

@st.cache_data(ttl=60, show_spinner=False)
def get_tech_users_df():
    return pd.DataFrame(list(db.tech_users.find({}, {"_id": 0})))

@st.cache_data(ttl=15, show_spinner=False)
def get_active_borrows():
    return list(db.transactions.find({"status": "กำลังยืม"}, {"_id": 0, "borrower_image": 0, "return_image": 0}).sort("id", -1))

@st.cache_data(ttl=15, show_spinner=False)
def get_pending_reqs():
    return list(db.requisition_requests.find({"status": "รออนุมัติ"}, {"_id": 0}).sort("id", -1))

@st.cache_data(ttl=15, show_spinner=False)
def get_inspection_count(category, today_str):
    # ใช้ช่วงสตริงแทน $regex เพื่อให้ใช้ index (category, inspection_date) ได้
    # วันรอบตรวจ = 01:00 ถึง 00:59 ของวันถัดไป (กะดึกตรวจหลังเที่ยงคืนยังนับเป็นรอบของวันที่เริ่มกะ)
    next_day = (datetime.strptime(today_str, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
    return db.inspections.count_documents({"category": category,
                                           "inspection_date": {"$gte": f"{today_str} 01:00:00", "$lt": f"{next_day} 01:00:00"}})

@st.cache_data(ttl=30, show_spinner=False)
def get_tx_history(limit=5000):
    return list(db.transactions.find({}, {"_id": 0, "borrower_image": 0, "return_image": 0}).sort("id", -1).limit(limit))

@st.cache_data(ttl=30, show_spinner=False)
def build_tx_history_df():
    """ตารางประวัติยืม-คืนพร้อมใช้ (แคช 30 วินาที) ไม่ต้องสร้างใหม่ทุกครั้งที่หน้ารีรัน"""
    _items = get_items_df()
    _names = dict(zip(_items["id"], _items["name"])) if not _items.empty else {}
    return pd.DataFrame([{
        "รหัส": t["id"],
        "ชื่ออุปกรณ์": _names.get(t["item_id"], "Unknown"),
        "จำนวน": t.get("quantity", 1),
        "ผู้ยืม": t.get("borrower_name"),
        "ผู้ให้ยืม": get_display_name(t.get("giver_name")),
        "ผู้รับคืน": get_display_name(t.get("receiver_name")),
        "วันที่ยืม": t.get("borrow_date"),
        "วันที่คืน": t.get("return_date"),
        "สถานะ": t.get("status"),
    } for t in get_tx_history()])

@st.cache_data(ttl=600, max_entries=300, show_spinner=False)
def get_tx_image(tx_id):
    d = db.transactions.find_one({"id": tx_id}, {"_id": 0, "borrower_image": 1})
    return b64_to_bytes(d.get("borrower_image")) if d else None

@st.cache_data(ttl=30, show_spinner=False)
def get_inspections_list(limit=1000):
    return list(db.inspections.find({}, {"_id": 0, "photos": 0}).sort("id", -1).limit(limit))

def get_recent_reductions(inspections, days=7):
    """คืนรายการอุปกรณ์ที่ถูกปรับลดจำนวนจากการตรวจเช็ค/แก้ไขในช่วง N วันล่าสุด (ช่าง + สระว่ายน้ำ) เรียงใหม่สุดก่อน"""
    rows = []
    cutoff = pd.Timestamp(get_now_str("%Y-%m-%d %H:%M:%S")) - pd.Timedelta(days=days)
    for rec in inspections:  # inspections เรียงใหม่สุดก่อนอยู่แล้ว
        cat = rec.get("category")
        if cat not in ("อุปกรณ์ช่าง", "อุปกรณ์สระว่ายน้ำ"):
            continue
        when = pd.to_datetime(rec.get("inspection_date"), errors="coerce")
        if pd.isna(when) or when < cutoff:
            continue
        found = []
        if isinstance(rec.get("changes"), list):
            for c in rec["changes"]:
                try:
                    if int(c["new_qty"]) < int(c["old_qty"]):
                        found.append((c.get("name", "-"), int(c["old_qty"]), int(c["new_qty"]), c.get("reason", "")))
                except (KeyError, TypeError, ValueError):
                    continue
        else:
            # ข้อมูลเก่าที่ยังไม่มีฟิลด์ changes: ดึงจากข้อความ "ชื่อ: ปรับจาก X เหลือ Y" (เฉพาะสระว่ายน้ำ)
            txt = str(rec.get("details", "")).split("|")[-1].replace("การเปลี่ยนแปลง:", "")
            for part in txt.split(", "):
                m = re.match(r"^\s*(.*?):\s*ปรับจาก (\d+) เหลือ (\d+)\s*$", part)
                if m and int(m.group(3)) < int(m.group(2)):
                    found.append((m.group(1).strip(), int(m.group(2)), int(m.group(3)), "ปรับจำนวน"))
        for name, old_q, new_q, reason in found:
            rows.append({
                "วันที่ตรวจ": when.strftime("%d/%m/%Y %H:%M"), "อุปกรณ์": name, "หมวดหมู่": cat,
                "จำนวนเดิม": old_q, "จำนวนใหม่": new_q, "ลดลง": old_q - new_q,
                "สาเหตุ": reason or "ปรับจำนวน", "ผู้ตรวจ": get_display_name(rec.get("tech_name", "-")),
            })
    return rows

@st.cache_data(ttl=60, show_spinner=False)
def get_recent_reductions_cached(days=7):
    return get_recent_reductions(get_inspections_list(), days=days)

@st.cache_data(ttl=8, show_spinner=False)
def _shift_alert_rows():
    """แถวตาราง 8.5 (สถานะสดของวันนี้ + บันทึก 15 รายการล่าสุด) แคชร่วมทุกเซสชัน 8 วินาที
    เดิมทุกแท็บที่เปิดอยู่ยิงหลาย query ทุก 10 วินาที; ล้างแคชทันทีเมื่อมีผลตรวจใหม่ (clear_inspection_cache)"""
    _status_th = {"alerted": "🔔 แจ้งเตือนแล้ว", "ok": "✅ ส่งผลตรวจแล้ว", "no_duty": "⏸️ ไม่มีช่างประจำ",
                  "send_failed": "❌ ส่งไลน์ไม่สำเร็จ", "skipped_late": "⏭️ ข้าม (เกินเวลา)",
                  "checking": "⏳ กำลังตรวจ / ค้าง"}
    _now_h = get_now_th()
    _today_h = shift_alerts.inspection_day(_now_h)  # 00:00-00:59 ยังแสดงช่วงของเมื่อวาน (กะดึก)
    _now_hs = _now_h.strftime("%Y-%m-%d %H:%M:%S")
    _logged = {d.get("key") for d in db.shift_alert_log.find({"date": _today_h}, {"_id": 0, "key": 1})}
    _live_rows = []
    # สถานะสดของช่วงวันนี้ที่ยังไม่มีบันทึก (ยังไม่ปิดช่วง หรือรอรอบตรวจถัดไป)
    for _k, (_lbl, _s_hm, _e_hm) in SHIFT_WINDOWS.items():
        if f"{_today_h}|{_k}" in _logged:
            continue
        _w_start, _w_end = shift_alerts.window_bounds(_today_h, _s_hm, _e_hm)
        if _now_hs < _w_start:
            _live_st, _live_detail = "🕒 ยังไม่ถึงช่วง", f"เริ่มส่งผลตรวจได้ {_s_hm} น."
        else:
            _insp = list(db.inspections.find({"inspection_date": {"$gte": _w_start, "$lte": _w_end}},
                                             {"_id": 0, "inspection_date": 1}).sort("inspection_date", -1).limit(1))
            _n = db.inspections.count_documents({"inspection_date": {"$gte": _w_start, "$lte": _w_end}}) if _insp else 0
            _closed = _now_hs > _w_end
            if _insp:
                _live_st = "✅ ส่งผลตรวจแล้ว"
                _live_detail = f"{_n} รายการ ล่าสุด {str(_insp[0]['inspection_date'])[11:16]} น."
            else:
                _live_st = "⏳ ยังไม่มีผลตรวจ"
                _live_detail = f"ช่วงส่งผล {_s_hm}-{_e_hm} น."
            _live_detail += " · ปิดช่วงแล้ว รอระบบตรวจบันทึก" if _closed else " · ยังไม่ปิดช่วง (ยังไม่บันทึก)"
        _live_rows.append({"วันที่": _today_h, "กะ": _lbl, "สถานะ": _live_st, "รายละเอียด": _live_detail, "ตรวจเมื่อ": "สด"})
    _log_rows = list(db.shift_alert_log.find({}, {"_id": 0}).sort("at", -1).limit(15))
    _hist_rows = [{"วันที่": r.get("date"), "กะ": SHIFT_WINDOWS.get(r.get("shift"), (r.get("shift"),))[0],
                   "สถานะ": _status_th.get(r.get("status"), r.get("status")),
                   "รายละเอียด": r.get("detail", ""), "ตรวจเมื่อ": r.get("at", "")} for r in _log_rows]
    return list(reversed(_live_rows)) + _hist_rows

@st.cache_data(ttl=8, show_spinner=False)
def get_audit_rows(limit=500):
    return list(db.audit_logs.find({}, {"_id": 0}).sort("datetime", -1).limit(limit))

def clear_inspection_cache():
    _shift_alert_rows.clear()
    get_inspections_list.clear()
    get_recent_reductions_cached.clear()

@st.cache_data(ttl=600, max_entries=100, show_spinner=False)
def get_inspection_photos(insp_id):
    doc = db.inspections.find_one({"id": insp_id}, {"_id": 0, "photos": 1})
    raw = doc.get("photos") if doc else None
    if not raw or not str(raw).strip():
        return []
    return [b for b in (b64_to_bytes(p) for p in str(raw).split("|||")) if b]

@st.cache_data(ttl=30, show_spinner=False)
def get_req_history(limit=300):
    return list(db.requisition_requests.find({"status": {"$ne": "รออนุมัติ"}}, {"_id": 0}).sort("id", -1).limit(limit))

def clear_tx_cache():
    get_active_borrows.clear()
    get_tx_history.clear()
    build_tx_history_df.clear()

def _fetch_iot_logs(systems, limit, fields):
    q = {"system": systems[0]} if len(systems) == 1 else {"system": {"$in": list(systems)}}
    proj = {"_id": 0, **{f: 1 for f in fields}} if fields else {"_id": 0}
    return list(db.iot_logs.find(q, proj).sort("datetime", -1).limit(limit))

@st.cache_data(ttl=5, max_entries=20, show_spinner=False)
def _iot_logs_live(systems, limit, fields):
    return _fetch_iot_logs(systems, limit, fields)

@st.cache_data(ttl=30, max_entries=20, show_spinner=False)
def _iot_logs_hist(systems, limit, fields):
    return _fetch_iot_logs(systems, limit, fields)

def get_iot_logs(systems, limit, fields, ttl_tag="hist"):
    """อ่าน iot_logs ล่าสุดแบบมีแคชร่วมทุกเซสชัน (เดิม query ใหม่ทุกครั้งที่หน้า/ส่วนสดรัน)
    ttl_tag="live" = 5 วินาที (ตารางที่อัปเดตเองทุก 10 วินาที), "hist" = 30 วินาที (สถิติย้อนหลัง 5000 รายการ)"""
    fn = _iot_logs_live if ttl_tag == "live" else _iot_logs_hist
    return fn(tuple(systems), int(limit), tuple(fields) if fields else None)

def clear_req_cache():
    get_pending_reqs.clear()
    get_req_history.clear()

def refresh_items(images=False):
    get_items_df.clear()
    if images:
        get_image_store.clear()
        get_item_thumb.clear()

def done(msg, icon="✅"):
    st.session_state["_flash"] = (msg, icon)
    st.rerun()

def close_quick_edit():
    st.session_state.pop("quick_edit_id", None)
    st.session_state.items_tbl_ver = st.session_state.get("items_tbl_ver", 0) + 1

def nz(v):
    return "" if v is None or (isinstance(v, float) and pd.isna(v)) else str(v)

def parse_tech_txt_content(text_content):
    tech_list = []
    u, p = None, None
    for line in text_content.splitlines():
        line_s = line.strip()
        if not line_s:
            continue
        if "username" in line_s:
            m = re.search(r'["\']([^"\']+)["\']', line_s)
            if m:
                u = m.group(1)
        elif "password" in line_s:
            m = re.search(r'["\']([^"\']+)["\']', line_s)
            if m:
                p = m.group(1)
        if u and p:
            tech_list.append((u, p))
            u, p = None, None
    return tech_list

def esc(text):
    return _html.escape(str(text))

# =====================================================================
#  ALARM ANALYTICS DASHBOARD (Water Alarm / Fire Alarm) - กราฟ Chart.js
# =====================================================================
ALARM_BUCKET_COLORS = ["#ef4444", "#f59e0b", "#3b82f6", "#8b5cf6", "#10b981"]
WATER_ZONES = [("A", "Transferpump A"), ("B", "Transferpump B"), ("C", "Transferpump C"),
               ("D", "Transferpump D"), ("UG", "Pool Ug Pump")]
WATER_ZONE_NAME = dict(WATER_ZONES)
FIRE_ZONE_NAME = {
    "A": "อาคาร A", "B": "อาคาร B", "C": "อาคาร C", "D": "อาคาร D",
    "CLUB": "สโมสร / Pavilion", "LIBRARY": "ห้องสมุด", "ST": "บันไดหนีไฟ (ST Zone)", "UNKNOWN": "ไม่สามารถระบุโซนได้",
}
FIRE_BUCKETS = [("A", "อาคาร A"), ("B", "อาคาร B"), ("C", "อาคาร C"), ("D", "อาคาร D"), ("OTHER", "สโมสร/บันได/อื่นๆ")]
TH_MONTH_OPTS = ["ALL", "01", "02", "03", "04", "05", "06", "07", "08", "09", "10", "11", "12"]
TH_MONTH_NAME = {"ALL": "ทุกเดือน (All Months)", "01": "มกราคม", "02": "กุมภาพันธ์", "03": "มีนาคม", "04": "เมษายน",
                 "05": "พฤษภาคม", "06": "มิถุนายน", "07": "กรกฎาคม", "08": "สิงหาคม", "09": "กันยายน",
                 "10": "ตุลาคม", "11": "พฤศจิกายน", "12": "ธันวาคม"}

def norm_water_loc(raw_loc):
    """แปลงชื่อจุดตรวจน้ำจากหลายรูปแบบ (A / PUMP A / TransferpumpA / UNDERGROUND / PAVILION) ให้เป็น A,B,C,D,UG"""
    u = str(raw_loc).upper().strip()
    if any(k in u for k in ("UNDERGROUND", "PAVILION", "POOL")):
        return "UG"
    u = re.sub(r"TRANSFERPUMP|PUMP", "", u).strip()
    return u if u in ("A", "B", "C", "D") else (u or "-")

def classify_fire_zone(text):
    """จัดข้อความตำแหน่ง Fire Alarm เข้าโซน A,B,C,D,CLUB,LIBRARY,ST,UNKNOWN"""
    t = str(text)
    u = t.upper()
    for k in ("A", "B", "C", "D"):
        if f"อาคาร {k}" in t or f"BUILDING {k}" in u or f"BLDG{k}" in u:
            return k
    if "สโมสร" in t or "CLUB" in u or "PAVILION" in u:
        return "CLUB"
    if "ห้องสมุด" in t or "LIBRARY" in u:
        return "LIBRARY"
    if "ST" in u or "บันไดหนีไฟ" in t:
        return "ST"
    return "UNKNOWN"


# =====================================================================
#  SOLAR ANALYTICS (ข้อมูลจาก Google Sheets: Solar_Data_Log) - กราฟสไตล์ Neon Glass
# =====================================================================
SOLAR_SHEET_ID_DEFAULT = "1FQHhjrzsnK3a1_StCgb0dbOA_lywbhlDv7TgNHYusF8"
SOLAR_SHEET_GID_DEFAULT = "0"

@st.cache_data(ttl=120, show_spinner=False)
def load_solar_sheet(sheet_id, gid):
    """ดึงชีตเป็น CSV (ชีตต้องแชร์แบบ Anyone with the link = Viewer) คืนค่า (DataFrame|None, ข้อความผิดพลาด)"""
    if requests is None:
        return None, "ยังไม่ได้ติดตั้งไลบรารี requests"
    url = f"https://docs.google.com/spreadsheets/d/{sheet_id}/export?format=csv&gid={gid}"
    try:
        r = requests.get(url, timeout=8, headers={"User-Agent": "Mozilla/5.0"})
        if r.status_code != 200:
            return None, f"Google ตอบกลับ HTTP {r.status_code} (ตรวจสอบว่าแชร์ชีตเป็น Anyone with the link)"
        if "text/html" in r.headers.get("Content-Type", ""):
            return None, "ชีตไม่ได้เปิดสาธารณะ (ต้องตั้งค่าแชร์เป็น Anyone with the link: Viewer)"
        return pd.read_csv(io.StringIO(r.content.decode("utf-8-sig"))), ""
    except Exception as e:
        return None, str(e)

def _solar_find_col(cols, pred):
    """หาชื่อคอลัมน์แรกที่ตรงเงื่อนไข (ไม่สนใจตัวพิมพ์ เว้นวรรค _ - และวงเล็บ)"""
    for c in cols:
        n = re.sub(r"[\s_\-()]", "", str(c).lower())
        if pred(n):
            return c
    return None

SOLAR_COL_RULES = {
    "ts":     lambda n: "timestamp" in n or "datetime" in n or n in ("time", "date") or "วัน" in n,
    "soc":    lambda n: "soc" in n,
    "vbat":   lambda n: ("vbat" in n or "battv" in n or "batteryv" in n or ("batt" in n and "volt" in n)
                         or ("แรงดัน" in n and "pv" not in n)) and "pv" not in n,
    "status": lambda n: ("status" in n or "state" in n or "สถานะ" in n) and "pv" not in n and "grid" not in n and "load" not in n,
    "pvi":    lambda n: "pv" in n and ("curr" in n or "amp" in n or "กระแส" in n or n.endswith("a")) and "power" not in n,
    "pv":     lambda n: "pv" in n and "curr" not in n and "amp" not in n and "volt" not in n and "กระแส" not in n
                        and ("power" in n or n.endswith("w") or "กำลัง" in n or "พลัง" in n),
    "load_pct": lambda n: "load" in n and ("%" in n or "pct" in n or "percent" in n) or ("โหลด" in n and "%" in n),
    "load":   lambda n: ("load" in n or "โหลด" in n) and "pv" not in n and "%" not in n and "pct" not in n and "percent" not in n,
    "grid":   lambda n: "grid" in n or "กริด" in n,
    "temp":   lambda n: "temp" in n or "อุณหภูมิ" in n,
}
SOLAR_REQUIRED = ("ts", "soc", "vbat", "pv", "pvi", "load")
SOLAR_LABELS = {  # ชื่อคอลัมน์ที่แสดงในตาราง (ตามรูปที่ใช้งาน)
    "วัน-เวลา": "วัน-เวลา", "soc": "SOC (%)", "vbat": "แรงดันแบต (V)", "status": "สถานะแบต",
    "pv": "กำลังแผง PV (W)", "pvi": "กระแส PV (A)", "load": "โหลด AC (W)", "load_pct": "โหลด (%)",
    "grid": "ไฟ Grid (W)", "temp": "อุณหภูมิ (°C)",
}

def prep_solar_df(df, date_order="auto"):
    """แมปคอลัมน์ของชีตโซลาร์ (จากชื่อหัวตาราง) เป็นค่ามาตรฐาน; date_order: auto | dmy | mdy"""
    cols = list(df.columns)
    found = {k: _solar_find_col(cols, rule) for k, rule in SOLAR_COL_RULES.items()}
    missing = [k for k in SOLAR_REQUIRED if found.get(k) is None]
    if missing:
        return None, "ไม่พบคอลัมน์: " + ", ".join(missing) + " (หัวตารางที่อ่านได้: " + ", ".join(map(str, cols)) + ")"
    d = pd.DataFrame(index=df.index)
    for k, src_col in found.items():
        if src_col is not None:
            d[k] = df[src_col]
    for c in ("vbat", "soc", "pv", "pvi", "load", "load_pct", "grid", "temp"):
        if c in d.columns:
            d[c] = pd.to_numeric(d[c], errors="coerce")
    if "status" in d.columns:
        d["status"] = d["status"].astype(str).str.strip().str.upper().replace({"NAN": "-", "": "-"})
    ts = d["ts"].astype(str).str.strip()
    dayfirst = True  # ค่าเริ่มต้นแบบไทย วัน/เดือน/ปี
    if date_order == "mdy":
        dayfirst = False
    elif date_order == "auto":
        parts = ts.str.extract(r"^(\d{1,2})/(\d{1,2})/")
        a_ = pd.to_numeric(parts[0], errors="coerce")
        b_ = pd.to_numeric(parts[1], errors="coerce")
        if (a_ > 12).any():
            dayfirst = True
        elif (b_ > 12).any():
            dayfirst = False
    d["dt"] = pd.to_datetime(ts, dayfirst=dayfirst, errors="coerce")
    d = d.dropna(subset=["dt", "pv", "load"]).sort_values("dt").reset_index(drop=True)
    if d.empty:
        return None, "อ่านวัน-เวลาหรือค่าพลังงานจากชีตไม่ได้"
    return d, ""

def solar_age_seconds(updated_str):
    """อายุของข้อมูลโซลาร์ (วินาที) จากข้อความเวลา YYYY-MM-DD HH:MM:SS; คืน None ถ้าอ่านไม่ได้"""
    try:
        return (pd.Timestamp(get_now_str("%Y-%m-%d %H:%M:%S")) - pd.Timestamp(str(updated_str))).total_seconds()
    except Exception:
        return None

def fmt_age_th(sec):
    sec = max(int(sec), 0)
    if sec < 3600:
        return f"{sec // 60} นาที"
    if sec < 86400:
        return f"{sec // 3600} ชั่วโมง"
    return f"{sec // 86400} วัน"

def _age_since(dt_str):
    """ข้อความ 'x นาที ที่แล้ว' จากสตริงเวลา (เวลาไทย)"""
    try:
        t = datetime.strptime(str(dt_str), "%Y-%m-%d %H:%M:%S").replace(tzinfo=TZ_TH)
        sec = (get_now_th() - t).total_seconds()
        return "เมื่อสักครู่" if sec < 60 else f"{fmt_age_th(sec)} ที่แล้ว"
    except (TypeError, ValueError):
        return ""

def water_diag_rows_html(w, on):
    """บรรทัดรายละเอียดการเชื่อมต่อของบอร์ด 1 ตัว (หลุดเมื่อไร, สาเหตุล่าสุด, RSSI)"""
    rows = []
    if not on and w.get("offline_since"):
        rows.append(f'<div class="row"><b>หลุดเมื่อ</b>{esc(w["offline_since"])} '
                    f'<span class="muted">({esc(_age_since(w["offline_since"]))})</span></div>')
    elif w.get("last_offline"):
        rows.append(f'<div class="row"><b>หลุดล่าสุด</b>{esc(w["last_offline"])}</div>')
    if on and w.get("last_online"):
        rows.append(f'<div class="row"><b>ต่อกลับเมื่อ</b>{esc(w["last_online"])}</div>')
    if w.get("cause"):
        label = "สาเหตุล่าสุดที่ทราบ" if not on else "สาเหตุล่าสุด"
        got = esc(w.get("cause_at") or "-")
        if w.get("cause_retained"):
            got += ' <span class="muted">(ข้อความค้างจาก broker: เวลาที่แอปได้รับ ไม่ใช่เวลาที่บอร์ดส่ง)</span>'
        extra = " · ".join(x for x in [f"heap {w['heap']}" if w.get("heap") else "", w.get("version") or ""] if x)
        rows.append(f'<div class="row"><b>{label}</b></div><div class="cause">{esc(w["cause"])}</div>'
                    f'<div class="row"><b>ได้รับเมื่อ</b>{got}</div>'
                    + (f'<div class="row muted">{esc(extra)}</div>' if extra else ""))
    else:
        rows.append('<div class="row muted">ยังไม่ได้รับข้อมูลสาเหตุจากบอร์ด (ต้องเป็นเฟิร์มแวร์ v2.5)</div>')
    rssi = w.get("rssi")
    if rssi is not None:
        rc = "rssi-good" if rssi >= -67 else ("rssi-ok" if rssi >= -75 else "rssi-bad")
        rq = "ดี" if rssi >= -67 else ("พอใช้" if rssi >= -75 else ("อ่อน" if rssi >= -85 else "แย่มาก"))
        stale = " · ค่าล่าสุดก่อนหลุด" if not on else ""
        rows.append(f'<div class="row"><b>RSSI</b><span class="{rc}">{rssi} dBm ({rq})</span> '
                    f'<span class="muted">{esc(_age_since(w.get("rssi_at")))}{stale}</span></div>')
    else:
        rows.append('<div class="row muted">RSSI: ยังไม่มีข้อมูล</div>')
    return "".join(rows)

@live_fragment
def render_water_pump_cards(mgr, pump_meta):
    """การ์ดสถานะปั๊ม (NORMAL/ALARM/OFFLINE) คลิกที่การ์ดเพื่อเปิดดูสถานะการเชื่อมต่อของบอร์ด"""
    with mgr.lock:
        diag = {k: dict(v) for k, v in mgr.water_diag.items()}
        online = dict(mgr.water_online)
        status = dict(mgr.water_status)
    cols = st.columns(len(pump_meta))
    for col, (pk, title, desc) in zip(cols, pump_meta):
        on_val = online.get(pk, True)
        st_val = status.get(pk, "NORMAL")
        pill_c = "pill-off" if not on_val else ("pill-alarm" if st_val == "ALARM" else "pill-normal")
        pill_t = "OFFLINE" if not on_val else st_val
        col.markdown(
            f'<details class="live iot-card wpump-card"><summary>'
            f'<div class="hd">{esc(title)}</div>'
            f'<div class="bd"><span class="nm">{esc(desc)}</span><span class="pill {pill_c}">{pill_t}</span></div>'
            f'<div class="hint">🩺 คลิกดูสถานะการเชื่อมต่อ</div></summary>'
            f'<div class="wdiag">{water_diag_rows_html(diag.get(pk, {}), on_val)}</div></details>',
            unsafe_allow_html=True
        )

@live_fragment
def render_water_diag_history(pump_meta):
    """ประวัติสาเหตุการหลุด และการเปลี่ยนสถานะออนไลน์/ออฟไลน์จาก iot_logs"""
    with st.expander("📜 ประวัติสาเหตุการหลุด / ออฟไลน์-ออนไลน์ของบอร์ด (100 รายการล่าสุด)"):
        hist = get_iot_logs(("WATER_DIAG", "WATER_CONN"), 100,
                            ("datetime", "system", "location", "status", "raw"), ttl_tag="live")
        if hist:
            names = {pk: title for pk, title, _ in pump_meta}
            hist_df = pd.DataFrame([{
                "เวลา (แอปได้รับ)": h.get("datetime"), "บอร์ด": names.get(h.get("location"), h.get("location")),
                "สถานะ/หมวดสาเหตุ": h.get("status"),
                "ประเภท": "สาเหตุ" if h.get("system") == "WATER_DIAG" else "สถานะ",
                "รายละเอียด": h.get("raw") if h.get("system") == "WATER_DIAG" else "",
            } for h in hist])
            # 4 คอลัมน์แรกกะทัดรัด คอลัมน์รายละเอียดกว้างพอให้ข้อความ diag ยาวอยู่บรรทัดเดียว
            widths = {"เวลา (แอปได้รับ)": 150, "บอร์ด": 125, "สถานะ/หมวดสาเหตุ": 150, "ประเภท": 75, "รายละเอียด": 820}
            try:
                st.dataframe(hist_df, hide_index=True, use_container_width=True,
                             column_config={c: st.column_config.TextColumn(c, width=w) for c, w in widths.items()})
            except Exception:
                # Streamlit รุ่นเก่ารับเฉพาะ small/medium/large
                st.dataframe(hist_df, hide_index=True, use_container_width=True, column_config={
                    c: st.column_config.TextColumn(c, width="large" if c == "รายละเอียด" else "small") for c in widths})
        else:
            st.info("ยังไม่มีประวัติ")

def get_solar_sheet_df():
    """โหลดข้อมูลชีตโซลาร์ตามค่าที่ตั้งไว้ในกล่อง 'แหล่งข้อมูล' (หรือไฟล์ CSV ที่อัปโหลด) คืนค่า (DataFrame|None, ข้อความผิดพลาด)"""
    sid = (st.session_state.get("solar_sheet_id") or SOLAR_SHEET_ID_DEFAULT).strip()
    gid = (st.session_state.get("solar_sheet_gid") or SOLAR_SHEET_GID_DEFAULT).strip() or "0"
    order = st.session_state.get("solar_date_order", "auto")
    up = st.session_state.get("solar_csv_upload")
    if up is not None:
        try:
            up.seek(0)
            raw_df, err = pd.read_csv(up), ""
        except Exception as e:
            raw_df, err = None, str(e)
    else:
        raw_df, err = load_solar_sheet(sid, gid)
    if raw_df is None:
        return None, err
    return prep_solar_df(raw_df, order)

def _solar_charts_html(spec):
    """กราฟ Neon Glass: เกจครึ่งวงกลม 3 ตัว + Power Flow + แบตเตอรี่ + พลังงานรายชั่วโมง + สมดุลพลังงาน + PV vs Current"""
    payload = json.dumps(spec, ensure_ascii=False).replace("</", "<\\/")
    tpl = """
<!DOCTYPE html><html><head><meta charset="utf-8">
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js"></script>
<style>
*{margin:0;padding:0;box-sizing:border-box;font-family:'IBM Plex Sans Thai','Segoe UI',system-ui,sans-serif;}
html,body{overflow:hidden;}
body{background:transparent;color:#f1f5f9;padding:2px;}
.row{display:grid;gap:14px;margin-bottom:14px;}
.r3{grid-template-columns:repeat(3,1fr);}.r2{grid-template-columns:repeat(2,1fr);}.r1{grid-template-columns:1fr;}
@media (max-width:760px){.r3,.r2{grid-template-columns:1fr;}}
.card{position:relative;overflow:hidden;background:linear-gradient(145deg,rgba(255,255,255,.09),rgba(14,24,42,.62));border:1px solid rgba(255,255,255,.16);
  border-radius:16px;padding:14px 16px;box-shadow:0 10px 30px rgba(0,10,30,.38),inset 0 1px 0 rgba(255,255,255,.2);animation:up .7s cubic-bezier(.2,.8,.2,1) backwards;}
.card::before{content:"";position:absolute;inset:0 0 auto 0;height:2px;background:var(--ac,#22d3ee);opacity:.8;box-shadow:0 0 14px var(--ac,#22d3ee);}
@keyframes up{from{opacity:0;transform:translateY(16px)}to{opacity:1;transform:none}}
.ttl{font-size:.74rem;color:#cbd5e1;font-weight:600;margin-bottom:6px;letter-spacing:.2px;}
.box{position:relative;width:100%;height:250px;}
.g{height:150px;}
.gv{position:absolute;left:0;right:0;bottom:6px;text-align:center;}
.gv b{font-size:1.55rem;font-weight:800;color:var(--ac);text-shadow:0 0 16px var(--ac);}
.gv span{display:block;font-size:.72rem;color:#94a3b8;margin-top:1px;}
#err{display:none;color:#fbbf24;font-size:.85rem;padding:10px;}
@media (prefers-reduced-motion:reduce){*{animation:none!important;}}
</style></head><body>
<div id="err">⚠️ โหลด Chart.js ไม่สำเร็จ (ต้องเชื่อมต่ออินเทอร์เน็ตเพื่อแสดงกราฟ)</div>
<div class="row r3">
  <div class="card" style="--ac:#34d399;animation-delay:.05s"><div class="ttl" id="gt0"></div><div class="box g"><canvas id="g0"></canvas><div class="gv"><b id="gn0"></b><span id="gs0"></span></div></div></div>
  <div class="card" style="--ac:#fbbf24;animation-delay:.12s"><div class="ttl" id="gt1"></div><div class="box g"><canvas id="g1"></canvas><div class="gv"><b id="gn1"></b><span id="gs1"></span></div></div></div>
  <div class="card" style="--ac:#22d3ee;animation-delay:.19s"><div class="ttl" id="gt2"></div><div class="box g"><canvas id="g2"></canvas><div class="gv"><b id="gn2"></b><span id="gs2"></span></div></div></div>
</div>
<div class="row r1"><div class="card" style="--ac:#fbbf24;animation-delay:.26s"><div class="ttl" id="t1"></div><div class="box"><canvas id="c1"></canvas></div></div></div>
<div class="row r2">
  <div class="card" style="--ac:#a78bfa;animation-delay:.33s"><div class="ttl">BATTERY · แรงดันแบตเตอรี่ (V) และ SOC (%)</div><div class="box"><canvas id="c2"></canvas></div></div>
  <div class="card" style="--ac:#22d3ee;animation-delay:.40s"><div class="ttl" id="t3"></div><div class="box"><canvas id="c3"></canvas></div></div>
</div>
<div class="row r2">
  <div class="card" style="--ac:#34d399;animation-delay:.47s"><div class="ttl">ENERGY BALANCE · สมดุลพลังงานของช่วงที่เลือก (kWh)</div><div class="box"><canvas id="c4"></canvas></div></div>
  <div class="card" style="--ac:#f472b6;animation-delay:.54s"><div class="ttl">PV EFFICIENCY · กำลังแผง (W) เทียบกับกระแสชาร์จ (A)</div><div class="box"><canvas id="c5"></canvas></div></div>
</div>
<script>
const S=__PAYLOAD__;
if(typeof Chart==='undefined'){document.getElementById('err').style.display='block';}
else{
Chart.defaults.color='#94a3b8';Chart.defaults.animation={duration:1300,easing:'easeOutQuart'};
const grid={color:'rgba(148,163,184,.13)'};
const tip={backgroundColor:'rgba(8,18,34,.92)',borderColor:'rgba(255,255,255,.2)',borderWidth:1,titleColor:'#f1f5f9',bodyColor:'#cbd5e1',padding:10,cornerRadius:10};
const leg={labels:{color:'#94a3b8',usePointStyle:true,pointStyle:'rectRounded',boxWidth:8,font:{size:11}}};
function grad(ctx,c,a0,a1){const g=ctx.createLinearGradient(0,0,0,250);g.addColorStop(0,c.replace('1)',a0+')'));g.addColorStop(1,c.replace('1)',a1+')'));return g;}
// เกจครึ่งวงกลม
S.gauges.forEach((g,i)=>{
  document.getElementById('gt'+i).textContent=g.title;document.getElementById('gs'+i).textContent=g.sub;
  const out=document.getElementById('gn'+i),t0=performance.now();
  const f=n=>{const p=Math.min(1,(n-t0)/1300),e=1-Math.pow(1-p,3);out.textContent=(g.val*e).toFixed(g.dec)+g.unit;if(p<1)requestAnimationFrame(f);};requestAnimationFrame(f);
  new Chart(document.getElementById('g'+i),{type:'doughnut',data:{datasets:[{data:[Math.min(g.val,g.max),Math.max(g.max-g.val,0)],backgroundColor:[g.color,'rgba(148,163,184,.14)'],borderWidth:0,borderRadius:8}]},
    options:{responsive:true,maintainAspectRatio:false,rotation:-90,circumference:180,cutout:'74%',plugins:{legend:{display:false},tooltip:{enabled:false}}}});
});
const xs={ticks:{color:'#94a3b8',maxRotation:0,autoSkip:true,maxTicksLimit:10},grid:grid};
const ctx1=document.getElementById('c1').getContext('2d');
document.getElementById('t1').textContent=S.flowTitle;
// โหลดแยกตามแหล่งไฟ (พื้นที่ซ้อนกัน) + เส้น PV และเส้นโหลดรวม
const area=(lbl,dat,c)=>({label:lbl,data:dat,borderColor:c,backgroundColor:c.replace('1)','.45)'),fill:'stack',stack:'src',tension:.3,pointRadius:0,pointHoverRadius:4,borderWidth:1,yAxisID:'y'});
new Chart(ctx1,{type:'line',data:{labels:S.labels,datasets:[
  area('โหลดจากแผงโซลาร์ (W)',S.ldSolar,'rgba(52,211,153,1)'),
  area('โหลดจากแบตเตอรี่ (W)',S.ldBatt,'rgba(167,139,250,1)'),
  area('โหลดจากการไฟฟ้า (W)',S.ldGrid,'rgba(248,113,113,1)'),
  {label:'PV Power (W)',data:S.pv,borderColor:'rgba(251,191,36,1)',backgroundColor:'transparent',fill:false,stack:'pv',tension:.38,pointRadius:0,pointHoverRadius:5,borderWidth:2.5,borderDash:[6,4],yAxisID:'y'},
  {label:'Load (W)',data:S.load,borderColor:'rgba(34,211,238,1)',backgroundColor:'transparent',fill:false,stack:'ld',tension:.38,pointRadius:0,pointHoverRadius:5,borderWidth:2,yAxisID:'y'}]},
  options:{responsive:true,maintainAspectRatio:false,interaction:{mode:'index',intersect:false},plugins:{legend:leg,tooltip:tip},scales:{x:xs,y:{stacked:true,beginAtZero:true,ticks:{color:'#94a3b8'},grid:grid}}}});
new Chart(document.getElementById('c2'),{type:'line',data:{labels:S.labels,datasets:[
  {label:'Vbat (V)',data:S.vbat,borderColor:'#a78bfa',backgroundColor:'rgba(167,139,250,.15)',fill:true,tension:.35,pointRadius:0,pointHoverRadius:5,borderWidth:2.5,yAxisID:'y'},
  {label:'SOC (%)',data:S.soc,borderColor:'#34d399',stepped:true,pointRadius:0,borderWidth:2.5,yAxisID:'y1'}]},
  options:{responsive:true,maintainAspectRatio:false,interaction:{mode:'index',intersect:false},plugins:{legend:leg,tooltip:tip},
  scales:{x:xs,y:{ticks:{color:'#c4b5fd'},grid:grid,suggestedMin:S.vmin,suggestedMax:S.vmax},y1:{position:'right',min:0,max:100,ticks:{color:'#6ee7b7'},grid:{drawOnChartArea:false}}}}});
document.getElementById('t3').textContent=S.hourTitle;
new Chart(document.getElementById('c3'),{type:'bar',data:{labels:S.hours,datasets:[
  {label:'PV (kWh)',data:S.hourPv,backgroundColor:'rgba(251,191,36,.85)',borderRadius:6},
  {label:'Load (kWh)',data:S.hourLoad,backgroundColor:'rgba(34,211,238,.85)',borderRadius:6}]},
  options:{responsive:true,maintainAspectRatio:false,plugins:{legend:leg,tooltip:tip},scales:{x:{ticks:{color:'#94a3b8'},grid:{display:false}},y:{beginAtZero:true,ticks:{color:'#94a3b8'},grid:grid}}}});
new Chart(document.getElementById('c4'),{type:'doughnut',data:{labels:S.balLabels,datasets:[{data:S.balData,backgroundColor:['#34d399','#fbbf24','#f87171'],borderColor:'rgba(10,22,40,.9)',borderWidth:3,hoverOffset:8}]},
  options:{responsive:true,maintainAspectRatio:false,cutout:'62%',plugins:{legend:{position:'bottom',labels:leg.labels},tooltip:tip}}});
new Chart(document.getElementById('c5'),{type:'scatter',data:{datasets:[{label:'PV Power vs Current',data:S.scatter,backgroundColor:'rgba(244,114,182,.7)',borderColor:'rgba(244,114,182,1)',pointRadius:4,pointHoverRadius:7}]},
  options:{responsive:true,maintainAspectRatio:false,plugins:{legend:{display:false},tooltip:{...tip,callbacks:{label:c=>c.raw.y+' W @ '+c.raw.x+' A'}}},
  scales:{x:{title:{display:true,text:'PV Current (A)',color:'#94a3b8'},ticks:{color:'#94a3b8'},grid:grid},y:{title:{display:true,text:'PV Power (W)',color:'#94a3b8'},ticks:{color:'#94a3b8'},grid:grid}}}});
}
function __fit(){try{const h=Math.ceil(document.body.getBoundingClientRect().height)+8;
  if(window.frameElement){window.frameElement.style.height=h+'px';window.frameElement.setAttribute('height',h);}}catch(e){}}
window.addEventListener('load',__fit);window.addEventListener('resize',__fit);setTimeout(__fit,250);setTimeout(__fit,1400);
</script></body></html>
"""
    return tpl.replace("__PAYLOAD__", payload)

def render_solar_dashboard(d_all):
    """แดชบอร์ดโซลาร์จากชีต: ตัวกรองวัน + KPI + กราฟ Neon Glass + ตารางข้อมูล"""
    import numpy as np
    d_all = d_all.copy()
    d_all["date"] = d_all["dt"].dt.strftime("%Y-%m-%d")
    date_opts = ["ALL"] + sorted(d_all["date"].unique().tolist(), reverse=True)
    c1, c2 = st.columns([1.2, 3])
    sel_date = c1.selectbox("เลือกวันที่ (Date)", date_opts, key="solar_dash_date",
                            format_func=lambda v: "ทุกวันที่มีข้อมูล (All)" if v == "ALL" else v)
    d = d_all if sel_date == "ALL" else d_all[d_all["date"] == sel_date]
    d = d.reset_index(drop=True)
    if d.empty:
        st.info("ไม่มีข้อมูลในวันที่เลือก")
        return
    c2.caption(f"📊 ข้อมูล {len(d):,} จุด · ตั้งแต่ {d['dt'].iloc[0].strftime('%d/%m/%Y %H:%M')} ถึง {d['dt'].iloc[-1].strftime('%d/%m/%Y %H:%M')}")

    # ---- คำนวณพลังงาน (kWh) ด้วย trapezoid; ข้ามช่วงที่ข้อมูลขาดนานเกิน 15 นาที ----
    dt_h = d["dt"].diff().dt.total_seconds().div(3600)
    ok = dt_h.between(0, 0.25)
    pv_avg = (d["pv"] + d["pv"].shift()) / 2
    ld_avg = (d["load"] + d["load"].shift()) / 2
    e_pv = (pv_avg * dt_h).where(ok, 0).fillna(0) / 1000
    e_ld = (ld_avg * dt_h).where(ok, 0).fillna(0) / 1000
    e_direct = (np.minimum(pv_avg, ld_avg) * dt_h).where(ok, 0).fillna(0) / 1000
    e_surplus = (np.maximum(pv_avg - ld_avg, 0) * dt_h).where(ok, 0).fillna(0) / 1000
    e_deficit = (np.maximum(ld_avg - pv_avg, 0) * dt_h).where(ok, 0).fillna(0) / 1000
    tot_pv, tot_ld = float(e_pv.sum()), float(e_ld.sum())

    # ---- แยกโหลดแต่ละจุดตามแหล่งไฟ: แผงโซลาร์ / แบตเตอรี่ / การไฟฟ้า ----
    ld_solar = np.minimum(d["pv"], d["load"]).clip(lower=0)
    need = (d["load"] - ld_solar).clip(lower=0)  # ส่วนที่แผงจ่ายไม่พอ
    has_grid = "grid" in d.columns and d["grid"].notna().any()
    if has_grid:  # มีค่า Grid In จากอินเวอร์เตอร์: ส่วนขาดใช้ไฟการไฟฟ้าก่อน ที่เหลือมาจากแบต
        ld_grid = np.minimum(d["grid"].fillna(0).clip(lower=0), need)
    else:  # ไม่มีค่า Grid: ประมาณจากสถานะแบต หรือแนวโน้มแรงดันแบต (แบตลดลง = จ่ายจากแบต)
        st_txt = d["status"].astype(str) if "status" in d.columns else pd.Series("", index=d.index)
        vb_trend = d["vbat"].rolling(5, min_periods=2).mean().diff()
        from_batt = st_txt.str.contains("DISCH") | (~st_txt.str.contains("CHARG") & (vb_trend.fillna(0) < 0))
        ld_grid = need.where(~from_batt, 0)
    ld_batt = (need - ld_grid).clip(lower=0)
    coverage = (float(e_direct.sum()) / tot_ld * 100) if tot_ld > 0 else 0.0

    i_pk = int(d["pv"].idxmax())
    i_ld = int(d["load"].idxmax())
    last = d.iloc[-1]

    # ---- KPI cards (ตัวเลขนับขึ้นด้วย .cnt เมื่อเป็นจำนวนเต็ม) ----
    def kpi(lbl, icon, val_html, sub, color="#FFFFFF"):
        return (f'<div class="glass-kpi"><div class="top"><span class="lbl">{lbl}</span><span class="ic-badge">{icon}</span></div>'
                f'<div class="val" style="color:{color} !important;">{val_html}</div><div class="sub">{sub}</div></div>')
    cards = "".join([
        kpi("PV PEAK (กำลังแผงสูงสุด)", "☀️", f'<span class="cnt" style="--n:{int(d.loc[i_pk, "pv"])}"></span> W', f'เวลา {d.loc[i_pk, "dt"].strftime("%H:%M")} · กระแส {d.loc[i_pk, "pvi"]:.1f} A', "#FBBF24"),
        kpi("PV ENERGY (พลังงานจากแผง)", "⚡", f'{tot_pv:.2f} kWh', f'เฉลี่ย {d["pv"].mean():.0f} W · สะสมจากข้อมูลที่บันทึก', "#FBBF24"),
        kpi("LOAD ENERGY (พลังงานที่ใช้)", "🏠", f'{tot_ld:.2f} kWh', f'เฉลี่ย {d["load"].mean():.0f} W · พุ่งสูงสุด {int(d.loc[i_ld, "load"])} W @ {d.loc[i_ld, "dt"].strftime("%H:%M")}', "#22D3EE"),
        kpi("SOLAR COVERAGE (แผงรองรับโหลด)", "🌞", f'<span class="cnt" style="--n:{int(round(coverage))}"></span>%', "สัดส่วนโหลดที่แผงจ่ายได้โดยตรง", "#34D399"),
        kpi("BATTERY NOW", "🔋", f'<span class="cnt" style="--n:{int(last["soc"])}"></span>% <span style="font-size:1rem;color:#94A3B8;">({last["vbat"]:.2f} V)</span>', f'แรงดัน {d["vbat"].min():.2f} – {d["vbat"].max():.2f} V', "#A78BFA"),
    ])
    st.markdown(f'<div class="kpi-grid" style="grid-template-columns:repeat(auto-fit,minmax(215px,1fr));">{cards}</div>', unsafe_allow_html=True)

    # ---- เตรียมข้อมูลกราฟ (ลดจุดถ้าเกิน 600 จุดเพื่อให้เบา) ----
    step = max(1, int(np.ceil(len(d) / 600)))
    g = d.iloc[::step]
    multi = d["date"].nunique() > 1
    labels = g["dt"].dt.strftime("%d/%m %H:%M" if multi else "%H:%M").tolist()
    hr = d["dt"].shift().dt.hour  # พลังงานของช่วงเวลา นับเข้าชั่วโมงที่ช่วงนั้นเริ่ม
    hdf = pd.DataFrame({"h": hr, "pv": e_pv, "ld": e_ld}).dropna(subset=["h"])
    hsum = hdf.groupby("h")[["pv", "ld"]].sum()
    hours_idx = list(range(int(hsum.index.min()), int(hsum.index.max()) + 1)) if not hsum.empty else []
    hsum = hsum.reindex(hours_idx, fill_value=0)
    spec = {
        "labels": labels,
        "pv": [round(float(v), 1) for v in g["pv"]], "load": [round(float(v), 1) for v in g["load"]],
        "ldSolar": [round(float(v), 1) for v in ld_solar.loc[g.index]],
        "ldBatt": [round(float(v), 1) for v in ld_batt.loc[g.index]],
        "ldGrid": [round(float(v), 1) for v in ld_grid.loc[g.index]],
        "flowTitle": "POWER FLOW · โหลดใช้งานแยกตามแหล่งไฟ (แผงโซลาร์ / แบตเตอรี่ / การไฟฟ้า) เทียบกับกำลังแผง (W)"
                     + ("" if has_grid else " · ไม่มีค่า Grid ในชีต: แบต/การไฟฟ้าเป็นค่าประมาณจากแรงดันแบต"),
        "vbat": [round(float(v), 2) for v in g["vbat"]], "soc": [round(float(v), 0) for v in g["soc"]],
        "vmin": round(float(d["vbat"].min()) - 0.3, 1), "vmax": round(float(d["vbat"].max()) + 0.3, 1),
        "hours": [f"{h:02d}:00" for h in hours_idx],
        "hourPv": [round(float(v), 3) for v in hsum["pv"]], "hourLoad": [round(float(v), 3) for v in hsum["ld"]],
        "hourTitle": "HOURLY ENERGY · พลังงานรายชั่วโมง PV เทียบกับโหลด (kWh)" + (" · รวมทุกวัน" if multi else ""),
        "balLabels": ["แผงจ่ายโหลดโดยตรง", "ส่วนเกิน (ชาร์จแบต)", "ส่วนขาด (ใช้แบต/กริด)"],
        "balData": [round(float(e_direct.sum()), 3), round(float(e_surplus.sum()), 3), round(float(e_deficit.sum()), 3)],
        "scatter": [{"x": round(float(a), 1), "y": round(float(b), 0)} for a, b in zip(g["pvi"], g["pv"])],
        "gauges": [
            {"title": "BATTERY SOC", "val": float(last["soc"]), "max": 100, "unit": "%", "dec": 0, "color": "#34d399", "sub": f'Vbat {last["vbat"]:.2f} V'},
            {"title": "PV POWER NOW", "val": float(last["pv"]), "max": max(float(d["pv"].max()) * 1.15, 1), "unit": " W", "dec": 0, "color": "#fbbf24", "sub": f'เทียบกับค่าสูงสุดของช่วงนี้ ({int(d["pv"].max())} W)'},
            {"title": "AC LOAD NOW", "val": float(last["load"]), "max": 5000, "unit": " W", "dec": 0, "color": "#22d3ee", "sub": "เทียบกับพิกัดอินเวอร์เตอร์ 5,000 W"},
        ],
    }
    chart_html = _solar_charts_html(spec)
    if hasattr(st, "iframe"):
        st.iframe(chart_html, height=1170)
    else:
        components.html(chart_html, height=1170, scrolling=False)

    # ---- ตารางข้อมูล ----
    st.markdown("##### 🗂️ ข้อมูลจาก Google Sheets (Solar_Data_Log)")
    t1, t2 = st.columns([3, 1.2])
    q = t1.text_input("🔍 ค้นหา", key="solar_dash_search", placeholder="พิมพ์วันที่ เวลา สถานะ หรือค่าที่ต้องการ...", label_visibility="collapsed")

    def _table_view(frame):
        """เลือกคอลัมน์ตามที่ตกลง จัดรูปแบบ และใส่ '-' ในช่องที่ชีตไม่มีคอลัมน์นั้น"""
        out = pd.DataFrame(index=frame.index)
        out["วัน-เวลา"] = frame["dt"].dt.strftime("%Y-%m-%d %H:%M:%S")
        for key in ("soc", "vbat", "status", "pv", "pvi", "load", "load_pct", "grid", "temp"):
            out[SOLAR_LABELS[key]] = frame[key] if key in frame.columns else "-"
        return out

    csv_bytes = _table_view(d_all).to_csv(index=False).encode("utf-8-sig")
    t2.download_button("📥 โหลด Solar CSV", data=csv_bytes, file_name="solar_log.csv", mime="text/csv", key="solar_dash_dl", use_container_width=True)
    tv = _table_view(d.sort_values("dt", ascending=False))
    if q.strip():
        ql = q.strip().lower()
        tv = tv[tv.astype(str).apply(lambda r: ql in " ".join(r.values).lower(), axis=1)]
    st.dataframe(tv.head(100), hide_index=True, use_container_width=True)
    st.caption(f"แสดง {min(len(tv), 100)} จาก {len(tv):,} รายการล่าสุดตามตัวกรอง")

def show_html_frame(html_str, height):
    """แสดง HTML แบบ self-contained ใน iframe (รองรับ Streamlit ทั้งรุ่นเก่าและใหม่)"""
    if hasattr(st, "iframe"):
        st.iframe(html_str, height=height)
    else:
        components.html(html_str, height=height, scrolling=False)

def _vault_html(state, prev, pending):
    """ตู้เซฟลิ้นชักอัจฉริยะ (CSS+JS): UP = ปลดล็อก/เปิด (0°), DOWN = ล็อก/ปิด (180°)
    เล่นลำดับ: รับคำสั่ง -> เซอร์โวหมุน -> ปลดสลัก -> ประตูเปิด (หรือย้อนกลับ) ทุกครั้งที่สถานะเปลี่ยน"""
    tpl = """
<!DOCTYPE html><html><head><meta charset="utf-8"><style>
*{margin:0;padding:0;box-sizing:border-box;font-family:'IBM Plex Sans Thai','Segoe UI',system-ui,sans-serif;}
body{background:transparent;color:#e2e8f0;padding:2px;}
.wrap{border:1px solid rgba(255,255,255,.16);border-radius:16px;padding:12px;background:linear-gradient(145deg,rgba(255,255,255,.08),rgba(10,26,44,.55));box-shadow:0 10px 30px rgba(0,10,30,.4),inset 0 1px 0 rgba(255,255,255,.18);}
.stage{position:relative;height:290px;border-radius:12px;display:flex;align-items:center;justify-content:center;perspective:1100px;overflow:hidden;
  background:radial-gradient(60% 70% at 50% 40%,rgba(56,189,248,.16),transparent 70%),#0a1624;}
.floor{position:absolute;bottom:0;left:0;right:0;height:36px;background:linear-gradient(180deg,transparent,rgba(56,189,248,.10));}
.safe{position:relative;width:230px;height:236px;border-radius:14px;padding:14px;background:linear-gradient(145deg,#52627a,#1e293b);
  box-shadow:0 18px 34px rgba(0,0,0,.55),inset 0 2px 0 rgba(255,255,255,.2),inset 0 -3px 8px rgba(0,0,0,.4);}
.cav{position:absolute;inset:14px;border-radius:8px;background:#08101c;overflow:hidden;box-shadow:inset 0 0 18px rgba(0,0,0,.8);}
.cav::after{content:"";position:absolute;inset:0;background:radial-gradient(80% 70% at 50% 35%,rgba(125,211,252,.55),rgba(56,189,248,.12) 60%,transparent);opacity:0;transition:opacity .8s;}
.safe.light .cav::after{opacity:1;animation:flick 3s ease-in-out infinite;}
@keyframes flick{0%,100%{filter:brightness(1)}50%{filter:brightness(1.25)}}
.shelf{position:absolute;left:0;right:0;height:3px;background:#334155;}
.s1{top:46%}.s2{top:84%}
.item{position:absolute;font-size:30px;filter:drop-shadow(0 2px 3px rgba(0,0,0,.6));transform:translateY(8px);opacity:.25;transition:all .7s .2s;}
.safe.light .item{opacity:1;transform:none;}
.i1{left:12%;top:14%}.i2{left:44%;top:14%}.i3{left:72%;top:14%}.i4{left:20%;top:55%}.i5{left:58%;top:55%}
.mote{position:absolute;width:3px;height:3px;border-radius:50%;background:#bae6fd;opacity:0;}
.safe.light .mote{animation:float 4s linear infinite;}
.m1{left:25%;top:80%}.m2{left:50%;top:90%;animation-delay:1.2s!important}.m3{left:75%;top:85%;animation-delay:2.2s!important}
@keyframes float{0%{transform:translateY(0);opacity:0}20%{opacity:.9}100%{transform:translateY(-120px);opacity:0}}
.door{position:absolute;inset:14px;border-radius:8px;transform-origin:left center;transition:transform 1.25s cubic-bezier(.65,0,.25,1);
  background:linear-gradient(145deg,#7587a1,#3b4a62);box-shadow:inset 0 2px 0 rgba(255,255,255,.28),inset 0 -3px 10px rgba(0,0,0,.35),4px 0 12px rgba(0,0,0,.35);}
.safe.open .door{transform:rotateY(-112deg);}
.plate{position:absolute;left:50%;top:10px;transform:translateX(-50%);font-size:10px;letter-spacing:2px;color:#cbd5e1;background:rgba(15,23,42,.55);padding:2px 8px;border-radius:4px;}
.dial{position:absolute;left:50%;top:50%;width:84px;height:84px;margin:-38px 0 0 -42px;border-radius:50%;
  background:conic-gradient(from 0deg,#94a3b8,#e2e8f0,#64748b,#cbd5e1,#94a3b8,#e2e8f0,#64748b,#cbd5e1,#94a3b8);
  box-shadow:0 4px 10px rgba(0,0,0,.5),inset 0 0 0 5px #475569,inset 0 0 0 7px rgba(255,255,255,.25);transition:transform 1.3s cubic-bezier(.3,.1,.2,1);}
.dial::before{content:"";position:absolute;inset:26px;border-radius:50%;background:radial-gradient(circle at 35% 30%,#e2e8f0,#475569);box-shadow:0 2px 4px rgba(0,0,0,.5);}
.dial i{position:absolute;left:50%;top:50%;width:6px;height:46px;margin:-23px 0 0 -3px;background:#1e293b;border-radius:3px;}
.dial i:nth-child(2){transform:rotate(60deg)}.dial i:nth-child(3){transform:rotate(120deg)}
.safe.locked .dial{animation:breathe 3s ease-in-out infinite;}
@keyframes breathe{0%,100%{box-shadow:0 4px 10px rgba(0,0,0,.5),inset 0 0 0 5px #475569,0 0 0 0 rgba(248,113,113,0)}50%{box-shadow:0 4px 10px rgba(0,0,0,.5),inset 0 0 0 5px #475569,0 0 14px 3px rgba(248,113,113,.35)}}
.led{position:absolute;right:12px;top:12px;width:13px;height:13px;border-radius:50%;background:#ef4444;box-shadow:0 0 10px #ef4444;transition:background .3s,box-shadow .3s;}
.safe.unlocked .led{background:#34d399;box-shadow:0 0 12px #34d399;}
.safe.working .led{background:#fbbf24;box-shadow:0 0 12px #fbbf24;animation:blink .35s steps(2) infinite;}
@keyframes blink{50%{opacity:.25}}
.bolt{position:absolute;right:-10px;width:20px;height:16px;border-radius:3px;background:linear-gradient(180deg,#e2e8f0,#94a3b8);box-shadow:0 2px 4px rgba(0,0,0,.5);transition:right .55s cubic-bezier(.5,0,.3,1);}
.b1{top:22%}.b2{top:48%}.b3{top:74%}
.safe.unlocked .bolt{right:3px;}
.handle{position:absolute;left:10px;top:50%;width:8px;height:56px;margin-top:-28px;border-radius:4px;background:linear-gradient(90deg,#cbd5e1,#64748b);box-shadow:0 2px 4px rgba(0,0,0,.5);}
.row{display:flex;gap:12px;margin-top:12px;flex-wrap:wrap;align-items:stretch;}
.panel{flex:1;min-width:190px;border:1px solid rgba(255,255,255,.14);border-radius:12px;padding:10px 12px;background:rgba(255,255,255,.05);}
.ttl{font-size:11px;color:#94a3b8;margin-bottom:6px;letter-spacing:.5px;}
.status{display:inline-flex;align-items:center;gap:8px;font-weight:600;font-size:15px;padding:3px 12px;border-radius:999px;border:1px solid;}
.st-lock{color:#fca5a5;border-color:rgba(248,113,113,.5);background:rgba(239,68,68,.14);}
.st-open{color:#6ee7b7;border-color:rgba(52,211,153,.5);background:rgba(16,185,129,.14);}
.st-work{color:#fde68a;border-color:rgba(251,191,36,.5);background:rgba(245,158,11,.14);}
.note{font-size:12px;color:#94a3b8;margin-top:6px;min-height:16px;}
.gauge{position:relative;width:170px;height:124px;margin:0 auto;}
.gauge svg{width:100%;height:96px;overflow:visible;}
.needle{transform-origin:85px 85px;transition:transform 1.4s cubic-bezier(.4,.1,.2,1);}
.ang{position:absolute;left:0;right:0;bottom:0;text-align:center;font-size:19px;font-weight:600;color:#f1f5f9;}
.steps{list-style:none;display:grid;gap:5px;font-size:12.5px;color:#94a3b8;}
.steps li{display:flex;align-items:center;gap:8px;transition:color .3s;}
.steps li::before{content:"";width:9px;height:9px;border-radius:50%;background:#334155;transition:all .3s;flex:none;}
.steps li.on{color:#fde68a;}.steps li.on::before{background:#fbbf24;box-shadow:0 0 8px #fbbf24;}
.steps li.done{color:#a7f3d0;}.steps li.done::before{background:#34d399;}
button{margin-top:8px;font:inherit;font-size:12.5px;color:#e2e8f0;cursor:pointer;padding:6px 12px;border-radius:8px;border:1px solid rgba(255,255,255,.26);background:linear-gradient(180deg,rgba(255,255,255,.16),rgba(10,30,52,.4));}
button:hover{border-color:rgba(186,230,253,.7);}
.laser{position:absolute;left:8%;right:8%;top:6%;height:2px;border-radius:2px;background:linear-gradient(90deg,transparent,#38bdf8,transparent);box-shadow:0 0 14px #38bdf8;opacity:0;pointer-events:none;z-index:5;}
.stage.scan .laser{opacity:1;animation:scan 1.1s ease-in-out infinite alternate;}
@keyframes scan{from{top:6%}to{top:92%}}
.stamp{position:absolute;top:12px;left:50%;transform:translateX(-50%);padding:4px 16px;border:2px solid;border-radius:8px;font-weight:700;letter-spacing:3px;font-size:14px;opacity:0;pointer-events:none;z-index:6;}
.stamp.ok{color:#6ee7b7;border-color:#34d399;background:rgba(16,185,129,.16);}
.stamp.lk{color:#fca5a5;border-color:#f87171;background:rgba(239,68,68,.16);}
.stamp.show{animation:stampIn 1.7s ease forwards;}
@keyframes stampIn{0%{opacity:0;transform:translateX(-50%) scale(1.9)}14%{opacity:1;transform:translateX(-50%) scale(1)}78%{opacity:1}100%{opacity:0;transform:translateX(-50%) scale(1)}}
.safe.shake{animation:shake .38s;}
@keyframes shake{0%,100%{transform:none}20%{transform:translateX(-5px)}40%{transform:translateX(5px)}60%{transform:translateX(-3px)}80%{transform:translateX(3px)}}
.chips{display:grid;gap:5px;font-size:12px;}
.chip{display:flex;align-items:center;gap:7px;color:#cbd5e1;animation:chipIn .5s ease backwards;}
.chip b{font-weight:600;padding:1px 8px;border-radius:999px;font-size:11px;border:1px solid;}
.chip b.u{color:#6ee7b7;border-color:rgba(52,211,153,.5);}.chip b.d{color:#fca5a5;border-color:rgba(248,113,113,.5);}
.chip span{color:#94a3b8;}
@keyframes chipIn{from{opacity:0;transform:translateX(-10px)}to{opacity:1;transform:none}}
@media (prefers-reduced-motion:reduce){*{animation:none!important;transition-duration:.01s!important;}}
</style></head><body><div class="wrap">
<div class="stage" id="stage"><div class="floor"></div><div class="laser"></div><div class="stamp" id="stamp"></div>
  <div class="safe locked" id="safe">
    <div class="cav"><div class="shelf s1"></div><div class="shelf s2"></div>
      <div class="item i1">🔧</div><div class="item i2">🔨</div><div class="item i3">🪛</div><div class="item i4">📦</div><div class="item i5">🔦</div>
      <div class="mote m1"></div><div class="mote m2"></div><div class="mote m3"></div></div>
    <div class="door"><div class="plate">SMART DRAWER</div><div class="led"></div>
      <div class="dial" id="dial"><i></i><i></i><i></i></div><div class="handle"></div>
      <div class="bolt b1"></div><div class="bolt b2"></div><div class="bolt b3"></div></div>
  </div>
</div>
<div class="row">
  <div class="panel"><div class="ttl">สถานะตู้</div><span class="status st-lock" id="st">LOCK · ล็อกอยู่</span><div class="note" id="note"></div>
    <button id="demo">▶ ทดสอบอนิเมชัน (ไม่ส่งคำสั่งจริง)</button> <button id="snd">🔇 เสียง: ปิด</button></div>
  <div class="panel"><div class="ttl">มุมเซอร์โว (SERVO ANGLE)</div>
    <div class="gauge"><svg viewBox="0 0 170 96"><path d="M10 85 A75 75 0 0 1 160 85" fill="none" stroke="#1e293b" stroke-width="12" stroke-linecap="round"/>
      <path d="M10 85 A75 75 0 0 1 85 10" fill="none" stroke="#34d399" stroke-width="12" stroke-linecap="round" opacity=".85"/>
      <path d="M85 10 A75 75 0 0 1 160 85" fill="none" stroke="#f87171" stroke-width="12" stroke-linecap="round" opacity=".85"/>
      <g class="needle" id="needle"><line x1="85" y1="85" x2="24" y2="85" stroke="#f1f5f9" stroke-width="3" stroke-linecap="round"/><circle cx="85" cy="85" r="6" fill="#f1f5f9"/></g></svg>
      <div class="ang" id="ang">180°</div></div></div>
  <div class="panel"><div class="ttl">ลำดับการทำงาน</div>
    <ul class="steps" id="steps"><li>1 รับคำสั่ง MQTT</li><li>2 เซอร์โวหมุน</li><li>3 ปลดสลัก/ใส่สลัก</li><li>4 ประตูเปิด/ปิด</li></ul></div>
</div></div>
<script>
const STATE="__STATE__",PREV="__PREV__",PENDING=__PENDING__;
const safe=document.getElementById('safe'),st=document.getElementById('st'),note=document.getElementById('note'),
  needle=document.getElementById('needle'),ang=document.getElementById('ang'),dial=document.getElementById('dial'),
  steps=[...document.querySelectorAll('#steps li')];
let cur=PREV,busy=false,angle=PREV==='UP'?0:180,dialDeg=0;
const stage=document.getElementById('stage'),stampEl=document.getElementById('stamp'),sndBtn=document.getElementById('snd');
let sndOn=false,ac=null;
function beep(f,d,type,vol){if(!sndOn)return;try{ac=ac||new (window.AudioContext||window.webkitAudioContext)();const o=ac.createOscillator(),g=ac.createGain();
  o.type=type||'sine';o.frequency.value=f;g.gain.value=vol||.05;o.connect(g);g.connect(ac.destination);o.start();g.gain.exponentialRampToValueAtTime(.0001,ac.currentTime+d);o.stop(ac.currentTime+d);}catch(e){}}
function whirr(){for(let i=0;i<8;i++)setTimeout(()=>beep(280+i*45,.12,'sawtooth',.02),i*130);}
function clunk(){beep(90,.28,'square',.08);}
function stamp(ok){stampEl.className='stamp '+(ok?'ok':'lk');stampEl.textContent=ok?'ACCESS GRANTED':'LOCKED';void stampEl.offsetWidth;stampEl.classList.add('show');}
function shake(){safe.classList.remove('shake');void safe.offsetWidth;safe.classList.add('shake');}
sndBtn.addEventListener('click',()=>{sndOn=!sndOn;sndBtn.textContent=sndOn?'🔊 เสียง: เปิด':'🔇 เสียง: ปิด';beep(660,.12,'sine',.05);});
function setStatus(kind,txt){st.className='status '+kind;st.textContent=txt;}
function setStep(n){steps.forEach((li,i)=>{li.className=i<n?'done':(i===n?'on':'');});}
function tween(to,ms){const from=angle,t0=performance.now();angle=to;needle.style.transform='rotate('+to+'deg)';
  const f=now=>{const p=Math.min(1,(now-t0)/ms),e=1-Math.pow(1-p,3);ang.textContent=Math.round(from+(to-from)*e)+'°';if(p<1)requestAnimationFrame(f);};requestAnimationFrame(f);}
function spin(d){dialDeg+=d;dial.style.transform='rotate('+dialDeg+'deg)';}
function statics(s){
  const up=s==='UP';safe.classList.toggle('open',up);safe.classList.toggle('unlocked',up);safe.classList.toggle('light',up);safe.classList.toggle('locked',!up);
  needle.style.transform='rotate('+(up?0:180)+'deg)';ang.textContent=(up?0:180)+'°';
  setStatus(up?'st-open':'st-lock',up?'OPEN · เปิดอยู่':'LOCK · ล็อกอยู่');steps.forEach(li=>li.className=PENDING?'':'done');
}
function run(target,cb){
  if(busy)return;busy=true;const opening=target==='UP';
  safe.classList.add('working');stage.classList.add('scan');beep(880,.1,'sine',.05);setStatus('st-work',opening?'กำลังเปิด…':'กำลังล็อก…');note.textContent='';setStep(0);
  const T=(ms,f)=>setTimeout(f,ms);
  if(opening){
    T(500,()=>{setStep(1);tween(0,1400);spin(720);whirr();});
    T(1500,()=>{setStep(2);safe.classList.add('unlocked');clunk();});
    T(2100,()=>{setStep(3);safe.classList.add('open');safe.classList.remove('locked');beep(180,.5,'triangle',.05);});
    T(2900,()=>{safe.classList.add('light');});
    T(3500,()=>{safe.classList.remove('working');stage.classList.remove('scan');setStatus('st-open','OPEN · เปิดอยู่');setStep(4);stamp(true);beep(660,.12,'sine',.06);setTimeout(()=>beep(990,.2,'sine',.06),140);cur='UP';busy=false;cb&&cb();});
  }else{
    T(400,()=>{setStep(3);safe.classList.remove('light');});
    T(700,()=>{safe.classList.remove('open');});
    T(2100,()=>{setStep(2);safe.classList.remove('unlocked');safe.classList.add('locked');clunk();shake();});
    T(2600,()=>{setStep(1);tween(180,1400);spin(-720);whirr();});
    T(4100,()=>{safe.classList.remove('working');stage.classList.remove('scan');setStatus('st-lock','LOCK · ล็อกอยู่');setStep(4);stamp(false);beep(220,.3,'square',.06);cur='DOWN';busy=false;cb&&cb();});
  }
}
function waitNote(){if(PENDING){note.textContent='ส่งคำสั่งแล้ว รอ ESP8266 ยืนยันสถานะ…';}}
statics(PREV);
if(STATE!==PREV){setTimeout(()=>run(STATE,waitNote),500);}else{waitNote();}
document.getElementById('demo').addEventListener('click',()=>{if(!busy){run(cur==='UP'?'DOWN':'UP',()=>{note.textContent='(โหมดทดสอบ: ยังไม่ได้สั่งบอร์ดจริง)';});}});
</script></body></html>
"""
    return (tpl.replace("__STATE__", "UP" if state == "UP" else "DOWN")
               .replace("__PREV__", "UP" if prev == "UP" else "DOWN")
               .replace("__PENDING__", "true" if pending else "false"))


def _alarm_charts_html(spec):
    """สร้าง HTML กราฟ 4 ช่อง (Bar / Doughnut / Line / Hourly Bar) ด้วย Chart.js ตามแบบแดชบอร์ดตัวอย่าง"""
    payload = json.dumps(spec, ensure_ascii=False).replace("</", "<\\/")
    tpl = """
<!DOCTYPE html><html><head><meta charset="utf-8">
<script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
<style>
  *{margin:0;padding:0;box-sizing:border-box;font-family:'IBM Plex Sans Thai','Segoe UI',system-ui,sans-serif;}
  html,body{overflow:hidden;}
  body{background:transparent;color:#f1f5f9;padding:2px;}
  .grid{display:grid;grid-template-columns:repeat(2,1fr);gap:16px;}
  @media (max-width:700px){.grid{grid-template-columns:1fr;}}
  .card{background:linear-gradient(145deg,rgba(255,255,255,0.08),rgba(21,28,44,0.62));border:1px solid rgba(255,255,255,0.16);
        border-radius:14px;padding:14px 16px;box-shadow:0 8px 26px rgba(0,10,30,0.35),inset 0 1px 0 rgba(255,255,255,0.18);}
  .ttl{font-size:0.74rem;color:#cbd5e1;font-weight:600;margin-bottom:6px;}
  .box{position:relative;height:250px;width:100%;}
  #err{display:none;color:#fbbf24;font-size:0.85rem;padding:10px;}
</style></head><body>
<div id="err">⚠️ โหลด Chart.js ไม่สำเร็จ (ต้องเชื่อมต่ออินเทอร์เน็ตเพื่อแสดงกราฟ)</div>
<div class="grid">
  <div class="card"><div class="ttl" id="t1"></div><div class="box"><canvas id="c1"></canvas></div></div>
  <div class="card"><div class="ttl" id="t2"></div><div class="box"><canvas id="c2"></canvas></div></div>
  <div class="card"><div class="ttl" id="t3"></div><div class="box"><canvas id="c3"></canvas></div></div>
  <div class="card"><div class="ttl" id="t4"></div><div class="box"><canvas id="c4"></canvas></div></div>
</div>
<script>
const S = __PAYLOAD__;
['t1','t2','t3','t4'].forEach((id,i)=>{document.getElementById(id).textContent=S.titles[i];});
if (typeof Chart === 'undefined') { document.getElementById('err').style.display='block'; }
else {
  Chart.defaults.color = '#94a3b8';
  const grid = {color:'rgba(148,163,184,0.16)'};
  const opts = (noScale) => ({
    responsive:true, maintainAspectRatio:false,
    plugins:{legend:{labels:{color:'#94a3b8',font:{size:11}}}},
    scales: noScale ? {} : {
      x:{ticks:{color:'#94a3b8',maxRotation:0,autoSkip:true},grid:grid},
      y:{beginAtZero:true,ticks:{color:'#94a3b8',precision:0},grid:grid}
    }
  });
  new Chart(document.getElementById('c1'),{type:'bar',
    data:{labels:S.labels,datasets:[{label:S.l1,data:S.counts,backgroundColor:S.colors,borderRadius:6}]},options:opts(false)});
  new Chart(document.getElementById('c2'),{type:'doughnut',
    data:{labels:S.labels,datasets:[{data:S.counts,backgroundColor:S.colors,borderWidth:2,borderColor:'#151c2c'}]},options:opts(true)});
  new Chart(document.getElementById('c3'),{type:'line',
    data:{labels:S.dates,datasets:[{label:S.l3,data:S.dateCounts,borderColor:S.trendColor,backgroundColor:S.trendFill,fill:true,tension:0.3}]},options:opts(false)});
  new Chart(document.getElementById('c4'),{type:'bar',
    data:{labels:S.hours,datasets:[{label:S.l4,data:S.hourCounts,backgroundColor:S.hourColor,borderRadius:4}]},options:opts(false)});
}
function __fit(){try{const h=Math.ceil(document.body.getBoundingClientRect().height)+8;
  if(window.frameElement){window.frameElement.style.height=h+'px';window.frameElement.setAttribute('height',h);}}catch(e){}}
window.addEventListener('load',__fit);window.addEventListener('resize',__fit);setTimeout(__fit,250);setTimeout(__fit,1400);
</script></body></html>
"""
    return tpl.replace("__PAYLOAD__", payload)

def render_alarm_dashboard(kind, df):
    """แดชบอร์ดสถิติ Water Alarm (kind='water') / Fire Alarm (kind='fire'): ตัวกรอง + KPI 3 ใบ + กราฟ 4 ช่อง + ตารางประวัติ"""
    is_fire = kind == "fire"
    p = f"{kind}_dash"
    if df is None or df.empty:
        st.info("ยังไม่มีประวัติสัญญาณแจ้งเตือนอัคคีภัยในฐานข้อมูล" if is_fire else "ยังไม่มีข้อมูลประวัติระดับน้ำในฐานข้อมูล")
        return

    d = df.copy()
    for col in ("datetime", "location", "status"):
        if col not in d.columns:
            d[col] = ""
    d["dt"] = pd.to_datetime(d["datetime"], errors="coerce")
    d = d.dropna(subset=["dt"]).copy()
    if d.empty:
        st.warning("พบข้อมูลแต่รูปแบบวัน-เวลาอ่านไม่ได้ (ต้องเป็น YYYY-MM-DD HH:MM:SS)")
        return
    d["year"] = d["dt"].dt.strftime("%Y")
    d["month"] = d["dt"].dt.strftime("%m")
    d["date"] = d["dt"].dt.strftime("%Y-%m-%d")
    d["hour"] = d["dt"].dt.hour
    d["status"] = d["status"].astype(str).str.upper().str.strip()
    d["loc_text"] = d["location"].astype(str).str.replace(r"\s*\n\s*", " ", regex=True).str.strip()
    d["zone"] = d["loc_text"].map(classify_fire_zone) if is_fire else d["location"].map(norm_water_loc)
    inc_word = "ALERT" if is_fire else "ALARM"

    # ---------- แถบตัวกรอง ----------
    year_opts = ["ALL"] + sorted(d["year"].unique().tolist(), reverse=True)
    zone_opts = ["ALL"] + (list(FIRE_ZONE_NAME.keys()) if is_fire else [z for z, _ in WATER_ZONES])
    zone_name = FIRE_ZONE_NAME if is_fire else WATER_ZONE_NAME
    status_opts = ["ALL", "ALERT", "CLEAR"] if is_fire else ["ALL", "ALARM", "NORMAL"]

    def _reset_filters():
        for k in ("year", "month", "zone", "status"):
            st.session_state[f"{p}_{k}"] = "ALL"
        st.session_state[f"{p}_search"] = ""

    c1, c2, c3, c4, c5 = st.columns([1, 1.1, 1.3, 1, 0.9])
    sel_year = c1.selectbox("กรองตามปี (Year)", year_opts, key=f"{p}_year",
                            format_func=lambda v: "ทุกปี (All Years)" if v == "ALL" else v)
    sel_month = c2.selectbox("กรองตามเดือน (Month)", TH_MONTH_OPTS, key=f"{p}_month",
                             format_func=lambda v: TH_MONTH_NAME[v])
    sel_zone = c3.selectbox("อาคาร/โซน (Zone)" if is_fire else "ตำแหน่ง (Location)", zone_opts, key=f"{p}_zone",
                            format_func=lambda v: ("ทุกสถานที่ (All Areas)" if is_fire else "ทั้งหมด (All Pumps)") if v == "ALL" else zone_name.get(v, v))
    sel_status = c4.selectbox("สถานะ (Status)", status_opts, key=f"{p}_status",
                              format_func=lambda v: "ทุกสถานะ (All Status)" if v == "ALL" else v)
    c5.markdown("<div style='height:1.85rem'></div>", unsafe_allow_html=True)
    c5.button("🔄 ล้างการกรอง", key=f"{p}_reset", on_click=_reset_filters, use_container_width=True)

    f = d
    if sel_year != "ALL":
        f = f[f["year"] == sel_year]
    if sel_month != "ALL":
        f = f[f["month"] == sel_month]
    if sel_zone != "ALL":
        f = f[f["zone"] == sel_zone]
    if sel_status != "ALL":
        f = f[f["status"].str.contains(sel_status, na=False)]
    inc = f[f["status"].str.contains(inc_word, na=False)]

    # ---------- สรุปตัวเลข ----------
    if is_fire:
        bucket_keys = [k for k, _ in FIRE_BUCKETS]
        bucket_names = [n for _, n in FIRE_BUCKETS]
        bucket_series = inc["zone"].where(inc["zone"].isin(["A", "B", "C", "D"]), "OTHER")
    else:
        bucket_keys = [k for k, _ in WATER_ZONES]
        bucket_names = [n for _, n in WATER_ZONES]
        bucket_series = inc["zone"]
    counts = [int((bucket_series == k).sum()) for k in bucket_keys]

    if sum(counts) > 0:
        top_i = max(range(len(counts)), key=lambda i: counts[i])
        top_txt = f"{bucket_names[top_i]} ({counts[top_i]} ครั้ง)"
    else:
        top_txt = "-"
    if not inc.empty:
        hc = inc["hour"].value_counts()
        ph, pn = int(hc.idxmax()), int(hc.max())
        peak_txt = f"{ph:02d}:00 - {ph:02d}:59 น. ({pn} ครั้ง)"
    else:
        peak_txt = "-"

    if is_fire:
        kpis = [
            ("จำนวนการเตือนภัย (FIRE INCIDENT COUNT)", str(len(inc)), "#ff334b", "จำนวนครั้งที่ตรวจพบอัคคีภัยตามตัวกรอง"),
            ("อาคาร/โซนเสี่ยงสูงสุด (MOST TRIGGERED ZONE)", top_txt, "#f59e0b", "พื้นที่ที่ส่งสัญญาณอลามบ่อยที่สุด"),
            ("ช่วงเวลาเกิดเหตุสูงสุด (PEAK ALARM HOUR)", peak_txt, "#8b5cf6", "ชั่วโมงในรอบวันที่เกิดเหตุบ่อยที่สุด"),
        ]
    else:
        kpis = [
            ("จำนวนการแจ้งเตือน (FILTERED WATER ALARMS)", str(len(inc)), "#00f2fe", "จำนวนครั้งที่เกิด Alarm ในช่วงที่เลือก"),
            ("จุดเสี่ยงแจ้งเตือนสูงสุด (MOST FREQUENT)", top_txt, "#f59e0b", "ตำแหน่งที่มีอัตราการเกิด Alarm สูงสุด"),
            ("ช่วงเวลาเสี่ยงสูง (PEAK ALARM HOUR)", peak_txt, "#8b5cf6", "ชั่วโมงในรอบวันที่เกิด Alarm ถี่ที่สุด"),
        ]
    cards = "".join(
        f'<div class="glass-kpi"><div class="top"><span class="lbl">{esc(lbl)}</span></div>'
        f'<div class="val" style="color:{col} !important;">{esc(val)}</div><div class="sub">{esc(sub)}</div></div>'
        for lbl, val, col, sub in kpis
    )
    st.markdown(f'<div class="kpi-grid" style="grid-template-columns:repeat(auto-fit,minmax(250px,1fr));">{cards}</div>', unsafe_allow_html=True)

    # ---------- กราฟ 4 ช่อง ----------
    day_counts = inc["date"].value_counts().sort_index()
    hour_counts = [int((inc["hour"] == h).sum()) for h in range(24)]
    if is_fire:
        titles = ["1. สถิติการเกิดเหตุแยกตามอาคาร (FIRE INCIDENTS BY BUILDING)",
                  "2. สัดส่วน % การแจ้งเตือนแต่ละอาคาร (BUILDING ALARM DISTRIBUTION)",
                  "3. แนวโน้มการแจ้งเตือนตามวัน (FIRE INCIDENTS TIMELINE)",
                  "4. ช่วงเวลาการเกิด FIRE ALARM ในรอบวัน (PEAK HOUR ANALYSIS)"]
        labels3 = ("จำนวนเหตุการณ์เตือนภัย", "จำนวนเหตุการณ์ต่อวัน", "ความถี่ Fire Alarm แต่ละชั่วโมง")
        trend_c, trend_f, hour_c = "#ff416c", "rgba(255, 65, 108, 0.12)", "#ff4b2b"
    else:
        titles = ["1. จำนวนครั้งการแจ้งเตือนแยกตามจุด (WATER ALARM COUNT)",
                  "2. สัดส่วนเปอร์เซ็นต์การเกิด ALARM (WATER ALARM DISTRIBUTION %)",
                  "3. แนวโน้มการแจ้งเตือนตามช่วงเวลา (TIMELINE TREND)",
                  "4. ช่วงเวลาการเกิด ALARM ในรอบวัน (PEAK HOUR 00:00 - 23:00)"]
        labels3 = ("จำนวนครั้งที่แจ้งเตือน", "จำนวน Alarm ต่อวัน", "ความถี่การเกิด Alarm ในแต่ละชั่วโมง")
        trend_c, trend_f, hour_c = "#00f2fe", "rgba(0, 242, 254, 0.12)", "#8b5cf6"
    spec = {
        "titles": titles, "labels": bucket_names, "counts": counts, "colors": ALARM_BUCKET_COLORS,
        "l1": labels3[0], "l3": labels3[1], "l4": labels3[2],
        "dates": day_counts.index.tolist(), "dateCounts": [int(v) for v in day_counts.values],
        "hours": [f"{h:02d}:00" for h in range(24)], "hourCounts": hour_counts,
        "trendColor": trend_c, "trendFill": trend_f, "hourColor": hour_c,
    }
    chart_html = _alarm_charts_html(spec)  # ข้อมูลในกราฟเป็นตัวเลข/ชื่อมาตรฐานเท่านั้น ไม่ใส่ข้อความดิบจาก MQTT
    if hasattr(st, "iframe"):
        st.iframe(chart_html, height=650)  # Streamlit รุ่นใหม่ (components.html ถูกเลิกใช้)
    else:
        components.html(chart_html, height=650, scrolling=False)

    # ---------- ตารางประวัติ ----------
    st.markdown(f"##### {'ประวัติบันทึกสัญญาณแจ้งเตือนอัคคีภัย (Fire Alarm Log History)' if is_fire else 'ประวัติการบันทึกระดับน้ำ (Water Level Incident History)'}")
    t1, t2 = st.columns([3, 1.2])
    q = t1.text_input("🔍 ค้นหาในตาราง", key=f"{p}_search", placeholder="พิมพ์วันที่ ตำแหน่ง หรือสถานะ...", label_visibility="collapsed")
    full_csv = df[[c for c in ("datetime", "location", "status") if c in df.columns]].rename(
        columns={"datetime": "DateTime", "location": "Location", "status": "Status"}
    ).to_csv(index=False).encode("utf-8-sig")
    t2.download_button("📥 โหลด Fire CSV" if is_fire else "📥 โหลด CSV ทั้งหมด", data=full_csv,
                       file_name="fire_log.csv" if is_fire else "water_log.csv", mime="text/csv",
                       key=f"{p}_dl", use_container_width=True)

    t = f.sort_values("dt", ascending=False)
    if is_fire:
        disp = t["loc_text"]  # Fire: แสดงข้อความตำแหน่งเต็ม (อาคาร/ชั้น/โซน)
    else:
        disp = t["zone"].map(lambda z: zone_name.get(z, ""))  # Water: แสดงชื่อปั๊มมาตรฐาน
        disp = disp.where(disp != "", t["loc_text"])
    t = t.assign(disp=disp)
    if q.strip():
        ql = q.strip().lower()
        mask = (t["datetime"].astype(str).str.lower().str.contains(ql, regex=False) |
                t["disp"].str.lower().str.contains(ql, regex=False) |
                t["status"].str.lower().str.contains(ql, regex=False))
        t = t[mask]
    shown = t.head(50)
    if shown.empty:
        st.info("ไม่พบประวัติการแจ้งเตือนตามเงื่อนไข")
    else:
        view = pd.DataFrame({
            "วัน-เวลา (Date Time)": shown["datetime"].astype(str).values,
            "อาคาร / ชั้น / โซน (Location Details)" if is_fire else "ตำแหน่ง (Location)": shown["disp"].values,
            "สถานะ (Status)": [("🔴 " if inc_word in s_ else "🟢 ") + s_ for s_ in shown["status"]],
        })
        st.dataframe(view, hide_index=True, use_container_width=True)
        st.caption(f"แสดง {len(shown)} จาก {len(t)} รายการล่าสุดตามตัวกรอง (สูงสุด 50 รายการ)")


def keyed_container(key, **kwargs):
    if kwargs.get("height", 0) is None:
        kwargs.pop("height")  # height=None = สูงตามเนื้อหา (Streamlit รุ่นใหม่ไม่รับค่า None)
    try:
        return st.container(key=key, **kwargs)
    except TypeError:
        return st.container(**kwargs)

def switch_role(new_role):
    st.session_state.role = new_role
    st.session_state.original_role = ROLE_ADMIN
    tk = st.session_state.get("token")
    if tk:
        db.sessions.update_one({"token": tk}, {"$set": {"role": new_role}})
    st.rerun()

# =====================================================================
#  ADMIN DASHBOARD V2 - COOL OCEAN GLASSMORPHISM UI (NO ORANGE SELECTED BG)
# =====================================================================
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Sans+Thai:wght@400;500;600;700&family=Plus+Jakarta+Sans:wght@500;600;700;800&display=swap');

:root {
  color-scheme: dark;
  --bg-main: #08121E;
  --bg-mesh:
    radial-gradient(at 15% 10%, rgba(14, 165, 233, 0.20) 0px, transparent 52%),
    radial-gradient(at 85% 15%, rgba(56, 189, 248, 0.14) 0px, transparent 48%),
    radial-gradient(at 50% 90%, rgba(20, 184, 166, 0.10) 0px, transparent 55%),
    linear-gradient(160deg, #07101C 0%, #0C1B2E 55%, #081320 100%);
  --glass-surface: rgba(16, 30, 48, 0.65);
  --glass-surface-strong: rgba(13, 24, 40, 0.84);
  --glass-border: rgba(148, 163, 184, 0.16);
  --glass-border-active: rgba(56, 189, 248, 0.55);
  --ink: #F8FAFC;
  --muted: #94A3B8;
  --cyan: #38BDF8;
  --sky: #0EA5E9;
  --teal: #14B8A6;
  --ok: #10B981;
  --warn: #F59E0B;
  --bad: #EF4444;
}

.stApp, .stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp p, .stApp label, .stApp li,
.stApp input, .stApp textarea, .stApp button, .stApp [data-baseweb="tab"], .stApp [data-baseweb="select"] {
  font-family: 'IBM Plex Sans Thai', 'Plus Jakarta Sans', system-ui, -apple-system, sans-serif;
  color: var(--ink) !important;
}

.stApp {
  background-color: var(--bg-main) !important;
  background-image: var(--bg-mesh) !important;
  background-attachment: fixed !important;
  color: var(--ink);
}

header[data-testid="stHeader"] { display: none !important; height: 0 !important; }
div[data-testid="stToolbar"], div[data-testid="stDecoration"], .stAppToolbar,
.stAppDeployButton, button[title*="Fork"], a[title*="GitHub"] {
  display: none !important;
  visibility: hidden !important;
  height: 0 !important;
}
footer { visibility: hidden !important; display: none !important; }
#MainMenu { visibility: hidden !important; display: none !important; }
.stDeployButton { display: none !important; }
[data-testid="stStatusWidget"] { display: none !important; }

.block-container {
  padding-top: 0.65rem !important;
  padding-bottom: 3rem !important;
  max-width: 1380px !important;
}

/* --- SIDEBAR: ADMIN DASHBOARD V2 FROSTED SLATE-BLUE --- */
section[data-testid="stSidebar"] {
  background: linear-gradient(180deg, rgba(10, 21, 36, 0.92) 0%, rgba(7, 15, 27, 0.96) 100%) !important;
  border-right: 1px solid var(--glass-border) !important;
  backdrop-filter: blur(22px) !important;
}

.brand-box {
  display: flex; align-items: center; gap: 0.75rem;
  padding: 0.75rem 0.9rem; margin-bottom: 0.75rem;
  border-radius: 14px;
  background: rgba(14, 165, 233, 0.10);
  border: 1px solid rgba(56, 189, 248, 0.25);
}
.brand-logo {
  width: 2.35rem; height: 2.35rem; border-radius: 10px;
  background: linear-gradient(135deg, #0EA5E9, #2563EB);
  display: flex; align-items: center; justify-content: center;
  font-weight: 800; font-size: 1.15rem; color: #fff;
  box-shadow: 0 4px 14px rgba(14, 165, 233, 0.35);
}
.brand-title { font-weight: 800; font-size: 0.95rem; letter-spacing: 0.3px; color: #F8FAFC; line-height: 1.15; }
.brand-sub { font-size: 0.72rem; color: #94A3B8; }

.user-card {
  display: flex; align-items: center; gap: .75rem; padding: .7rem .85rem;
  border: 1px solid var(--glass-border); border-radius: 14px;
  background: rgba(255, 255, 255, 0.03);
  margin-bottom: 0.75rem;
}
.avatar {
  width: 2.3rem; height: 2.3rem; border-radius: 50%;
  background: rgba(56, 189, 248, 0.18);
  border: 1px solid rgba(56, 189, 248, 0.45);
  color: #38BDF8 !important; display: flex; align-items: center; justify-content: center;
  font-weight: 800; flex: none;
}
.u-name { font-weight: 700; font-size: 0.9rem; color: #F8FAFC; }
.u-role { font-size: 0.74rem; color: var(--muted); }

/* Sidebar Radio Navigation - Clean Translucent Pill (No Orange!) */
section[data-testid="stSidebar"] .stRadio > div[role="radiogroup"] > label {
  padding: 0.52rem 0.75rem !important;
  border-radius: 10px !important;
  margin-bottom: 0.22rem !important;
  border: 1px solid transparent !important;
  background: transparent !important;
  transition: all 0.16s ease !important;
}
section[data-testid="stSidebar"] .stRadio > div[role="radiogroup"] > label:hover {
  background: rgba(255, 255, 255, 0.04) !important;
  border-color: rgba(148, 163, 184, 0.14) !important;
}
section[data-testid="stSidebar"] .stRadio > div[role="radiogroup"] > label:has(input:checked) {
  background: rgba(56, 189, 248, 0.13) !important;
  border: 1px solid rgba(56, 189, 248, 0.42) !important;
  box-shadow: inset 3px 0 0 #38BDF8 !important;
}

/* --- TOP BAR / HERO CARD --- */
.app-hero {
  background: var(--glass-surface);
  backdrop-filter: blur(20px);
  border-radius: 16px;
  padding: 0.85rem 1.2rem;
  border: 1px solid var(--glass-border);
  box-shadow: 0 8px 28px rgba(0, 0, 0, 0.25);
  display: flex; justify-content: space-between; align-items: center; gap: 0.75rem; flex-wrap: wrap;
  margin-bottom: 0.85rem;
}
.app-hero .t { font-size: 1.18rem; font-weight: 800; color: #FFFFFF; letter-spacing: 0.2px; }
.app-hero .s { font-size: 0.78rem; color: #94A3B8; margin-top: 0.12rem; }
.badge-row { display: flex; gap: 0.45rem; align-items: center; flex-wrap: wrap; }
.status-pill-top {
  padding: 0.25rem 0.7rem; border-radius: 999px; font-size: 0.73rem; font-weight: 600;
  display: inline-flex; align-items: center; gap: 0.35rem;
  border: 1px solid var(--glass-border); background: rgba(15, 23, 42, 0.6);
}
.status-pill-top.ok { color: #34D399 !important; border-color: rgba(16, 185, 129, 0.38); background: rgba(16, 185, 129, 0.10); }
.status-pill-top.warn { color: #FBBF24 !important; border-color: rgba(245, 158, 11, 0.38); background: rgba(245, 158, 11, 0.10); }
.status-pill-top.bad { color: #F87171 !important; border-color: rgba(239, 68, 68, 0.45); background: rgba(239, 68, 68, 0.14); }
.status-pill-top.info { color: #38BDF8 !important; border-color: rgba(56, 189, 248, 0.38); background: rgba(56, 189, 248, 0.10); }
/* ปุ่ม Logout เล็กๆ ต่อท้ายชื่อช่างในแถบหัว */
.logout-mini {
  margin-left: 0.3rem; padding: 0.05rem 0.45rem; border-radius: 999px;
  font-size: 0.66rem; font-weight: 700; line-height: 1.4; white-space: nowrap;
  color: #FCA5A5 !important; text-decoration: none !important;
  border: 1px solid rgba(239, 68, 68, 0.45); background: rgba(239, 68, 68, 0.14);
}
.logout-mini:hover { color: #FFFFFF !important; background: rgba(239, 68, 68, 0.55); }

/* --- GLASSY KPI CARDS (Admin Dashboard V2 Style) --- */
.kpi-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(195px, 1fr));
  gap: 0.75rem;
  margin-bottom: 0.85rem;
}
.glass-kpi {
  background: linear-gradient(145deg, rgba(22, 38, 60, 0.62) 0%, rgba(14, 25, 42, 0.76) 100%);
  backdrop-filter: blur(18px);
  border: 1px solid var(--glass-border);
  border-radius: 16px;
  padding: 0.95rem 1.05rem;
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.22), inset 0 1px 0 rgba(255, 255, 255, 0.06);
  transition: transform 0.18s ease, border-color 0.18s ease;
}
.glass-kpi:hover {
  transform: translateY(-2px);
  border-color: rgba(56, 189, 248, 0.38);
}
.glass-kpi .top { display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.4rem; }
.glass-kpi .lbl { font-size: 0.74rem; color: #94A3B8; font-weight: 600; }
.glass-kpi .ic-badge {
  width: 1.85rem; height: 1.85rem; border-radius: 9px;
  background: rgba(56, 189, 248, 0.12); border: 1px solid rgba(56, 189, 248, 0.24);
  display: flex; align-items: center; justify-content: center; font-size: 0.9rem;
}
.glass-kpi .val { font-size: 1.55rem; font-weight: 800; color: #FFFFFF; line-height: 1.15; }
.glass-kpi .sub { font-size: 0.73rem; color: #94A3B8; margin-top: 0.28rem; }

/* --- IOT STATUS CARDS --- */
.iot-card {
  background: var(--glass-surface);
  backdrop-filter: blur(16px);
  border: 1px solid var(--glass-border);
  border-radius: 14px;
  padding: 0.85rem 1rem;
  box-shadow: 0 4px 18px rgba(0,0,0,0.2);
}
.iot-card .hd { font-size: 0.71rem; color: var(--muted); text-transform: uppercase; font-weight: 700; margin-bottom: 0.4rem; }
.water-status-card .hd { font-size: 1rem; line-height: 1.35; color: #E2E8F0; text-transform: none; }
.wpump-card { margin-bottom: .6rem; }
.wpump-card summary { list-style: none; cursor: pointer; }
.wpump-card summary::-webkit-details-marker { display: none; }
.wpump-card .hint { font-size: .7rem; color: #64748B; margin-top: .45rem; }
.wpump-card[open] .hint { color: #94A3B8; }
.wpump-card .wdiag { border-top: 1px solid var(--glass-border); margin-top: .55rem; padding-top: .2rem; }
.wpump-card .row { font-size: .78rem; color: #CBD5E1; margin-top: .38rem; line-height: 1.4; }
.wpump-card .row b { color: #94A3B8; font-weight: 600; margin-right: .25rem; }
.wpump-card .cause { font-size: .8rem; color: #F1F5F9; background: rgba(15, 23, 42, .35);
  border: 1px solid var(--glass-border); border-radius: 10px; padding: .45rem .55rem; margin-top: .4rem; }
.wpump-card .muted { color: #64748B; font-size: .72rem; }
.rssi-good { color: #34D399 !important; } .rssi-ok { color: #FBBF24 !important; } .rssi-bad { color: #F87171 !important; }
.iot-card .bd { display: flex; justify-content: space-between; align-items: center; }
.iot-card .nm { font-size: 0.94rem; font-weight: 700; color: #F8FAFC; }
.pill {
  padding: 0.2rem 0.65rem; border-radius: 999px; font-size: 0.73rem; font-weight: 700;
  display: inline-block;
}
.pill-normal { background: rgba(16, 185, 129, 0.14); color: #34D399 !important; border: 1px solid rgba(16, 185, 129, 0.45); }
.pill-alarm {
  background: rgba(239, 68, 68, 0.20); color: #FCA5A5 !important; border: 1px solid rgba(239, 68, 68, 0.55);
  animation: pulse-red 1.5s infinite;
}
.pill-off { background: rgba(148, 163, 184, 0.12); color: #94A3B8 !important; border: 1px solid rgba(148, 163, 184, 0.3); }

@keyframes pulse-red {
  0%, 100% { box-shadow: 0 0 0 0 rgba(239, 68, 68, 0.45); }
  50% { box-shadow: 0 0 0 7px rgba(239, 68, 68, 0); }
}

/* --- TABS (NO ORANGE BACKGROUND! Clean Frosted Glass Pill + Cyan Indicator) --- */
.stTabs [data-baseweb="tab-list"] {
  gap: 0.35rem;
  background: rgba(11, 22, 36, 0.68);
  padding: 0.32rem;
  border-radius: 12px;
  border: 1px solid var(--glass-border);
  overflow-x: auto;
  flex-wrap: nowrap;
}
.stTabs [data-baseweb="tab"] {
  height: auto;
  padding: 0.45rem 0.95rem;
  border-radius: 9px;
  font-weight: 500;
  color: #94A3B8 !important;
  background: transparent !important;
  border: 1px solid transparent !important;
  white-space: nowrap;
  transition: all 0.16s ease;
}
.stTabs [data-baseweb="tab"]:hover {
  color: #E2E8F0 !important;
  background: rgba(255, 255, 255, 0.04) !important;
}
.stTabs [aria-selected="true"] {
  background: transparent !important;
  color: #FFFFFF !important;
  border: 1px solid transparent !important;
  font-weight: 600 !important;
  box-shadow: none !important;
}
.stTabs [data-baseweb="tab-highlight"] {
  background-color: transparent !important;
  display: none !important;
}

/* --- EXPANDERS, FORMS, TABLES & BUTTONS --- */
[data-testid="stExpander"] {
  border: 1px solid var(--glass-border) !important;
  border-radius: 12px !important;
  background: var(--glass-surface) !important;
  backdrop-filter: blur(14px) !important;
  margin-bottom: 0.42rem !important;
}
[data-testid="stForm"] {
  border: 1px solid var(--glass-border) !important;
  border-radius: 14px !important;
  background: var(--glass-surface) !important;
  backdrop-filter: blur(16px) !important;
  padding: 0.9rem !important;
}
[data-testid="stDataFrame"], .stTable {
  border: 1px solid var(--glass-border) !important;
  border-radius: 12px !important;
  overflow-x: auto !important;
}

.stApp button {
  border-radius: 10px !important;
  font-weight: 600 !important;
  border: 1px solid var(--glass-border) !important;
  background: rgba(20, 35, 56, 0.72) !important;
  transition: all 0.16s ease !important;
}
.stApp button:hover {
  border-color: rgba(56, 189, 248, 0.45) !important;
  background: rgba(28, 48, 76, 0.85) !important;
}
.stApp button[kind="primary"], .stApp button[data-testid="stBaseButton-primary"],
.stApp button[data-testid="stBaseButton-primaryFormSubmit"] {
  background: linear-gradient(135deg, #0EA5E9 0%, #0284C7 100%) !important;
  border: 1px solid rgba(125, 211, 252, 0.35) !important;
  color: #FFFFFF !important;
  box-shadow: 0 4px 14px rgba(2, 132, 199, 0.32) !important;
}
.stApp button[kind="primary"]:hover, .stApp button[data-testid="stBaseButton-primary"]:hover,
.stApp button[data-testid="stBaseButton-primaryFormSubmit"]:hover {
  filter: brightness(1.08);
  transform: translateY(-1px);
}

.req-banner {
  display: flex; align-items: center; gap: .9rem; padding: 0.7rem 1rem; margin-bottom: 0.75rem;
  border-radius: 12px; border: 1px solid rgba(56, 189, 248, 0.45);
  background: linear-gradient(90deg, rgba(14, 116, 144, 0.35), rgba(15, 23, 42, 0.75));
}

/* =================================================================
   OCEAN GLASSMORPHISM LAYER - ชั้นเสริมความเป็นกระจกใสสีมหาสมุทร
   ================================================================= */
:root {
  --ocean-glass: linear-gradient(145deg, rgba(56, 189, 248, 0.10) 0%, rgba(14, 38, 64, 0.55) 45%, rgba(8, 24, 42, 0.62) 100%);
  --ocean-edge: rgba(186, 230, 253, 0.22);
  --ocean-glow: 0 10px 34px rgba(2, 20, 40, 0.45), 0 0 0 1px rgba(125, 211, 252, 0.05);
  --ocean-shine: inset 0 1px 0 rgba(255, 255, 255, 0.14), inset 0 -1px 0 rgba(125, 211, 252, 0.05);
}

/* พื้นหลังน้ำทะเลลึก + ลูกแสงลอยช้าๆ เหมือนแสงใต้น้ำ */
.stApp::before {
  content: ""; position: fixed; inset: -10%; z-index: 0; pointer-events: none;
  background:
    radial-gradient(38% 32% at 12% 18%, rgba(34, 211, 238, 0.20), transparent 70%),
    radial-gradient(34% 30% at 88% 12%, rgba(56, 189, 248, 0.18), transparent 70%),
    radial-gradient(40% 34% at 70% 88%, rgba(20, 184, 166, 0.16), transparent 70%),
    radial-gradient(30% 26% at 22% 82%, rgba(59, 130, 246, 0.14), transparent 70%);
  filter: blur(18px);
  animation: oceanDrift 28s ease-in-out infinite alternate;
}
@keyframes oceanDrift {
  0%   { transform: translate3d(0, 0, 0) scale(1); }
  100% { transform: translate3d(-2.5%, 2%, 0) scale(1.06); }
}
.block-container, section[data-testid="stSidebar"], header[data-testid="stHeader"] { position: relative; z-index: 1; }

/* การ์ดกระจกใส: เบลอแรง + เส้นขอบสว่างด้านบน + เงาลึก */
.app-hero, .glass-kpi, .iot-card, .user-card, .brand-box,
[data-testid="stExpander"], [data-testid="stForm"], .req-banner {
  background: var(--ocean-glass) !important;
  backdrop-filter: blur(24px) saturate(165%) !important;
  -webkit-backdrop-filter: blur(24px) saturate(165%) !important;
  border: 1px solid var(--ocean-edge) !important;
  box-shadow: var(--ocean-glow), var(--ocean-shine) !important;
}
.app-hero, .glass-kpi { border-radius: 20px !important; position: relative; overflow: hidden; }
/* เงาสะท้อนผิวกระจกเฉียงมุมบนซ้าย */
.app-hero::after, .glass-kpi::after {
  content: ""; position: absolute; inset: 0; pointer-events: none;
  background: linear-gradient(120deg, rgba(255, 255, 255, 0.10) 0%, rgba(255, 255, 255, 0) 38%);
}
.glass-kpi:hover {
  transform: translateY(-3px);
  border-color: rgba(125, 211, 252, 0.50) !important;
  box-shadow: 0 14px 38px rgba(2, 20, 40, 0.5), 0 0 22px rgba(56, 189, 248, 0.16), var(--ocean-shine) !important;
}
.glass-kpi .ic-badge {
  background: linear-gradient(145deg, rgba(125, 211, 252, 0.22), rgba(14, 165, 233, 0.08)) !important;
  border: 1px solid rgba(186, 230, 253, 0.30) !important;
  backdrop-filter: blur(8px);
}

/* Sidebar กระจกฝ้า */
section[data-testid="stSidebar"] {
  background: linear-gradient(180deg, rgba(12, 32, 54, 0.62) 0%, rgba(6, 16, 30, 0.78) 100%) !important;
  backdrop-filter: blur(28px) saturate(150%) !important;
  border-right: 1px solid var(--ocean-edge) !important;
}

/* แท็บ: แถบกระจกใส */
.stTabs [data-baseweb="tab-list"] {
  background: rgba(10, 26, 44, 0.45) !important;
  backdrop-filter: blur(20px) saturate(150%) !important;
  border: 1px solid var(--ocean-edge) !important;
  border-radius: 14px !important;
  box-shadow: var(--ocean-shine) !important;
}

/* ปุ่มกระจก + ปุ่มหลักไล่สีน้ำทะเลมีประกาย */
.stApp button {
  background: linear-gradient(180deg, rgba(125, 211, 252, 0.12), rgba(14, 38, 64, 0.55)) !important;
  border: 1px solid var(--ocean-edge) !important;
  backdrop-filter: blur(12px) !important;
  box-shadow: var(--ocean-shine) !important;
}
.stApp button:hover {
  border-color: rgba(125, 211, 252, 0.55) !important;
  box-shadow: 0 0 18px rgba(56, 189, 248, 0.20), var(--ocean-shine) !important;
}
.stApp button[kind="primary"], .stApp button[data-testid="stBaseButton-primary"],
.stApp button[data-testid="stBaseButton-primaryFormSubmit"] {
  background: linear-gradient(135deg, rgba(34, 211, 238, 0.85) 0%, rgba(14, 165, 233, 0.90) 50%, rgba(37, 99, 235, 0.88) 100%) !important;
  border: 1px solid rgba(186, 230, 253, 0.45) !important;
  box-shadow: 0 6px 20px rgba(14, 165, 233, 0.35), inset 0 1px 0 rgba(255, 255, 255, 0.35) !important;
}

/* ช่องกรอกข้อมูล / Dropdown / ตาราง: กระจกใส */
.stApp [data-baseweb="input"], .stApp [data-baseweb="base-input"], .stApp [data-baseweb="select"] > div,
.stApp [data-baseweb="textarea"], .stApp textarea {
  background: rgba(8, 22, 40, 0.50) !important;
  border-color: rgba(148, 163, 184, 0.22) !important;
  border-radius: 12px !important;
  backdrop-filter: blur(10px) !important;
}
.stApp [data-baseweb="input"]:focus-within, .stApp [data-baseweb="select"] > div:focus-within, .stApp textarea:focus {
  border-color: rgba(125, 211, 252, 0.65) !important;
  box-shadow: 0 0 0 3px rgba(56, 189, 248, 0.14) !important;
}
[data-testid="stDataFrame"], .stTable {
  border: 1px solid var(--ocean-edge) !important;
  border-radius: 14px !important;
  background: rgba(8, 22, 40, 0.35) !important;
  box-shadow: var(--ocean-shine) !important;
}
[data-testid="stAlert"] {
  border-radius: 14px !important;
  backdrop-filter: blur(16px) saturate(150%) !important;
  border: 1px solid var(--ocean-edge) !important;
}

/* =================================================================
   GLASS PLUS - กระจกใสมากขึ้น: โปร่งแสงกว่าเดิม เห็นฉากหลังทะลุ มีประกายผิว
   ================================================================= */
:root {
  --g-fill: linear-gradient(135deg, rgba(255, 255, 255, 0.13) 0%, rgba(125, 211, 252, 0.06) 38%, rgba(10, 30, 52, 0.26) 100%);
  --g-edge: rgba(255, 255, 255, 0.24);
  --g-shadow: 0 14px 44px rgba(0, 12, 32, 0.52), inset 0 1px 0 rgba(255, 255, 255, 0.38), inset 1px 0 0 rgba(255, 255, 255, 0.10), inset 0 -1px 0 rgba(125, 211, 252, 0.10), inset 0 0 28px rgba(125, 211, 252, 0.05);
}

/* ฉากหลังใต้น้ำสว่างขึ้น ให้กระจกมีอะไรให้เบลอ */
.stApp::before {
  background:
    radial-gradient(34% 30% at 10% 14%, rgba(34, 211, 238, 0.34), transparent 70%),
    radial-gradient(30% 28% at 90% 10%, rgba(56, 189, 248, 0.30), transparent 70%),
    radial-gradient(38% 32% at 72% 90%, rgba(20, 184, 166, 0.28), transparent 70%),
    radial-gradient(28% 26% at 18% 84%, rgba(59, 130, 246, 0.26), transparent 70%),
    radial-gradient(22% 20% at 50% 48%, rgba(103, 232, 249, 0.14), transparent 70%) !important;
  filter: blur(14px) !important;
}
/* ฟองอากาศโปร่งแสงลอยขึ้นช้าๆ */
.stApp::after {
  content: ""; position: fixed; inset: 0; z-index: 0; pointer-events: none;
  background:
    radial-gradient(circle at 8% 88%, rgba(255,255,255,0.20) 0 1.5px, rgba(186,230,253,0.07) 2px 26px, transparent 27px),
    radial-gradient(circle at 24% 62%, rgba(255,255,255,0.16) 0 1px, rgba(186,230,253,0.06) 1.5px 16px, transparent 17px),
    radial-gradient(circle at 78% 74%, rgba(255,255,255,0.18) 0 1.5px, rgba(186,230,253,0.07) 2px 34px, transparent 35px),
    radial-gradient(circle at 92% 38%, rgba(255,255,255,0.14) 0 1px, rgba(186,230,253,0.05) 1.5px 14px, transparent 15px),
    radial-gradient(circle at 55% 20%, rgba(255,255,255,0.14) 0 1px, rgba(186,230,253,0.05) 1.5px 20px, transparent 21px);
  animation: bubbleRise 40s linear infinite alternate;
}
@keyframes bubbleRise {
  0%   { transform: translateY(3%); }
  100% { transform: translateY(-4%); }
}

/* การ์ด/กล่องทั้งหมด: กระจกโปร่ง เบลอลึก ขอบสว่างเป็นประกาย */
.app-hero, .glass-kpi, .iot-card, .user-card, .brand-box,
[data-testid="stExpander"], [data-testid="stForm"], .req-banner {
  background: var(--g-fill) !important;
  backdrop-filter: blur(30px) saturate(190%) brightness(1.06) !important;
  -webkit-backdrop-filter: blur(30px) saturate(190%) brightness(1.06) !important;
  border: 1px solid var(--g-edge) !important;
  border-top-color: rgba(255, 255, 255, 0.40) !important;
  border-left-color: rgba(255, 255, 255, 0.30) !important;
  box-shadow: var(--g-shadow) !important;
}
.app-hero::after, .glass-kpi::after {
  background:
    linear-gradient(115deg, rgba(255, 255, 255, 0.22) 0%, rgba(255, 255, 255, 0.05) 26%, rgba(255, 255, 255, 0) 46%),
    radial-gradient(120% 60% at 0% 0%, rgba(255, 255, 255, 0.10), transparent 60%) !important;
}
.glass-kpi:hover {
  border-color: rgba(186, 230, 253, 0.65) !important;
  box-shadow: 0 18px 48px rgba(0, 12, 32, 0.55), 0 0 28px rgba(103, 232, 249, 0.22), inset 0 1px 0 rgba(255, 255, 255, 0.45) !important;
}
.glass-kpi .ic-badge {
  background: linear-gradient(145deg, rgba(255, 255, 255, 0.26), rgba(56, 189, 248, 0.10)) !important;
  border: 1px solid rgba(255, 255, 255, 0.34) !important;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.40) !important;
}

section[data-testid="stSidebar"] {
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.08) 0%, rgba(10, 30, 52, 0.46) 100%) !important;
  backdrop-filter: blur(34px) saturate(190%) !important;
  border-right: 1px solid rgba(255, 255, 255, 0.20) !important;
  box-shadow: inset -1px 0 0 rgba(255, 255, 255, 0.06) !important;
}

.stTabs [data-baseweb="tab-list"] {
  background: linear-gradient(135deg, rgba(255, 255, 255, 0.10), rgba(10, 30, 52, 0.30)) !important;
  backdrop-filter: blur(26px) saturate(180%) !important;
  border: 1px solid rgba(255, 255, 255, 0.22) !important;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.30), 0 8px 26px rgba(0, 12, 32, 0.35) !important;
}

.stApp button {
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.18), rgba(125, 211, 252, 0.06) 55%, rgba(10, 30, 52, 0.34)) !important;
  border: 1px solid rgba(255, 255, 255, 0.26) !important;
  backdrop-filter: blur(16px) saturate(170%) !important;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.34), 0 4px 14px rgba(0, 12, 32, 0.30) !important;
}
.stApp button:hover {
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.26), rgba(125, 211, 252, 0.12) 55%, rgba(10, 30, 52, 0.30)) !important;
  border-color: rgba(186, 230, 253, 0.65) !important;
}
.stApp button[kind="primary"], .stApp button[data-testid="stBaseButton-primary"],
.stApp button[data-testid="stBaseButton-primaryFormSubmit"] {
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.34) 0%, rgba(56, 189, 248, 0.62) 40%, rgba(14, 116, 190, 0.74) 100%) !important;
  border: 1px solid rgba(255, 255, 255, 0.50) !important;
  box-shadow: 0 8px 24px rgba(14, 165, 233, 0.38), inset 0 1px 0 rgba(255, 255, 255, 0.55) !important;
}

.stApp [data-baseweb="input"], .stApp [data-baseweb="base-input"], .stApp [data-baseweb="select"] > div,
.stApp [data-baseweb="textarea"], .stApp textarea {
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.08), rgba(8, 22, 40, 0.32)) !important;
  border: 1px solid rgba(255, 255, 255, 0.20) !important;
  backdrop-filter: blur(14px) saturate(160%) !important;
  box-shadow: inset 0 1px 2px rgba(0, 0, 0, 0.18) !important;
}
[data-testid="stDataFrame"], .stTable {
  background: rgba(255, 255, 255, 0.05) !important;
  border: 1px solid rgba(255, 255, 255, 0.20) !important;
  backdrop-filter: blur(20px) saturate(160%) !important;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.22), 0 8px 26px rgba(0, 12, 32, 0.30) !important;
}
[data-testid="stAlert"] {
  background-image: linear-gradient(135deg, rgba(255, 255, 255, 0.10), rgba(255, 255, 255, 0.02)) !important;
  backdrop-filter: blur(22px) saturate(180%) !important;
  border: 1px solid rgba(255, 255, 255, 0.22) !important;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.26) !important;
}

/* =================================================================
   INPUT TEXT FIX - แก้ข้อความในช่องกรอก (รวมถึงรหัสผ่านหน้า Login) มองไม่เห็นบนเครื่องที่ใช้ธีมสว่าง
   ================================================================= */
.stApp { color-scheme: dark; }
.stApp input, .stApp textarea,
.stApp [data-baseweb="input"] input, .stApp [data-baseweb="base-input"] input,
.stApp [data-baseweb="textarea"] textarea {
  background: transparent !important;            /* ไม่ให้ธีมสว่างทับพื้นกระจกด้วยสีขาว */
  color: #F1F5F9 !important;
  -webkit-text-fill-color: #F1F5F9 !important;   /* บังคับสีตัวอักษร/จุดรหัสผ่านบน iOS/Safari */
  caret-color: #7DD3FC !important;
}
.stApp input::placeholder, .stApp textarea::placeholder {
  color: #94A3B8 !important;
  -webkit-text-fill-color: #94A3B8 !important;
  opacity: 1 !important;
}
/* เบราว์เซอร์เติมรหัสอัตโนมัติ (autofill) ปกติจะเปลี่ยนพื้นเป็นสีสว่าง */
.stApp input:-webkit-autofill, .stApp input:-webkit-autofill:hover, .stApp input:-webkit-autofill:focus {
  -webkit-text-fill-color: #F1F5F9 !important;
  caret-color: #7DD3FC !important;
  -webkit-box-shadow: 0 0 0 1000px rgba(12, 30, 52, 0.96) inset !important;
  transition: background-color 9999s ease-in-out 0s;
}
/* ไอคอนตา (แสดง/ซ่อนรหัส), ปุ่ม +/- ของ number input */
.stApp [data-baseweb="input"] button, .stApp [data-baseweb="base-input"] button {
  background: transparent !important; box-shadow: none !important; border: none !important;
}
.stApp [data-baseweb="input"] svg, .stApp [data-baseweb="base-input"] svg, .stApp [data-baseweb="select"] svg {
  fill: #CBD5E1 !important; color: #CBD5E1 !important;
}
/* Dropdown (selectbox) ทั้งค่าที่เลือกและรายการที่เด้งขึ้นมา */
.stApp [data-baseweb="select"] div, .stApp [data-baseweb="select"] span { color: #F1F5F9 !important; }
[data-baseweb="popover"] [data-baseweb="menu"], [data-baseweb="popover"] ul[role="listbox"] {
  background: rgba(12, 30, 52, 0.96) !important; color: #F1F5F9 !important;
}
[data-baseweb="popover"] li, [data-baseweb="popover"] li * { color: #F1F5F9 !important; }
[data-baseweb="popover"] li:hover, [data-baseweb="popover"] li[aria-selected="true"] { background: rgba(56, 189, 248, 0.18) !important; }
/* ป้ายชื่อช่องกรอก */
.stApp label, .stApp [data-testid="stWidgetLabel"] p { color: #E2E8F0 !important; }
/* Streamlit รุ่นใหม่: กล่องช่องกรอกไม่มี data-baseweb แล้ว ธีมสว่างจึงทาพื้นขาวทับ -> บังคับพื้นเข้ม */
.stApp [data-testid="stTextInputRootElement"], .stApp [data-testid="stNumberInputContainer"],
.stApp [data-testid="stTextAreaRootElement"], .stApp [data-testid="stDateInputField"],
.stApp [data-testid="stSelectbox"] > div > div {
  background-color: rgba(12, 30, 52, 0.85) !important;
}
.stApp [data-testid="stNumberInputContainer"] button { background: transparent !important; }
/* กล่องแจ้งเตือน (error/warning/info/success): ธีมสว่างทำพื้นสีอ่อน แต่ตัวอักษรถูกบังคับเป็นสีขาว */
.stApp [data-testid="stAlertContainer"] { background-color: rgba(12, 30, 52, 0.85) !important; }
.stApp [data-testid="stAlertContainer"]:has([data-testid="stAlertContentError"]) { background-color: rgba(127, 29, 29, 0.55) !important; }
.stApp [data-testid="stAlertContainer"]:has([data-testid="stAlertContentWarning"]) { background-color: rgba(120, 83, 9, 0.55) !important; }
.stApp [data-testid="stAlertContainer"]:has([data-testid="stAlertContentInfo"]) { background-color: rgba(30, 64, 140, 0.55) !important; }
.stApp [data-testid="stAlertContainer"]:has([data-testid="stAlertContentSuccess"]) { background-color: rgba(6, 78, 59, 0.55) !important; }

/* =================================================================
   MOTION LAYER - อนิเมชั่นเบาๆ ทั้งแอป (CSS ล้วน ไม่รีเฟรชอัตโนมัติ)
   1 ไล่ขึ้นทีละใบ  2 ตัวเลขนับขึ้น  3 ยกตัว+แสงกวาด  4 จุดสถานะกะพริบ  5 เด้งเมื่อค่าเปลี่ยน  6 แสงใต้น้ำลอย
   * Streamlit วาด HTML ใหม่เมื่อข้อความเปลี่ยน อนิเมชั่นจึงเล่นซ้ำเองเมื่อค่าเปลี่ยน
   ================================================================= */
@property --num { syntax: "<integer>"; initial-value: 0; inherits: false; }
.cnt { --num: 0; animation: cntUp 1.1s cubic-bezier(.2,.8,.2,1) forwards; counter-reset: cn var(--num); }
.cnt::after { content: counter(cn); }
@keyframes cntUp { from { --num: 0; } to { --num: var(--n); } }

@keyframes riseIn { from { opacity: 0; transform: translateY(16px) scale(.97); } to { opacity: 1; transform: none; } }
/* ส่วนข้อมูลสด (live_fragment) วาดใหม่เมื่อข้อมูลเปลี่ยน: ปิดแอนิเมชันตอนปรากฏ ไม่ให้กระพริบ (ไฟกะพริบสถานะ ALARM ยังอยู่) */
.live, .live .glass-kpi, .live .val { animation: none !important; }
.live .cnt { animation: none !important; --num: var(--n); }
.app-hero, .glass-kpi, .iot-card, .req-banner, [data-testid="stExpander"], [data-testid="stAlert"], [data-testid="stDataFrame"] {
  animation: riseIn .6s cubic-bezier(.2,.8,.2,1) backwards;
}
.kpi-grid > .glass-kpi:nth-child(1), [data-testid="stColumn"]:nth-child(1) .iot-card { animation-delay: .05s; }
.kpi-grid > .glass-kpi:nth-child(2), [data-testid="stColumn"]:nth-child(2) .iot-card { animation-delay: .14s; }
.kpi-grid > .glass-kpi:nth-child(3), [data-testid="stColumn"]:nth-child(3) .iot-card { animation-delay: .23s; }
.kpi-grid > .glass-kpi:nth-child(4), [data-testid="stColumn"]:nth-child(4) .iot-card { animation-delay: .32s; }
.kpi-grid > .glass-kpi:nth-child(5), [data-testid="stColumn"]:nth-child(5) .iot-card { animation-delay: .41s; }
.kpi-grid > .glass-kpi:nth-child(6) { animation-delay: .50s; }

/* ยกตัว + แสงเฉียงกวาดผ่านผิวกระจกเมื่อชี้เมาส์ */
.glass-kpi, .iot-card { position: relative; overflow: hidden; transition: transform .25s ease, border-color .25s ease, box-shadow .25s ease; }
.glass-kpi:hover, .iot-card:hover { transform: translateY(-4px); }
.glass-kpi::before, .iot-card::before {
  content: ""; position: absolute; top: 0; left: -60%; width: 40%; height: 100%; pointer-events: none; z-index: 2;
  background: linear-gradient(105deg, transparent, rgba(255,255,255,.20), transparent); transform: skewX(-18deg);
}
.glass-kpi:hover::before, .iot-card:hover::before { animation: sheen .9s ease; }
@keyframes sheen { to { left: 130%; } }

/* ตัวเลขหลักเด้งเข้ามา (เล่นซ้ำเมื่อค่าเปลี่ยน) */
.glass-kpi .val { animation: valPop .7s cubic-bezier(.2,1.4,.4,1) backwards; animation-delay: .12s; display: block; }
@keyframes valPop { 0% { transform: scale(1.14); filter: brightness(1.5); } 100% { transform: none; filter: none; } }

/* จุดสถานะกะพริบ: ปกติ = เขียววงแหวนขยาย, ALARM = แดงเรืองกะพริบ */
.pill-normal::before, .status-pill-top.ok::before, .status-pill-top.info::before {
  content: ""; display: inline-block; width: 7px; height: 7px; border-radius: 50%; margin-right: 6px; vertical-align: 1px;
  background: currentColor; animation: dotRing 1.8s ease-out infinite;
}
.status-pill-top.bad, .status-pill-top.warn { animation: pulse-red 1.5s infinite; }
@keyframes dotRing { 0% { box-shadow: 0 0 0 0 currentColor; } 70% { box-shadow: 0 0 0 7px transparent; } 100% { box-shadow: 0 0 0 0 transparent; } }

/* แท็บ: เนื้อหาเฟดเข้า */
.stTabs [role="tabpanel"] { animation: riseIn .45s ease backwards; }

/* คนที่ตั้งค่าลดการเคลื่อนไหว / เครื่องช้า: ปิดอนิเมชั่น และแสดงตัวเลขจริงทันที */
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after { animation: none !important; transition: none !important; }
  .cnt { --num: var(--n); }
}

/* =================================================================
   IOT CARD OVERFLOW FIX - ชื่อ/ป้ายสถานะไม่ล้นการ์ด: ตัดบรรทัดอัตโนมัติ ป้ายสถานะลงบรรทัดใหม่เมื่อที่ไม่พอ
   ================================================================= */
.iot-card { min-height: 6rem; display: flex; flex-direction: column; justify-content: space-between; min-width: 0; }
.iot-card .hd { overflow-wrap: anywhere; }
.iot-card .bd { flex-wrap: wrap; gap: 0.35rem 0.6rem; align-items: center; justify-content: space-between; min-width: 0; }
.iot-card .nm { flex: 1 1 6rem; min-width: 0; line-height: 1.3; overflow-wrap: anywhere; word-break: break-word; }
.iot-card .pill { flex: none; white-space: nowrap; max-width: 100%; }

@media (max-width:768px){
  .block-container { padding-left: .4rem !important; padding-right: .4rem !important; }
  .kpi-grid { grid-template-columns: repeat(2, 1fr); gap: 0.45rem; }
  .glass-kpi .val { font-size: 1.25rem; }
}
</style>
""", unsafe_allow_html=True)

# =====================================================================
#  MOBILE DETECTION (ใช้ User-Agent ที่เบราว์เซอร์ส่งมา)
# =====================================================================
def get_user_agent():
    try:
        return str(st.context.headers.get("User-Agent", "") or "")
    except Exception:
        return ""

_UA = get_user_agent()
IS_MOBILE = bool(re.search(r"Android|iPhone|iPad|iPod|Mobile|Line/|FBAN|FBAV", _UA, re.I))
IS_LINE_INAPP = " Line/" in _UA

LITE_CSS = """<style>
.stApp::before, .stApp::after { display: none !important; animation: none !important; }
*, *::before, *::after { backdrop-filter: none !important; -webkit-backdrop-filter: none !important; }
.stApp { background-attachment: scroll !important; }
.glass-kpi, .app-hero, .iot-card, .req-banner, [data-testid="stExpander"], [data-testid="stForm"],
.stTabs [data-baseweb="tab-list"] { background: rgba(14, 30, 52, 0.95) !important; box-shadow: none !important; }
.stApp button { box-shadow: none !important; }
.glass-kpi:hover { transform: none !important; }
""" + ("""
*, *::before, *::after { animation: none !important; transition: none !important; }
.cnt { --num: var(--n); }
""" if IS_MOBILE else """""") + "</style>"

# มือถือ: ปิดเอฟเฟกต์เบลอ/แอนิเมชันตั้งแต่หน้าล็อกอิน (มือถือสเปกต่ำค้างตั้งแต่ก่อนเข้าระบบ)
if IS_MOBILE:
    st.markdown(LITE_CSS, unsafe_allow_html=True)

# =====================================================================
#  LOGIN STATE & SESSION RESTORATION
# =====================================================================
# --- Password hashing for technician accounts (stdlib PBKDF2-HMAC-SHA256) ---
PASSWORD_HASH_ROUNDS = 600000

def hash_user_password(password):
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), PASSWORD_HASH_ROUNDS).hex()
    return f"pbkdf2${PASSWORD_HASH_ROUNDS}${salt}${digest}"

def verify_user_password(password, stored):
    """คืน (ถูกต้องไหม, ควรอัปเกรดแฮชไหม)
    - ค่าแฮชเก็บจำนวนรอบไว้ในตัวเอง (pbkdf2$รอบ$salt$digest) รหัสเก่าที่รอบน้อยกว่าปัจจุบันจึงยังตรวจผ่าน
      และจะถูกอัปเกรดเป็น 600,000 รอบอัตโนมัติหลังล็อกอินสำเร็จ
    - ไม่รับรหัสแบบ plaintext อีกต่อไป (ถูกแปลงเป็นแฮชทั้งหมดโดย migrate_plaintext_tech_passwords)"""
    stored = str(stored or "")
    if not stored.startswith("pbkdf2$"):
        return False, False
    try:
        _, rounds, salt, expected = stored.split("$", 3)
        rounds_i = int(rounds)
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), rounds_i).hex()
        return secrets.compare_digest(actual, expected), rounds_i < PASSWORD_HASH_ROUNDS
    except (ValueError, TypeError):
        return False, False

def safe_equals(a, b):
    """เทียบข้อความแบบเวลาคงที่ (รองรับอักษรไทย/ไม่ใช่ ASCII)"""
    return secrets.compare_digest(str(a or "").encode("utf-8"), str(b or "").encode("utf-8"))

@st.cache_resource(show_spinner=False)
def migrate_plaintext_tech_passwords():
    """แปลงรหัสผ่านช่างที่ยังเป็น plaintext ทั้งหมดเป็น PBKDF2 ครั้งเดียวตอนแอปเริ่มทำงาน (รันซ้ำได้ปลอดภัย)"""
    converted = 0
    try:
        for doc in db.tech_users.find({"password": {"$not": re.compile(r"^pbkdf2\$")}}, {"_id": 1, "username": 1, "password": 1}):
            pw = doc.get("password")
            if not isinstance(pw, str) or pw == "":
                continue  # ไม่มีรหัสผ่านให้แปลง
            res = db.tech_users.update_one({"_id": doc["_id"], "password": pw}, {"$set": {"password": hash_user_password(pw)}})
            converted += res.modified_count
        if converted:
            log_audit("TECH_PASSWORD_MIGRATION", "tech_users", detail=f"hashed {converted} plaintext passwords")
            get_tech_users_df.clear()
    except Exception:
        pass  # ถ้าฐานข้อมูลยังไม่พร้อม จะลองใหม่ตอนเริ่มแอปรอบหน้า (cache ไม่ถูกบันทึกเมื่อเกิดข้อผิดพลาดก่อน return)
    return converted

migrate_plaintext_tech_passwords()

@st.cache_resource(show_spinner=False)
def migrate_pool_hose_items():
    """ปรับรายการในฐานข้อมูลเดิม (ทำครั้งเดียว): 80 สายดูดตะกอนสั้น, 81 สายดูดตะกอนยาว (ชำรุดอยู่ตอนนี้), 82 หัวดูดตะกอน
    - เปลี่ยนชื่อรายการ 80 เฉพาะเมื่อยังเป็น 'สายดูดตะกอน สั้น+ยาว'
    - สร้าง 81 เป็นสถานะชำรุด (จำนวน 0) พร้อมรายการในทะเบียนอุปกรณ์ชำรุดให้แอดมินดำเนินการ
    - สร้าง 82 ถ้ายังไม่มี และจดบันทึกว่าทำแล้ว จะไม่สร้างซ้ำถ้าแอดมินลบทิ้งภายหลัง"""
    try:
        if db.settings.find_one({"key": "migration_pool_hoses_v1"}):
            return "already"
        cat, sub = "อุปกรณ์สระว่ายน้ำ", "เคมีภัณฑ์"
        it80 = db.items.find_one({"id": 80}, {"_id": 0, "name": 1})
        if it80 and it80.get("name") == "สายดูดตะกอน สั้น+ยาว":
            db.items.update_one({"id": 80}, {"$set": {"name": "สายดูดตะกอนสั้น"}})

        def ensure(item_id, name, qty, status):
            if db.items.find_one({"$or": [{"id": item_id}, {"name": name}]}, {"_id": 1}):
                return False
            db.items.insert_one({"id": item_id, "name": name, "category": cat, "subcategory": sub, "quantity": qty,
                                 "orig_quantity": qty, "status": status, "alert_zero": 0, "note": "-", "image": None})
            return True

        created81 = ensure(81, "สายดูดตะกอนยาว", 0, "ชำรุด")
        ensure(82, "หัวดูดตะกอน", 1, "ปกติ")
        if created81:
            db.defective_items.insert_one({
                "id": get_next_sequence("defective_items_id"), "item_id": 81, "item_name": "สายดูดตะกอนยาว", "category": cat,
                "quantity": 1, "remaining_after": 0, "detail": "ชำรุด (บันทึกตั้งต้นโดยระบบ รอแอดมินซ่อมหรืออนุมัติเบิกใหม่)",
                "photos": "", "reported_by": "ระบบ (ตั้งค่าเริ่มต้น)", "reported_at": get_now_str(),
                "status": "รอดำเนินการ", "inspection_id": None,
            })
        db.counters.update_one({"_id": "items_id"}, {"$max": {"seq": 82}}, upsert=True)
        db.settings.update_one({"key": "migration_pool_hoses_v1"}, {"$set": {"value": "done", "at": get_now_str()}}, upsert=True)
        get_items_df.clear()
        return "migrated"
    except Exception:
        return "error"  # แคชผลนี้ไว้ในโปรเซสนี้ ลองใหม่เมื่อรีสตาร์ทแอป

migrate_pool_hose_items()

@st.cache_resource(show_spinner=False)
def migrate_pool_hose_items_v2():
    """ยืนยันชื่อและสถานะรายการ 80-82 ให้ตรงตามที่กำหนด โดยไม่สร้างรายการซ้ำ"""
    try:
        if db.settings.find_one({"key": "migration_pool_hoses_v2"}):
            return "already"
        cat, sub = "อุปกรณ์สระว่ายน้ำ", "เคมีภัณฑ์"
        definitions = {
            80: ("สายดูดตะกอนสั้น", None, None),
            81: ("สายดูดตะกอนยาว", 0, "ชำรุด"),
            82: ("หัวดูดตะกอน", None, None),
        }
        for item_id, (name, qty, status) in definitions.items():
            doc = db.items.find_one({"id": item_id}, {"_id": 1})
            if not doc:
                initial_qty = 0 if item_id == 81 else (1 if item_id == 82 else 1)
                db.items.insert_one({"id": item_id, "name": name, "category": cat, "subcategory": sub,
                                     "quantity": initial_qty, "orig_quantity": initial_qty,
                                     "status": "ชำรุด" if item_id == 81 else "ปกติ",
                                     "alert_zero": 0, "note": "-", "image": None})
            else:
                fields = {"name": name, "category": cat, "subcategory": sub}
                if qty is not None:
                    fields.update({"quantity": qty, "orig_quantity": qty, "status": status})
                db.items.update_one({"id": item_id}, {"$set": fields})
        # รายการ 81 ต้องมีรายการชำรุดค้างไว้ให้แอดมินซ่อมหรืออนุมัติเบิกทดแทน
        pending81 = db.defective_items.find_one({"item_id": 81, "status": "รอดำเนินการ"}, {"_id": 1})
        if not pending81:
            db.defective_items.insert_one({
                "id": get_next_sequence("defective_items_id"), "item_id": 81,
                "item_name": "สายดูดตะกอนยาว", "category": cat, "quantity": 1,
                "remaining_after": 0,
                "detail": "ชำรุด (รายการตั้งต้น) รอแอดมินซ่อมหรืออนุมัติเบิกใหม่",
                "photos": "", "reported_by": "ระบบ (ตั้งค่าเริ่มต้น)",
                "reported_at": get_now_str(), "status": "รอดำเนินการ", "inspection_id": None,
            })
        db.counters.update_one({"_id": "items_id"}, {"$max": {"seq": 82}}, upsert=True)
        db.settings.update_one({"key": "migration_pool_hoses_v2"},
                                {"$set": {"value": "done", "at": get_now_str()}}, upsert=True)
        get_items_df.clear()
        clear_defect_cache()
        return "migrated"
    except Exception:
        return "error"

migrate_pool_hose_items_v2()

@st.cache_resource(show_spinner=False)
def migrate_pool_hose_items_v3():
    """อัปเดตชื่อหัวดูดตะกอน #82 เป็น EMAUX และยืนยันรายการ #83 HAYWARD โดยไม่ทับจำนวนเดิม"""
    try:
        if db.settings.find_one({"key": "migration_pool_hoses_v3"}):
            return "already"
        cat, sub = "อุปกรณ์สระว่ายน้ำ", "เคมีภัณฑ์"
        # รายการ 82 มีอยู่แล้ว: เปลี่ยนเฉพาะชื่อและหมวด ไม่แก้จำนวน/สถานะ
        item82 = db.items.find_one({"id": 82}, {"_id": 1})
        if item82:
            db.items.update_one({"id": 82}, {"$set": {
                "name": 'หัวดูดตะกอน EMAUX 14"', "category": cat, "subcategory": sub
            }})
        else:
            db.items.insert_one({"id": 82, "name": 'หัวดูดตะกอน EMAUX 14"', "category": cat,
                                 "subcategory": sub, "quantity": 1, "orig_quantity": 1,
                                 "status": "ปกติ", "alert_zero": 0, "note": "-", "image": None})
        # รายการ 83: ถ้ามีอยู่แล้วให้ปรับชื่อ แต่คงจำนวนและสถานะเดิม
        item83 = db.items.find_one({"id": 83}, {"_id": 1})
        if item83:
            db.items.update_one({"id": 83}, {"$set": {
                "name": 'หัวดูดตะกอน HAYWARD 14"', "category": cat, "subcategory": sub
            }})
        else:
            db.items.insert_one({"id": 83, "name": 'หัวดูดตะกอน HAYWARD 14"', "category": cat,
                                 "subcategory": sub, "quantity": 1, "orig_quantity": 1,
                                 "status": "ปกติ", "alert_zero": 0, "note": "-", "image": None})
        db.counters.update_one({"_id": "items_id"}, {"$max": {"seq": 83}}, upsert=True)
        db.settings.update_one({"key": "migration_pool_hoses_v3"},
                               {"$set": {"value": "done", "at": get_now_str()}}, upsert=True)
        get_items_df.clear()
        return "migrated"
    except Exception:
        return "error"

migrate_pool_hose_items_v3()

@st.cache_resource(show_spinner=False)
def migrate_inventory_items_v4():
    """เพิ่มรายการคลัง 84-86 เพียงครั้งเดียว โดยไม่ทับจำนวน/สถานะของรายการที่มีอยู่แล้ว"""
    try:
        if db.settings.find_one({"key": "migration_inventory_items_v4"}):
            return "already"
        definitions = {
            84: "น้ำยาประสานท่อพีวีซี (PVC Solvent Cement)",
            85: 'สกรูไดร์วอลล์ (Drywall Screw) 3/4"',
            86: 'สกรูไดร์วอลล์ (Drywall Screw) 2"',
        }
        category, subcategory = "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป"
        for item_id, item_name in definitions.items():
            existing = db.items.find_one({"id": item_id}, {"_id": 1})
            if existing:
                # ID นี้มีอยู่แล้ว: ปรับเฉพาะชื่อ/หมวด ไม่เปลี่ยนยอดคงเหลือหรือสถานะ
                db.items.update_one({"id": item_id}, {"$set": {
                    "name": item_name, "category": category, "subcategory": subcategory
                }})
            else:
                # รายการใหม่เริ่มต้นที่ 1 หน่วย; ผู้ดูแลสามารถปรับจำนวนจริงในหน้าคลังได้
                db.items.insert_one({
                    "id": item_id, "name": item_name,
                    "category": category, "subcategory": subcategory,
                    "quantity": 1, "orig_quantity": 1, "status": "ปกติ",
                    "alert_zero": 0, "note": "-", "image": None,
                })
        db.counters.update_one({"_id": "items_id"}, {"$max": {"seq": 86}}, upsert=True)
        db.settings.update_one({"key": "migration_inventory_items_v4"},
                               {"$set": {"value": "done", "at": get_now_str()}}, upsert=True)
        get_items_df.clear()
        return "migrated"
    except Exception:
        return "error"

migrate_inventory_items_v4()

@st.cache_resource(show_spinner=False)
def migrate_inventory_items_v5():
    """เพิ่มอุปกรณ์ช่างทั่วไปรายการ 87-90 เพียงครั้งเดียว
    - ถ้ามีชื่อนี้อยู่แล้วในคลัง จะไม่เพิ่มซ้ำ
    - ถ้ารหัสนี้ถูกใช้โดยอุปกรณ์ชิ้นอื่นแล้ว จะไม่ทับ แต่เพิ่มด้วยรหัสถัดไปแทน"""
    try:
        if db.settings.find_one({"key": "migration_inventory_items_v5"}):
            return "already"
        definitions = {
            87: "พุกผีเสื้อ",
            88: 'เคเบิ้ลไทร์ขนาด 4" สีขาว',
            89: 'เคเบิ้ลไทร์ขนาด 4" สีดำ',
            90: 'เคเบิ้ลไทร์ขนาด 12" สีดำ',
        }
        category, subcategory = "อุปกรณ์ช่าง", "อุปกรณ์ช่างทั่วไป"
        db.counters.update_one({"_id": "items_id"}, {"$max": {"seq": 90}}, upsert=True)
        for item_id, item_name in definitions.items():
            if db.items.find_one({"name": item_name}, {"_id": 1}):
                continue  # มีอุปกรณ์ชื่อนี้แล้ว ไม่เพิ่มซ้ำ
            if db.items.find_one({"id": item_id}, {"_id": 1}):
                item_id = get_next_sequence("items_id")  # รหัสถูกใช้แล้ว ใช้รหัสถัดไปแทน
            # รายการใหม่เริ่มต้นที่ 1 หน่วย; ผู้ดูแลปรับจำนวนจริงได้ในหน้าคลัง
            db.items.insert_one({
                "id": item_id, "name": item_name,
                "category": category, "subcategory": subcategory,
                "quantity": 1, "orig_quantity": 1, "status": "ปกติ",
                "alert_zero": 0, "note": "-", "image": None,
            })
        db.settings.update_one({"key": "migration_inventory_items_v5"},
                               {"$set": {"value": "done", "at": get_now_str()}}, upsert=True)
        get_items_df.clear()
        return "migrated"
    except Exception:
        return "error"

migrate_inventory_items_v5()
if "logged_in" not in st.session_state:
    st.session_state.logged_in = False
    st.session_state.role = None
    st.session_state.username = ""
    st.session_state.original_role = None
    st.session_state.token = None

if "uploader_version" not in st.session_state:
    st.session_state.uploader_version = 0

LS_KEY = "inv_token"
# หมายเหตุ: เลิกใช้ streamlit_local_storage แล้ว เพราะตอนเปิดหน้าครั้งแรกมันวนรอค่าจากเบราว์เซอร์
# แบบไม่มีกำหนด (while ... time.sleep) ถ้าเบราว์เซอร์มือถือบางเครื่อง/แอป LINE ตอบไม่ได้ หน้าเว็บจะค้างตลอด
# ตอนนี้จำการล็อกอินด้วยคุกกี้ + ?token= ใน URL แทน
cookie_manager = None
saved_cookie_token = None
if stx is not None:
    try:
        cookie_manager = stx.CookieManager(key="login_cookie_manager")
        saved_cookie_token = cookie_manager.get(cookie=LS_KEY)
    except Exception:
        cookie_manager = None

def perform_logout(token=None):
    """ออกจากระบบ: ลบ session ใน DB, ลบคุกกี้, ล้าง state และ query params"""
    if token:
        db.sessions.delete_one({"token": token})
    if cookie_manager is not None:
        try:
            cookie_manager.delete(cookie=LS_KEY, key="logout_del_cookie")
        except Exception:
            pass
    st.session_state.logged_in = False
    st.session_state.role = None
    st.session_state.username = ""
    st.session_state.original_role = None
    st.session_state.token = None
    st.query_params.clear()


# ปุ่ม Logout ท้ายชื่อช่างเป็นลิงก์ ?logout=1 (เปิดหน้าใหม่) จึงต้องจัดการก่อนกู้ session จากคุกกี้
if st.query_params.get("logout"):
    perform_logout(st.session_state.get("token") or st.query_params.get("token") or saved_cookie_token)
    saved_cookie_token = None

if not st.session_state.logged_in:
    cand_token = st.query_params.get("token") or saved_cookie_token
    if cand_token:
        sess = db.sessions.find_one({"token": cand_token})
        if sess and sess.get("role") and sess.get("role") not in ["None", "null", ""]:
            db.sessions.update_one({"token": cand_token}, {"$set": {"created": datetime.now(timezone.utc)}})
            st.session_state.logged_in = True
            st.session_state.role = sess["role"]
            st.session_state.username = sess["username"]
            st.session_state.original_role = sess.get("original_role")
            st.session_state.token = sess["token"]
            st.query_params["token"] = sess["token"]
            if cookie_manager is not None and saved_cookie_token != sess["token"]:
                try:
                    cookie_manager.set(cookie=LS_KEY, val=sess["token"], expires_at=datetime.now() + timedelta(days=3650))
                except Exception:
                    pass
        else:
            st.query_params.clear()
            if saved_cookie_token and cookie_manager is not None:
                try:
                    cookie_manager.delete(cookie=LS_KEY, key="del_stale_token")  # ลบคุกกี้ที่หมดอายุแล้ว
                except Exception:
                    pass

_flash = st.session_state.pop("_flash", None)
if _flash:
    st.toast(_flash[0], icon=_flash[1])

# =====================================================================
#  LOGIN SCREEN (IF NOT LOGGED IN)
# =====================================================================
if not st.session_state.logged_in or not st.session_state.role or st.session_state.role == "None":
    _, col_login, _ = st.columns([1, 1.45, 1])
    with col_login:
        st.markdown("""
        <div class="app-hero" style="margin-top:2rem;">
          <div>
            <div class="t">🛠️ ระบบจัดการอุปกรณ์ช่าง & สระว่ายน้ำ</div>
            <div class="s">เข้าสู่ระบบเพื่อตรวจเช็ค ยืม-คืน และบริหารจัดการระบบ</div>
          </div>
        </div>
        """, unsafe_allow_html=True)
        try:
            _admin_cfg_ok = bool(st.secrets["admin"]["username"] and st.secrets["admin"]["password"])
        except Exception:
            _admin_cfg_ok = False
        if not _admin_cfg_ok:
            st.warning("ยังไม่ได้ตั้งค่า [admin] username/password ใน Secrets ล็อกอินแอดมินจึงใช้งานไม่ได้ (ช่างล็อกอินได้ตามปกติ)")
        if IS_LINE_INAPP:
            st.info("📱 เปิดจากในแอป LINE อยู่ ถ้าหน้าเว็บค้างหรือล็อกอินแล้วหลุด ให้กดเมนู ⋮ แล้วเลือก "
                    "'เปิดในเบราว์เซอร์อื่น' (Chrome / Safari)")
        with st.form("login_form"):
            username = st.text_input("ชื่อผู้ใช้งาน (Username)", autocomplete="username")
            password = st.text_input("รหัสผ่าน (Password)", type="password", autocomplete="current-password")
            submitted = st.form_submit_button("เข้าสู่ระบบ", type="primary", use_container_width=True)

        tech_df = get_tech_users_df()
        if submitted:
            username = (username or "").strip()
            role_val, user_val = "", ""
            try:
                admin_user = str(st.secrets["admin"]["username"])
                admin_pass = str(st.secrets["admin"]["password"])
            except Exception:
                admin_user, admin_pass = "", ""  # ไม่ได้ตั้งค่า -> ปิดการล็อกอินแอดมิน (ไม่มีรหัสเริ่มต้น)

            if admin_user and admin_pass and safe_equals(username, admin_user) and safe_equals(password, admin_pass):
                role_val, user_val = ROLE_ADMIN, admin_user
            else:
                matched_tech = tech_df[tech_df['username'] == username] if not tech_df.empty else pd.DataFrame()
                if matched_tech.empty and not tech_df.empty:
                    # มือถือมักพิมพ์ตัวแรกเป็นตัวใหญ่หรือมีเว้นวรรคติดมา: ยอมรับถ้าตรงกับบัญชีเดียวแบบไม่สนตัวพิมพ์
                    _ci = tech_df[tech_df['username'].astype(str).str.strip().str.lower() == username.lower()]
                    if len(_ci) == 1:
                        matched_tech = _ci
                        username = str(_ci.iloc[0]['username'])
                if not matched_tech.empty:
                    saved_password = matched_tech.iloc[0].get('password', '')
                    password_ok, needs_upgrade = verify_user_password(password, saved_password)
                    if password_ok:
                        role_val, user_val = ROLE_TECH, username
                        if needs_upgrade:
                            upgraded_hash = hash_user_password(password)
                            db.tech_users.update_one({"username": username}, {"$set": {"password": upgraded_hash}})
                            get_tech_users_df.clear()

            if role_val:
                orig_role = role_val if role_val == ROLE_ADMIN else None
                token = secrets.token_urlsafe(24)
                db.sessions.insert_one({
                    "token": token, "username": user_val, "role": role_val,
                    "original_role": orig_role, "created": datetime.now(timezone.utc)
                })
                st.session_state.logged_in = True
                st.session_state.role = role_val
                st.session_state.username = user_val
                st.session_state.original_role = orig_role
                st.session_state.token = token
                st.query_params["token"] = token
                if cookie_manager is not None:
                    try:
                        cookie_manager.set(cookie=LS_KEY, val=token, expires_at=datetime.now() + timedelta(days=3650))
                    except Exception:
                        pass
                st.success("เข้าสู่ระบบสำเร็จ!")
                st.rerun()
            else:
                st.error("ชื่อผู้ใช้งานหรือรหัสผ่านไม่ถูกต้อง")
    st.stop()

# =====================================================================
#  SHARED DATA FETCH (INVENTORY + BORROWS + ALERTS)
# =====================================================================
low_stock_limit = int(get_settings_val('low_stock_threshold', '1'))
items_df = get_items_df()
item_name_map = dict(zip(items_df['id'], items_df['name'])) if not items_df.empty else {}

active_borrows = get_active_borrows()
borrowed_item_map = {}
borrower_details_map = {}
for t in active_borrows:
    it_id = t["item_id"]
    q_borrowed = t.get("quantity", 1)
    b_name = t.get("borrower_name", "ไม่ระบุ")
    borrowed_item_map[it_id] = borrowed_item_map.get(it_id, 0) + q_borrowed
    borrower_details_map.setdefault(it_id, []).append(f"{b_name} ({q_borrowed} ชิ้น)")

is_tech_view = st.session_state.role in TECH_ROLES
abn_statuses = ['ชำรุด', 'อุปกรณ์หมด'] if is_tech_view else ['ชำรุด', 'สูญหาย', 'อุปกรณ์หมด']
abn_label = "ชำรุด / กำลังใช้งาน / หมด"
abn_title = "อุปกรณ์ชำรุด/กำลังใช้งาน/หมด"

def compute_inventory_alerts(df):
    """คืน (อุปกรณ์ผิดปกติ, อุปกรณ์ทั่วไปใกล้หมด) จากตารางคลัง"""
    if df.empty:
        return pd.DataFrame(), pd.DataFrame()
    abnormal = df[
        df['status'].isin(abn_statuses) |
        df['status'].str.startswith('กำลังใช้งาน', na=False) |
        df['status'].str.contains('กำลังใช้งาน', na=False)
    ]
    if "alert_threshold" in df.columns:
        item_thresholds = pd.to_numeric(df["alert_threshold"], errors="coerce").fillna(low_stock_limit)
    else:
        item_thresholds = pd.Series(low_stock_limit, index=df.index, dtype="float64")
    thr = item_thresholds.where(df['alert_zero'] != 1, 0)
    low = df[(df['subcategory'] != 'เครื่องมือช่าง') & (df['quantity'] <= thr)]
    return abnormal, low

abnormal_items, low_stock_items = compute_inventory_alerts(items_df)

borrowed_cnt = len(active_borrows)
abn_cnt, low_cnt = len(abnormal_items), len(low_stock_items)
pending_reqs_all = get_pending_reqs()
pending_req_alert_hours = max(1, int(get_settings_val("pending_req_alert_hours", "24")))

def request_age_hours(request):
    try:
        requested_at = datetime.strptime(request.get("request_date", ""), "%Y-%m-%d %H:%M").replace(tzinfo=TZ_TH)
        return (get_now_th() - requested_at).total_seconds() / 3600
    except (TypeError, ValueError):
        return None

overdue_reqs = [r for r in pending_reqs_all if (request_age_hours(r) or 0) >= pending_req_alert_hours]

# =====================================================================
#  SHARED BORROW / RETURN COMPONENT
# =====================================================================
def render_sections(sections, key, lite):
    """sections = [(ชื่อเมนู, ฟังก์ชันแสดงหน้า)]
    lite=True  : แสดงเฉพาะหน้าที่เลือก (รันเฉพาะหน้านั้น) และมีปุ่มไปหน้าอื่นเท่านั้น (ซ่อนปุ่มของหน้าที่เปิดอยู่)
    lite=False : แท็บแบบเดิม แสดงครบทุกแท็บ"""
    labels = [lbl for lbl, _ in sections]
    if not lite:
        for tab, (_, fn) in zip(st.tabs(labels), sections):
            with tab:
                fn()
        return
    cur = st.session_state.get(key, labels[0])
    if cur not in labels:
        cur = labels[0]
    others = [lbl for lbl in labels if lbl != cur]
    cols = st.columns(len(others) + 1)  # คอลัมน์ท้ายเป็นที่ว่าง ไม่ให้ปุ่มกว้างเกินไป
    for col, lbl in zip(cols, others):
        if col.button(lbl, key=f"{key}__go_{lbl}", use_container_width=True):
            st.session_state[key] = lbl
            st.rerun()
    dict(sections)[cur]()

def render_req_history_table():
    """ตารางประวัติคำขอเบิกของที่ดำเนินการแล้ว (ใช้ร่วมกันทั้งหน้าแอดมินและหน้าช่าง)"""
    req_history_list = get_req_history()
    if req_history_list:
        st.dataframe(pd.DataFrame([{
            "รหัส": r["id"], "ผู้ขอ": get_display_name(r.get("tech_name")),
            "ชื่ออุปกรณ์": item_name_map.get(r["item_id"], "Unknown"),
            "จำนวนที่ขอ": r.get("quantity"), "หมายเหตุ": r.get("note"),
            "วันที่ขอ": r.get("request_date"), "วันที่อนุมัติ": r.get("approval_date"),
            "สถานะ": r.get("status")
        } for r in req_history_list]), use_container_width=True, hide_index=True)
    else:
        st.info("ยังไม่มีประวัติการอนุมัติคำขอ")

def render_borrow_return_system():
    st.subheader("🔄 ระบบยืม-คืน เครื่องมือและอุปกรณ์")

    def _br_borrow_section():
        available_items = items_df[items_df['quantity'] > 0] if not items_df.empty else pd.DataFrame()
        if not available_items.empty:
            if "borrow_request_id" not in st.session_state:
                st.session_state.borrow_request_id = secrets.token_urlsafe(18)
            with st.form("borrow_form_shared", clear_on_submit=True):
                item_dict = {f"{row['name']} (คงเหลือ: {row['quantity']} ชิ้น)": row['id']
                             for _, row in available_items.iterrows()}
                sel_item_label = st.selectbox("เลือกเครื่องมือ/อุปกรณ์ที่ต้องการยืม *", list(item_dict.keys()))
                borrow_qty = st.number_input("จำนวนที่ต้องการยืม *", min_value=1,
                                             max_value=int(available_items['quantity'].max()), value=1)
                borrower_name = st.text_input("ชื่อผู้ยืม * (ระบุชื่อ-นามสกุล / แผนก)")
                borrow_img_file = st.file_uploader("ถ่ายภาพ/แนบรูปถ่ายผู้ยืมหรือหลักฐานการยืม (ถ้ามี)", type=["jpg", "jpeg", "png"])
                st.info(f"📌 ผู้ทำรายการ/ผู้ให้ยืม: **{get_display_name(st.session_state.username)}** (บันทึกอัตโนมัติ)")

                if st.form_submit_button("ยืนยันการยืมอุปกรณ์", type="primary"):
                    selected_id = item_dict[sel_item_label]
                    cur = db.items.find_one({"id": selected_id}, {"_id": 0, "quantity": 1, "status": 1, "name": 1})
                    if not borrower_name.strip():
                        st.error("❌ กรุณากรอกชื่อผู้ยืมให้เรียบร้อย")
                    elif not cur or int(cur["quantity"]) < borrow_qty:
                        st.error(f"❌ จำนวนคงเหลือไม่พอ (คงเหลือ {cur['quantity'] if cur else 0} ชิ้น)")
                    else:
                        b_img_b64 = compress_image_to_base64(borrow_img_file)
                        tx_id = get_next_sequence("transactions_id")
                        try:
                            with db.client.start_session() as mongo_session:
                                with mongo_session.start_transaction():
                                    stock_update = db.items.update_one(
                                        {"id": selected_id, "quantity": {"$gte": int(borrow_qty)}},
                                        {"$inc": {"quantity": -int(borrow_qty)}},
                                        session=mongo_session,
                                    )
                                    if not stock_update.modified_count:
                                        raise ValueError("สต็อกถูกเปลี่ยนโดยผู้ใช้อื่น กรุณาตรวจสอบจำนวนแล้วลองใหม่")
                                    new_qty = int(cur["quantity"]) - int(borrow_qty)
                                    if new_qty == 0:
                                        db.items.update_one({"id": selected_id}, {"$set": {"status": "ยืม"}}, session=mongo_session)
                                    db.transactions.insert_one({
                                        "id": tx_id, "item_id": selected_id, "borrower_name": borrower_name,
                                        "borrow_date": get_now_str("%Y-%m-%d %H:%M"), "return_date": None,
                                        "status": "กำลังยืม", "borrower_image": b_img_b64, "quantity": int(borrow_qty),
                                        "giver_name": st.session_state.username, "receiver_name": None, "return_image": None,
                                        "borrow_request_id": st.session_state.borrow_request_id
                                    }, session=mongo_session)
                            refresh_items()
                            clear_tx_cache()
                            st.session_state.borrow_request_id = secrets.token_urlsafe(18)
                            done(f"บันทึกการยืม {cur['name']} จำนวน {borrow_qty} ชิ้น เรียบร้อยแล้ว")
                        except ValueError as e:
                            st.warning(str(e))
                        except Exception as e:
                            st.error(f"บันทึกการยืมไม่สำเร็จ ระบบยกเลิกรายการแล้ว: {e}")
        else:
            st.info("ไม่มีอุปกรณ์ที่มีจำนวนคงเหลือให้ยืมในขณะนี้")

    def _br_return_section():
        st.markdown("#### รายการที่กำลังถูกยืมอยู่")
        active_txs = get_active_borrows()
        if active_txs:
            for t in active_txs:
                item_name = item_name_map.get(t["item_id"], "Unknown")
                giver_str = f" | ผู้ให้ยืม: {get_display_name(t.get('giver_name'))}" if t.get('giver_name') else ""
                with st.expander(f"📦 อุปกรณ์: {item_name} (จำนวนยืม: {t.get('quantity', 1)} ชิ้น) | ผู้ยืม: {t.get('borrower_name')}{giver_str}"):
                    col_r1, col_r2 = st.columns([1, 2])
                    with col_r1:
                        p_img = get_tx_image(t['id'])
                        if p_img:
                            st.image(p_img, caption=f"ผู้ยืม: {t.get('borrower_name')}", width=200)
                        else:
                            st.write("*(ไม่มีรูปถ่าย)*")
                    with col_r2:
                        st.write(f"**ชื่ออุปกรณ์:** {item_name}")
                        st.write(f"**จำนวนที่ยืม:** {t.get('quantity', 1)} ชิ้น")
                        st.write(f"**ผู้ยืม:** {t.get('borrower_name')}")
                        if t.get('giver_name'):
                            st.write(f"**ผู้ให้ยืม/บันทึก:** {get_display_name(t.get('giver_name'))}")
                        st.write(f"**วันที่ยืม:** {t.get('borrow_date')}")

                        with st.form(key=f"return_form_{t['id']}"):
                            st.info(f"📌 ผู้รับคืน: **{get_display_name(st.session_state.username)}** (บันทึกอัตโนมัติ)")
                            ret_img_file = st.file_uploader("ถ่ายภาพ/แนบรูปถ่ายตอนคืนอุปกรณ์ (ถ้ามี)", type=["jpg", "jpeg", "png"], key=f"ret_img_{t['id']}")
                            if st.form_submit_button("✅ รับคืนอุปกรณ์รายการนี้", type="primary"):
                                r_img_b64 = compress_image_to_base64(ret_img_file)
                                tx_qty = int(t.get('quantity', 1))
                                try:
                                    with db.client.start_session() as mongo_session:
                                        with mongo_session.start_transaction():
                                            returned = db.transactions.update_one(
                                                {"id": t['id'], "status": "กำลังยืม"},
                                                {"$set": {"return_date": get_now_str("%Y-%m-%d %H:%M"), "status": "คืนแล้ว",
                                                          "receiver_name": st.session_state.username, "return_image": r_img_b64}},
                                                session=mongo_session,
                                            )
                                            if not returned.modified_count:
                                                raise ValueError("รายการนี้ถูกคืนไปแล้ว กรุณารีเฟรชรายการ")
                                            stock_restored = db.items.update_one(
                                                {"id": t['item_id']},
                                                {"$inc": {"quantity": tx_qty}, "$set": {"status": "ปกติ"}},
                                                session=mongo_session,
                                            )
                                            if not stock_restored.matched_count:
                                                raise ValueError("ไม่พบอุปกรณ์ในคลัง จึงยกเลิกรายการคืน")
                                    refresh_items()
                                    clear_tx_cache()
                                    done(f"รับคืน {item_name} จำนวน {tx_qty} ชิ้น เรียบร้อยแล้ว")
                                except ValueError as e:
                                    st.warning(str(e))
                                except Exception as e:
                                    st.error(f"บันทึกการคืนไม่สำเร็จ ระบบยกเลิกรายการแล้ว: {e}")
        else:
            st.info("ไม่มีรายการอุปกรณ์ที่กำลังถูกยืมในขณะนี้")

    def _br_history_section():
        st.markdown("#### ประวัติการยืม-คืน")
        tx_history = build_tx_history_df()
        if not tx_history.empty:
            tx_col1, tx_col3 = st.columns([3, 1])
            tx_search = tx_col1.text_input("ค้นหาชื่อผู้ยืม/อุปกรณ์/ผู้บันทึก", key="borrow_history_search")
            tx_status = tx_col3.selectbox("สถานะ", ["ทั้งหมด", "กำลังยืม", "คืนแล้ว"], key="borrow_history_status")

            filtered_txs = tx_history.copy()
            if tx_search.strip():
                searchable = filtered_txs.fillna("").astype(str).agg(" ".join, axis=1)
                filtered_txs = filtered_txs[searchable.str.contains(re.escape(tx_search.strip()), case=False, na=False)]
            if tx_status != "ทั้งหมด":
                filtered_txs = filtered_txs[filtered_txs["สถานะ"] == tx_status]

            # แบ่งหน้า: หน้าละ 50 รายการ เรียงล่าสุดก่อน (ข้อมูลเรียงตามรหัสจากมากไปน้อยอยู่แล้ว)
            page_size = 50
            total_rows = len(filtered_txs)
            total_pages = max(1, -(-total_rows // page_size))
            filter_sig = (tx_search.strip(), tx_status)
            if st.session_state.get("borrow_history_filter_sig") != filter_sig:
                st.session_state["borrow_history_filter_sig"] = filter_sig
                st.session_state["borrow_history_page"] = 0  # เปลี่ยนตัวกรองแล้วกลับไปหน้าล่าสุด
            page = min(st.session_state.get("borrow_history_page", 0), total_pages - 1)
            start_i = page * page_size
            page_txs = filtered_txs.iloc[start_i:start_i + page_size]

            if total_rows:
                st.caption(f"แสดงรายการที่ {start_i + 1}-{start_i + len(page_txs)} จาก {total_rows} รายการ "
                           f"(หน้า {page + 1}/{total_pages})")
            else:
                st.caption("ไม่พบรายการตามเงื่อนไขที่เลือก")
            st.dataframe(page_txs, use_container_width=True, hide_index=True)

            nav_newer, nav_info, nav_older = st.columns([1, 1, 1])
            if nav_newer.button("⬅️ รายการใหม่กว่า", key="borrow_history_newer", use_container_width=True, disabled=page <= 0):
                st.session_state["borrow_history_page"] = page - 1
                st.rerun()
            nav_info.markdown(f"<div style='text-align:center;padding-top:.45rem'>หน้า {page + 1} / {total_pages}</div>",
                              unsafe_allow_html=True)
            if nav_older.button("รายการก่อนหน้า ➡️", key="borrow_history_older", use_container_width=True,
                                disabled=page >= total_pages - 1):
                st.session_state["borrow_history_page"] = page + 1
                st.rerun()
            csv_data = filtered_txs.to_csv(index=False).encode("utf-8-sig")
            st.download_button(
                "⬇️ ดาวน์โหลดผลลัพธ์เป็น CSV",
                data=csv_data,
                file_name=f"borrow_return_history_{get_now_th().strftime('%Y%m%d')}.csv",
                mime="text/csv",
                key="download_borrow_history_csv",
                disabled=filtered_txs.empty,
            )
        else:
            st.info("ยังไม่มีประวัติการยืม-คืน")

    render_sections([("📝 ทำรายการยืม", _br_borrow_section), ("🔙 ทำรายการคืน", _br_return_section),
                     ("📜 ประวัติยืม-คืน", _br_history_section)], "br_sub_sel", st.session_state.get("tech_lite_mode", False))

# =====================================================================
#  INSPECTION LISTS
# =====================================================================
# ---------- ตรวจแบบ "เครื่องมือช่าง": สถานะ / ชำรุด(พร้อมรูป) / แจ้ง LINE / ทะเบียนอุปกรณ์ชำรุด ----------
POOL_TOOL_KEYWORDS = ("ตาข่ายตักขยะ", "แปรงขัดสระ", "ด้ามจับยาว", "ด้ามจับสั้น", "สายดูดตะกอน", "หัวดูดตะกอน")
# ตัดตัวเลือก "อุปกรณ์หมด" ออกจากการตรวจเช็ค (ยังคงรองรับข้อมูลเดิมที่มีสถานะนี้อยู่ในฐานข้อมูล)
TOOL_STATUS_OPTIONS = ["ปกติ", "ชำรุด", "สูญหาย", "กำลังใช้งาน"]
MAX_DEFECT_PHOTOS = 3

def is_pool_tool_item(name):
    """อุปกรณ์สระว่ายน้ำที่ตรวจแบบเครื่องมือช่าง (เลือกสถานะ) แทนการปรับจำนวนอย่างเดียว"""
    return any(k in str(name) for k in POOL_TOOL_KEYWORDS)

def photos_required():
    """แอดมินที่สลับมาโหมดช่าง/ตรวจเองไม่จำเป็นต้องแนบรูป ช่างทั่วไปต้องแนบ"""
    return st.session_state.get("original_role") != ROLE_ADMIN

def item_status_badge(current_status, borrow_qty, borrower_info=""):
    if borrow_qty > 0:
        return "🔵", f"[ถูกยืมโดย {borrower_info}]"
    if current_status == "ปกติ":
        return "🟢", "[ปกติ]"
    if current_status.startswith("กำลังใช้งาน"):
        return "🟡", f"[{current_status}]"
    if current_status == "อุปกรณ์หมด":
        return "🟠", "[อุปกรณ์หมด]"
    return "🔴", f"[{current_status}]"

def is_defect_locked(row):
    """ล็อกอุปกรณ์ที่มีรายการชำรุดรอดำเนินการ: ช่างห้ามเปลี่ยนสถานะ/แนบรูปซ้ำ
    ปลดล็อกได้เมื่อแอดมินซ่อมหรืออนุมัติเบิกทดแทนจนปิดรายการชำรุดแล้วเท่านั้น"""
    try:
        rid = int(row.get("id", -1))
        # ตรวจจากทะเบียนจริง (ไม่อิงจำนวนคงเหลือ เพราะแม้ยังเหลือชิ้นปกติก็ห้ามส่งรายงานชำรุดซ้ำ)
        # ใช้ชุด item_id ที่แคชไว้ แทนการ query ฐานข้อมูลทีละรายการทุกครั้งที่หน้ารัน
        if rid in get_pending_defect_item_ids():
            return True
        base = str(row.get("status", "")).split(" (")[0].strip()
        return base == "ชำรุด"
    except (TypeError, ValueError):
        return False

def render_item_status_inputs(rid, row, current_status, borrow_qty):
    """ช่องตรวจสถานะของอุปกรณ์ 1 ชิ้น (ใช้ร่วมกันทั้งเครื่องมือช่างและอุปกรณ์สระที่ตรวจแบบเครื่องมือ)"""
    if is_defect_locked(row):
        st.warning("🔒 อุปกรณ์นี้แจ้งชำรุดครบทุกชิ้นแล้ว สถานะถูกล็อกไว้ รอแอดมินดำเนินการ "
                   "(ซ่อมแล้ว หรืออนุมัติเบิกอุปกรณ์ใหม่) จึงจะเพิ่มจำนวนและกลับเป็นปกติ ไม่ต้องตรวจหรือแนบรูปซ้ำ")
        rec = next((r for r in get_defective_list() if int(r.get("item_id", -1)) == rid and r.get("status") == "รอดำเนินการ"), None)
        if rec:
            st.caption(f"อาการที่แจ้งไว้: {rec.get('detail', '-')} · แจ้งโดย {rec.get('reported_by', '-')} · {str(rec.get('reported_at', ''))[:16]}")
        return
    base_st = current_status.split(" (")[0] if "(" in current_status else current_status
    if base_st == "ชำรุด":
        base_st = "ปกติ"  # ยังมีจำนวนคงเหลือ = ชิ้นที่เหลือปกติ (ชิ้นที่ชำรุดอยู่ในทะเบียนอุปกรณ์ชำรุดแล้ว)
    if borrow_qty > 0:
        base_st = "ยืม"
    def_idx = TOOL_STATUS_OPTIONS.index(base_st) if base_st in TOOL_STATUS_OPTIONS else 0
    selected_status = st.selectbox("สถานะการตรวจสอบ *", TOOL_STATUS_OPTIONS, index=def_idx, key=f"status_sel_{rid}")
    if selected_status == "ปกติ":
        return
    orig_q = int(row['orig_quantity'])
    if selected_status == "กำลังใช้งาน":
        detail_def = current_status.split("(")[1].replace(")", "") if "กำลังใช้งาน (" in current_status else ""
        st.text_input("ระบุรายละเอียดการใช้งาน *", value=detail_def, key=f"issue_detail_{rid}")
        if orig_q > 1:
            st.number_input("จำนวนชิ้นที่นำไปใช้งาน *", min_value=1, max_value=orig_q, value=1, key=f"issue_qty_{rid}")
    elif selected_status in ["ชำรุด", "สูญหาย"]:
        if orig_q > 1:
            st.number_input(f"จำนวนชิ้นที่{selected_status} *", min_value=1, max_value=orig_q, value=1, key=f"issue_qty_{rid}")
        if selected_status == "ชำรุด":
            st.text_input("ระบุอาการ/รายละเอียดที่ชำรุด *", key=f"defect_detail_{rid}")
            st.file_uploader(
                "📸 รูปอุปกรณ์ที่ชำรุด" + (" *" if photos_required() else " (แอดมินไม่บังคับ)") + f" (สูงสุด {MAX_DEFECT_PHOTOS} รูป)",
                type=["jpg", "jpeg", "png"], accept_multiple_files=True,
                key=f"defect_photos_{rid}_{st.session_state.uploader_version}")
            st.caption("⚠️ เมื่อบันทึก ระบบจะตัดจำนวนคงเหลือออกตามจำนวนที่ชำรุด และเก็บข้อมูลไว้ที่หัวข้อ 'อุปกรณ์ชำรุด'")

def collect_tool_report(rid, row):
    """อ่านค่าที่กรอกของอุปกรณ์แบบเครื่องมือ 1 ชิ้น คืน (รายงาน, ข้อความผิดพลาดหรือว่าง)"""
    if is_defect_locked(row):
        return {"type": "tool", "locked": True, "flagged": False, "status": "ชำรุด", "detail": "", "qty": 1,
                "defect_detail": "", "defect_files": []}, ""
    sel = st.session_state.get(f"status_sel_{rid}", "ปกติ")
    rep = {
        "type": "tool", "flagged": sel != "ปกติ", "status": sel,
        "detail": (st.session_state.get(f"issue_detail_{rid}", "") or "").strip(),
        "qty": int(st.session_state.get(f"issue_qty_{rid}", 1) or 1),
        "defect_detail": "", "defect_files": [],
    }
    err = ""
    if sel == "กำลังใช้งาน" and not rep["detail"]:
        err = f"❌ {row['name']}: กรุณากรอกรายละเอียดการใช้งาน"
    elif sel == "ชำรุด":
        rep["defect_detail"] = (st.session_state.get(f"defect_detail_{rid}", "") or "").strip()
        rep["defect_files"] = st.session_state.get(f"defect_photos_{rid}_{st.session_state.uploader_version}") or []
        if not rep["defect_detail"]:
            err = f"❌ {row['name']}: กรุณาระบุอาการ/รายละเอียดที่ชำรุด"
        elif photos_required() and not rep["defect_files"]:
            err = f"❌ {row['name']}: กรุณาแนบรูปอุปกรณ์ที่ชำรุดอย่างน้อย 1 รูป"
    return rep, err

LINE_ALERT_STATUSES = ("กำลังใช้งาน", "อุปกรณ์หมด")  # สถานะชั่วคราวที่แจ้งตอนเปลี่ยน และแจ้งอีกครั้งตอนกลับมาปกติ

def _base_status(status):
    return str(status or "ปกติ").split(" (")[0].strip()

def apply_tool_report(rid, name, category, orig_q, cur_q, data, prev_status="ปกติ"):
    """คำนวณการอัปเดตของอุปกรณ์ 1 ชิ้น คืน (ops, สรุป, change, ข้อความแจ้ง LINE, งานบันทึกชำรุด)
    - ชำรุด: ตัดจำนวนคงเหลือและจำนวนตั้งต้นออกถาวรตามจำนวนที่ชำรุด + สร้างรายการในทะเบียนอุปกรณ์ชำรุด (แจ้ง LINE ทุกครั้งที่แจ้งชำรุดใหม่)
    - กำลังใช้งาน/หมด: แจ้ง LINE เฉพาะครั้งแรกที่สถานะเปลี่ยน (ถ้าสถานะเดิมอยู่แล้วจะไม่แจ้งซ้ำ)
    - กลับมาปกติ: แจ้ง LINE 1 ครั้งเมื่อสถานะเดิมเป็นกำลังใช้งาน/หมด (กรณีชำรุด แจ้งตอนแอดมินบันทึก 'ซ่อมแล้ว')"""
    UpdateOne = pymongo.operations.UpdateOne
    if data.get("locked"):  # ชำรุดครบทุกชิ้นและรอแอดมิน: ไม่แก้ไข ไม่แจ้งซ้ำ ไม่สร้างรายการชำรุดซ้ำ
        return [], None, None, None, None
    prev_base = _base_status(prev_status)
    if not data["flagged"]:
        recovered = f"✅ กลับมาปกติ: {name} (เดิม: {prev_base})" if prev_base in LINE_ALERT_STATUSES else None
        return [UpdateOne({"id": rid}, {"$set": {"status": "ปกติ", "quantity": orig_q}})], None, None, recovered, None
    st_ = data["status"]
    if st_ == "ชำรุด":
        q_def = max(1, min(int(data["qty"]), orig_q))
        new_orig = max(0, orig_q - q_def)
        # มีรายการชำรุดค้างอยู่ ให้คงสถานะชำรุดเสมอ แม้ยังเหลือจำนวนชิ้นอื่นในคลัง
        ops = [UpdateOne({"id": rid}, {"$set": {"status": "ชำรุด",
                                                  "quantity": new_orig, "orig_quantity": new_orig}})]
        summary = f"{name}: ชำรุด {q_def} ชิ้น ({data['defect_detail']})"
        change = {"item_id": rid, "name": name, "old_qty": cur_q, "new_qty": new_orig, "reason": "ชำรุด"} if new_orig < cur_q else None
        alert = f"🔴 ชำรุด: {name} {q_def} ชิ้น (คงเหลือ {new_orig}) — {data['defect_detail']}"
        job = {"item_id": rid, "item_name": name, "category": category, "quantity": q_def,
               "remaining_after": new_orig, "detail": data["defect_detail"], "files": data["defect_files"]}
        return ops, summary, change, alert, job
    final_st = f"กำลังใช้งาน ({data['detail']})" if (st_ == "กำลังใช้งาน" and data["detail"]) else st_
    new_q = 0 if st_ == "อุปกรณ์หมด" else max(0, orig_q - data["qty"])
    ops = [UpdateOne({"id": rid}, {"$set": {"status": final_st, "quantity": new_q}})]
    summary = f"{name}: {st_}" + (f" ({data['detail']})" if data["detail"] else "")
    change = {"item_id": rid, "name": name, "old_qty": cur_q, "new_qty": new_q, "reason": st_} if new_q < cur_q else None
    alert = None
    if prev_base != st_:  # แจ้งเฉพาะตอนสถานะเปลี่ยนจริง
        if st_ == "กำลังใช้งาน":
            alert = f"🟡 กำลังใช้งาน: {name} ({data['detail']})" + (f" {data['qty']} ชิ้น" if data["qty"] > 1 else "")
        elif st_ == "อุปกรณ์หมด":
            alert = f"🟠 อุปกรณ์หมด: {name}"
    return ops, summary, change, alert, None

LINE_IMAGE_KEEP_DAYS = 14

def _line_image_base_url():
    """อ่าน URL แอปจาก Secrets; รองรับทั้ง URL โดเมนหลักและ URL ที่ลงท้าย /app/static"""
    try:
        return str(st.secrets.get("iot", {}).get("line_image_base_url", "") or "").strip().rstrip("/")
    except Exception:
        return ""

def _build_line_static_url(base, filename):
    """สร้าง URL ตามเส้นทาง static file serving ของ Streamlit Community Cloud"""
    from urllib.parse import urlparse
    parsed = urlparse(base)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError("line_image_base_url ต้องเป็น URL HTTPS ของแอป เช่น https://ชื่อแอป.streamlit.app")
    path = parsed.path.rstrip("/")
    if path.endswith("/app/static"):
        prefix = path
    elif path.endswith("/static"):
        prefix = path
    else:
        # Streamlit static serving ใช้ route /app/static/<filename>
        prefix = path + "/app/static"
    return f"{parsed.scheme}://{parsed.netloc}{prefix}/line_images/{filename}"

def _cloudinary_cfg():
    try:
        c = st.secrets.get("iot", {})
        return str(c.get("cloudinary_cloud_name", "") or "").strip(), str(c.get("cloudinary_upload_preset", "") or "").strip()
    except Exception:
        return "", ""

def upload_images_cloudinary(b64_list, prefix):
    """อัปโหลดรูปไป Cloudinary (unsigned preset) แล้วคืน (รายการ URL HTTPS, ข้อความผิดพลาดหรือว่าง)"""
    cloud, preset = _cloudinary_cfg()
    if not cloud or not preset:
        return [], "ยังไม่ได้ตั้ง cloudinary_cloud_name / cloudinary_upload_preset ใน Secrets [iot]"
    urls = []
    try:
        for n, b64 in enumerate(b64_list, 1):
            r = requests.post(f"https://api.cloudinary.com/v1_1/{cloud}/image/upload",
                              data={"file": f"data:image/jpeg;base64,{b64}", "upload_preset": preset,
                                    "folder": "kave_defects", "public_id": f"{prefix}_{n}_{secrets.token_hex(6)}"}, timeout=25)
            if r.status_code != 200:
                return [], f"Cloudinary HTTP {r.status_code}: {r.text[:160]}"
            u = str(r.json().get("secure_url", ""))
            if not u.startswith("https://"):
                return [], "Cloudinary ไม่ส่ง secure_url กลับมา"
            urls.append(u)
        return urls, ""
    except Exception as e:
        return [], f"Cloudinary: {type(e).__name__}: {e}"

def publish_line_images(b64_list, prefix):
    """เตรียมรูปให้มี URL สาธารณะสำหรับ LINE: ใช้ Cloudinary ก่อนถ้าตั้งค่าไว้ ไม่สำเร็จค่อยลอง static serving"""
    if not b64_list:
        return [], ""
    errs = []
    cloud, preset = _cloudinary_cfg()
    if cloud and preset:
        urls, err = upload_images_cloudinary(b64_list, prefix)
        if urls:
            return urls, ""
        errs.append(err)
    urls, err = _publish_line_images_static(b64_list, prefix)
    if urls:
        return urls, ""
    if err:
        errs.append(err)
    return [], " | ".join(errs)

def _publish_line_images_static(b64_list, prefix):
    """บันทึกรูปลง static/line_images และตรวจ URL สาธารณะก่อนนำไปส่ง LINE"""
    if not b64_list:
        return [], ""
    if requests is None:
        return [], "requests library not installed"
    base = _line_image_base_url()
    if not base:
        return [], "ยังไม่ได้ตั้ง [iot].line_image_base_url ใน Secrets"
    try:
        static_on = bool(st.get_option("server.enableStaticServing"))
    except Exception:
        static_on = None
    if static_on is False:
        return [], ("server.enableStaticServing ยังปิดอยู่ในเซิร์ฟเวอร์ที่รันอยู่ — ต้องตั้ง enableStaticServing = true ในไฟล์ "
                    ".streamlit/config.toml ของ repo (ตั้งในช่อง Secrets ไม่มีผล) แล้วกด Reboot app")
    try:
        app_dir = os.path.dirname(os.path.abspath(__file__))
        folder = os.path.join(app_dir, "static", "line_images")
        os.makedirs(folder, exist_ok=True)
        now = time.time()
        for fn in os.listdir(folder):
            fp = os.path.join(folder, fn)
            if os.path.isfile(fp) and now - os.path.getmtime(fp) > LINE_IMAGE_KEEP_DAYS * 86400:
                try:
                    os.remove(fp)
                except OSError:
                    pass
        urls = []
        for n, b64 in enumerate(b64_list, 1):
            raw = b64_to_bytes(b64)
            if not raw:
                continue
            fn = f"{prefix}_{n}_{secrets.token_hex(8)}.jpg"
            fp = os.path.join(folder, fn)
            with open(fp, "wb") as fh:
                fh.write(raw)
            urls.append(_build_line_static_url(base, fn))
        if not urls:
            return [], "ไม่มีข้อมูลรูปภาพที่สามารถแปลงได้"
        # ทดสอบจาก URL จริง พร้อมรายงานสาเหตุที่ชัดเจนเพื่อแก้ Secrets ได้ตรงจุด
        test_url = urls[0]
        r = requests.get(test_url, timeout=12, allow_redirects=True,
                         headers={"User-Agent": "KAVE-TOWN-SHIFT-ImageCheck/1.0"}, stream=True)
        status = r.status_code
        ctype = r.headers.get("Content-Type", "")
        final_url = r.url
        r.close()
        if status == 200 and "text/html" in ctype.lower():
            return [], ("เส้นทาง /app/static ไม่ได้ส่งไฟล์รูป (ได้หน้าเว็บของแอปกลับมาแทน) แปลว่า static serving ยังไม่ทำงานบนเซิร์ฟเวอร์นี้ "
                        "ตรวจ .streamlit/config.toml (enableStaticServing = true) แล้ว Reboot หรือใช้ Cloudinary แทน")
        if status != 200 or "image/" not in ctype.lower():
            return [], f"ตรวจ URL รูปไม่ผ่าน: HTTP {status}, Content-Type={ctype}, URL={final_url}"
        return urls, ""
    except Exception as e:
        return [], f"สร้าง/ตรวจ URL รูปไม่สำเร็จ: {type(e).__name__}: {e}"

def render_line_image_diagnostics():
    """ตรวจทีละขั้นว่าทำไมรูปส่งเข้า LINE ไม่ได้ (Secrets, static serving, การเขียนไฟล์, URL สาธารณะ) + ส่งรูปทดสอบ"""
    st.markdown("#### 📷 ทดสอบการส่งรูปเข้า LINE (static serving)")
    st.caption("สร้างรูปทดสอบ แล้วตรวจ URL ที่ LINE จะดึงรูปทีละขั้น พร้อมบอกวิธีแก้ตามผลที่พบ")
    if st.button("🧪 เริ่มตรวจสอบ", key="line_img_diag_run"):
        steps, test_url, test_path = [], "", ""
        base = _line_image_base_url()
        steps.append((bool(base), "Secrets [iot].line_image_base_url", base or "ยังไม่ได้ตั้ง"))
        try:
            static_on = bool(st.get_option("server.enableStaticServing"))
        except Exception:
            static_on = None
        steps.append((static_on is True, "server.enableStaticServing (ค่าที่เซิร์ฟเวอร์ใช้อยู่จริง)", str(static_on)))
        folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "line_images")
        hint = ""
        try:
            os.makedirs(folder, exist_ok=True)
            buf = io.BytesIO()
            Image.new("RGB", (240, 160), (34, 139, 230)).save(buf, format="JPEG", quality=80)
            test_path = os.path.join(folder, f"diag_{secrets.token_hex(6)}.jpg")
            with open(test_path, "wb") as fh:
                fh.write(buf.getvalue())
            steps.append((True, "เขียนไฟล์ลงโฟลเดอร์ static ได้", folder))
        except Exception as e:
            steps.append((False, "เขียนไฟล์ลงโฟลเดอร์ static ได้", f"{type(e).__name__}: {e}"))
        status, ctype = None, ""
        if base and test_path:
            try:
                test_url = _build_line_static_url(base, os.path.basename(test_path))
                r = requests.get(test_url, timeout=12, allow_redirects=True, headers={"User-Agent": "KAVE-ImageCheck/1.0"}, stream=True)
                status, ctype = r.status_code, r.headers.get("Content-Type", "")
                sample = ""
                if status != 200 or "image/" not in ctype.lower():
                    try:
                        sample = (r.raw.read(120) or b"").decode("utf-8", errors="replace").replace("\n", " ")
                    except Exception:
                        pass
                final_url = r.url
                r.close()
                steps.append((status == 200 and "image/" in ctype.lower(), "เปิด URL รูปทดสอบได้",
                              f"HTTP {status} · {ctype or '-'} · {test_url}" + (f" · ถูกเปลี่ยนเส้นทางไป {final_url}" if final_url != test_url else "")
                              + (f" · เนื้อหา: {sample}" if sample else "")))
            except Exception as e:
                steps.append((False, "เปิด URL รูปทดสอบได้", f"{type(e).__name__}: {e}"))
        if static_on is False:
            hint = "ใส่ `[server]` `enableStaticServing = true` ในไฟล์ `.streamlit/config.toml` ใน repo (ไม่ใช่ช่อง Secrets) แล้วกด Reboot app"
        elif status == 404:
            hint = ("เซิร์ฟเวอร์ตอบ 404: เพิ่มไฟล์ว่าง `static/line_images/.gitkeep` ใน repo (ให้โฟลเดอร์ static มีตั้งแต่ตอนแอปเริ่ม) "
                    "แล้ว Reboot app และตรวจว่า base URL เป็นโดเมนของแอปนี้")
        elif status is not None and status != 200:
            hint = "แอปอาจเป็นแบบส่วนตัวหรือมีหน้าล็อกอินคั่น ต้องตั้งแอปเป็น Public ให้ LINE ดึงรูปได้"
        elif status == 200 and "image/" not in ctype.lower():
            hint = "ได้หน้าเว็บแทนรูป: ตรวจว่า base URL ถูกโดเมน และแอปเป็น Public"
        url_ok = status == 200 and "image/" in ctype.lower()
        cloud_name, cloud_preset = _cloudinary_cfg()
        cloud_url = ""
        if cloud_name and cloud_preset:
            tiny = io.BytesIO()
            Image.new("RGB", (240, 160), (34, 139, 230)).save(tiny, format="JPEG", quality=80)
            cu, cerr = upload_images_cloudinary([base64.b64encode(tiny.getvalue()).decode()], "diag")
            if cu:
                cloud_url = cu[0]
                steps.append((True, "อัปโหลดไป Cloudinary ได้", cloud_url))
            else:
                steps.append((False, "อัปโหลดไป Cloudinary ได้", cerr))
        else:
            steps.append((None, "Cloudinary (ทางเลือกสำรอง)", "ยังไม่ได้ตั้งค่า (ไม่บังคับ)"))
        if cloud_url:
            hint = ""  # มี Cloudinary ใช้ได้ ไม่ต้องพึ่ง static serving
        st.session_state["line_img_diag"] = {"steps": steps, "url": (cloud_url or (test_url if url_ok else "")), "hint": hint}
        if test_path and not url_ok:
            try:
                os.remove(test_path)  # ไม่ผ่านจึงลบไฟล์ทดสอบ (ถ้าผ่านเก็บไว้ให้ส่งรูปทดสอบเข้า LINE)
            except OSError:
                pass
    res = st.session_state.get("line_img_diag")
    if res:
        for ok, title, detail in res["steps"]:
            st.write(f"{'⚪' if ok is None else ('✅' if ok else '❌')} **{title}** — {detail}")
        if res["hint"]:
            st.warning("💡 วิธีแก้: " + res["hint"])
        if res.get("url"):
            st.success("มีช่องทางส่งรูปที่ใช้ได้ (กดปุ่มด้านล่างเพื่อลองส่งรูปทดสอบเข้ากลุ่มจริง)")
            if res.get("url") and st.button("📣 ส่งรูปทดสอบเข้า LINE กลุ่ม", key="line_img_diag_send"):
                cfg_t = get_iot_config()
                ok_t, info_t = send_line_message_obj(
                    [{"type": "text", "text": "🧪 ทดสอบส่งรูปจากระบบ KAVE TOWN SHIFT"},
                     {"type": "image", "originalContentUrl": res["url"], "previewImageUrl": res["url"]}],
                    cfg_t["line_token"], cfg_t["line_group_id"])
                if ok_t:
                    st.success("ส่งรูปทดสอบเข้ากลุ่มแล้ว ตรวจดูในไลน์ว่ารูปขึ้นหรือไม่")
                else:
                    st.error(f"LINE ปฏิเสธการส่ง: {info_t}")

def store_defect_records(jobs, reporter, insp_id):
    """บันทึกรายการอุปกรณ์ชำรุด (รูป + รายละเอียด) ลงทะเบียน คืน (URL รูปสำหรับส่ง LINE, ข้อความผิดพลาดของการส่งรูป)"""
    all_urls, errs = [], []
    for j in jobs:
        files = (j.get("files") or [])[:MAX_DEFECT_PHOTOS]
        b64_list = [compress_image_to_base64(f, max_size=(1000, 1000), quality=70) for f in files]
        defect_id = get_next_sequence("defective_items_id")
        db.defective_items.insert_one({
            "id": defect_id, "item_id": j["item_id"], "item_name": j["item_name"],
            "category": j["category"], "quantity": j["quantity"], "remaining_after": j["remaining_after"],
            "detail": j["detail"], "photos": "|||".join(b64_list), "reported_by": reporter, "reported_at": get_now_str(),
            "status": "รอดำเนินการ", "inspection_id": insp_id,
        })
        urls, err = publish_line_images(b64_list, f"defect{defect_id}")
        all_urls.extend(urls)
        if err:
            errs.append(err)
    if jobs:
        clear_defect_cache()
    return all_urls, "; ".join(dict.fromkeys(errs))

def send_inspection_alert(category, reporter, alert_lines, image_urls=None, image_err="", title=None):
    """ส่งสรุปสถานะอุปกรณ์เข้า LINE กลุ่ม (ข้อความ + รูปอุปกรณ์ชำรุดถ้ามี) คืนข้อความหมายเหตุ (ว่างถ้าสำเร็จ)"""
    if not alert_lines:
        return ""
    try:
        cfg = get_iot_config()
        lines = list(alert_lines)
        if image_err:
            lines.append("📷 รูปภาพถูกเก็บไว้ในทะเบียนอุปกรณ์ชำรุดในระบบ (อาจไม่สามารถแนบเข้า LINE ได้)")
        head = title or f"📋 แจ้งผลตรวจ{category}"
        text = (f"{head}\nผู้ดำเนินการ: {reporter}\nเวลา: {get_now_str('%d/%m/%Y %H:%M')}\n" + "\n".join(lines))[:4800]
        messages = [{"type": "text", "text": text}]
        for u in (image_urls or [])[:8]:
            messages.append({"type": "image", "originalContentUrl": u, "previewImageUrl": u})
        fail = ""
        for i in range(0, len(messages), 5):  # LINE รับสูงสุด 5 ข้อความต่อการส่ง 1 ครั้ง
            ok, info = send_line_message_obj(messages[i:i + 5], cfg["line_token"], cfg["line_group_id"])
            if not ok:
                fail = info
                break
        note = f" (แต่ส่งแจ้ง LINE ไม่สำเร็จ: {fail})" if fail else ""
        if image_err:
            note += f" (ส่งรูปเข้า LINE ไม่ได้: {image_err})"
        return note
    except Exception as e:
        return f" (แต่ส่งแจ้ง LINE ไม่สำเร็จ: {e})"

def notify_new_item_line(item_id, name, category, subcategory, quantity, status, note, image_b64, alert_zero=False):
    """แจ้ง LINE กลุ่มเมื่อ admin เพิ่มอุปกรณ์ใหม่ (รายละเอียด + รูปอุปกรณ์ถ้ามี) คืนข้อความหมายเหตุ (ว่างถ้าสำเร็จ)"""
    try:
        image_urls, image_err = publish_line_images([image_b64], f"newitem{item_id}") if image_b64 else ([], "")
        lines = [
            f"รหัส: #{item_id}",
            f"ชื่ออุปกรณ์: {name}",
            f"หมวดหมู่: {category} / {subcategory}",
            f"จำนวน: {int(quantity)} ชิ้น",
            f"สภาพ: {status}",
        ]
        if alert_zero:
            lines.append("🔔 เปิดแจ้งเตือนเมื่อจำนวนเหลือ 0")
        if (note or "").strip():
            lines.append(f"หมายเหตุ: {note.strip()}")
        if not image_b64:
            lines.append("📷 ไม่มีรูปภาพ")
        elif image_err:
            lines.append("📷 มีรูปในระบบ แต่แนบเข้า LINE ไม่ได้")
        note_out = send_inspection_alert("", get_display_name(st.session_state.username), lines,
                                         image_urls=image_urls, title="🆕 เพิ่มอุปกรณ์ใหม่เข้าคลัง")
        if image_err:
            note_out += f" (ส่งรูปเข้า LINE ไม่ได้: {image_err})"
        return note_out
    except Exception as e:
        return f" (แต่ส่งแจ้ง LINE ไม่สำเร็จ: {e})"

@st.cache_data(ttl=30, show_spinner=False)
def get_defective_list():
    return list(db.defective_items.find({}, {"_id": 0, "photos": 0}).sort("id", -1).limit(500))

@st.cache_data(ttl=30, show_spinner=False)
def get_pending_defect_item_ids():
    """ชุด item_id ที่มีรายการชำรุด 'รอดำเนินการ' (query ครั้งเดียว ใช้เช็คล็อกทุกรายการ)"""
    ids = set()
    for v in db.defective_items.distinct("item_id", {"status": "รอดำเนินการ"}):
        try:
            ids.add(int(v))
        except (TypeError, ValueError):
            pass
    return frozenset(ids)

def clear_defect_cache():
    get_defective_list.clear()
    get_pending_defect_item_ids.clear()

@st.cache_data(ttl=600, max_entries=100, show_spinner=False)
def get_defective_photos(defect_id):
    d = db.defective_items.find_one({"id": int(defect_id)}, {"_id": 0, "photos": 1}) or {}
    return [p for p in str(d.get("photos", "")).split("|||") if p]

def _restock_defect(rec, note, new_status, audit_action, line_text, done_text, resolved_photos=None):
    """ปิดรายการชำรุด คืนจำนวนเข้าคลัง เก็บรูปหลังซ่อม และแจ้ง LINE"""
    sel_id = int(rec["id"])
    item_id = int(rec["item_id"])
    qty = int(rec.get("quantity", 0) or 0)
    item = db.items.find_one({"id": item_id}, {"_id": 0, "status": 1})
    # ปิดรายการก่อน แล้วคำนวณว่ามีรายการชำรุดอื่นค้างอยู่หรือไม่
    upd_def = {"status": new_status, "resolved_by": st.session_state.username,
               "resolved_at": get_now_str(), "resolve_note": note}
    if resolved_photos:
        upd_def["resolved_photos"] = "|||".join(resolved_photos)
    closed = db.defective_items.update_one({"id": sel_id, "status": "รอดำเนินการ"}, {"$set": upd_def})
    if not closed.modified_count:
        st.warning("รายการนี้ถูกดำเนินการไปแล้ว กรุณารีเฟรชข้อมูล")
        st.stop()
    if item is not None:
        pending_other = db.defective_items.find_one({"item_id": item_id, "status": "รอดำเนินการ"}, {"_id": 1})
        stock_update = {"$inc": {"quantity": qty, "orig_quantity": qty}}
        if not pending_other:
            stock_update["$set"] = {"status": "ปกติ"}
        else:
            stock_update["$set"] = {"status": "ชำรุด"}
        db.items.update_one({"id": item_id}, stock_update)
    log_audit(audit_action, "defective_items", detail=f"#{sel_id} {rec['item_name']} x{qty}; repaired_photos={len(resolved_photos or [])}")
    clear_defect_cache()
    get_defective_photos.clear()
    refresh_items()
    # ส่งรูปหลังซ่อมเข้า LINE ด้วย (ใช้ URL สาธารณะของ Streamlit static serving)
    repair_urls, repair_img_err = publish_line_images(resolved_photos or [], f"repair{sel_id}") if resolved_photos else ([], "")
    line_note = send_inspection_alert(
        "", st.session_state.username, [line_text], image_urls=repair_urls,
        image_err=repair_img_err, title="🔧 อัปเดตสถานะอุปกรณ์ชำรุด"
    )
    done(done_text + line_note)

def _render_defect_manage_actions(rec, ctx_key):
    sel_id = int(rec["id"])
    note = st.text_input("หมายเหตุการดำเนินการ (ไม่บังคับ)", key=f"defect_note_{ctx_key}_{sel_id}")
    repair_files = st.file_uploader(
        "📸 แนบรูปภาพหลังซ่อม/รูปอุปกรณ์ที่แก้ไขแล้ว (สูงสุด 3 รูป)",
        type=["jpg", "jpeg", "png"], accept_multiple_files=True,
        key=f"defect_resolved_upload_{ctx_key}_{sel_id}"
    )
    c1, c2, c3 = st.columns(3)
    if c1.button("✅ ซ่อมแล้ว (คืนจำนวนเข้าคลัง)", type="primary", use_container_width=True, key=f"defect_fix_{ctx_key}_{sel_id}"):
        if not repair_files:
            st.error("กรุณาแนบรูปภาพหลังซ่อมอย่างน้อย 1 รูปก่อนยืนยัน")
        else:
            fixed_b64 = [compress_image_to_base64(f, max_size=(1000, 1000), quality=75) for f in repair_files[:3]]
            repair_line_note = (note or "ไม่มีหมายเหตุการดำเนินการ")
        _restock_defect(
            rec, note, "ซ่อมแล้ว", "DEFECT_REPAIRED",
            f"✅ ดำเนินการซ่อมอุปกรณ์: {rec['item_name']} จำนวน {rec['quantity']} ชิ้น\n"
            f"📝 หมายเหตุการดำเนินการ: {repair_line_note}",
            "บันทึกว่าซ่อมแล้ว แนบรูปหลังซ่อม และคืนจำนวนเข้าคลังเรียบร้อย", fixed_b64
        )
    if c2.button("🆕 อนุมัติเบิกอุปกรณ์ใหม่ (เพิ่มจำนวน)", use_container_width=True, key=f"defect_new_{ctx_key}_{sel_id}"):
        _restock_defect(rec, note, "เบิกทดแทนแล้ว", "DEFECT_REPLACED",
                        f"🆕 อนุมัติเบิกอุปกรณ์ใหม่แล้ว กลับมาใช้งานปกติ: {rec['item_name']} {rec['quantity']} ชิ้น (เพิ่มเข้าระบบ)",
                        "อนุมัติเบิกอุปกรณ์ใหม่ และเพิ่มจำนวนเข้าระบบเรียบร้อย")
    if c3.button("🗑️ ตัดจำหน่าย (ไม่เพิ่มสต็อก)", use_container_width=True, key=f"defect_scrap_{ctx_key}_{sel_id}"):
        db.defective_items.update_one({"id": sel_id, "status": "รอดำเนินการ"}, {"$set": {
            "status": "ตัดจำหน่าย", "resolved_by": st.session_state.username,
            "resolved_at": get_now_str(), "resolve_note": note
        }})
        log_audit("DEFECT_SCRAPPED", "defective_items", detail=f"#{sel_id} {rec['item_name']} x{rec['quantity']}")
        clear_defect_cache()
        refresh_items()
        done("บันทึกการตัดจำหน่ายเรียบร้อย (สถานะจะปลดล็อกเมื่อไม่มีรายการชำรุดค้างอยู่)")

def _render_defect_card(rec, can_manage, ctx_key):
    rid = int(rec["id"])
    st_val = rec.get("status", "รอดำเนินการ")
    badge_color = {"รอดำเนินการ": "#f59e0b", "ซ่อมแล้ว": "#10b981", "เบิกทดแทนแล้ว": "#38bdf8", "ตัดจำหน่าย": "#ef4444"}.get(st_val, "#64748b")
    photos = get_defective_photos(rid)
    with st.container(border=True):
        top_l, top_r = st.columns([3.5, 1.2])
        with top_l:
            st.markdown(f"### #{rid} · {esc(rec.get('item_name', '-'))}")
            st.caption(
                f"หมวด: **{esc(rec.get('category', '-'))}** · "
                f"ชำรุด: **{rec.get('quantity', 0)}** ชิ้น · "
                f"คงเหลือหลังตัด: **{rec.get('remaining_after', '-')}** ชิ้น"
            )
        with top_r:
            st.markdown(
                f"<div style='text-align:right;'><span style='background:{badge_color}22;color:{badge_color};"
                f"border:1px solid {badge_color}66;padding:4px 10px;border-radius:999px;font-weight:700;font-size:0.85rem;'>"
                f"{esc(st_val)}</span></div>",
                unsafe_allow_html=True
            )
        st.markdown(f"**อาการที่พบ:** {esc(rec.get('detail', '-') or '-')}")
        st.caption(
            f"ผู้แจ้ง: **{esc(rec.get('reported_by', '-'))}** · "
            f"วันที่แจ้ง: {esc(rec.get('reported_at', '-'))} · "
            f"รหัสตรวจเช็ค: {esc(rec.get('inspection_id', '-') or '-')}"
        )
        if rec.get("resolved_at") or rec.get("resolved_by") or rec.get("resolve_note"):
            st.info(
                f"การดำเนินการ: **{esc(rec.get('status', '-'))}** โดย **{esc(rec.get('resolved_by', '-'))}** "
                f"เมื่อ {esc(rec.get('resolved_at', '-'))}"
                + (f" — หมายเหตุ: {esc(rec.get('resolve_note', ''))}" if rec.get("resolve_note") else "")
            )
        if photos:
            st.markdown("**รูปภาพอุปกรณ์ที่ชำรุด:**")
            cols = st.columns(min(len(photos), 3))
            for i, ph in enumerate(photos):
                with cols[i % 3]:
                    st.image(b64_to_bytes(ph), caption=f"#{rid} · รูปที่ {i + 1}", use_container_width=True)
        else:
            st.caption("*(ไม่มีรูปภาพแนบ)*")
        if rec.get("resolved_photos"):
            st.markdown("**📸 รูปภาพหลังซ่อม/หลังดำเนินการ:**")
            resolved_photos = [x for x in str(rec.get("resolved_photos", "")).split("|||") if x]
            rcols = st.columns(min(len(resolved_photos), 3))
            for i, ph in enumerate(resolved_photos):
                with rcols[i % 3]:
                    st.image(b64_to_bytes(ph), caption=f"หลังซ่อม · รูปที่ {i + 1}", use_container_width=True)
        if can_manage and st_val == "รอดำเนินการ":
            st.markdown("---")
            _render_defect_manage_actions(rec, f"{ctx_key}_card")

def render_defective_registry(can_manage, ctx_key="default"):
    """หัวข้อ 'อุปกรณ์ชำรุด': ดูรายการ รูป รายละเอียด (แอดมินจัดการได้: ซ่อมแล้ว/ตัดจำหน่าย)"""
    st.markdown("#### 🔧 ทะเบียนอุปกรณ์ชำรุด & รูปภาพประกอบ")
    records = get_defective_list()
    total_n = len(records)
    pending_n = sum(1 for r in records if r.get("status") == "รอดำเนินการ")
    fixed_n = sum(1 for r in records if r.get("status") in ("ซ่อมแล้ว", "เบิกทดแทนแล้ว"))
    scrapped_n = sum(1 for r in records if r.get("status") == "ตัดจำหน่าย")

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("ประวัติชำรุดทั้งหมด", f"{total_n} รายการ")
    m2.metric("รอดำเนินการ", f"{pending_n} รายการ")
    m3.metric("ซ่อม/เบิกใหม่แล้ว", f"{fixed_n} รายการ")
    m4.metric("ตัดจำหน่าย", f"{scrapped_n} รายการ")

    f1, f2, f3 = st.columns([2, 2, 1.3])
    with f1:
        q_text = st.text_input("🔍 ค้นหาชื่ออุปกรณ์ / อาการ / ผู้แจ้ง / หมวด", placeholder="พิมพ์คำค้นหา...", key=f"defect_search_{ctx_key}_{int(can_manage)}").strip().lower()
    with f2:
        status_pick = st.radio(
            "สถานะ",
            ["ทั้งหมด", "รอดำเนินการ", "ซ่อมแล้ว", "เบิกทดแทนแล้ว", "ตัดจำหน่าย"],
            horizontal=True,
            key=f"defect_status_pick_{ctx_key}_{int(can_manage)}"
        )
    with f3:
        view_mode = st.selectbox(
            "รูปแบบการดู",
            ["🖼️ แกลเลอรีรูป + รายละเอียด", "📋 ตาราง + เลือกรายการ"],
            key=f"defect_view_mode_{ctx_key}_{int(can_manage)}"
        )

    shown = []
    for r in records:
        if status_pick != "ทั้งหมด" and r.get("status") != status_pick:
            continue
        if q_text:
            hay = " ".join([
                str(r.get("id", "")),
                str(r.get("item_name", "")),
                str(r.get("category", "")),
                str(r.get("detail", "")),
                str(r.get("reported_by", "")),
                str(r.get("reported_at", "")),
                str(r.get("status", "")),
            ]).lower()
            if q_text not in hay:
                continue
        shown.append(r)

    st.caption(f"แสดง {len(shown)} รายการ จากทั้งหมด {total_n} รายการ")
    if not shown:
        st.info("ไม่พบรายการอุปกรณ์ชำรุดตามเงื่อนไขที่เลือก")
        return

    if view_mode.startswith("🖼️"):
        for rec in shown:
            _render_defect_card(rec, can_manage, ctx_key)
    else:
        st.dataframe(pd.DataFrame([{
            "เลขที่": r["id"],
            "อุปกรณ์": r["item_name"],
            "หมวด": r.get("category", ""),
            "จำนวนที่ชำรุด": r["quantity"],
            "คงเหลือหลังตัด": r.get("remaining_after", "-"),
            "อาการ": r.get("detail", ""),
            "ผู้แจ้ง": r.get("reported_by", ""),
            "วันที่แจ้ง": r.get("reported_at", ""),
            "สถานะ": r.get("status", ""),
        } for r in shown]), hide_index=True, use_container_width=True)

        labels = {r["id"]: f"#{r['id']} · {r['item_name']} ×{r['quantity']} · [{r.get('status', '-')}] · {r.get('reported_at', '')[:16]}" for r in shown}
        sel_id = st.selectbox("เลือกรายการเพื่อดูรูปและรายละเอียด", list(labels.keys()), format_func=lambda k: labels[k],
                              key=f"defect_sel_{ctx_key}_{int(can_manage)}")
        rec = next(r for r in shown if r["id"] == sel_id)
        _render_defect_card(rec, can_manage, f"{ctx_key}_tbl")

def render_item_photo_on_demand(rid, name, ctx):
    """แสดงรูปอุปกรณ์เฉพาะเมื่อช่างติ๊กดู (ไม่ส่งรูปทุกรายการไปที่มือถือทุกครั้ง)"""
    if int(rid) not in get_image_store():
        st.caption("*(ไม่มีรูปภาพประกอบ)*")
        return
    if st.checkbox("📷 ดูรูปภาพอุปกรณ์", key=f"show_img_{ctx}_{rid}"):
        img_bytes = get_item_thumb(rid)
        if img_bytes:
            st.image(img_bytes, caption=name, use_container_width=True)

def render_tool_inspection_list(tools_all_df):
    tech_search = st.text_input("🔍 ค้นหาอุปกรณ์ช่าง...", key="tech_search_box")
    tools_df = tools_all_df
    if tech_search.strip():
        tools_df = tools_df[tools_df['name'].str.contains(tech_search.strip(), case=False, na=False)]

    st.caption("💡 คลิกที่ชื่ออุปกรณ์เพื่อตรวจสอบสถานะ · อุปกรณ์ช่างทั่วไปสามารถปรับแก้จำนวนคงเหลือจริงได้ทันที")

    with keyed_container("tech_check_list", height=None if IS_MOBILE else 520):
        for _, row in tools_df.iterrows():
            rid = int(row['id'])
            current_status = str(row['status'])
            subcat = str(row.get('subcategory', ''))
            borrow_qty = borrowed_item_map.get(rid, 0)
            borrower_info = ", ".join(borrower_details_map.get(rid, []))
            badge_color, status_text = item_status_badge(current_status, borrow_qty, borrower_info)

            with st.expander(f"{badge_color} {row['name']} (คงเหลือ: {row['quantity']})  {status_text}"):
                if subcat == "อุปกรณ์ช่างทั่วไป":
                    st.number_input("ปรับจำนวนคงเหลือจริง *", min_value=0, value=int(row['quantity']), step=1, key=f"gen_q_{rid}")
                else:
                    render_item_status_inputs(rid, row, current_status, borrow_qty)

                render_item_photo_on_demand(rid, row['name'], "tech")

def render_pool_list(pool_all_df):
    tech_pool_search = st.text_input("🔍 ค้นหาอุปกรณ์สระว่ายน้ำ...", key="tech_pool_search_box")
    pool_df = pool_all_df
    if tech_pool_search.strip():
        pool_df = pool_df[pool_df['name'].str.contains(tech_pool_search.strip(), case=False, na=False)]

    st.caption("💡 เคมีภัณฑ์: ปรับจำนวนคงเหลือ · ตาข่าย แปรง ด้ามจับ สายและหัวดูดตะกอน: เลือกสถานะแบบเครื่องมือช่าง")

    with keyed_container("pool_check_list", height=None if IS_MOBILE else 520):
        for _, row in pool_df.iterrows():
            rid = int(row['id'])
            if is_pool_tool_item(row['name']):
                current_status = str(row['status'])
                borrow_qty = borrowed_item_map.get(rid, 0)
                badge_color, status_text = item_status_badge(current_status, borrow_qty, ", ".join(borrower_details_map.get(rid, [])))
                with st.expander(f"{badge_color} 🏊 {row['name']} (คงเหลือ: {row['quantity']})  {status_text}"):
                    render_item_status_inputs(rid, row, current_status, borrow_qty)
                    render_item_photo_on_demand(rid, row['name'], "pool")
            else:
                with st.expander(f"🏊 {row['name']} (ปัจจุบัน: {row['quantity']} ชิ้น)"):
                    st.number_input("ปรับจำนวนคงเหลือจริง *", min_value=0, value=int(row['quantity']), step=1, key=f"pool_q_{rid}")
                    render_item_photo_on_demand(rid, row['name'], "pool")

def clear_inspection_widget_state():
    prefixes = ("issue_type_", "issue_detail_", "issue_qty_", "pool_q_", "status_sel_", "gen_q_", "defect_detail_", "defect_photos_")
    for k in list(st.session_state.keys()):
        if isinstance(k, str) and k.startswith(prefixes):
            del st.session_state[k]

# =====================================================================
#  ROLE 1: ADMIN VIEW (FULL ACCESS TO ALL 7 MODULES)
# =====================================================================
_dialog = getattr(st, "dialog", None) or (lambda *a, **k: (lambda f: f))

# ---------- ลิ้นชัก: ช่วง 17:00-08:00 ต้องยืนยันรหัสผ่านแอดมินก่อนเปิด ----------
DRAWER_NIGHT_START_HOUR = 17  # ตั้งแต่ 17:00
DRAWER_NIGHT_END_HOUR = 8     # ถึง 08:00 (ไม่รวม 08:00:00)

def is_drawer_restricted(now=None):
    h = (now or get_now_th()).hour
    return h >= DRAWER_NIGHT_START_HOUR or h < DRAWER_NIGHT_END_HOUR

def admin_password_configured():
    try:
        return bool(st.secrets["admin"]["password"])
    except Exception:
        return False

def verify_admin_password(pw):
    """ตรวจรหัสแอดมินจาก Secrets เท่านั้น ไม่มีค่าเริ่มต้น (ถ้ายังไม่ได้ตั้ง = ไม่ผ่านเสมอ)"""
    if not admin_password_configured():
        return False
    return safe_equals(pw, st.secrets["admin"]["password"])

def _servo_send_open(origin, verified_night=False):
    """ส่งคำสั่งเปิดลิ้นชัก + บันทึกประวัติ (ใช้ร่วมกันทุกปุ่มเปิด)"""
    iot_mgr.publish(cfg_iot["topic_servo_cmd"], "UP")
    log_audit("IOT_COMMAND", "MQTT", detail="Publish command requested")
    tag = " (ยืนยันรหัสช่วงกลางคืน)" if verified_night else ""
    db.iot_logs.insert_one({
        "datetime": get_now_str(), "system": "SERVO",
        "location": "Admin Remote", "status": "UP",
        "raw": f"Admin {st.session_state.username} sent UP [{origin}]{tag}"
    })
    st.session_state["servo_cmd"] = {"target": "UP", "ts": time.time()}

_dialog = getattr(st, "dialog", None) or (lambda *a, **k: (lambda f: f))

@_dialog("🔐 ยืนยันรหัสผ่านแอดมิน")
def servo_night_password_dialog():
    st.warning("🌙 ช่วง 17:00–08:00 น. ต้องใส่รหัสผ่านแอดมินก่อนเปิดลิ้นชัก")
    if not admin_password_configured():
        st.error("ยังไม่ได้ตั้งรหัสแอดมินใน Secrets ([admin] password) จึงเปิดลิ้นชักช่วงกลางคืนไม่ได้")
    pw = st.text_input("รหัสผ่านแอดมิน", type="password", key="servo_night_pw")
    origin = st.session_state.get("_servo_pw_origin", "drawer")
    c1, c2 = st.columns(2)
    if c1.button("🔓 ยืนยันและเปิดลิ้นชัก", type="primary", use_container_width=True, key="servo_night_ok"):
        if verify_admin_password(pw):
            _servo_send_open(origin, verified_night=True)
            done("ยืนยันรหัสแล้ว ส่งคำสั่ง OPEN เรียบร้อย")
        else:
            log_audit("DRAWER_NIGHT_OPEN_DENIED", "MQTT", detail=f"wrong password by {st.session_state.username}")
            st.error("❌ รหัสผ่านไม่ถูกต้อง ไม่สามารถเปิดลิ้นชักได้")
    if c2.button("ยกเลิก", use_container_width=True, key="servo_night_cancel"):
        st.rerun()

def request_servo_open(origin):
    """คืน True ถ้าเปิดได้เลย (กลางวัน) / False ถ้าต้องยืนยันรหัสก่อน (ระบบจะเปิด dialog ให้เอง)"""
    if is_drawer_restricted():
        st.session_state["_servo_pw_origin"] = origin
        servo_night_password_dialog()
        return False
    _servo_send_open(origin)
    return True

# ---------- แท็บตรวจสอบอุปกรณ์ของช่าง: ครอบเป็น fragment ----------
# เมื่อช่างพิมพ์/เลือกในรายการ จะรันเฉพาะส่วนนี้ ไม่รันทั้งหน้าใหม่ (ลดอาการหน่วง/แลค)
_fragment = getattr(st, "fragment", None) or getattr(st, "experimental_fragment", None) or (lambda f: f)

def get_photo_thumb(uploaded_file):
    """ภาพตัวอย่างขนาดเล็ก (แคชใน session) แทนการแสดงรูปต้นฉบับทุกครั้งที่หน้ารีรัน"""
    key = f"thumb::{uploaded_file.name}::{uploaded_file.size}"
    cache = st.session_state.setdefault("_thumb_cache", {})
    if key not in cache:
        if len(cache) > 30:
            cache.clear()
        try:
            uploaded_file.seek(0)
            img = Image.open(uploaded_file)
            img.draft("RGB", (480, 480))
            img = ImageOps.exif_transpose(img).convert("RGB")
            img.thumbnail((240, 240), Image.Resampling.BILINEAR)
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=70)
            cache[key] = buf.getvalue()
        except Exception:
            return None
    return cache[key]

@_fragment
def _render_tech_inspection_tab(tech_category_choice):
    today_str = shift_alerts.inspection_day(get_now_th())  # ก่อน 01:00 ยังเป็นรอบของเมื่อวาน

    if tech_category_choice == "🔧 หมวดอุปกรณ์ช่าง":
        st.markdown("### 🔧 หมวดอุปกรณ์ช่าง")
        global_count = get_inspection_count("อุปกรณ์ช่าง", today_str)
        base_quota = int(get_settings_val('global_daily_quota', '3'))
        extra_quota = int(get_settings_val(f"extra_quota_{today_str}", '0'))
        total_allowed = base_quota + extra_quota

        if global_count >= total_allowed:
            st.error("⚠️ ครบโควตารอบการตรวจสำหรับวันนี้แล้ว (กรุณาติดต่อผู้ออกแบบ/ดูแลระบบเพื่อเพิ่มรอบตรวจพิเศษ)")
        else:
            tools_all_df = items_df[(items_df['category'] == 'อุปกรณ์ช่าง') & ((items_df['orig_quantity'] > 0) | items_df['status'].astype(str).str.startswith('ชำรุด'))] if not items_df.empty else pd.DataFrame()
            if not tools_all_df.empty:
                render_tool_inspection_list(tools_all_df)

                st.markdown("### 📸 รูปถ่ายอุปกรณ์ที่ตรวจเช็ค")
                st.info("💡 สามารถกดเลือกหรือถ่ายรูปให้ครบทั้ง 4 รูปพร้อมกันในช่องอัปโหลดด้านล่างนี้ได้เลยครับ" if photos_required()
                        else "💡 โหมดแอดมิน: ไม่จำเป็นต้องแนบรูป (แนบได้ถ้าต้องการ)")

                photo_files = st.file_uploader(
                    "เลือก / ถ่ายรูปภาพรวมหน้างาน (ครบ 4 รูป)",
                    type=["jpg", "jpeg", "png"],
                    accept_multiple_files=True,
                    key=f"tech_multi_uploader_{st.session_state.uploader_version}"
                )

                num_photos = len(photo_files) if photo_files else 0
                st.progress(min(num_photos / 4.0, 1.0), text=f"📸 แนบรูปแล้ว {num_photos}/4 รูป" + ("" if photos_required() else " (ไม่บังคับ)"))

                if photo_files:
                    cols_prev = st.columns(min(num_photos, 4))
                    for p_idx, p_file in enumerate(photo_files):
                        with cols_prev[p_idx % 4]:
                            _thumb = get_photo_thumb(p_file)
                            if _thumb:
                                st.image(_thumb, caption=f"รูปที่ {p_idx + 1}", use_container_width=True)

                if st.button(f"💾 ยืนยันส่งผลตรวจ (รอบที่ {global_count + 1})", type="primary", use_container_width=True):
                    item_reports, error_msg = {}, ""
                    for _, row in tools_all_df.iterrows():
                        rid = int(row['id'])
                        if str(row.get('subcategory', '')) == "อุปกรณ์ช่างทั่วไป":
                            item_reports[rid] = {"type": "general", "quantity": int(st.session_state.get(f"gen_q_{rid}", row['quantity']))}
                        else:
                            rep_i, err_i = collect_tool_report(rid, row)
                            item_reports[rid] = rep_i
                            if err_i and not error_msg:
                                error_msg = err_i

                    if not error_msg and photos_required() and num_photos < 4:
                        error_msg = f"❌ กรุณาอัปโหลดรูปถ่ายรวมหน้างานให้ครบ 4 รูป (ปัจจุบันเลือกแล้ว {num_photos} รูป)"

                    if error_msg:
                        st.error(error_msg)
                    else:
                        with st.spinner("กำลังบันทึกผลการตรวจ..."):
                            photos_b64 = [compress_image_to_base64(f, max_size=(1000, 1000), quality=70) for f in (photo_files or [])]
                            flagged_summaries, bulk_operations, changes_list, alert_lines, defect_jobs = [], [], [], [], []
                            row_map = tools_all_df.set_index('id')

                            for item_id, data in item_reports.items():
                                orig_q = int(row_map.loc[item_id, 'orig_quantity'])
                                cur_q = int(row_map.loc[item_id, 'quantity'])
                                item_name = row_map.loc[item_id, 'name']
                                if data["type"] == "general":
                                    new_q = data["quantity"]
                                    bulk_operations.append(pymongo.operations.UpdateOne(
                                        {"id": item_id}, {"$set": {"quantity": new_q, "orig_quantity": new_q, "status": "ปกติ"}}))
                                    if new_q != cur_q:
                                        flagged_summaries.append(f"{item_name}: ปรับสต็อกเหลือ {new_q} ชิ้น")
                                    if new_q < cur_q:
                                        changes_list.append({"item_id": int(item_id), "name": item_name, "old_qty": cur_q, "new_qty": new_q, "reason": "ปรับสต็อก"})
                                else:
                                    ops_i, summ_i, chg_i, alert_i, job_i = apply_tool_report(int(item_id), item_name, "อุปกรณ์ช่าง", orig_q, cur_q, data, str(row_map.loc[item_id, 'status']))
                                    bulk_operations.extend(ops_i)
                                    if summ_i: flagged_summaries.append(summ_i)
                                    if chg_i: changes_list.append(chg_i)
                                    if alert_i: alert_lines.append(alert_i)
                                    if job_i: defect_jobs.append(job_i)

                            if bulk_operations:
                                db.items.bulk_write(bulk_operations, ordered=False)

                            summary_details = ", ".join(flagged_summaries) if flagged_summaries else "ปกติทุกรายการ"
                            insp_id = get_next_sequence("inspections_id")
                            reporter = get_display_name(st.session_state.username)
                            defect_imgs, img_err = store_defect_records(defect_jobs, reporter, insp_id)
                            save_inspection_once({
                                "id": insp_id,
                                "tech_name": st.session_state.username,
                                "category": "อุปกรณ์ช่าง",
                                "inspection_date": get_now_str("%Y-%m-%d %H:%M:%S"),
                                "session_num": global_count + 1,
                                "details": f"รอบที่ {global_count + 1} | รายการผิดปกติ: {summary_details}",
                                "changes": changes_list,
                                "photos": "|||".join(photos_b64)
                            })
                            line_note = send_inspection_alert("อุปกรณ์ช่าง", reporter, alert_lines, defect_imgs, img_err)

                        refresh_items()
                        get_inspection_count.clear()
                        clear_inspection_cache()
                        clear_inspection_widget_state()
                        st.session_state.uploader_version += 1
                        done("บันทึกผลการตรวจสอบเรียบร้อยแล้ว!" + line_note)
            else:
                st.info("ไม่มีอุปกรณ์ช่างให้ตรวจสอบในขณะนี้")
    else:
        st.markdown("### 🏊 หมวดอุปกรณ์สระว่ายน้ำ")
        pool_all_df = items_df[items_df['category'] == 'อุปกรณ์สระว่ายน้ำ'] if not items_df.empty else pd.DataFrame()
        if not pool_all_df.empty:
            render_pool_list(pool_all_df)

            st.markdown("### 📸 รูปถ่ายอุปกรณ์ที่ตรวจเช็ค")
            pool_photo_files = st.file_uploader(
                "เลือก / ถ่ายรูปภาพสระว่ายน้ำรวม (ครบ 4 รูป)",
                type=["jpg", "jpeg", "png"],
                accept_multiple_files=True,
                key=f"tech_pool_multi_{st.session_state.uploader_version}"
            )

            num_pool_photos = len(pool_photo_files) if pool_photo_files else 0
            st.progress(min(num_pool_photos / 4.0, 1.0), text=f"📸 แนบรูปแล้ว {num_pool_photos}/4 รูป" + ("" if photos_required() else " (ไม่บังคับ)"))

            if pool_photo_files:
                cols_pool_prev = st.columns(min(num_pool_photos, 4))
                for p_idx, p_file in enumerate(pool_photo_files):
                    with cols_pool_prev[p_idx % 4]:
                        _thumb = get_photo_thumb(p_file)
                        if _thumb:
                            st.image(_thumb, caption=f"รูปที่ {p_idx + 1}", use_container_width=True)

            if st.button("💾 บันทึกจำนวนอุปกรณ์สระว่ายน้ำ", type="primary", use_container_width=True):
                row_map = pool_all_df.set_index('id')
                pool_reports, pool_err = {}, ""
                for item_id in pool_all_df['id']:
                    rid = int(item_id)
                    if is_pool_tool_item(row_map.loc[rid, 'name']):
                        rep_p, err_p = collect_tool_report(rid, row_map.loc[rid])
                        pool_reports[rid] = rep_p
                        if err_p and not pool_err:
                            pool_err = err_p
                if pool_err:
                    st.error(pool_err)
                elif photos_required() and num_pool_photos < 4:
                    st.error(f"❌ กรุณาอัปโหลดรูปถ่ายรวมหน้างานสระว่ายน้ำให้ครบ 4 รูป (ปัจจุบันเลือกแล้ว {num_pool_photos} รูป)")
                else:
                    with st.spinner("กำลังบันทึกข้อมูล..."):
                        photos_b64 = [compress_image_to_base64(f, max_size=(1000, 1000), quality=70) for f in (pool_photo_files or [])]
                        pool_summaries, bulk_pool_ops, pool_changes, alert_lines, defect_jobs = [], [], [], [], []

                        for item_id in pool_all_df['id']:
                            rid = int(item_id)
                            name_i = row_map.loc[rid, 'name']
                            old_q = int(row_map.loc[rid, 'quantity'])
                            if rid in pool_reports:
                                ops_i, summ_i, chg_i, alert_i, job_i = apply_tool_report(
                                    rid, name_i, "อุปกรณ์สระว่ายน้ำ", int(row_map.loc[rid, 'orig_quantity']), old_q, pool_reports[rid], str(row_map.loc[rid, 'status']))
                                bulk_pool_ops.extend(ops_i)
                                if summ_i: pool_summaries.append(summ_i)
                                if chg_i: pool_changes.append(chg_i)
                                if alert_i: alert_lines.append(alert_i)
                                if job_i: defect_jobs.append(job_i)
                                continue
                            key = f"pool_q_{rid}"
                            if key not in st.session_state:
                                continue
                            q_val = int(st.session_state[key])
                            if q_val != old_q:
                                bulk_pool_ops.append(pymongo.operations.UpdateOne({"id": rid}, {"$set": {"quantity": q_val, "orig_quantity": q_val}}))
                                pool_summaries.append(f"{name_i}: ปรับจาก {old_q} เหลือ {q_val}")
                                if q_val < old_q:
                                    pool_changes.append({"item_id": rid, "name": name_i, "old_qty": old_q, "new_qty": q_val, "reason": "ปรับจำนวน"})

                        if bulk_pool_ops:
                            db.items.bulk_write(bulk_pool_ops, ordered=False)

                        summary_note = "อัปเดตจำนวนอุปกรณ์สระว่ายน้ำ" + (f" | การเปลี่ยนแปลง: {', '.join(pool_summaries)}" if pool_summaries else "")
                        insp_id = get_next_sequence("inspections_id")
                        reporter = get_display_name(st.session_state.username)
                        defect_imgs, img_err = store_defect_records(defect_jobs, reporter, insp_id)
                        inspection_saved = save_inspection_once({
                            "id": insp_id,
                            "tech_name": st.session_state.username,
                            "category": "อุปกรณ์สระว่ายน้ำ",
                            "inspection_date": get_now_str("%Y-%m-%d %H:%M:%S"),
                            "session_num": 1,
                            "details": summary_note,
                            "changes": pool_changes,
                            "photos": "|||".join(photos_b64)
                        })
                        line_note = send_inspection_alert("อุปกรณ์สระว่ายน้ำ", reporter, alert_lines, defect_imgs, img_err)

                    refresh_items()
                    get_inspection_count.clear()
                    clear_inspection_cache()
                    clear_inspection_widget_state()
                    st.session_state.uploader_version += 1
                    done(
                        ("อัปเดตจำนวนอุปกรณ์สระว่ายน้ำเรียบร้อยแล้ว!" if inspection_saved
                         else "รายการตรวจนี้ถูกบันทึกแล้ว ระบบไม่เพิ่มประวัติซ้ำ") + line_note,
                        icon="✅" if inspection_saved else "ℹ️",
                    )
        else:
            st.info("ไม่มีอุปกรณ์สระว่ายน้ำในระบบ")

# ---------- อัปเดตข้อมูลสดในหน้าแอดมิน (ไม่รันทั้งหน้า จึงไม่กระพริบ) ----------
# Streamlit วาดหน้าใหม่เฉพาะตอนผู้ใช้กด/เลือก ข้อมูลจาก MQTT (เธรดเบื้องหลัง) และที่ผู้อื่นเขียนลง MongoDB จึงไม่ขึ้นเอง
# แต่ละจุดที่แสดงข้อมูลสด (การ์ดสถานะ, ตารางประวัติ ฯลฯ) ห่อด้วย live_fragment: วาดใหม่เฉพาะจุดนั้นทุก N วินาที
# ส่วนอื่นของหน้า (ฟอร์ม, ปุ่ม, กราฟ) ไม่ถูกวาดใหม่ ถ้าข้อมูลไม่เปลี่ยน React จะไม่แตะ DOM เลย

_SIG_POOL = ThreadPoolExecutor(max_workers=8, thread_name_prefix="dbsig")

@st.cache_data(ttl=5, show_spinner=False)
def _db_signature():
    """ลายเซ็นข้อมูลที่ผู้ใช้อื่นหรือ GitHub Actions เขียนลง MongoDB (query ด้วย index ทีละ 1 เอกสาร)
    - ยิงทั้ง 8 query พร้อมกัน (เดิมทีละตัว = 8 รอบ network ต่อการคลิก) → เหลือเวลาราว 1 รอบ
    - แคชร่วมทุกเซสชัน/แท็บ 5 วินาที: คลิกถี่ ๆ หรือเปิดหลายแท็บ ไม่ query ซ้ำ"""
    def last(coll, field):
        d = db[coll].find_one({}, {"_id": 0, field: 1}, sort=[(field, -1)])
        return d.get(field) if d else None
    jobs = [
        (last, "inspections", "id"), (last, "transactions", "id"),
        (db.transactions.count_documents, {"status": "กำลังยืม"}),
        (last, "requisition_requests", "id"), (db.requisition_requests.count_documents, {"status": "รออนุมัติ"}),
        (last, "defective_items", "id"), (db.defective_items.count_documents, {"status": "รอดำเนินการ"}),
        (last, "shift_alert_log", "at"),
    ]
    futures = [_SIG_POOL.submit(fn, *args) for fn, *args in jobs]
    return tuple(f.result(timeout=15) for f in futures)

def _clear_shared_caches():
    _db_signature.clear()
    refresh_items()
    clear_tx_cache()
    clear_req_cache()
    clear_inspection_cache()
    get_inspection_count.clear()
    clear_defect_cache()

@live_fragment
def admin_cache_watch():
    """ไม่มีส่วนแสดงผล: ถ้าข้อมูลในฐานข้อมูลเปลี่ยน ล้างแคช เพื่อให้จุดแสดงผลสดรอบถัดไปได้ข้อมูลใหม่"""
    try:
        sig = _db_signature()
    except Exception:
        return  # ฐานข้อมูลสะดุดชั่วคราว รอบถัดไปลองใหม่
    old = st.session_state.get("_live_db_sig")
    st.session_state["_live_db_sig"] = sig
    if old is not None and old != sig:
        _clear_shared_caches()

# ---------- ส่วนแสดงข้อมูลสดของหน้าแอดมิน (แต่ละส่วนวาดใหม่เองเฉพาะตัว) ----------
@live_fragment
def render_sidebar_telemetry():
    mqtt_badge = "🟢 Online" if iot_mgr.connected else "🔴 Offline"
    servo_badge = "🔓 OPEN" if iot_mgr.servo_status == "UP" else "🔒 LOCK"
    fire_badge = "🚨 ALERT" if iot_mgr.fire_status == "ALERT" else "🟢 NORMAL"
    water_any_alarm = any(v == "ALARM" for v in iot_mgr.water_status.values())
    water_badge = "🚨 ALARM" if water_any_alarm else "🟢 NORMAL"

    st.markdown(f"""
    <div style="font-size:0.77rem; line-height:1.85; background:rgba(15,23,42,0.55); padding:0.65rem 0.8rem; border-radius:12px; border:1px solid var(--glass-border);">
      <div><b>MQTT Broker:</b> {mqtt_badge}</div>
      <div><b>Servo Drawer:</b> {servo_badge}</div>
      <div><b>Water Pumps:</b> {water_badge}</div>
      <div><b>Fire Alarm:</b> {fire_badge}</div>
    </div>
    """, unsafe_allow_html=True)

@live_fragment
def render_admin_hero():
    mqtt_cls = "ok" if iot_mgr.connected else "bad"
    mqtt_txt = "MQTT: ONLINE" if iot_mgr.connected else "MQTT: OFFLINE"
    _fire_online = iot_mgr.fire_device_online()
    if not _fire_online:
        fire_cls, fire_txt = "bad", "FIRE: ESP32 OFFLINE"
    elif iot_mgr.fire_status == "ALERT":
        fire_cls, fire_txt = "bad", "FIRE: ALERT"
    else:
        fire_cls, fire_txt = "ok", "FIRE: CLEAR · ONLINE"
    water_alarm_cnt = sum(1 for v in iot_mgr.water_status.values() if v == "ALARM")
    water_cls = "bad" if water_alarm_cnt > 0 else "ok"
    water_txt = f"WATER ALARM: {water_alarm_cnt}" if water_alarm_cnt else "WATER: NORMAL"
    servo_cls = "info" if iot_mgr.servo_status == "UP" else "ok"
    servo_txt = "DRAWER: OPEN" if iot_mgr.servo_status == "UP" else "DRAWER: LOCK"

    st.markdown(f"""
    <div class="app-hero live">
      <div>
        <div class="t">🛠️ KAVE TOWN SHIFT · ADMIN COMMAND DASHBOARD</div>
        <div class="s">วันที่ {get_now_str("%d/%m/%Y %H:%M")} · ผู้ดูแลระบบ: <b>{esc(get_display_name(st.session_state.username))}</b></div>
      </div>
      <div class="badge-row">
        <span class="status-pill-top {mqtt_cls}">📡 {mqtt_txt}</span>
        <span class="status-pill-top {servo_cls}">🗄️ {servo_txt}</span>
        <span class="status-pill-top {water_cls}">💧 {water_txt}</span>
        <span class="status-pill-top {fire_cls}">🔥 {fire_txt}</span>
      </div>
    </div>
    """, unsafe_allow_html=True)

# =====================================================================
#  ตารางกะรายวัน: นำเข้าจาก Excel "ตารางกำหนดวันปฏิบัติงานล่วงหน้า" + ดู/แก้ไขรายเดือน
# =====================================================================
ROSTER_CODES = ["1", "2", "5", "6", "ช-บ", "บ-ด", "off", "นข", "สป.", "ก", "พ", "ช", "ข", "ป", "WFH", ""]
ROSTER_SKIP = "— ไม่นำเข้า —"
TH_MONTH_NAMES = {v: k for k, v in roster_excel.THAI_MONTHS.items()}

def roster_month_label(ym):
    y, m = int(ym[:4]), int(ym[5:7])
    return f"{TH_MONTH_NAMES[m]} {y + 543}"

def roster_cell_style(code):
    """สีช่องตามรหัส (คล้ายไฟล์ Excel)"""
    bg = {"1": "#BFDBFE", "2": "#BAE6FD", "5": "#FED7AA", "6": "#DDD6FE", "ช-บ": "#BBF7D0", "บ-ด": "#BBF7D0",
          "off": "#E5E7EB", "นข": "#FECACA", "WFH": "#99F6E4"}.get(code, "#FEF08A" if code else "")
    return f"background-color: {bg}; color: #0F172A;" if bg else ""

def guess_roster_user(name, users):
    """เดาบัญชีช่างจากชื่อในไฟล์: ชื่อเล่นในวงเล็บ หรือชื่อไลน์/username ที่อยู่ในชื่อ"""
    nick = re.search(r"\(([^)]+)\)", name)
    nick = nick.group(1).strip().lower() if nick else ""
    low = name.lower()
    for u in users:
        keys = [k.strip().lower() for k in (u.get("username"), u.get("line_name")) if k and str(k).strip()]
        if any(k == nick or k in low for k in keys):
            return u["username"]
    return None

def render_daily_roster_section():
    st.markdown("#### 📆 ตารางกะรายวัน (นำเข้า Excel / ดูและแก้ไข)")
    st.caption("วันที่มีตารางรายวัน ระบบแจ้งเตือนกะและเบรกเกอร์จะใช้ตารางนี้แทนตารางกะแบบรอบด้านบน · "
               "รหัส 1, 2 = กะเช้า · 5 = กะบ่าย · 6 = กะดึก · ช-บ = เช้า+บ่าย · บ-ด = บ่าย+ดึก · รหัสอื่น (off, นข, ลา) = ไม่อยู่กะ")
    users = list(db.tech_users.find({}, {"_id": 0, "username": 1, "line_name": 1}))
    usernames = sorted(u["username"] for u in users)

    up = st.file_uploader("อัปโหลดไฟล์ตารางกำหนดวันปฏิบัติงานล่วงหน้า (.xlsx)", type=["xlsx"], key="roster_xlsx")
    if up is not None:
        try:
            months = roster_excel.parse_workbook(up)
        except Exception as e:
            st.error(f"อ่านไฟล์ไม่ได้: {type(e).__name__}")
            months = []
        if up and not months:
            st.warning("ไม่พบชีตตารางกะในไฟล์ (ต้องมีแถว \"ประจำเดือน ... พ.ศ. ...\" และหัวตาราง \"ชื่อ-นามสกุล\" กับวันที่ 1..สิ้นเดือน)")
        if months:
            by_key = {f"{m['year']}-{m['month']:02d}": m for m in months}
            picked = st.multiselect("เดือนที่จะนำเข้า", list(by_key), default=list(by_key),
                                    format_func=lambda k: f"{roster_month_label(k)} (ชีต {by_key[k]['sheet']})", key="roster_xlsx_months")
            names = sorted({p["name"] for k in picked for p in by_key[k]["people"]})
            saved_map = {d["_id"]: d["username"] for d in db.roster_name_map.find()}
            map_df = pd.DataFrame({"ชื่อในไฟล์": names,
                                   "บัญชีช่าง": [(saved_map[n] or ROSTER_SKIP) if n in saved_map else (guess_roster_user(n, users) or ROSTER_SKIP) for n in names]})
            st.markdown("**1) จับคู่ชื่อในไฟล์กับบัญชีช่าง** (ระบบจำไว้ใช้ครั้งต่อไป)")
            map_edit = st.data_editor(map_df, hide_index=True, use_container_width=True, disabled=["ชื่อในไฟล์"], key="roster_map_editor",
                                      column_config={"บัญชีช่าง": st.column_config.SelectboxColumn("บัญชีช่าง", options=[ROSTER_SKIP] + usernames, required=True)})
            name_to_user = {r["ชื่อในไฟล์"]: r["บัญชีช่าง"] for _, r in map_edit.iterrows() if r["บัญชีช่าง"] in usernames}
            dup = sorted({u for u in name_to_user.values() if list(name_to_user.values()).count(u) > 1})
            if dup:
                st.error("บัญชีช่างถูกจับคู่ซ้ำ: " + ", ".join(dup))
            st.markdown("**2) ตรวจสอบก่อนบันทึก**")
            for k in picked:
                m = by_key[k]
                rows = {name_to_user[p["name"]]: {str(d): c for d, c in p["codes"].items()} for p in m["people"] if p["name"] in name_to_user}
                st.caption(f"{roster_month_label(k)} · นำเข้า {len(rows)} คน")
                if rows:
                    st.dataframe(pd.DataFrame.from_dict(rows, orient="index").style.map(roster_cell_style), use_container_width=True)
            if st.button("📥 นำเข้าตารางกะ (แทนที่ข้อมูลเดิมของเดือนที่เลือก)", type="primary", key="roster_xlsx_save",
                         disabled=bool(dup) or not name_to_user or not picked):
                for n, u in zip(map_edit["ชื่อในไฟล์"], map_edit["บัญชีช่าง"]):
                    db.roster_name_map.update_one({"_id": n}, {"$set": {"username": None if u == ROSTER_SKIP else u}}, upsert=True)
                now_s, total = get_now_str(), 0
                for k in picked:
                    docs = [{"_id": f"{k}-{d:02d}|{name_to_user[p['name']]}", "date": f"{k}-{d:02d}", "username": name_to_user[p["name"]],
                             "code": c, "source": "excel", "set_at": now_s}
                            for p in by_key[k]["people"] if p["name"] in name_to_user for d, c in p["codes"].items()]
                    db.tech_daily_roster.delete_many({"date": {"$regex": f"^{k}-"}})
                    if docs:
                        db.tech_daily_roster.insert_many(docs)
                    total += len(docs)
                log_audit("TECH_DAILY_ROSTER_IMPORT", "tech_daily_roster", detail=f"months {', '.join(picked)}, {total} cells")
                done(f"นำเข้าแล้ว {len(picked)} เดือน ({total} ช่อง)")

    months_avail = sorted({d[:7] for d in db.tech_daily_roster.distinct("date")})
    if not months_avail:
        st.info("ยังไม่มีตารางกะรายวัน อัปโหลดไฟล์ Excel ด้านบนเพื่อเริ่มใช้")
        return
    this_month = get_now_th().strftime("%Y-%m")
    sel = st.selectbox("ดูตารางกะเดือน", months_avail, index=months_avail.index(this_month) if this_month in months_avail else len(months_avail) - 1,
                       format_func=roster_month_label, key="roster_view_month")
    docs = list(db.tech_daily_roster.find({"date": {"$regex": f"^{sel}-"}}, {"_id": 0, "date": 1, "username": 1, "code": 1}))
    ndays = calendar.monthrange(int(sel[:4]), int(sel[5:7]))[1]
    grid = {u: {str(d): "" for d in range(1, ndays + 1)} for u in sorted({d["username"] for d in docs})}
    for d in docs:
        grid[d["username"]][str(int(d["date"][8:10]))] = d.get("code", "")
    df = pd.DataFrame.from_dict(grid, orient="index")
    df.index.name = "ช่าง"
    options = sorted(set(ROSTER_CODES) | set(df.values.ravel()), key=lambda c: (c not in ROSTER_CODES, ROSTER_CODES.index(c) if c in ROSTER_CODES else 0, c))
    # คอลัมน์วันที่แคบ ให้เห็นครบทั้งเดือนบนจอคอมโดยไม่ต้องเลื่อนแนวนอน
    st.dataframe(df.style.map(roster_cell_style), use_container_width=True,
                 column_config={c: st.column_config.Column(c, width=30) for c in df.columns})
    with st.expander("✏️ แก้ไขตารางเดือนนี้"):
        st.caption("กดที่ช่องเพื่อเปลี่ยนรหัส แล้วกดบันทึก (ช่องว่าง = ลบ) · แบ่งเป็น 2 ช่วงให้เห็นครบทุกวัน")
        halves = []
        for lo, hi in ((1, 15), (16, ndays)):  # ช่องแก้ไขกว้างกว่า (มีไอคอน) จึงแยกครึ่งเดือน
            cols = [str(d) for d in range(lo, hi + 1)]
            st.markdown(f"วันที่ {lo}-{hi}")
            halves.append(st.data_editor(df[cols], use_container_width=True, key=f"roster_month_editor_{sel}_{lo}", disabled=["_index"],
                                         column_config={c: st.column_config.SelectboxColumn(c, options=options, width=52) for c in cols}))
        edited = pd.concat(halves, axis=1)
        save_month = st.button("💾 บันทึกการแก้ไขตารางเดือนนี้", key="roster_month_save")
    if save_month:
        changed = 0
        for u in df.index:
            for c in df.columns:
                old, new = df.at[u, c], edited.at[u, c] or ""
                if new == old:
                    continue
                date_s = f"{sel}-{int(c):02d}"
                if new:
                    db.tech_daily_roster.update_one({"_id": f"{date_s}|{u}"}, {"$set": {"date": date_s, "username": u, "code": new,
                                                                                      "source": "edit", "set_at": get_now_str()}}, upsert=True)
                else:
                    db.tech_daily_roster.delete_one({"_id": f"{date_s}|{u}"})
                changed += 1
        log_audit("TECH_DAILY_ROSTER_EDIT", "tech_daily_roster", detail=f"{sel}, changed {changed} cells")
        done(f"บันทึกแล้ว {changed} ช่อง")

@st.cache_data(ttl=60, show_spinner=False)
def get_breaker_status():
    """ค่าเบรกเกอร์จาก Tuya Cloud (แคช 60 วินาที ประหยัดโควต้า API) คืน (ผลแปลงค่า, ข้อความ error)"""
    try:
        return tuya_breaker.parse_status(tuya_breaker.get_status(get_tuya_config())), ""
    except Exception as e:
        return None, f"{type(e).__name__}: {e}"

@live_fragment
def render_breaker_tab():
    """8.7 ค่าเบรกเกอร์ Tuya (W, A, V, kWh, สถานะ) + ผลตรวจเวลาเปิด/ปิดล่าสุด"""
    if not tuya_breaker.is_configured(get_tuya_config()):
        st.info("ยังไม่ได้ตั้งค่า [tuya] ใน Streamlit secrets (access_id, access_secret, device_id, endpoint)")
        return
    data, err = get_breaker_status()
    if err:
        st.error(f"อ่านค่าเบรกเกอร์ไม่สำเร็จ: {err}")
        return
    fmt = lambda v: "-" if v is None else f"{v:,.2f}"  # หน่วยอยู่ในหัวข้อ ค่าไม่ถูกตัดเมื่อจอแคบ
    sw = {True: "🟢 ON", False: "🔴 OFF"}.get(data["switch"], "-")
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("กำลังไฟ (W)", fmt(data["watt"]))
    c2.metric("กระแส (A)", fmt(data["amp"]))
    c3.metric("แรงดัน (V)", fmt(data["volt"]))
    c4.metric("พลังงานสะสม (kWh)", fmt(data["kwh"]))
    c5.metric("สถานะ", sw)
    st.caption(f"เกณฑ์: 10:05 ต้อง ≥ {tuya_breaker.BREAKER_ON_WATT:g} W (กะเช้าเปิด) · 22:26 ต้อง < {tuya_breaker.BREAKER_ON_WATT:g} W (กะบ่ายปิด) · ค่าอัปเดตทุก 60 วินาที")
    logs = list(db.breaker_alert_log.find({}, {"_id": 0}).sort([("date", -1), ("event", 1)]).limit(14))
    if logs:
        st.markdown("##### ผลตรวจเวลาเปิด/ปิดล่าสุด")
        st.dataframe(pd.DataFrame(logs), hide_index=True, use_container_width=True)
    with st.expander("ค่าดิบจากอุปกรณ์ (ใช้ดูชื่อ DP จริง)"):
        st.json(data["raw"])

@live_fragment
def render_admin_alerts():
    """แบนเนอร์คำขอรออนุมัติ + กล่องแจ้งเตือนระบบ (แสดงเฉพาะหน้า 1. ภาพรวมระบบ)"""
    pending_reqs_all = get_pending_reqs()  # ข้อมูลสด (แคชถูกล้างเมื่อมีคำขอใหม่)
    overdue_reqs = [r for r in pending_reqs_all if (request_age_hours(r) or 0) >= pending_req_alert_hours]
    if pending_reqs_all:
        st.markdown(
            f'<div class="req-banner live"><div style="font-size:1.5rem;">📥</div><div>'
            f'<div style="font-weight:700; color:#E0F2FE;">มีคำขอเบิกของรออนุมัติ {len(pending_reqs_all)} รายการ</div>'
            f'<div style="font-size:0.78rem; color:#BAE6FD;">ไปที่เมนู "2. คลังอุปกรณ์ช่าง & สระว่ายน้ำ -> อนุมัติคำขอเพิ่มอุปกรณ์" เพื่อพิจารณา</div></div></div>',
            unsafe_allow_html=True
        )

    system_alert_messages = []
    if overdue_reqs:
        system_alert_messages.append(
            f"มีคำขอ {len(overdue_reqs)} รายการรออนุมัติเกิน {pending_req_alert_hours} ชั่วโมง"
        )
    if not iot_mgr.connected:
        system_alert_messages.append("MQTT Broker ขาดการเชื่อมต่อ")
    offline_water_nodes = [
        {"A": "อาคาร A", "B": "อาคาร B", "C": "อาคาร C", "D": "อาคาร D", "UNDERGROUND": "สระว่ายน้ำใต้ดิน"}.get(node, node)
        for node, online in iot_mgr.water_online.items() if not online
    ]
    if offline_water_nodes:
        system_alert_messages.append("จุดตรวจวัดน้ำออฟไลน์: " + ", ".join(offline_water_nodes))
    # เบรกเกอร์เปิด/ปิดไม่ตรงเวลา (ผลตรวจวันนี้จาก tuya_breaker.run_breaker_checks) ที่ยังไม่มีคนกดตกลง
    breaker_alerts = list(db.breaker_alert_log.find({"date": get_now_th().strftime("%Y-%m-%d"), "status": {"$in": ["alerted", "send_failed"]},
                                                     "acked_at": {"$exists": False}}).sort("_id", 1))
    if system_alert_messages or breaker_alerts:
        with st.expander(f"🔔 การแจ้งเตือนระบบ ({len(system_alert_messages) + len(breaker_alerts)})", expanded=True):
            for alert_message in system_alert_messages:
                st.warning(alert_message)
            for b in breaker_alerts:
                hm, _, _, want_on = tuya_breaker.BREAKER_CHECKS.get(b.get("event"), ("-", "", "", True))
                what = "ยังไม่ได้เปิดเบรกเกอร์" if want_on else "ยังไม่ได้ปิดเบรกเกอร์"
                col_msg, col_ok = st.columns([6, 1])
                col_msg.warning(f"⚡ {what} (ตรวจเวลา {hm} น. วัดได้ {b.get('watt')} W) · ผู้รับผิดชอบ: {b.get('shift')} ({b.get('techs')})")
                # กดตกลงเมื่อเปิด/ปิดเรียบร้อยแล้ว -> ซ่อนคำเตือนนี้ (สถานะ LINE เดิมยังเก็บไว้)
                if col_ok.button("✅ ตกลง", key=f"breaker_ack_{b['_id']}", use_container_width=True):
                    db.breaker_alert_log.update_one({"_id": b["_id"]}, {"$set": {"acked_at": get_now_str(), "acked_by": st.session_state.username}})
                    st.rerun(scope="fragment")

@live_fragment
def render_overview_kpis(soc_disp, pv_disp):
    items_df = get_items_df()
    abnormal, low = compute_inventory_alerts(items_df)
    abn_cnt, low_cnt = len(abnormal), len(low)
    borrowed_cnt = len(get_active_borrows())
    pending_reqs_all = get_pending_reqs()
    water_alarm_cnt = sum(1 for v in iot_mgr.water_status.values() if v == "ALARM")
    st.markdown(f"""
    <div class="kpi-grid live">
      <div class="glass-kpi">
        <div class="top"><span class="lbl">รายการอุปกรณ์ทั้งหมด</span><span class="ic-badge">🛠️</span></div>
        <div class="val"><span class="cnt" style="--n:{len(items_df)}"></span></div>
        <div class="sub">สภาพปกติพร้อมใช้งาน {len(items_df) - abn_cnt} รายการ</div>
      </div>
      <div class="glass-kpi">
        <div class="top"><span class="lbl">ชำรุด / กำลังใช้งาน / หมด</span><span class="ic-badge">⚠️</span></div>
        <div class="val" style="color:{'#F87171' if abn_cnt else '#34D399'} !important;"><span class="cnt" style="--n:{abn_cnt}"></span></div>
        <div class="sub">สต็อกเหลือน้อยกว่าเกณฑ์: {low_cnt} รายการ</div>
      </div>
      <div class="glass-kpi">
        <div class="top"><span class="lbl">กำลังถูกยืม / รออนุมัติเบิก</span><span class="ic-badge">📦</span></div>
        <div class="val"><span class="cnt" style="--n:{borrowed_cnt}"></span> / <span class="cnt" style="--n:{len(pending_reqs_all)}"></span></div>
        <div class="sub">ยืมอยู่ {borrowed_cnt} รายการ · รออนุมัติ {len(pending_reqs_all)} รายการ</div>
      </div>
      <div class="glass-kpi">
        <div class="top"><span class="lbl">ระบบปั๊มน้ำ (Water Alarm)</span><span class="ic-badge">💧</span></div>
        <div class="val" style="color:{'#F87171' if water_alarm_cnt else '#34D399'} !important;">{'ALARM ('+str(water_alarm_cnt)+')' if water_alarm_cnt else 'NORMAL'}</div>
        <div class="sub">ออนไลน์ {sum(1 for v in iot_mgr.water_online.values() if v)}/5 จุดตรวจวัด</div>
      </div>
      <div class="glass-kpi">
        <div class="top"><span class="lbl">ระบบอัคคีภัย & โซลาร์เซลล์</span><span class="ic-badge">☀️</span></div>
        <div class="val">{('OFFLINE' if not iot_mgr.fire_device_online() else iot_mgr.fire_status)} · {soc_disp}</div>
        <div class="sub">PV Input: {pv_disp}</div>
      </div>
    </div>
    """, unsafe_allow_html=True)

@live_fragment
def render_overview_iot_cards():
    st.markdown("#### 💧 สถานะปั๊มน้ำและจุดตรวจจับน้ำท่วม (5 จุด)")
    p_cols = st.columns(5)
    p_labels = [("A", "อาคาร A"), ("B", "อาคาร B"), ("C", "อาคาร C"), ("D", "อาคาร D"), ("UNDERGROUND", "สระว่ายน้ำใต้ดิน")]
    for idx, (pk, pname) in enumerate(p_labels):
        st_val = iot_mgr.water_status.get(pk, "NORMAL")
        on_val = iot_mgr.water_online.get(pk, True)
        pill_c = "pill-off" if not on_val else ("pill-alarm" if st_val == "ALARM" else "pill-normal")
        pill_t = "OFFLINE" if not on_val else st_val
        p_cols[idx].markdown(
            f'<div class="live iot-card water-status-card"><div class="hd">{pname}</div>'
            f'<div class="bd"><span class="pill {pill_c}">{pill_t}</span></div></div>',
            unsafe_allow_html=True
        )

    st.markdown("#### 🔥 สถานะโซนแจ้งเตือนอัคคีภัย (Fire Alarm Zones)")
    f_cols = st.columns(4)
    f_labels = [("A", "อาคาร A"), ("B", "อาคาร B"), ("C", "อาคาร C"), ("D", "อาคาร D")]
    for idx, (fk, fname) in enumerate(f_labels):
        fst = iot_mgr.fire_zones.get(fk, "NORMAL")
        fc = "pill-alarm" if fst == "ALERT" else "pill-normal"
        f_cols[idx].markdown(
            f'<div class="live iot-card">'
            f'<div class="bd"><span class="nm">{fname}</span>'
            f'<span class="pill {fc}">{fst}</span></div></div>',
            unsafe_allow_html=True
        )

@live_fragment
def render_drawer_vault():
    # สถานะที่ใช้แสดงในตู้เซฟ: ถ้าเพิ่งสั่งงานและบอร์ดยังไม่ยืนยัน ให้เล่นอนิเมชั่นไปยังสถานะเป้าหมายก่อน
    servo_cmd = st.session_state.get("servo_cmd")
    if servo_cmd and (iot_mgr.servo_status == servo_cmd["target"] or time.time() - servo_cmd["ts"] > 45):
        st.session_state.pop("servo_cmd", None)
        servo_cmd = None
    eff_state = servo_cmd["target"] if servo_cmd else iot_mgr.servo_status
    prev_state = st.session_state.get("servo_view_prev", eff_state)

    show_html_frame(_vault_html(eff_state, prev_state, bool(servo_cmd)), 580)
    st.session_state["servo_view_prev"] = eff_state  # จำสถานะที่แสดงล่าสุด เพื่อเล่นอนิเมชั่นเฉพาะตอนสถานะเปลี่ยน

@live_fragment
def render_drawer_status():
    is_up = iot_mgr.servo_status == "UP"
    st.markdown(f"""
    <div class="glass-kpi live" style="padding:1.35rem;">
      <div class="top"><span class="lbl">CURRENT SERVO POSITION</span><span class="ic-badge">{'🔓' if is_up else '🔒'}</span></div>
      <div class="val" style="font-size:1.7rem; color:{'#38BDF8' if is_up else '#34D399'} !important;">
        {'OPEN (เปิด 0°)' if is_up else 'LOCK (ล็อก 180°)'}
      </div>
      <div class="sub">อัปเดตสถานะล่าสุด: {iot_mgr.servo_last_update}</div>
    </div>
    """, unsafe_allow_html=True)

    if is_up and iot_mgr.servo_open_since:
        _elapsed = int(time.time() - iot_mgr.servo_open_since)
        _remain = max(0, SERVO_AUTO_LOCK_SECONDS - _elapsed)
        st.warning(f"⏱️ ลิ้นชักเปิดค้างมาแล้ว {_elapsed // 60} นาที · จะล็อกอัตโนมัติในอีก {_remain // 60} นาที {_remain % 60} วินาที "
                   f"(ครบ {SERVO_AUTO_LOCK_SECONDS // 60} นาที)")

@live_fragment
def render_servo_logs():
    servo_db_logs = get_iot_logs(("SERVO",), 50, None, ttl_tag="live")
    if servo_db_logs:
        st.dataframe(pd.DataFrame(servo_db_logs), use_container_width=True, hide_index=True)
    else:
        st.info("ยังไม่มีประวัติการสั่งเปิด-ปิดลิ้นชัก")

@live_fragment
def render_fire_main_status():
    is_alert = iot_mgr.fire_status == "ALERT"
    st.markdown(f"""
    <div class="glass-kpi live" style="padding:1.2rem;">
      <div class="top"><span class="lbl">MAIN FIRE ALARM STATUS</span><span class="ic-badge">🔥</span></div>
      <div class="val" style="color:{'#F87171' if is_alert else '#34D399'} !important;">
        {'🚨 FIRE ALERT! ตรวจพบสัญญาณเตือนภัย' if is_alert else '✅ NORMAL (CLEAR) สถานะปกติ'}
      </div>
      <div class="sub">ตำแหน่งล่าสุด: <b>{esc(iot_mgr.fire_location)}</b></div>
    </div>
    """, unsafe_allow_html=True)

@live_fragment
def render_fire_zones():
    z_cols = st.columns(4)
    z_items = [
        ("A", "อาคาร A (ชั้น 1-8 โซน 1-3)"),
        ("B", "อาคาร B (ชั้น 1-8 โซน 1-3)"),
        ("C", "อาคาร C (ชั้น 1-8 โซน 1-3)"),
        ("D", "อาคาร D (ชั้น 1-8 โซน 1-3)"),
        ("CLUB", "สโมสร / Pavilion"),
        ("LIBRARY", "ห้องสมุด (Library)"),
        ("ST", "บันไดหนีไฟ (A/B/C/D-ST1,2)"),
        ("UNKNOWN", "ไม่ระบุโซน (Unspecified)"),
    ]
    for idx, (zk, zlabel) in enumerate(z_items):
        zst = iot_mgr.fire_zones.get(zk, "NORMAL")
        zc = "pill-alarm" if zst == "ALERT" else "pill-normal"
        z_cols[idx % 4].markdown(
            f'<div class="live iot-card" style="margin-bottom:0.6rem;"><div class="hd">{zk} ZONE</div>'
            f'<div class="bd"><span class="nm" style="font-size:0.88rem;">{zlabel}</span>'
            f'<span class="pill {zc}">{zst}</span></div></div>',
            unsafe_allow_html=True
        )

@live_fragment
def render_mqtt_feed():
    if iot_mgr.raw_mqtt_feed:
        st.dataframe(pd.DataFrame(iot_mgr.raw_mqtt_feed), use_container_width=True, hide_index=True)
    else:
        st.info("ยังไม่มีข้อความ MQTT เข้ามาในเซสชันนี้")

@live_fragment
def render_shift_alert_history():
    st.caption("ระบบบันทึกผลของแต่ละกะหลังสิ้นสุดช่วงส่งผลตรวจแล้วเท่านั้น (เช่น กะ 1 บันทึกหลัง 10:00 น.) "
               "ช่วงของวันนี้ที่ยังไม่ปิดจึงแสดงสถานะสดจากผลตรวจที่ส่งเข้ามา และยังไม่ถูกบันทึก")
    _rows = _shift_alert_rows()
    if _rows:
        st.dataframe(pd.DataFrame(_rows), hide_index=True, use_container_width=True)
    else:
        st.caption("ยังไม่มีประวัติการแจ้งเตือน")

@live_fragment
def render_audit_log():
    audit_rows = get_audit_rows()
    if audit_rows:
        audit_df = pd.DataFrame(audit_rows)
        if "actor" in audit_df.columns:
            audit_df["actor"] = audit_df["actor"].map(get_display_name)
        audit_df = audit_df.rename(columns={"datetime": "เวลา", "actor": "ผู้กระทำ", "role": "บทบาท", "action": "การกระทำ", "target": "รายการ", "before": "ค่าก่อน", "after": "ค่าหลัง", "detail": "รายละเอียด"})
        st.dataframe(audit_df, use_container_width=True, hide_index=True)
    else:
        st.info("ยังไม่มีประวัติการกระทำ")

# ---------- แดชบอร์ดกระแสปั๊มน้ำ 12 ตัว (เมนู 5 แท็บที่ 2) : ค่าจริงจาก MQTT WaterAlarm/ct/<บอร์ด> ----------
CT_CSS = """
<style>
.ct-kpis { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:10px; margin:6px 0 12px; }
.ct-kpi { background:linear-gradient(160deg,rgba(120,190,255,.12),rgba(120,190,255,.06)); border:1px solid rgba(150,210,255,.18);
  border-radius:16px; padding:12px 14px; }
.ct-kpi span { font-size:.78rem; color:#9db7cf; }
.ct-kpi .num { font-size:1.6rem; font-weight:700; color:#e8f3ff; line-height:1.2; }
.ct-kpi small { display:block; font-size:.74rem; color:#6f8aa3; }
.ct-kpi.alert .num { color:#ff6b6b; }
.ct-sites { display:grid; grid-template-columns:repeat(auto-fill,minmax(min(100%,330px),1fr)); gap:12px; }
.ct-site { background:linear-gradient(160deg,rgba(120,190,255,.12),rgba(120,190,255,.06)); border:1px solid rgba(150,210,255,.18);
  border-radius:16px; padding:12px 12px 6px; }
.ct-site header { display:flex; justify-content:space-between; gap:8px; align-items:baseline; margin-bottom:4px; }
.ct-site header b { color:#e8f3ff; } .ct-site header small { color:#6f8aa3; font-size:.75rem; }
.ct-pump { display:grid; grid-template-columns:auto minmax(0,1fr) auto; gap:2px 10px; align-items:center; padding:8px 4px;
  border-top:1px solid rgba(150,210,255,.08); }
.ct-pump .nm { color:#e8f3ff; font-weight:500; } .ct-pump .st { font-size:.78rem; color:#9db7cf; }
.ct-pump .st.r { color:#34d399; } .ct-pump .st.x { color:#ff6b6b; }
.ct-pump .amp { font-size:1.45rem; font-weight:700; color:#e8f3ff; text-align:right; white-space:nowrap; }
.ct-pump .amp small { font-size:.8rem; color:#9db7cf; margin-left:2px; } .ct-pump .amp.x { color:#ff6b6b; }
.ct-dot { width:9px; height:9px; border-radius:50%; background:#6f8aa3; display:inline-block; }
.ct-dot.on { background:#34d399; } .ct-dot.bad { background:#ff6b6b; }
.ct-gauge { grid-column:1/-1; position:relative; height:7px; border-radius:6px; background:rgba(255,255,255,.07); overflow:hidden; }
.ct-gauge i { position:absolute; top:0; bottom:0; background:rgba(52,211,153,.18); }
.ct-gauge b { position:absolute; left:0; top:0; bottom:0; border-radius:6px; background:linear-gradient(90deg,#2aa7d6,#4fd1ff); }
.ct-gauge b.x { background:linear-gradient(90deg,#d64545,#ff6b6b); }
.ct-spark { grid-column:1/-1; width:100%; height:28px; display:block; }
.ct-meta { grid-column:1/-1; display:flex; justify-content:space-between; font-size:.75rem; color:#6f8aa3; }
.ct-al { display:flex; gap:10px; align-items:center; padding:10px 14px; border-radius:14px; margin-bottom:6px;
  background:rgba(255,107,107,.08); border:1px solid rgba(255,107,107,.25); border-left:4px solid #ff6b6b; color:#e8f3ff; }
.ct-al.hi { background:rgba(251,191,36,.08); border-color:rgba(251,191,36,.25); border-left-color:#fbbf24; }
.ct-al small { display:block; color:#9db7cf; font-size:.75rem; }
.ct-bars { display:grid; gap:6px; }
.ct-bar { display:grid; grid-template-columns:13em minmax(0,1fr) 3.5em; gap:10px; align-items:center; font-size:.82rem; color:#9db7cf; }
.ct-bar .tr { height:12px; border-radius:6px; background:rgba(255,255,255,.06); overflow:hidden; }
.ct-bar .tr i { display:block; height:100%; border-radius:6px; background:linear-gradient(90deg,#1f8fbf,#4fd1ff); }
.ct-bar.p2 .tr i { background:linear-gradient(90deg,#1d7f63,#34d399); }
.ct-bar em { font-style:normal; text-align:right; color:#e8f3ff; }
.ct-cols { display:flex; align-items:flex-end; gap:8px; height:170px; padding-top:20px; }
.ct-cols div { flex:1; display:flex; flex-direction:column; align-items:center; justify-content:flex-end; height:100%;
  font-size:.75rem; color:#9db7cf; }
.ct-cols i { width:100%; max-width:42px; border-radius:7px 7px 3px 3px; background:linear-gradient(180deg,#4fd1ff,#1a6f99);
  position:relative; min-height:2px; }
.ct-cols i span { position:absolute; top:-18px; left:50%; transform:translateX(-50%); font-size:.72rem; color:#e8f3ff; white-space:nowrap; }
.ct-cols div:last-child i { background:linear-gradient(180deg,#34d399,#1d7f63); }
.ct-note { margin-top:8px; font-size:.82rem; color:#fbbf24; }
.ct-prog { height:8px; border-radius:5px; background:rgba(255,255,255,.07); overflow:hidden; min-width:80px; }
.ct-prog i { display:block; height:100%; background:#4fd1ff; } .ct-prog i.w { background:#fbbf24; }
.ct-table { width:100%; border-collapse:collapse; font-size:.85rem; color:#e8f3ff; }
.ct-table th { text-align:left; font-weight:500; color:#9db7cf; font-size:.76rem; padding:7px 8px; border-bottom:1px solid rgba(150,210,255,.18); }
.ct-table td { padding:7px 8px; border-bottom:1px solid rgba(150,210,255,.08); }
.ct-tag { display:inline-block; font-size:.72rem; padding:1px 8px; border-radius:999px; border:1px solid; }
.ct-tag.lo { color:#ff6b6b; border-color:rgba(255,107,107,.4); } .ct-tag.hi { color:#fbbf24; border-color:rgba(251,191,36,.4); }
.ct-tag.off { color:#9db7cf; border-color:rgba(150,210,255,.18); }
.ct-flow { display:flex; flex-wrap:wrap; gap:8px; }
.ct-flow div { flex:1 1 150px; padding:10px; border-radius:12px; background:rgba(255,255,255,.04);
  border:1px solid rgba(150,210,255,.18); font-size:.8rem; color:#9db7cf; }
.ct-flow b { display:block; color:#4fd1ff; font-size:.85rem; }
@media (max-width:860px) { .ct-kpis { grid-template-columns:repeat(2,minmax(0,1fr)); } }
</style>
"""
CT_FAULT_TXT = {"lo": "กระแสต่ำผิดปกติ อาจเดินตัวเปล่า (น้ำไม่มา)", "hi": "กระแสสูงเกินเกณฑ์ อาจโหลดเกิน"}

@st.cache_data(ttl=10, show_spinner=False)
def get_ct_buckets(hours=24):
    """ค่ากระแสราย 5 นาทีย้อนหลัง N ชั่วโมง"""
    since = (get_now_th() - timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M")
    return list(db.pump_ct.find({"t": {"$gte": since}}, {"_id": 0, "pump": 1, "t": 1, "sum": 1, "n": 1, "max": 1, "run_s": 1}))

@st.cache_data(ttl=60, show_spinner=False)
def get_ct_daily_hours(days=7):
    """{(รหัสปั๊ม, วันที่): ชั่วโมงเดิน} ย้อนหลัง N วัน (รวมวันนี้)"""
    since = (get_now_th() - timedelta(days=days - 1)).strftime("%Y-%m-%d")
    rows = db.pump_ct.aggregate([{"$match": {"d": {"$gte": since}}},
                                 {"$group": {"_id": {"pump": "$pump", "d": "$d"}, "s": {"$sum": "$run_s"}}}])
    return {(r["_id"]["pump"], r["_id"]["d"]): r["s"] / 3600 for r in rows}

@st.cache_data(ttl=30, show_spinner=False)
def get_ct_runtime():
    """ชั่วโมงเดินสะสมต่อปั๊ม (นับตั้งแต่เริ่มรับค่า CT)"""
    return {d["_id"]: d.get("total_s", 0) / 3600 for d in db.pump_runtime.find({})}

@st.cache_data(ttl=10, show_spinner=False)
def get_ct_alerts(limit=20):
    return list(db.pump_ct_alerts.find({}, {"_id": 0}).sort("at", -1).limit(limit))

def ct_live_value(pid):
    """(แอมป์ล่าสุด, สถานะข้อมูล 'ok' / 'stale' / 'wait')"""
    with iot_mgr.lock:
        v = iot_mgr.ct_live.get(pid)
    if not v:
        return None, "wait"
    return v["amp"], ("stale" if time.time() - v["ts"] > CT_STALE_SEC else "ok")

def ct_hours_today(buckets):
    today = get_now_th().strftime("%Y-%m-%d")
    out = {pid: 0.0 for pid in CT_PUMPS}
    for b in buckets:
        if b["t"].startswith(today) and b["pump"] in out:
            out[b["pump"]] += b.get("run_s", 0) / 3600
    return out

def _f1(x):
    return f"{x:,.1f}"

@live_fragment
def render_ct_live():
    """สถานะปัจจุบัน: KPI, แจ้งเตือนกระแสผิดปกติ, การ์ดปั๊มแต่ละจุด"""
    buckets = get_ct_buckets(24)
    today_h = ct_hours_today(buckets)
    total_h = get_ct_runtime()
    live = {pid: ct_live_value(pid) for pid in CT_PUMPS}
    fresh = {pid: a for pid, (a, stt) in live.items() if stt == "ok"}
    running = [pid for pid, a in fresh.items() if a > CT_RUN_AMP]
    faults = {pid: ct_fault(pid, a) for pid, a in fresh.items() if ct_fault(pid, a)}
    boards_on = sum(1 for s in CT_SITES if any(pid in fresh for pid in (s[3], s[4])))

    if not live or all(stt == "wait" for _, stt in live.values()):
        st.info(f"⏳ รอข้อมูลจากบอร์ด: ยังไม่ได้รับค่ากระแสจาก topic `{CT_TOPIC_PREFIX}<ชื่อบอร์ด>` "
                f"(MQTT {'เชื่อมต่ออยู่' if iot_mgr.connected else 'ยังไม่เชื่อมต่อ'})")

    kpis = [
        ("ปั๊มกำลังเดิน", f"{len(running)} / {len(CT_PUMPS)}", f"บอร์ดส่งค่าอยู่ {boards_on}/{len(CT_SITES)} จุด", ""),
        ("กระแสรวมตอนนี้", f"{_f1(sum(fresh[p] for p in running))} A", "เฉพาะตัวที่เดิน วัดเฟสเดียว", ""),
        ("ชั่วโมงเดินรวมวันนี้", f"{_f1(sum(today_h.values()))} ชม.", f"รวม {len(CT_PUMPS)} ตัว", ""),
        ("กระแสผิดปกติ", f"{len(faults)} ตัว", ", ".join(faults) or "ไม่มี", "alert" if faults else ""),
    ]
    st.markdown('<div class="ct-kpis live">' + "".join(
        f'<div class="ct-kpi {c}"><span>{a}</span><div class="num">{b}</div><small>{esc(d)}</small></div>'
        for a, b, d, c in kpis) + "</div>", unsafe_allow_html=True)

    # แจ้งเตือนกระแสผิดปกติที่ยังเกิดอยู่ พร้อมปุ่มรับทราบ
    unacked = {a["pump"] for a in get_ct_alerts(50) if not a.get("ack_by")}
    for pid, kind in faults.items():
        p = CT_PUMPS[pid]
        c1, c2 = st.columns([5, 1])
        c1.markdown(
            f'<div class="ct-al live {"hi" if kind == "hi" else ""}"><span class="ct-dot bad"></span><div>'
            f'<b>{esc(p["name"])} ({esc(p["site"])})</b> {CT_FAULT_TXT[kind]}'
            f'<small>ตอนนี้ {_f1(fresh[pid])} A · เกณฑ์ปกติ {_f1(p["lo"])}–{_f1(p["hi"])} A</small></div></div>',
            unsafe_allow_html=True)
        if pid in unacked and c2.button("รับทราบ", key=f"ct_ack_{pid}", use_container_width=True):
            db.pump_ct_alerts.update_many({"pump": pid, "ack_by": ""},
                                          {"$set": {"ack_by": get_display_name(st.session_state.username),
                                                    "ack_at": get_now_str("%Y-%m-%d %H:%M:%S")}})
            get_ct_alerts.clear()
            log_audit("PUMP_CT_ACK", pid, detail=CT_FAULT_TXT[kind])
            st.rerun()  # ทั้งหน้า: ให้ตารางประวัติแจ้งเตือนแสดงผู้รับทราบทันที

    # การ์ดแต่ละจุด: สถานะ, กระแส, เกจช่วงปกติ, กราฟเล็ก 6 ชม., ชั่วโมงเดิน
    since6 = (get_now_th() - timedelta(hours=6)).strftime("%Y-%m-%d %H:%M")
    spark = {}
    for b in sorted(buckets, key=lambda x: x["t"]):
        if b["t"] >= since6 and b.get("n"):
            spark.setdefault(b["pump"], []).append(b["sum"] / b["n"])
    cards = []
    for key, site, _typ, p1, p2, _short in CT_SITES:
        rows = []
        for pid in (p1, p2):
            p = CT_PUMPS[pid]
            amp, stt = live[pid]
            kind = faults.get(pid)
            on = stt == "ok" and amp > CT_RUN_AMP
            if stt == "wait":
                st_txt, st_cls, amp_txt = "รอข้อมูลจากบอร์ด", "", "–"
            elif stt == "stale":
                st_txt, st_cls, amp_txt = "ขาดการเชื่อมต่อ (ค่าล่าสุด)", "x", _f1(amp)
            else:
                st_txt = ("กระแสต่ำ" if kind == "lo" else "กระแสสูง") if kind else ("กำลังเดิน" if on else "หยุด")
                st_cls, amp_txt = ("x" if kind else "r" if on else ""), _f1(amp)
            w = min(100.0, (amp or 0) / p["max"] * 100) if stt == "ok" else 0
            pts = spark.get(pid, [])
            poly = ""
            if len(pts) >= 2:
                poly = " ".join(f"{i / (len(pts) - 1) * 100:.1f},{28 - min(v, p['max']) / p['max'] * 26:.1f}" for i, v in enumerate(pts))
            rows.append(
                f'<div class="ct-pump"><span class="ct-dot {"bad" if kind or stt == "stale" else "on" if on else ""}"></span>'
                f'<div><div class="nm">{esc(p["name"])}</div><div class="st {st_cls}">{st_txt} · CT{p["ch"]}</div></div>'
                f'<div class="amp {"x" if kind else ""}">{amp_txt}<small>A</small></div>'
                f'<div class="ct-gauge" title="แถบเขียว = ช่วงกระแสปกติ"><i style="left:{p["lo"] / p["max"] * 100:.1f}%;'
                f'width:{(p["hi"] - p["lo"]) / p["max"] * 100:.1f}%"></i><b class="{"x" if kind else ""}" style="width:{w:.1f}%"></b></div>'
                + (f'<svg class="ct-spark" viewBox="0 0 100 30" preserveAspectRatio="none"><polyline points="{poly}" fill="none" '
                   f'stroke="{"#ff6b6b" if kind else "#4fd1ff"}" stroke-width="1.4" vector-effect="non-scaling-stroke"/></svg>' if poly else "")
                + f'<div class="ct-meta"><span>วันนี้ {_f1(today_h[pid])} ชม.</span><span>สะสม {total_h.get(pid, 0):,.0f} ชม.</span></div></div>')
        cards.append(f'<div class="ct-site"><header><b>{esc(site)}</b><small>{key}</small></header>{"".join(rows)}</div>')
    st.markdown('<div class="ct-sites live">' + "".join(cards) + "</div>", unsafe_allow_html=True)

@live_fragment
def render_ct_history():
    """กราฟย้อนหลัง 6/24 ชม., ชั่วโมงเดิน, รอบบำรุงรักษา, ประวัติแจ้งเตือน"""
    import altair as alt
    st.markdown("#### 📈 กราฟกระแสย้อนหลัง")
    c1, c2 = st.columns([3, 2])
    pid = c1.selectbox("เลือกปั๊ม", list(CT_PUMPS), key="ct_sel",
                       format_func=lambda x: f"{CT_PUMPS[x]['name']} ({CT_PUMPS[x]['site']})")
    rng = c2.radio("ช่วงเวลา", [6, 24], index=1, horizontal=True, key="ct_rng", format_func=lambda h: f"{h} ชม.")
    p = CT_PUMPS[pid]
    buckets = get_ct_buckets(24)
    since = (get_now_th() - timedelta(hours=rng)).strftime("%Y-%m-%d %H:%M")
    rows = sorted((b for b in buckets if b["pump"] == pid and b["t"] >= since and b.get("n")), key=lambda x: x["t"])
    if not rows:
        st.info("ยังไม่มีข้อมูลกระแสของปั๊มนี้ในช่วงเวลาที่เลือก (รอข้อมูลจากบอร์ด)")
    else:
        df = pd.DataFrame({"เวลา": pd.to_datetime([r["t"] for r in rows]), "กระแส (A)": [round(r["sum"] / r["n"], 2) for r in rows]})
        ymax = max(p["max"], float(df["กระแส (A)"].max()) + 1)
        y = alt.Y("กระแส (A):Q", scale=alt.Scale(domain=[0, ymax]))
        band = alt.Chart(pd.DataFrame({"lo": [p["lo"]], "hi": [p["hi"]]})).mark_rect(opacity=0.12, color="#34d399").encode(
            y=alt.Y("lo:Q", scale=alt.Scale(domain=[0, ymax])), y2="hi:Q")
        rules = alt.Chart(pd.DataFrame({"v": [p["lo"], p["hi"]], "c": ["เกณฑ์ต่ำ", "เกณฑ์สูง"]})).mark_rule(strokeDash=[5, 5]).encode(
            y="v:Q", color=alt.Color("c:N", scale=alt.Scale(domain=["เกณฑ์ต่ำ", "เกณฑ์สูง"], range=["#ff6b6b", "#fbbf24"]), legend=None))
        line = alt.Chart(df).mark_area(line={"color": "#4fd1ff"}, color=alt.Gradient(
            gradient="linear", stops=[alt.GradientStop(color="rgba(79,209,255,0.35)", offset=0),
                                      alt.GradientStop(color="rgba(79,209,255,0)", offset=1)], x1=1, x2=1, y1=0, y2=1)).encode(
            x=alt.X("เวลา:T", axis=alt.Axis(format="%H:%M", title=None)), y=y, tooltip=["เวลา:T", "กระแส (A):Q"])
        st.altair_chart((band + rules + line).properties(height=280), use_container_width=True)
        run_v = [r["sum"] / r["n"] for r in rows if r["sum"] / r["n"] > CT_RUN_AMP]
        starts = sum(1 for a, b in zip(rows, rows[1:]) if a["sum"] / a["n"] <= CT_RUN_AMP < b["sum"] / b["n"])
        s1, s2, s3, s4 = st.columns(4)
        s1.metric("เฉลี่ยขณะเดิน", f"{_f1(sum(run_v) / len(run_v))} A" if run_v else "–")
        s2.metric("สูงสุด", f"{_f1(max(r.get('max', 0) for r in rows))} A")
        s3.metric("จำนวนครั้งที่สตาร์ต", f"{starts} ครั้ง")
        s4.metric("เดินรวมในช่วงนี้", f"{_f1(sum(r.get('run_s', 0) for r in rows) / 3600)} ชม.")

    st.markdown("#### ⏱️ ชั่วโมงเดิน")
    h1, h2 = st.columns(2)
    today_h = ct_hours_today(buckets)
    daily = get_ct_daily_hours(7)
    with h1:
        st.caption("วันนี้ (ตั้งแต่ 00:00 น.)")
        mx = max(list(today_h.values()) + [1e-9])
        st.markdown('<div class="ct-bars live">' + "".join(
            f'<div class="ct-bar {"p2" if q["ch"] == 2 else ""}"><span>{q["id"]} · {esc(q["short"])}</span>'
            f'<div class="tr"><i style="width:{today_h[k] / mx * 100 if mx > 1e-9 else 0:.1f}%"></i></div><em>{_f1(today_h[k])}</em></div>'
            for k, q in CT_PUMPS.items()) + "</div>", unsafe_allow_html=True)
        # เตือนเมื่อปั๊มคู่เดียวกันเดินไม่สลับกัน (7 วัน ต่างกันเกิน 2 เท่า)
        notes = []
        for _k, site, _t, a, b_, _s in CT_SITES:
            ha = sum(v for (pp, _d), v in daily.items() if pp == a)
            hb = sum(v for (pp, _d), v in daily.items() if pp == b_)
            lo_h, hi_h = sorted((ha, hb))
            if hi_h >= 5 and hi_h > 2 * lo_h:
                notes.append(f"{a} เดิน {ha:,.0f} ชม. / {b_} เดิน {hb:,.0f} ชม. ใน 7 วัน: ควรตรวจการสลับตัวเดินของ{site}")
        for n in notes:
            st.markdown(f'<div class="ct-note">{esc(n)}</div>', unsafe_allow_html=True)
    with h2:
        st.caption(f"7 วันล่าสุด · {p['name']}")
        now_th = get_now_th()
        days = [(now_th - timedelta(days=6 - i)) for i in range(7)]
        vals = [daily.get((pid, d.strftime("%Y-%m-%d")), 0.0) for d in days]
        m = max(vals + [1e-9])
        wd = ["จ.", "อ.", "พ.", "พฤ.", "ศ.", "ส.", "อา."]
        st.markdown('<div class="ct-cols live">' + "".join(
            f'<div><i style="height:{v / m * 85 if m > 1e-9 else 0:.1f}%"><span>{_f1(v)}</span></i>{"วันนี้" if i == 6 else wd[d.weekday()]}</div>'
            for i, (d, v) in enumerate(zip(days, vals))) + "</div>", unsafe_allow_html=True)

    st.markdown(f"#### 🔧 รอบบำรุงรักษา (ทุก {CT_MAINT_HOURS:,} ชั่วโมงเดิน)")
    total_h = get_ct_runtime()
    trs = []
    for k, q in CT_PUMPS.items():
        tot = total_h.get(k, 0.0)
        nxt = (int(tot // CT_MAINT_HOURS) + 1) * CT_MAINT_HOURS
        rem = nxt - tot
        pct = (CT_MAINT_HOURS - rem) / CT_MAINT_HOURS * 100
        near = '<span class="ct-tag hi">ใกล้ถึงรอบ</span> ' if rem < 200 else ""
        trs.append(f'<tr><td>{esc(q["name"])} <small style="color:#6f8aa3">({esc(q["site"])})</small></td><td>{tot:,.0f} ชม.</td>'
                   f'<td><div class="ct-prog"><i class="{"w" if rem < 200 else ""}" style="width:{pct:.1f}%"></i></div></td>'
                   f'<td>{near}{rem:,.0f} ชม.</td></tr>')
    st.markdown('<table class="ct-table live"><thead><tr><th>ปั๊ม</th><th>ชั่วโมงสะสม</th><th>ถึงรอบถัดไป</th><th>เหลืออีก</th></tr></thead>'
                f'<tbody>{"".join(trs)}</tbody></table>', unsafe_allow_html=True)
    st.caption("ชั่วโมงสะสมนับตั้งแต่เริ่มรับค่า CT ในระบบนี้")

    st.markdown("#### 🚨 ประวัติแจ้งเตือนกระแสผิดปกติ")
    al = get_ct_alerts(20)
    if not al:
        st.caption("ยังไม่มีเหตุกระแสผิดปกติ")
    else:
        wait_tag = '<span class="ct-tag off">รอรับทราบ</span>'
        st.markdown('<table class="ct-table live"><thead><tr><th>เวลา</th><th>ปั๊ม</th><th>เหตุการณ์</th><th>ค่ากระแส</th><th>รับทราบ</th></tr></thead><tbody>'
                    + "".join(
                        f'<tr><td>{esc(a["at"][5:16])}</td><td>{esc(CT_PUMPS.get(a["pump"], {}).get("name", a["pump"]))} <small style="color:#6f8aa3">({esc(CT_PUMPS.get(a["pump"], {}).get("site", ""))})</small></td>'
                        f'<td><span class="ct-tag {a["kind"]}">{"กระแสต่ำ" if a["kind"] == "lo" else "กระแสสูง"}</span></td>'
                        f'<td>{_f1(a.get("amp", 0))} A</td>'
                        f'<td>{esc(a["ack_by"] + " " + a.get("ack_at", "")[11:16]) if a.get("ack_by") else wait_tag}</td></tr>'
                        for a in al) + "</tbody></table>", unsafe_allow_html=True)

def render_pump_ct_dashboard():
    st.markdown(CT_CSS, unsafe_allow_html=True)
    st.subheader("⚡ กระแสและชั่วโมงเดินปั๊มน้ำ 12 ตัว")
    st.caption(f"ค่าจาก CT คล้องสาย ผ่าน MQTT topic `{CT_TOPIC_PREFIX}<ชื่อบอร์ด>` รูปแบบ `{{\"ct1\": 10.8, \"ct2\": 0.0}}` "
               f"(topic แยกจาก `Water alarm` เดิม) · เก็บค่าเฉลี่ยราย 5 นาทีลง MongoDB · อัปเดตเองทุก {ADMIN_LIVE_REFRESH_SEC} วินาที")
    render_ct_live()
    render_ct_history()
    st.markdown("#### 🔌 ข้อมูลมาจากไหน")
    st.markdown(
        '<div class="ct-flow">'
        '<div><b>1. CT คล้องสาย</b>SCT-013 30A ปั๊มละ 1 ตัว คล้องสายไฟ 1 เฟส</div>'
        '<div><b>2. ADS1115</b>แปลงสัญญาณ CT 2 ช่องต่อบอร์ด</div>'
        '<div><b>3. บอร์ด ESP8266</b>แต่ละจุดคำนวณค่า A ทุก 5 วินาที</div>'
        f'<div><b>4. MQTT</b>ส่งไป topic แยก <code>{CT_TOPIC_PREFIX}&lt;ชื่อบอร์ด&gt;</code></div>'
        '<div><b>5. app.py</b>แสดงผล ตรวจเกณฑ์ และเก็บชั่วโมงเดินลง MongoDB</div></div>', unsafe_allow_html=True)

# Liquid Glass: เฉพาะผู้ออกแบบ/ดูแลระบบ บนจอคอม (>= 1024px และมีเมาส์) มือถือ/แท็บเล็ต/ช่างเห็นหน้าเดิม
# blur ไม่เกิน 10px และไม่ใส่กระจกที่ตาราง เพื่อไม่ให้หน้าเว็บช้า
ADMIN_LIQUID_GLASS_CSS = """<style>
@media (min-width: 1024px) and (hover: hover) {
  .stApp {
    background-image:
      radial-gradient(42% 38% at 12% 18%, rgba(56, 189, 248, 0.34), transparent 70%),
      radial-gradient(38% 34% at 88% 14%, rgba(167, 139, 250, 0.26), transparent 70%),
      radial-gradient(46% 40% at 78% 86%, rgba(45, 212, 191, 0.24), transparent 70%),
      radial-gradient(36% 32% at 22% 92%, rgba(244, 114, 182, 0.16), transparent 70%),
      var(--bg-mesh) !important;
  }
  .app-hero, .glass-kpi, .iot-card, .user-card, .brand-box, .req-banner,
  [data-testid="stExpander"], [data-testid="stForm"], .stTabs [data-baseweb="tab-list"] {
    background: linear-gradient(135deg, rgba(255, 255, 255, 0.16) 0%, rgba(255, 255, 255, 0.05) 45%, rgba(255, 255, 255, 0.02) 100%) !important;
    backdrop-filter: blur(10px) saturate(180%) !important;
    -webkit-backdrop-filter: blur(10px) saturate(180%) !important;
    border: 1px solid rgba(255, 255, 255, 0.26) !important;
    border-top-color: rgba(255, 255, 255, 0.55) !important;
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.60), inset 0 -1px 0 rgba(255, 255, 255, 0.10),
                inset 0 0 22px rgba(255, 255, 255, 0.05), 0 12px 32px rgba(0, 10, 30, 0.38) !important;
  }
  section[data-testid="stSidebar"] {
    backdrop-filter: blur(10px) saturate(170%) !important;
    -webkit-backdrop-filter: blur(10px) saturate(170%) !important;
  }
  .stApp button, .stApp [data-baseweb="input"], .stApp [data-baseweb="base-input"],
  .stApp [data-baseweb="select"] > div, .stApp [data-baseweb="textarea"], [data-testid="stAlert"] {
    backdrop-filter: blur(8px) saturate(160%) !important;
    -webkit-backdrop-filter: blur(8px) saturate(160%) !important;
  }
  /* ตารางยาว: ไม่เบลอ ใช้พื้นทึบโปร่งเล็กน้อยแทน */
  [data-testid="stDataFrame"], .stTable {
    background: rgba(8, 22, 40, 0.55) !important;
    backdrop-filter: none !important;
    -webkit-backdrop-filter: none !important;
  }
}
</style>"""

if st.session_state.role == ROLE_ADMIN:
    if not IS_MOBILE:
        st.markdown(ADMIN_LIQUID_GLASS_CSS, unsafe_allow_html=True)
    ADMIN_NAV_ITEMS = [
        "📊 1. ภาพรวมระบบ (Overview)",
        "🛠️ 2. คลังอุปกรณ์ช่าง & สระว่ายน้ำ",
        "🗄️ 4. ควบคุมลิ้นชัก",
        "💧 5. Water Alarm System",
        "🚨 6. Fire Alarm System",
        "☀️ 7. ระบบโซล่าเซลล์",
        "⚙️ 8. ตั้งค่าระบบ & บัญชีผู้ใช้งาน"
    ]

    with st.sidebar:
        st.markdown("""
        <div class="brand-box">
          <div class="brand-logo">K</div>
          <div>
            <div class="brand-title">KAVE TOWN SHIFT</div>
            <div class="brand-sub">Admin Dashboard V2</div>
          </div>
        </div>
        """, unsafe_allow_html=True)

        st.markdown(
            f'<div class="user-card"><div class="avatar">{esc(st.session_state.username[:1].upper() if st.session_state.username else "A")}</div>'
            f'<div><div class="u-name">{esc(get_display_name(st.session_state.username))}</div>'
            f'<div class="u-role">{esc(st.session_state.role)}</div></div></div>',
            unsafe_allow_html=True
        )

        st.caption("OVERVIEW & MODULES")
        selected_admin_module = st.radio(
            "เมนูควบคุมหลัก",
            ADMIN_NAV_ITEMS,
            label_visibility="collapsed",
            key="admin_sidebar_nav"
        )

        st.markdown("---")
        st.caption("SYSTEM TELEMETRY")
        render_sidebar_telemetry()

        if st.button("🔄 รีเฟรชการเชื่อมต่อ MQTT", use_container_width=True):
            iot_mgr.connect()
            st.toast("รีเฟรชการเชื่อมต่อ MQTT แล้ว", icon="📡")
            st.rerun()

        st.markdown("---")
        with st.expander("👤 สลับมุมมอง / ออกจากระบบ", expanded=False):
            if st.session_state.original_role == ROLE_ADMIN:
                if st.button("🔀 สลับเป็น 'ช่างประจำอาคารพิเศษ'", use_container_width=True):
                    switch_role(ROLE_TECH_SP)
            if st.button("🚪 ออกจากระบบ (Logout)", type="primary", use_container_width=True, key="sidebar_logout_btn"):
                perform_logout(st.session_state.get("token"))
                st.rerun()

    # ปิดเอฟเฟกต์ "stale" ของ Streamlit เฉพาะหน้าแอดมิน: ระหว่าง fragment อัปเดตทุก 10 วินาที
    # Streamlit จะทำให้ส่วนนั้นจางลง/เปลี่ยนสีขอบ และไฟ Running กะพริบ → ดูเหมือนหน้ากระพริบ
    # ทั้งที่ข้อมูลไม่เปลี่ยน (HTML ที่ส่งซ้ำเหมือนเดิม React ไม่วาด DOM ใหม่อยู่แล้ว)
    st.markdown("""
    <style>
    [data-testid="stElementContainer"], [data-testid="stElementContainer"][data-stale="true"],
    [data-testid="stExpander"] details, [data-testid="stExpander"] summary,
    [data-testid="stExpander"] summary > div, [data-testid="stVerticalBlock"],
    [data-testid="stHorizontalBlock"], [data-testid="stColumn"] {
        opacity: 1 !important; transition: none !important;
    }
    /* กรอบ expander: Streamlit เปลี่ยนเป็นสีจางระหว่างอัปเดต → ล็อกเป็นสีปกติของธีม */
    [data-testid="stExpander"] details { border-color: rgb(220, 216, 212) !important; }
    [data-testid="stStatusWidget"] { visibility: hidden !important; }
    </style>
    """, unsafe_allow_html=True)

    # Admin Top Hero Banner
    cfg_iot = get_iot_config()
    render_admin_hero()  # ส่วนหัว/สถานะ อัปเดตสด (แจ้งเตือนอยู่ที่หน้า 1. ภาพรวมระบบ)

    admin_cache_watch()  # ล้างแคชเมื่อข้อมูลในฐานข้อมูลเปลี่ยน (ไม่วาดอะไร)

    # -----------------------------------------------------------------
    # MODULE 1: EXECUTIVE OVERVIEW (Admin Dashboard V2 Glass Grid)
    # -----------------------------------------------------------------
    if selected_admin_module.startswith("📊 1."):
        render_admin_alerts()  # คำขอรออนุมัติ/แจ้งเตือนระบบ แสดงเฉพาะหน้านี้
        st.subheader("📊 ภาพรวมศูนย์ควบคุม (Executive Overview)")

        _ov_df, _ov_err = get_solar_sheet_df()
        if _ov_df is not None and not _ov_df.empty:
            _ov_last = _ov_df.iloc[-1]
            soc_disp = f"{int(_ov_last['soc'])}%"
            pv_disp = f"{int(_ov_last['pv'])} W"
        else:
            soc_disp, pv_disp = "--%", "-- W"

        render_overview_kpis(soc_disp, pv_disp)

        st.markdown("#### ⚡ แผงควบคุมด่วน (Quick Hardware & System Controls)")
        qa1, qa2, qa3, qa4, qa5 = st.columns(5)
        if qa1.button("🔓 เปิดลิ้นชัก (OPEN)", type="primary", use_container_width=True,
                      help="ช่วง 17:00–08:00 น. ต้องใส่รหัสผ่านแอดมิน"):
            if request_servo_open("overview"):
                st.toast("ส่งคำสั่ง UP ไปที่ esp8266/servo แล้ว", icon="🔓")
                st.rerun()
        if qa2.button("🔒 ล็อกลิ้นชัก (LOCK)", use_container_width=True):
            iot_mgr.publish(cfg_iot["topic_servo_cmd"], "DOWN")
            log_audit("IOT_COMMAND", "MQTT", detail="Publish command requested")
            st.toast("ส่งคำสั่ง DOWN ไปที่ esp8266/servo แล้ว", icon="🔒")
            st.rerun()
        if qa3.button("💧 เช็กสถานะปั๊มน้ำ", help="ส่งคำสั่ง CheckClients เพื่ออ่านสถานะปั๊มน้ำ", use_container_width=True):
            iot_mgr.publish(cfg_iot["topic_check_clients"], "CheckClients")
            log_audit("IOT_COMMAND", "MQTT", detail="Publish command requested")
            iot_mgr.publish(cfg_iot["topic_water"], "CheckClients")
            log_audit("IOT_COMMAND", "MQTT", detail="Publish command requested")
            st.toast("ส่งคำสั่ง CheckClients แล้ว", icon="💧")
            st.rerun()
        if qa4.button("⚡ สั่ง Reset Relay ไฟไหม้", use_container_width=True):
            iot_mgr.publish(cfg_iot["topic_fire_relay"], "reset")
            log_audit("IOT_COMMAND", "MQTT", detail="Publish command requested")
            iot_mgr.handle_message(cfg_iot["topic_fire"], "RESET CLEAR")
            st.toast("ส่งคำสั่ง reset ไปที่ nodemcu/control/relay แล้ว", icon="🚨")
            st.rerun()
        if qa5.button("☀️ รีเฟรชข้อมูลโซลาร์ (Google Sheets)", use_container_width=True):
            load_solar_sheet.clear()
            st.rerun()

        st.markdown("---")
        col_ov1, col_ov2 = st.columns([1.2, 1])
        with col_ov1:
            render_overview_iot_cards()

        with col_ov2:
            st.markdown("#### 📋 สรุปรายการอุปกรณ์ที่ต้องดูแล")
            if abn_cnt:
                with st.expander(f"❌ {abn_title} ({abn_cnt} รายการ)", expanded=True):
                    abn_admin_display = abnormal_items[['name', 'category', 'status', 'quantity']].rename(columns={
                        'name': 'ชื่ออุปกรณ์', 'category': 'หมวดหมู่', 'status': 'สถานะ', 'quantity': 'จำนวน'
                    })
                    st.dataframe(abn_admin_display, hide_index=True, use_container_width=True)
            else:
                st.success("✅ อุปกรณ์ทุกชิ้นอยู่ในสภาพปกติ")

            if low_cnt:
                with st.expander(f"⚠️ อุปกรณ์ทั่วไปเหลือน้อยกว่าเกณฑ์ ({low_cnt} รายการ)", expanded=False):
                    low_stock_display = low_stock_items[['name', 'category', 'quantity']].rename(columns={
                        'name': 'ชื่ออุปกรณ์', 'category': 'หมวดหมู่', 'quantity': 'จำนวน'
                    })
                    st.dataframe(low_stock_display, hide_index=True, use_container_width=True)
            else:
                st.success("✅ อุปกรณ์ทั่วไปมีจำนวนเพียงพอทุกรายการ")

            # แจ้งเตือนรายการที่ถูกปรับลดจำนวนใน 7 วันล่าสุด (ไม่มีการปรับลดเลย = ไม่แสดง)
            admin_reduced_rows = get_recent_reductions_cached(7)
            if admin_reduced_rows:
                with st.expander(f"📉 มีการปรับลดจำนวนอุปกรณ์ใน 7 วันล่าสุด ({len(admin_reduced_rows)} รายการ)", expanded=False):
                    st.dataframe(pd.DataFrame(admin_reduced_rows), hide_index=True, use_container_width=True)

            if borrowed_cnt:
                with st.expander(f"📤 อุปกรณ์ที่กำลังถูกยืม ({borrowed_cnt} รายการ)", expanded=False):
                    st.dataframe(pd.DataFrame([{
                        "อุปกรณ์": item_name_map.get(t["item_id"], "Unknown"),
                        "จำนวน": t.get("quantity", 1),
                        "ผู้ยืม": t.get("borrower_name"),
                        "วันที่ยืม": t.get("borrow_date"),
                    } for t in active_borrows]), hide_index=True, use_container_width=True)

    # -----------------------------------------------------------------
    # MODULE 2: INVENTORY, INSPECTIONS, REQUISITIONS & BORROW/RETURN
    # -----------------------------------------------------------------
    elif selected_admin_module.startswith("🛠️ 2."):
        admin_inv_tabs = st.tabs([
            "📋 2.1 จัดการอุปกรณ์ทั้งหมด",
            "🧑‍🔧 2.2 ตรวจเช็ค/ปรับสต็อกโดยตรง",
            "📊 2.3 รายงานการตรวจเช็ค",
            "📥 2.4 อนุมัติคำขอเพิ่มอุปกรณ์",
            "🔄 2.5 ยืม-คืน เครื่องมือ-อุปกรณ์",
            "🔧 2.6 อุปกรณ์ชำรุด"
        ])

        with admin_inv_tabs[0]:
            tab_list, tab_add_edit, tab_excel_import = st.tabs(["🔍 ดูและแก้ไขด่วนในตาราง", "➕ เพิ่ม/แก้ไขอุปกรณ์", "📥 นำเข้า/รีเซ็ตข้อมูลตั้งต้น"])

            with tab_list:
                c_f1, c_f2, c_f3 = st.columns([2, 1, 1])
                search_kw = c_f1.text_input("🔍 ค้นหาชื่ออุปกรณ์...", placeholder="พิมพ์ชื่ออุปกรณ์เพื่อค้นหา")
                cat_filter = c_f2.selectbox("กรองตามหมวดหลัก", ["ทั้งหมด", "อุปกรณ์ช่าง", "อุปกรณ์สระว่ายน้ำ"])
                status_filter = c_f3.selectbox("กรองตามสถานะ", ["ทั้งหมด", "ปกติ", "ชำรุด", "สูญหาย", "ยืม", "อุปกรณ์หมด"])

                filtered_df = items_df.copy()
                if not filtered_df.empty:
                    if search_kw.strip():
                        filtered_df = filtered_df[filtered_df['name'].str.contains(search_kw.strip(), case=False, na=False)]
                    if cat_filter != "ทั้งหมด":
                        filtered_df = filtered_df[filtered_df['category'] == cat_filter]
                    if status_filter != "ทั้งหมด":
                        filtered_df = filtered_df[filtered_df['status'] == status_filter]

                st.caption(f"แสดงรายการอุปกรณ์ทั้งหมด {len(filtered_df)} จาก {len(items_df)} รายการ (💡 คลิกเลือกแถวในตารางเพื่อเปิดหน้าต่างแก้ไขทันที)")

                cols_show = ['id', 'name', 'category', 'subcategory', 'quantity', 'status', 'alert_zero', 'note']
                show_df = filtered_df[cols_show].copy() if not filtered_df.empty else pd.DataFrame(columns=cols_show)
                if not show_df.empty:
                    show_df['alert_zero'] = show_df['alert_zero'].astype(bool)

                table_event = st.dataframe(
                    show_df, use_container_width=True, hide_index=True, height=360,
                    on_select="rerun", selection_mode="single-row",
                    key=f"items_tbl_{st.session_state.get('items_tbl_ver', 0)}",
                    column_config={
                        "id": st.column_config.NumberColumn("รหัส", width="small"),
                        "name": st.column_config.TextColumn("ชื่ออุปกรณ์", width="large"),
                        "category": "หมวดหมู่หลัก", "subcategory": "หมวดย่อย",
                        "quantity": st.column_config.NumberColumn("จำนวน", format="%d", width="small"),
                        "status": "สถานะ",
                        "alert_zero": st.column_config.CheckboxColumn("เตือนที่ 0", width="small"),
                        "note": "หมายเหตุ",
                    }
                )

                selected_rows = table_event.get("selection", {}).get("rows", [])
                if selected_rows and selected_rows[0] < len(filtered_df):
                    st.session_state.quick_edit_id = int(filtered_df.iloc[selected_rows[0]]['id'])

                if st.session_state.get("quick_edit_id"):
                    qe_id = st.session_state.quick_edit_id
                    qe_row = db.items.find_one({"id": qe_id}, {"_id": 0, "image": 0})
                    if qe_row:
                        st.markdown("---")
                        with st.expander(f"📌 แก้ไขข้อมูลอุปกรณ์: #{qe_row['id']} - {qe_row['name']}", expanded=True):
                            with st.form(f"quick_edit_form_{qe_id}"):
                                qe_name = st.text_input("ชื่ออุปกรณ์", value=qe_row['name'])
                                qe_category = st.selectbox("หมวดหมู่หลัก", ["อุปกรณ์ช่าง", "อุปกรณ์สระว่ายน้ำ"], index=0 if qe_row['category'] == "อุปกรณ์ช่าง" else 1)
                                if qe_category == "อุปกรณ์ช่าง":
                                    sub_idx = 0 if qe_row.get('subcategory') == "เครื่องมือช่าง" else 1
                                    qe_subcat = st.selectbox("หมวดหมู่ย่อย", ["เครื่องมือช่าง", "อุปกรณ์ช่างทั่วไป"], index=sub_idx)
                                else:
                                    qe_subcat = "เคมีภัณฑ์"
                                    st.info("📌 หมวดหมู่ย่อยถูกกำหนดเป็น: **เคมีภัณฑ์** โดยอัตโนมัติ")

                                qe_quantity = st.number_input("จำนวน", min_value=0, value=int(qe_row['quantity']))
                                status_list = ["ปกติ", "ชำรุด", "สูญหาย", "ยืม", "อุปกรณ์หมด"]
                                qe_status = st.selectbox("สถานะ", status_list, index=status_list.index(qe_row['status']) if qe_row['status'] in status_list else 0)
                                qe_alert_zero = st.checkbox("🔔 แจ้งเตือนเมื่อจำนวนเหลือ 0", value=bool(qe_row.get('alert_zero', 0)))
                                qe_note = st.text_area("หมายเหตุ", value=nz(qe_row.get('note')))

                                cur_img = get_item_image(qe_id)
                                if cur_img:
                                    st.image(cur_img, width=150, caption="รูปภาพปัจจุบัน")
                                qe_file = st.file_uploader("เปลี่ยนรูปภาพใหม่ (ถ้ามี)", type=["jpg", "jpeg", "png"], key=f"qe_file_{qe_id}")

                                col_qe1, col_qe2, col_qe3 = st.columns([1, 1, 2])
                                if col_qe1.form_submit_button("💾 บันทึกการแก้ไข", type="primary"):
                                    upd = {"name": qe_name, "category": qe_category, "subcategory": qe_subcat,
                                           "quantity": qe_quantity, "orig_quantity": qe_quantity, "status": qe_status,
                                           "alert_zero": 1 if qe_alert_zero else 0, "note": qe_note}
                                    if qe_file is not None:
                                        upd["image"] = compress_image_to_base64(qe_file)
                                    saved = db.items.update_one(
                                        {"id": qe_id, "name": qe_row.get("name"), "quantity": qe_row.get("quantity"), "status": qe_row.get("status")},
                                        {"$set": upd},
                                    )
                                    if saved.matched_count:
                                        log_audit("ITEM_UPDATE", qe_id, {"name": qe_row.get("name"), "quantity": qe_row.get("quantity"), "status": qe_row.get("status")}, {"name": qe_name, "quantity": qe_quantity, "status": qe_status})
                                        refresh_items(images=qe_file is not None)
                                        close_quick_edit()
                                        done("อัปเดตข้อมูลสำเร็จ!")
                                    else:
                                        st.warning("ข้อมูลอุปกรณ์ถูกแก้โดยผู้ใช้อื่นแล้ว กรุณาปิดหน้าต่างแล้วเปิดใหม่ก่อนบันทึก")
                                if col_qe2.form_submit_button("🗑️ ลบอุปกรณ์นี้", type="secondary"):
                                    deleted = db.items.delete_one({"id": qe_id, "name": qe_row.get("name"), "quantity": qe_row.get("quantity"), "status": qe_row.get("status")})
                                    if deleted.deleted_count:
                                        log_audit("ITEM_DELETE", qe_id, {"name": qe_row.get("name"), "quantity": qe_row.get("quantity"), "status": qe_row.get("status")})
                                        refresh_items(images=True)
                                        close_quick_edit()
                                        done("ลบเรียบร้อยแล้ว!")
                                    else:
                                        st.warning("ข้อมูลอุปกรณ์ถูกแก้โดยผู้ใช้อื่นแล้ว จึงไม่ได้ลบ กรุณารีเฟรชรายการ")
                                if col_qe3.form_submit_button("❌ ปิดหน้าต่าง"):
                                    close_quick_edit()
                                    st.rerun()

            with tab_add_edit:
                sub_a, sub_e, sub_bulk = st.tabs(["➕ เพิ่มอุปกรณ์ใหม่", "✏️ แก้ไข/ลบ รายการ", "🖼️ อัปโหลดรูปภาพแบบกลุ่ม"])
                with sub_a:
                    with st.form("add_item_form_new", clear_on_submit=True):
                        name = st.text_input("ชื่ออุปกรณ์ *")
                        category = st.selectbox("หมวดหมู่หลัก *", ["อุปกรณ์ช่าง", "อุปกรณ์สระว่ายน้ำ"])
                        if category == "อุปกรณ์ช่าง":
                            subcategory = st.selectbox("หมวดหมู่ย่อย *", ["เครื่องมือช่าง", "อุปกรณ์ช่างทั่วไป"])
                        else:
                            subcategory = "เคมีภัณฑ์"
                            st.info("📌 หมวดหมู่ย่อยถูกกำหนดเป็น: **เคมีภัณฑ์** โดยอัตโนมัติ")

                        quantity = st.number_input("จำนวน (ชิ้น)", min_value=1, value=1)
                        status = st.selectbox("สภาพเริ่มต้น", ["ปกติ", "ชำรุด", "สูญหาย", "อุปกรณ์หมด"])
                        alert_zero = st.checkbox("🔔 แจ้งเตือนเมื่อจำนวนเหลือ 0")
                        note = st.text_area("หมายเหตุ")
                        uploaded_file = st.file_uploader("อัปโหลดรูปภาพอุปกรณ์", type=["jpg", "jpeg", "png"])

                        if st.form_submit_button("บันทึกอุปกรณ์ใหม่", type="primary"):
                            if name.strip():
                                new_id = get_next_sequence("items_id")
                                new_img_b64 = compress_image_to_base64(uploaded_file)
                                db.items.insert_one({
                                    "id": new_id, "name": name, "category": category, "subcategory": subcategory,
                                    "quantity": quantity, "orig_quantity": quantity, "status": status,
                                    "alert_zero": 1 if alert_zero else 0, "note": note,
                                    "image": new_img_b64
                                })
                                log_audit("ITEM_CREATE", new_id, after={"name": name, "category": category, "quantity": int(quantity), "status": status})
                                refresh_items(images=uploaded_file is not None)
                                # แจ้ง LINE กลุ่ม: รายละเอียดอุปกรณ์ใหม่ + รูป (ถ้ามี)
                                with st.spinner("กำลังส่งแจ้งเตือนเข้า LINE กลุ่ม..."):
                                    new_line_note = notify_new_item_line(new_id, name.strip(), category, subcategory, quantity,
                                                                         status, note, new_img_b64, alert_zero)
                                done("เพิ่มอุปกรณ์สำเร็จ!" + (new_line_note or " และแจ้ง LINE กลุ่มแล้ว"))
                            else:
                                st.error("กรุณากรอกชื่ออุปกรณ์")

                with sub_e:
                    if not items_df.empty:
                        selected_item_id = st.selectbox("เลือกอุปกรณ์ที่ต้องการแก้ไข", items_df['id'].astype(str) + " - " + items_df['name'])
                        if selected_item_id:
                            item_id_int = int(selected_item_id.split(" - ")[0])
                            current_item = items_df[items_df['id'] == item_id_int].iloc[0]
                            with st.form(f"edit_form_{item_id_int}"):
                                e_name = st.text_input("ชื่ออุปกรณ์", value=current_item['name'])
                                e_category = st.selectbox("หมวดหมู่หลัก", ["อุปกรณ์ช่าง", "อุปกรณ์สระว่ายน้ำ"], index=0 if current_item['category'] == "อุปกรณ์ช่าง" else 1)
                                if e_category == "อุปกรณ์ช่าง":
                                    sub_idx = 0 if current_item['subcategory'] == "เครื่องมือช่าง" else 1
                                    e_subcat = st.selectbox("หมวดหมู่ย่อย", ["เครื่องมือช่าง", "อุปกรณ์ช่างทั่วไป"], index=sub_idx)
                                else:
                                    e_subcat = "เคมีภัณฑ์"
                                e_quantity = st.number_input("จำนวน", min_value=0, value=int(current_item['quantity']))
                                status_list = ["ปกติ", "ชำรุด", "สูญหาย", "ยืม", "อุปกรณ์หมด"]
                                e_status = st.selectbox("สถานะ", status_list, index=status_list.index(current_item['status']) if current_item['status'] in status_list else 0)
                                e_alert_zero = st.checkbox("🔔 แจ้งเตือนเมื่อจำนวนเหลือ 0", value=bool(current_item.get('alert_zero', 0)))
                                e_note = st.text_area("หมายเหตุ", value=nz(current_item['note']))
                                cur_img = get_item_image(item_id_int)
                                if cur_img:
                                    st.image(cur_img, width=150, caption="รูปภาพปัจจุบัน")
                                e_file = st.file_uploader("เปลี่ยนรูปภาพใหม่ (ถ้ามี)", type=["jpg", "jpeg", "png"], key=f"file_{item_id_int}")

                                col_e1, col_e2 = st.columns(2)
                                if col_e1.form_submit_button("บันทึกการแก้ไข", type="primary"):
                                    upd = {"name": e_name, "category": e_category, "subcategory": e_subcat,
                                           "quantity": e_quantity, "orig_quantity": e_quantity, "status": e_status,
                                           "alert_zero": 1 if e_alert_zero else 0, "note": e_note}
                                    if e_file is not None:
                                        upd["image"] = compress_image_to_base64(e_file)
                                    saved = db.items.update_one(
                                        {"id": item_id_int, "name": current_item["name"], "quantity": int(current_item["quantity"]), "status": current_item["status"]},
                                        {"$set": upd},
                                    )
                                    if saved.matched_count:
                                        log_audit("ITEM_UPDATE", item_id_int, {"name": current_item["name"], "quantity": int(current_item["quantity"]), "status": current_item["status"]}, {"name": e_name, "quantity": int(e_quantity), "status": e_status})
                                        refresh_items(images=e_file is not None)
                                        done("อัปเดตข้อมูลสำเร็จ!")
                                    else:
                                        st.warning("ข้อมูลอุปกรณ์ถูกแก้โดยผู้ใช้อื่นแล้ว กรุณารีเฟรชรายการก่อนบันทึก")
                                if col_e2.form_submit_button("ลบอุปกรณ์นี้", type="secondary"):
                                    deleted = db.items.delete_one({"id": item_id_int, "name": current_item["name"], "quantity": int(current_item["quantity"]), "status": current_item["status"]})
                                    if deleted.deleted_count:
                                        log_audit("ITEM_DELETE", item_id_int, {"name": current_item["name"], "quantity": int(current_item["quantity"]), "status": current_item["status"]})
                                        refresh_items(images=True)
                                        done("ลบเรียบร้อยแล้ว!")
                                    else:
                                        st.warning("ข้อมูลอุปกรณ์ถูกแก้โดยผู้ใช้อื่นแล้ว จึงไม่ได้ลบ กรุณารีเฟรชรายการ")

                with sub_bulk:
                    st.markdown("### 📁 อัปโหลดรูปภาพอุปกรณ์แบบกลุ่ม (ตามชื่อไฟล์รหัสอุปกรณ์ เช่น `1.jpg`, `2.png`)")
                    bulk_files = st.file_uploader("เลือกไฟล์รูปภาพทั้งหมด", type=["jpg", "jpeg", "png"], accept_multiple_files=True, key="bulk_img_files")
                    if bulk_files:
                        if st.button("🚀 ยืนยันจับคู่และอัปโหลดรูปภาพเข้าระบบ", type="primary"):
                            valid_ids = set(items_df['id'].tolist()) if not items_df.empty else set()
                            ops = []
                            with st.spinner("กำลังบีบอัดและอัปโหลดรูปภาพ..."):
                                for img_f in bulk_files:
                                    pure_name = img_f.name.rsplit('.', 1)[0]
                                    if pure_name.isdigit() and int(pure_name) in valid_ids:
                                        ops.append(pymongo.operations.UpdateOne(
                                            {"id": int(pure_name)}, {"$set": {"image": compress_image_to_base64(img_f)}}))
                                if ops:
                                    db.items.bulk_write(ops, ordered=False)
                            refresh_items(images=True)
                            done(f"อัปเดตรูปภาพตามชื่อไฟล์สำเร็จทั้งหมด {len(ops)} รายการ!")

            with tab_excel_import:
                st.markdown("### ⚡ โหลดชุดข้อมูลตั้งต้นทั้งหมด (ลำดับใหม่)")
                st.warning(f"การคลิกปุ่มนี้จะล้างข้อมูลอุปกรณ์เดิมและโหลดรายการตั้งต้น {len(DEFAULT_INITIAL_ITEMS)} รายการใหม่ทั้งหมด")
                if st.button("🚀 รีเซ็ตและโหลดอุปกรณ์ทั้งหมดตามรายการตั้งต้น", type="primary"):
                    db.items.delete_many({})
                    db.items.insert_many(build_default_docs())
                    db.counters.update_one({"_id": "items_id"}, {"$set": {"seq": len(DEFAULT_INITIAL_ITEMS)}}, upsert=True)
                    refresh_items(images=True)
                    done("นำเข้าอุปกรณ์และลำดับใหม่สำเร็จ!")

        with admin_inv_tabs[1]:
            st.markdown("#### 🧑‍🔧 ตรวจเช็คสภาพและปรับแก้จำนวนอุปกรณ์โดยแอดมิน")
            adm_cat = st.radio("เลือกหมวดหมู่", ["🔧 หมวดอุปกรณ์ช่าง", "🏊 หมวดอุปกรณ์สระว่ายน้ำ"], horizontal=True, key="adm_insp_cat")
            if adm_cat == "🔧 หมวดอุปกรณ์ช่าง":
                tools_all_df = items_df[items_df['category'] == 'อุปกรณ์ช่าง'] if not items_df.empty else pd.DataFrame()
                if not tools_all_df.empty:
                    render_tool_inspection_list(tools_all_df)
                    if st.button("💾 บันทึกการตรวจเช็ค/ปรับจำนวนอุปกรณ์ช่าง", type="primary", use_container_width=True):
                        adm_reports, adm_err = {}, ""
                        for _, row in tools_all_df.iterrows():
                            rid = int(row['id'])
                            if str(row.get('subcategory', '')) != "อุปกรณ์ช่างทั่วไป":
                                rep_a, err_a = collect_tool_report(rid, row)
                                adm_reports[rid] = rep_a
                                if err_a and not adm_err:
                                    adm_err = err_a
                        if adm_err:
                            st.error(adm_err)
                        else:
                            bulk_ops, summaries, adm_changes, alert_lines, defect_jobs = [], [], [], [], []
                            for _, row in tools_all_df.iterrows():
                                rid = int(row['id'])
                                orig_q = int(row['orig_quantity'])
                                cur_q = int(row['quantity'])
                                item_name = row['name']
                                if rid not in adm_reports:
                                    new_q = int(st.session_state.get(f"gen_q_{rid}", row['quantity']))
                                    bulk_ops.append(pymongo.operations.UpdateOne(
                                        {"id": rid}, {"$set": {"quantity": new_q, "orig_quantity": new_q, "status": "ปกติ"}}
                                    ))
                                    if new_q != cur_q:
                                        summaries.append(f"{item_name}: ปรับสต็อกเหลือ {new_q} ชิ้น")
                                    if new_q < cur_q:
                                        adm_changes.append({"item_id": rid, "name": item_name, "old_qty": cur_q, "new_qty": new_q, "reason": "ปรับสต็อก"})
                                else:
                                    ops_i, summ_i, chg_i, alert_i, job_i = apply_tool_report(rid, item_name, "อุปกรณ์ช่าง", orig_q, cur_q, adm_reports[rid], str(row['status']))
                                    bulk_ops.extend(ops_i)
                                    if summ_i: summaries.append(summ_i)
                                    if chg_i: adm_changes.append(chg_i)
                                    if alert_i: alert_lines.append(alert_i)
                                    if job_i: defect_jobs.append(job_i)
                            if bulk_ops:
                                db.items.bulk_write(bulk_ops, ordered=False)
                            insp_id = get_next_sequence("inspections_id")
                            reporter = f"{st.session_state.username} (Admin)"
                            defect_imgs, img_err = store_defect_records(defect_jobs, reporter, insp_id)
                            save_inspection_once({
                                "id": insp_id,
                                "tech_name": reporter,
                                "category": "อุปกรณ์ช่าง",
                                "inspection_date": get_now_str("%Y-%m-%d %H:%M:%S"),
                                "session_num": 1,
                                "details": "Admin Direct Update | " + (", ".join(summaries) if summaries else "ปกติทุกรายการ"),
                                "changes": adm_changes,
                                "photos": ""
                            })
                            line_note = send_inspection_alert("อุปกรณ์ช่าง", reporter, alert_lines, defect_imgs, img_err)
                            refresh_items()
                            clear_inspection_cache()
                            clear_inspection_widget_state()
                            st.session_state.uploader_version += 1
                            done("บันทึกการปรับแก้สถานะและจำนวนอุปกรณ์ช่างเรียบร้อยแล้ว!" + line_note)
            else:
                pool_all_df = items_df[items_df['category'] == 'อุปกรณ์สระว่ายน้ำ'] if not items_df.empty else pd.DataFrame()
                if not pool_all_df.empty:
                    render_pool_list(pool_all_df)
                    if st.button("💾 บันทึกจำนวนอุปกรณ์สระว่ายน้ำ", type="primary", use_container_width=True):
                        row_map = pool_all_df.set_index('id')
                        adm_pool_reports, adm_pool_err = {}, ""
                        for item_id in pool_all_df['id']:
                            rid = int(item_id)
                            if is_pool_tool_item(row_map.loc[rid, 'name']):
                                rep_p, err_p = collect_tool_report(rid, row_map.loc[rid])
                                adm_pool_reports[rid] = rep_p
                                if err_p and not adm_pool_err:
                                    adm_pool_err = err_p
                        if adm_pool_err:
                            st.error(adm_pool_err)
                        else:
                            bulk_pool_ops, pool_summaries, adm_pool_changes, alert_lines, defect_jobs = [], [], [], [], []
                            for item_id in pool_all_df['id']:
                                rid = int(item_id)
                                name_i = row_map.loc[rid, 'name']
                                old_q = int(row_map.loc[rid, 'quantity'])
                                if rid in adm_pool_reports:
                                    ops_i, summ_i, chg_i, alert_i, job_i = apply_tool_report(
                                        rid, name_i, "อุปกรณ์สระว่ายน้ำ", int(row_map.loc[rid, 'orig_quantity']), old_q, adm_pool_reports[rid], str(row_map.loc[rid, 'status']))
                                    bulk_pool_ops.extend(ops_i)
                                    if summ_i: pool_summaries.append(summ_i)
                                    if chg_i: adm_pool_changes.append(chg_i)
                                    if alert_i: alert_lines.append(alert_i)
                                    if job_i: defect_jobs.append(job_i)
                                    continue
                                q_val = int(st.session_state.get(f"pool_q_{rid}", old_q))
                                if q_val != old_q:
                                    bulk_pool_ops.append(pymongo.operations.UpdateOne({"id": rid}, {"$set": {"quantity": q_val, "orig_quantity": q_val}}))
                                    pool_summaries.append(f"{name_i}: ปรับจาก {old_q} เหลือ {q_val}")
                                    if q_val < old_q:
                                        adm_pool_changes.append({"item_id": rid, "name": name_i, "old_qty": old_q, "new_qty": q_val, "reason": "ปรับจำนวน"})
                            if bulk_pool_ops:
                                db.items.bulk_write(bulk_pool_ops, ordered=False)
                            insp_id = get_next_sequence("inspections_id")
                            reporter = f"{st.session_state.username} (Admin)"
                            defect_imgs, img_err = store_defect_records(defect_jobs, reporter, insp_id)
                            save_inspection_once({
                                "id": insp_id,
                                "tech_name": reporter,
                                "category": "อุปกรณ์สระว่ายน้ำ",
                                "inspection_date": get_now_str("%Y-%m-%d %H:%M:%S"),
                                "session_num": 1,
                                "details": "Admin Pool Update | " + (", ".join(pool_summaries) if pool_summaries else "ไม่มีการเปลี่ยนจำนวน"),
                                "changes": adm_pool_changes,
                                "photos": ""
                            })
                            line_note = send_inspection_alert("อุปกรณ์สระว่ายน้ำ", reporter, alert_lines, defect_imgs, img_err)
                            refresh_items()
                            clear_inspection_cache()
                            clear_inspection_widget_state()
                            st.session_state.uploader_version += 1
                            done("อัปเดตอุปกรณ์สระว่ายน้ำเรียบร้อยแล้ว!" + line_note)

        with admin_inv_tabs[5]:
            render_defective_registry(True, ctx_key="inv_tab26")

        with admin_inv_tabs[2]:
            st.subheader("📊 รายงานการตรวจเช็คสภาพอุปกรณ์")
            report_type = st.radio("เลือกมุมมองรายงาน", ["รายวัน (Daily)", "รายสัปดาห์ (Weekly)", "รายเดือน (Monthly)", "รายปี (Yearly)", "ประวัติทั้งหมด"], horizontal=True)
            inspections_df = pd.DataFrame(get_inspections_list())

            if not inspections_df.empty:
                inspections_df['inspection_date'] = pd.to_datetime(inspections_df['inspection_date'])
                now_dt = get_now_th()
                if report_type == "รายวัน (Daily)":
                    target_date = st.date_input("เลือกวันที่", value=now_dt.date())
                    filtered_insp = inspections_df[inspections_df['inspection_date'].dt.date == target_date]
                elif report_type == "รายสัปดาห์ (Weekly)":
                    # เลือกวันใดก็ได้ในสัปดาห์ แล้วคำนวณช่วง จันทร์-อาทิตย์ ให้อัตโนมัติ
                    week_pick = st.date_input("เลือกวันใดก็ได้ในสัปดาห์ที่ต้องการ", value=now_dt.date(), key="rep_week_pick")
                    week_start = week_pick - timedelta(days=week_pick.weekday())
                    week_end = week_start + timedelta(days=6)
                    st.caption(f"📅 ช่วงสัปดาห์: {week_start.strftime('%d/%m/%Y')} (จันทร์) – {week_end.strftime('%d/%m/%Y')} (อาทิตย์)")
                    _insp_day = inspections_df['inspection_date'].dt.date
                    filtered_insp = inspections_df[(_insp_day >= week_start) & (_insp_day <= week_end)]
                elif report_type == "รายเดือน (Monthly)":
                    col_m1, col_m2 = st.columns(2)
                    selected_month = col_m1.selectbox("เดือน", list(range(1, 13)), index=now_dt.month - 1)
                    selected_year = col_m2.number_input("ปี (ค.ศ.)", value=now_dt.year)
                    filtered_insp = inspections_df[(inspections_df['inspection_date'].dt.month == selected_month) & (inspections_df['inspection_date'].dt.year == selected_year)]
                elif report_type == "รายปี (Yearly)":
                    selected_year = st.number_input("ปี ค.ศ.", value=now_dt.year)
                    filtered_insp = inspections_df[inspections_df['inspection_date'].dt.year == selected_year]
                else:
                    filtered_insp = inspections_df

                display_insp = filtered_insp.copy()
                display_insp['tech_display_name'] = display_insp['tech_name'].map(lambda n: get_display_name(str(n)[:-8]) + ' (Admin)' if str(n).endswith(' (Admin)') else get_display_name(n))
                st.dataframe(
                    display_insp[['id', 'tech_display_name', 'category', 'inspection_date', 'session_num', 'details']],
                    use_container_width=True, hide_index=True,
                    column_config={
                        "id": st.column_config.NumberColumn("รหัส", width="small"),
                        "tech_display_name": "ผู้ตรวจ", "category": "หมวดหมู่",
                        "inspection_date": st.column_config.DatetimeColumn("วันที่ตรวจ", format="DD/MM/YYYY HH:mm"),
                        "session_num": st.column_config.NumberColumn("รอบ", width="small"),
                        "details": st.column_config.TextColumn("รายละเอียด", width="large"),
                    }
                )

                st.markdown("---")
                st.markdown("#### 📸 ดูรายละเอียดและรูปถ่ายหน้างานของการตรวจเช็ค")
                for _, row in display_insp.head(30).iterrows():
                    date_str_show = row['inspection_date'].strftime("%Y-%m-%d %H:%M:%S")
                    with st.expander(f"📌 {date_str_show} | ผู้ตรวจ: {row['tech_display_name']} | หมวด: {row['category']} (รอบที่ {row['session_num']})"):
                        st.write(f"📝 **รายละเอียดการตรวจ:** {row['details']}")
                        if st.checkbox("🖼️ โหลดรูปถ่าย", key=f"load_photos_{row['id']}"):
                            photo_imgs = get_inspection_photos(int(row['id']))
                            if photo_imgs:
                                cols_p = st.columns(min(len(photo_imgs), 4))
                                for idx, p_img in enumerate(photo_imgs):
                                    cols_p[idx % 4].image(p_img, caption=f"รูปที่ {idx + 1}", use_container_width=True)
                            else:
                                st.info("*(ไม่ได้อัปโหลดรูปถ่ายรวม)*")
            else:
                st.info("ยังไม่มีประวัติการตรวจเช็คในระบบ")

        with admin_inv_tabs[3]:
            st.subheader("📥 จัดการคำขอเพิ่มอุปกรณ์เข้าคลัง")
            sub_req_pending, sub_req_history = st.tabs(["📥 คำขอที่รออนุมัติ", "📜 ประวัติการอนุมัติคำขอ"])
            with sub_req_pending:
                current_qty_map = dict(zip(items_df['id'], items_df['quantity'])) if not items_df.empty else {}
                if pending_reqs_all:
                    for req in pending_reqs_all:
                        item_name = item_name_map.get(req["item_id"], "Unknown")
                        current_stock = current_qty_map.get(req["item_id"], 0)
                        with st.container():
                            st.write(f"🆔 **รหัสคำขอ:** #{req['id']} | 👤 **ผู้ขอเพิ่ม:** {get_display_name(req['tech_name'])} | 📅 **วันที่ขอ:** {req['request_date']}")
                            st.write(f"📦 **อุปกรณ์:** {item_name} | **จำนวนที่ขอเพิ่ม:** +{req['quantity']} ชิ้น (คงเหลือปัจจุบัน: {current_stock})")
                            st.write(f"📝 **หมายเหตุ/เหตุผล:** {req['note']}")
                            col_app1, col_app2 = st.columns(2)
                            if col_app1.button("✅ อนุมัติ (เพิ่มจำนวนเข้าคลัง)", key=f"approve_{req['id']}", type="primary"):
                                try:
                                    with db.client.start_session() as mongo_session:
                                        with mongo_session.start_transaction():
                                            res = db.requisition_requests.update_one(
                                                {"id": req['id'], "status": "รออนุมัติ"},
                                                {"$set": {"status": "อนุมัติ", "approval_date": get_now_str()}},
                                                session=mongo_session,
                                            )
                                            if not res.modified_count:
                                                raise ValueError("คำขอนี้ถูกดำเนินการไปแล้ว กรุณารีเฟรชรายการ")
                                            stock_added = db.items.update_one(
                                                {"id": req['item_id']},
                                                {"$inc": {"quantity": int(req['quantity']), "orig_quantity": int(req['quantity'])}, "$set": {"status": "ปกติ"}},
                                                session=mongo_session,
                                            )
                                            if not stock_added.matched_count:
                                                raise ValueError("ไม่พบอุปกรณ์ในคลัง ระบบยกเลิกการอนุมัติแล้ว")
                                    log_audit("REQUISITION_APPROVE", req["id"], before={"status": "รออนุมัติ", "quantity": current_stock}, after={"status": "อนุมัติ", "quantity": current_stock + int(req["quantity"])})
                                    refresh_items()
                                    clear_req_cache()
                                    req_line_note = send_inspection_alert(
                                        "", st.session_state.username,
                                        [f"📥 อนุมัติคำขอเพิ่มอุปกรณ์เข้าคลังแล้ว\nคำขอ #{req['id']}\nอุปกรณ์: {item_name}\nจำนวนที่เพิ่ม: {int(req['quantity'])} ชิ้น\nผู้ขอ: {get_display_name(req['tech_name'])}\nคงเหลือใหม่: {current_stock + int(req['quantity'])} ชิ้น"],
                                        title="✅ อนุมัติคำขอเพิ่มอุปกรณ์"
                                    )
                                    done(f"อนุมัติคำขอ #{req['id']} เรียบร้อยแล้ว" + req_line_note)
                                except ValueError as e:
                                    st.warning(str(e))
                                except Exception as e:
                                    st.error(f"อนุมัติคำขอไม่สำเร็จ ระบบยกเลิกการเปลี่ยนแปลงแล้ว: {e}")
                            if col_app2.button("❌ ไม่อนุมัติ", key=f"reject_{req['id']}"):
                                rejected = db.requisition_requests.update_one(
                                    {"id": req['id'], "status": "รออนุมัติ"},
                                    {"$set": {"status": "ไม่อนุมัติ", "approval_date": get_now_str()}})
                                if rejected.modified_count:
                                    log_audit("REQUISITION_REJECT", req["id"], before={"status": "รออนุมัติ"}, after={"status": "ไม่อนุมัติ"})
                                    clear_req_cache()
                                    done(f"ปฏิเสธคำขอ #{req['id']} เรียบร้อยแล้ว", icon="⚠️")
                                else:
                                    st.warning("คำขอนี้ถูกดำเนินการไปแล้ว กรุณารีเฟรชรายการ")
                            st.markdown("---")
                else:
                    st.info("ไม่มีคำขอเพิ่มอุปกรณ์ที่รอการอนุมัติในขณะนี้")

            with sub_req_history:
                render_req_history_table()

        with admin_inv_tabs[4]:
            render_borrow_return_system()

    # -----------------------------------------------------------------
    # MODULE 3: ESP8266 SMART DRAWER SERVO CONTROL
    # -----------------------------------------------------------------
    elif selected_admin_module.startswith("🗄️ 4."):
        st.subheader("🗄️ ระบบควบคุมลิ้นชักอัจฉริยะ (ESP8266 Servo Controller)")
        st.caption(f"เชื่อมโยงกับบอร์ด ESP8266 (Pin D4 / GPIO2) · Command Topic: `{cfg_iot['topic_servo_cmd']}` · Status Topic: `{cfg_iot['topic_servo_status']}`")

        s_col1, s_col2 = st.columns([1.5, 1])
        with s_col1:
            render_drawer_vault()

        with s_col2:
            render_drawer_status()

            b_up, b_down = st.columns(2)
            if is_drawer_restricted():
                st.caption("🌙 ช่วง 17:00–08:00 น. การเปิดลิ้นชักต้องใส่รหัสผ่านแอดมินทุกครั้ง")
            if b_up.button("🔓 สั่งเปิดลิ้นชัก (OPEN)", type="primary", use_container_width=True):
                if request_servo_open("drawer"):
                    done("ส่งคำสั่ง OPEN (หมุนเซอร์โวไปที่ 0°) เรียบร้อยแล้ว!")

            if b_down.button("🔒 สั่งล็อก/ปิดลิ้นชัก (LOCK)", use_container_width=True):
                iot_mgr.publish(cfg_iot["topic_servo_cmd"], "DOWN")
                log_audit("IOT_COMMAND", "MQTT", detail="Publish command requested")
                db.iot_logs.insert_one({
                    "datetime": get_now_str(), "system": "SERVO",
                    "location": "Admin Remote", "status": "DOWN",
                    "raw": f"Admin {st.session_state.username} sent DOWN"
                })
                st.session_state["servo_cmd"] = {"target": "DOWN", "ts": time.time()}
                done("ส่งคำสั่ง LOCK (หมุนเซอร์โวไปที่ 180°) เรียบร้อยแล้ว!")

            st.caption("💡 กดสั่งงานแล้วตู้เซฟจะเล่นลำดับ เซอร์โวหมุน → ปลดสลัก → ประตูเปิด/ปิด ทันที และขึ้น 'รอบอร์ดยืนยัน' จนกว่า ESP8266 ตอบกลับ (สถานะจริงอัปเดตเองทุก 10 วินาที)")

        st.markdown("#### 📜 ประวัติการสั่งงานและสถานะตอบกลับจาก ESP8266")
        render_servo_logs()

    # -----------------------------------------------------------------
    # MODULE 4: WATER LEVEL & PUMP ALARM
    # -----------------------------------------------------------------
    elif selected_admin_module.startswith("💧 5."):
        water_tab1, water_tab2 = st.tabs(["💧 ระบบตรวจจับระดับน้ำและปั๊มน้ำ", "⚡ กระแสปั๊มน้ำ 12 ตัว"])
        with water_tab1:
            st.subheader("💧 ระบบตรวจจับระดับน้ำและปั๊มน้ำ (Water Level & Pump Alarm System)")
            st.caption(f"เชื่อมโยงกับ NodeMCU Server & จอ TFT · Topic: `{cfg_iot['topic_water']}`, `Water alarm/status/#` "
                       f"และ `{WATER_DIAG_TOPIC_PREFIX}#` / `{WATER_RSSI_TOPIC_PREFIX}#` พร้อมแจ้งเตือนเข้ากลุ่ม LINE OA")

            pump_meta = [
                ("A", "Transferpump A", "อาคาร A ห้องปั๊มน้ำ"),
                ("B", "Transferpump B", "อาคาร B ห้องปั๊มน้ำ"),
                ("C", "Transferpump C", "อาคาร C ห้องปั๊มน้ำ"),
                ("D", "Transferpump D", "อาคาร D ห้องปั๊มน้ำ"),
                ("UNDERGROUND", "Pool Ug Pump", "ห้องปั๊มสระว่ายน้ำใต้ดิน"),
            ]
            render_water_pump_cards(iot_mgr, pump_meta)

            w_act1, w_act2, w_act3 = st.columns([1.2, 1.2, 1.6])
            with w_act1:  # combo เลือกปั๊ม (ซ่อนหัวข้อ ให้อยู่แนวเดียวกับปุ่ม)
                sim_pump = st.selectbox("จำลอง/ส่งสถานะปั๊ม", label_visibility="collapsed", options=[
                    "TransferpumpA Normal", "TransferpumpA Alarm",
                    "TransferpumpB Normal", "TransferpumpB Alarm",
                    "TransferpumpC Normal", "TransferpumpC Alarm",
                    "TransferpumpD Normal", "TransferpumpD Alarm",
                    "Underground pump Normal", "Underground pump Alarm"
                ])
            if w_act2.button("📡 ส่งคำสั่ง CheckClients (ตรวจสอบสถานะออนไลน์)", type="primary", use_container_width=True):
                iot_mgr.publish(cfg_iot["topic_check_clients"], "CheckClients")
                log_audit("IOT_COMMAND", "MQTT", detail="Publish command requested")
                iot_mgr.publish(cfg_iot["topic_water"], "CheckClients")
                log_audit("IOT_COMMAND", "MQTT", detail="Publish command requested")
                done("ส่งคำสั่ง CheckClients ไปยัง MQTT แล้ว")

            if w_act3.button("🚀 ส่งสถานะเข้า MQTT & แจ้งเตือน LINE OA", use_container_width=True):
                iot_mgr.publish(cfg_iot["topic_water"], sim_pump)
                log_audit("IOT_COMMAND", "MQTT", detail="Publish command requested")
                line_msg_map = {
                    "TransferpumpA Alarm": "Flood Alert⚠️ : อาคารA ห้องปั้มน้ำผิดปกติ❌",
                    "TransferpumpA Normal": "อาคารA ห้องปั้มน้ำสถานะ : ปกติ✅",
                    "TransferpumpB Alarm": "Flood Alert⚠️ : อาคารB ห้องปั้มน้ำผิดปกติ❌",
                    "TransferpumpB Normal": "อาคารB ห้องปั้มน้ำสถานะ : ปกติ✅",
                    "TransferpumpC Alarm": "Flood Alert⚠️ : อาคารC ห้องปั้มน้ำผิดปกติ❌",
                    "TransferpumpC Normal": "อาคารC ห้องปั้มน้ำสถานะ : ปกติ✅",
                    "TransferpumpD Alarm": "Flood Alert⚠️ : อาคารD ห้องปั้มน้ำผิดปกติ❌",
                    "TransferpumpD Normal": "อาคารD ห้องปั้มน้ำสถานะ : ปกติ✅",
                    "Underground pump Alarm": "Flood Alert⚠️ : ห้องปั้มสระว่ายน้ำใต้ดินผิดปกติ❌",
                    "Underground pump Normal": "ห้องปั้มสระว่ายน้ำใต้ดิน สถานะ : ปกติ✅",
                }
                ok_l, info_l = send_line_push(line_msg_map.get(sim_pump, sim_pump))
                done(f"ส่ง MQTT '{sim_pump}' แล้ว (LINE Push: {info_l})")

            render_water_diag_history(pump_meta)

            st.markdown("---")
            st.markdown("#### 📊 สถิติและประวัติการแจ้งเตือนระดับน้ำ (Water Alarm Incident Analytics)")
            water_logs = get_iot_logs(("WATER",), 5000, ("datetime", "location", "status"))
            w_df = pd.DataFrame(water_logs)

            render_alarm_dashboard("water", w_df)

            with st.expander("📂 นำเข้าไฟล์ `log.csv` จากการ์ด SD ของบอร์ด ESP32-TFT"):
                up_w_csv = st.file_uploader("เลือกไฟล์ log.csv (คอลัมน์ DateTime, Location, Status)", type=["csv"], key="up_water_csv")
                if up_w_csv is not None and st.button("📥 บันทึกข้อมูลจาก log.csv ลงฐานข้อมูล", key="btn_imp_w"):
                    csv_df = pd.read_csv(up_w_csv)
                    ins = []
                    for _, r in csv_df.iterrows():
                        ins.append({
                            "datetime": str(r.get("DateTime", get_now_str())),
                            "system": "WATER",
                            "location": str(r.get("Location", "A")).strip().upper(),
                            "status": str(r.get("Status", "NORMAL")).strip().upper(),
                            "raw": "Imported from SD log.csv"
                        })
                    if ins:
                        db.iot_logs.insert_many(ins)
                        _iot_logs_hist.clear()  # ให้กราฟสถิติเห็นข้อมูลที่นำเข้าทันที
                    done(f"นำเข้าข้อมูลประวัติระดับน้ำ {len(ins)} รายการสำเร็จ!")

        with water_tab2:
            render_pump_ct_dashboard()

    # -----------------------------------------------------------------
    # MODULE 5: FIRE ALARM & RELAY RESET
    # -----------------------------------------------------------------
    elif selected_admin_module.startswith("🚨 6."):
        st.subheader("🚨 ระบบแจ้งเตือนอัคคีภัยและรีเซ็ตรีเลย์ (Fire Alarm & Remote Relay Control)")
        st.caption(f"เชื่อมโยงกับบอร์ด ESP32 Fire Alarm (PCF8574 I2C 7 โมดูล `0x20-0x26`) · Alarm Topic: `{cfg_iot['topic_fire']}` · Relay Reset Topic: `{cfg_iot['topic_fire_relay']}`")

        f_top1, f_top2 = st.columns([2, 1])
        with f_top1:
            render_fire_main_status()

        with f_top2:
            st.markdown("#### ⚡ ควบคุมรีเลย์ตู้ไฟ (Remote Reset)")
            if st.button("⚡ สั่ง RESET RELAY อาราม (MQTT 'reset')", type="primary", use_container_width=True):
                iot_mgr.publish(cfg_iot["topic_fire_relay"], "reset")
                log_audit("IOT_COMMAND", "MQTT", detail="Publish command requested")
                iot_mgr.handle_message(cfg_iot["topic_fire"], "RESET CLEAR")
                done("ส่งคำสั่ง 'reset' ไปยังหัวข้อ nodemcu/control/relay เรียบร้อยแล้ว!")

            if st.button("🔔 ทดสอบส่งแจ้งเตือนสถานะปกติเข้า LINE OA", use_container_width=True):
                ok_l, info_l = send_line_push("✅ ALARM CLEAR! สถานะปกติ (ทดสอบจากระบบ Admin Portal)")
                done(f"ส่งข้อความเข้ากลุ่ม LINE แล้ว ({info_l})")

        render_fire_zones()

        with st.expander("🧪 จำลองการเกิดเหตุเพลิงไหม้รายโซน (สำหรับทดสอบระบบและแจ้งเตือน LINE OA)"):
            sim_c1, sim_c2, sim_c3 = st.columns([1.2, 1.2, 1])
            sim_bldg = sim_c1.selectbox("เลือกอาคาร / สถานที่", [
                "อาคาร A ชั้น 1 โซน 1", "อาคาร A ชั้น 4 โซน 2",
                "อาคาร B ชั้น 2 โซน 1", "อาคาร C ชั้น 5 โซน 3",
                "อาคาร D ชั้น 3 โซน 1", "สถานที่: สโมสร",
                "สถานที่: ห้องสมุด", "สถานที่: A-ST1", "ตรวจพบสัญญาณอาราม (ไม่ระบุโซน)"
            ])
            send_to_line_too = sim_c2.checkbox("ส่งแจ้งเตือนเข้ากลุ่ม LINE OA ด้วย", value=False)
            if sim_c3.button("🚨 ส่งสัญญาณทดสอบ Fire Alarm", type="primary", use_container_width=True):
                alert_msg = f"🚨 ALARM ALERT!\n- {sim_bldg}"
                iot_mgr.publish(cfg_iot["topic_fire"], alert_msg)
                log_audit("IOT_COMMAND", "MQTT", detail="Publish command requested")
                if send_to_line_too:
                    send_line_push(alert_msg)
                done(f"จำลองสัญญาณเตือนภัย: {sim_bldg}")

        st.markdown("---")
        st.markdown("#### 📊 สถิติและประวัติสัญญาณแจ้งเตือนอัคคีภัย (Fire Alarm Incident Analytics)")
        fire_logs = get_iot_logs(("FIRE",), 5000, ("datetime", "location", "status"))
        f_df = pd.DataFrame(fire_logs)

        with st.expander("📂 นำเข้าไฟล์ `fire_log.csv` จากการ์ด SD"):
            up_f_csv = st.file_uploader("เลือกไฟล์ fire_log.csv (คอลัมน์ DateTime, Location, Status)", type=["csv"], key="up_fire_csv")
            if up_f_csv is not None and st.button("📥 บันทึกข้อมูลจาก fire_log.csv ลงฐานข้อมูล", key="btn_imp_f"):
                csv_df = pd.read_csv(up_f_csv)
                ins = []
                for _, r in csv_df.iterrows():
                    ins.append({
                        "datetime": str(r.get("DateTime", get_now_str())),
                        "system": "FIRE",
                        "location": str(r.get("Location", "-")).strip(),
                        "status": str(r.get("Status", "CLEAR")).strip().upper(),
                        "raw": "Imported from SD fire_log.csv"
                    })
                if ins:
                    db.iot_logs.insert_many(ins)
                    _iot_logs_hist.clear()  # ให้กราฟสถิติเห็นข้อมูลที่นำเข้าทันที
                done(f"นำเข้าข้อมูลประวัติอัคคีภัย {len(ins)} รายการสำเร็จ!")

        render_alarm_dashboard("fire", f_df)

    # -----------------------------------------------------------------
    # MODULE 6: SOLAR MONITOR (Google Sheets)
    # -----------------------------------------------------------------
    elif selected_admin_module.startswith("☀️ 7."):
        st.subheader("☀️ ระบบมอนิเตอร์โซลาร์เซลล์ (ข้อมูลจาก Google Sheets)")
        solar_df, solar_err = get_solar_sheet_df()  # ข้อมูลจากชีต Solar_Data_Log (ใช้ทั้งการ์ดด้านบนและแดชบอร์ดด้านล่าง)

        if st.button("🔄 โหลดข้อมูลจากชีตใหม่", type="primary", key="solar_top_reload"):
            load_solar_sheet.clear()
            st.rerun()

        def _fmt(v, nd=0, unit=""):
            """จัดรูปแบบตัวเลขจากชีต: ช่องว่าง/NaN แสดงเป็น -"""
            try:
                if v is None or pd.isna(v):
                    return "-"
                return f"{float(v):.{nd}f}{unit}"
            except (TypeError, ValueError):
                return "-"

        if solar_df is not None and not solar_df.empty:
            _sl = solar_df.iloc[-1]
            _age = solar_age_seconds(_sl["dt"].strftime("%Y-%m-%d %H:%M:%S"))
            if _age is not None and _age > 900:
                st.warning(f"⏱️ ข้อมูลล่าสุดในชีตเก่า ({fmt_age_th(_age)}ที่แล้ว · บันทึกเมื่อ {_sl['dt'].strftime('%d/%m/%Y %H:%M:%S')}) ตรวจสอบว่าอุปกรณ์บันทึกข้อมูลลงชีตอยู่")
            else:
                _temp_txt = f" · อุณหภูมิอินเวอร์เตอร์: **{_fmt(_sl.get('temp'), 1)} °C**" if "temp" in solar_df.columns else ""
                st.info(f"📡 ข้อมูลล่าสุดในชีตเมื่อ: **{_sl['dt'].strftime('%d/%m/%Y %H:%M:%S')}**{_temp_txt}")
            _status_txt = str(_sl.get("status", "-")) if "status" in solar_df.columns else "-"
            _load_pct = _fmt(_sl.get("load_pct"), 1, "%") if "load_pct" in solar_df.columns else "-"
            _grid_txt = _fmt(_sl.get("grid"), 0, " W") if "grid" in solar_df.columns else "-"
            st.markdown(f"""
            <div class="kpi-grid">
              <div class="glass-kpi">
                <div class="top"><span class="lbl">BATTERY (SOC & VOLTAGE)</span><span class="ic-badge">🔋</span></div>
                <div class="val">{_fmt(_sl['soc'])}% <span style="font-size:1rem; color:#94A3B8;">({_fmt(_sl['vbat'], 1)} V)</span></div>
                <div class="sub">สถานะแบตเตอรี่: <b>{esc(_status_txt)}</b></div>
              </div>
              <div class="glass-kpi">
                <div class="top"><span class="lbl">SOLAR (PV INPUT)</span><span class="ic-badge">☀️</span></div>
                <div class="val">{_fmt(_sl['pv'])} W</div>
                <div class="sub">กระแส PV: <b>{_fmt(_sl['pvi'], 1)} A</b></div>
              </div>
              <div class="glass-kpi">
                <div class="top"><span class="lbl">AC LOAD (OUTPUT)</span><span class="ic-badge">🏠</span></div>
                <div class="val">{_fmt(_sl['load'])} W</div>
                <div class="sub">สัดส่วนโหลดใช้งาน: <b>{_load_pct}</b></div>
              </div>
              <div class="glass-kpi">
                <div class="top"><span class="lbl">GRID IN (AC INPUT)</span><span class="ic-badge">⚡</span></div>
                <div class="val">{_grid_txt}</div>
                <div class="sub">ข้อมูลจากแถวล่าสุดของชีต</div>
              </div>
            </div>
            """, unsafe_allow_html=True)
        else:
            st.info("💡 ยังไม่มีข้อมูลจากชีต ตรวจสอบการตั้งค่าแหล่งข้อมูลด้านล่าง")

        st.markdown("---")
        st.markdown("#### ⚡ วิเคราะห์พลังงานโซลาร์เซลล์จาก Google Sheets (Solar_Data_Log)")
        with st.expander("⚙️ แหล่งข้อมูล Google Sheets", expanded=False):
            sh_c1, sh_c2, sh_c3 = st.columns([3, 1, 1.4])
            solar_sheet_id = sh_c1.text_input("Sheet ID", value=SOLAR_SHEET_ID_DEFAULT, key="solar_sheet_id")
            solar_gid = sh_c2.text_input("GID (แท็บ)", value=SOLAR_SHEET_GID_DEFAULT, key="solar_sheet_gid")
            solar_date_order = sh_c3.selectbox("รูปแบบวันที่ในชีต", ["auto", "dmy", "mdy"], key="solar_date_order",
                                               format_func=lambda v: {"auto": "อัตโนมัติ (เดาให้)", "dmy": "วัน/เดือน/ปี", "mdy": "เดือน/วัน/ปี"}[v])
            if st.button("🔄 โหลดข้อมูลจากชีตใหม่", key="solar_sheet_reload"):
                load_solar_sheet.clear()
            solar_upload = st.file_uploader("หรืออัปโหลดไฟล์ CSV ที่ดาวน์โหลดจากชีตเอง (ใช้เมื่อดึงจากชีตตรงๆ ไม่ได้)", type=["csv"], key="solar_csv_upload")
        if solar_df is None:
            st.warning(f"⚠️ ดึงข้อมูลจากชีตไม่สำเร็จ: {solar_err}")
        else:
            render_solar_dashboard(solar_df)

    # -----------------------------------------------------------------
    # MODULE 8: SYSTEM SETTINGS, IOT CREDENTIALS & TECH ACCOUNTS
    # -----------------------------------------------------------------
    elif selected_admin_module.startswith("⚙️ 8."):
        st.subheader("⚙️ ตั้งค่าระบบ, เครือข่ายฮาร์ดแวร์ IoT และบัญชีช่าง")
        set_tab1, set_tab2, set_tab3, set_tab4, set_tab5, set_tab6, set_tab7 = st.tabs([
            "🔧 8.1 เกณฑ์แจ้งเตือน & โควต้าตรวจประจำวัน",
            "👷 8.2 จัดการบัญชีช่าง",
            "📡 8.3 ตั้งค่า IoT",
            "🖥️ 8.4 MQTT Live",
            "📜 8.5 History Log",
            "🗄️ 8.6 สำรอง/กู้คืนข้อมูล",
            "⚡ 8.7 เบรกเกอร์ไฟฟ้า"
        ])

        with set_tab7:
            render_breaker_tab()

        with set_tab1:
            col_s1, col_s2 = st.columns(2)
            with col_s1:
                st.markdown("#### ⚠️ ตั้งค่าเกณฑ์แจ้งเตือนอุปกรณ์ทั่วไปใกล้หมด")
                with st.form("low_stock_setting_form"):
                    new_threshold = st.number_input("แจ้งเตือนเมื่อจำนวนน้อยกว่าหรือเท่ากับ (ชิ้น)", min_value=0, value=low_stock_limit)
                    if st.form_submit_button("บันทึกค่าเกณฑ์การแจ้งเตือน", type="primary"):
                        set_settings_val('low_stock_threshold', new_threshold)
                        done("บันทึกค่าการแจ้งเตือนสำเร็จ!")
            with col_s2:
                st.markdown("#### 🔄 ตั้งค่าและเพิ่มโควต้าการตรวจเช็คประจำวัน (นับรวมทุกคน)")
                current_base_quota = int(get_settings_val('global_daily_quota', '3'))
                with st.form("global_quota_form"):
                    new_base_quota = st.number_input("กำหนดโควต้ารอบตรวจมาตรฐานต่อวัน (รอบ)", min_value=1, value=current_base_quota)
                    reset_date = st.date_input("เลือกวันที่ต้องการเพิ่มรอบตรวจพิเศษ", value=get_now_th().date())
                    date_str = reset_date.strftime("%Y-%m-%d")
                    current_extra = int(get_settings_val(f"extra_quota_{date_str}", '0'))
                    add_more_quota = st.number_input("ระบุจำนวนรอบพิเศษสำหรับวันนี้", min_value=0, value=current_extra)
                    if st.form_submit_button("บันทึกการตั้งค่าโควต้า", type="primary"):
                        set_settings_val('global_daily_quota', new_base_quota)
                        set_settings_val(f"extra_quota_{date_str}", add_more_quota)
                        done("บันทึกการตั้งค่าโควต้าเรียบร้อยแล้ว!")

                st.markdown("#### ⏱️ เตือนคำขอที่รออนุมัตินาน")
                with st.form("pending_request_alert_form"):
                    new_pending_alert_hours = st.number_input(
                        "แจ้งเตือนเมื่อรอเกิน (ชั่วโมง)", min_value=1,
                        value=pending_req_alert_hours, step=1,
                    )
                    if st.form_submit_button("บันทึกเวลาแจ้งเตือน"):
                        set_settings_val("pending_req_alert_hours", new_pending_alert_hours)
                        done("บันทึกเวลาการแจ้งเตือนคำขอแล้ว")

            st.markdown("#### 🎚️ เกณฑ์แจ้งเตือนสต็อกรายอุปกรณ์")
            st.caption("เว้นเกณฑ์ว่างเพื่อใช้ค่าเกณฑ์รวมของระบบ · กำหนด 0 เพื่อแจ้งเตือนเมื่อหมดเท่านั้น")
            if not items_df.empty:
                stock_alert_editor_df = items_df[["id", "name", "category", "quantity"]].copy()
                stock_alert_editor_df["เกณฑ์แจ้งเตือน"] = (
                    items_df["alert_threshold"] if "alert_threshold" in items_df.columns else None
                )
                with st.form("per_item_stock_alert_form"):
                    edited_alert_thresholds = st.data_editor(
                        stock_alert_editor_df,
                        use_container_width=True,
                        hide_index=True,
                        disabled=["id", "name", "category", "quantity"],
                        key="per_item_stock_alert_editor",
                        column_config={
                            "id": st.column_config.NumberColumn("รหัส"),
                            "quantity": st.column_config.NumberColumn("คงเหลือ"),
                            "เกณฑ์แจ้งเตือน": st.column_config.NumberColumn(
                                "เกณฑ์แจ้งเตือน",
                                min_value=0,
                                step=1,
                                format="%d",
                                help="ปล่อยว่างเพื่อใช้เกณฑ์รวมของระบบ",
                            ),
                        },
                    )
                    if st.form_submit_button("บันทึกเกณฑ์รายอุปกรณ์", type="primary"):
                        for _, alert_row in edited_alert_thresholds.iterrows():
                            threshold_value = alert_row.get("เกณฑ์แจ้งเตือน")
                            if pd.isna(threshold_value):
                                db.items.update_one({"id": int(alert_row["id"])}, {"$unset": {"alert_threshold": ""}})
                            else:
                                db.items.update_one(
                                    {"id": int(alert_row["id"])},
                                    {"$set": {"alert_threshold": int(threshold_value)}},
                                )
                        refresh_items()
                        log_audit("STOCK_ALERT_THRESHOLDS_UPDATE", "items", detail="Updated per-item stock alert thresholds")
                        done("บันทึกเกณฑ์แจ้งเตือนรายอุปกรณ์เรียบร้อยแล้ว")

        with set_tab2:
            st.markdown("#### 🪪 ตั้งชื่อแสดงผลบัญชีผู้ใช้")
            profile_users = [d.get("username", "") for d in db.tech_users.find({}, {"username": 1, "_id": 0})]
            profile_roles = {u: "ช่าง" for u in profile_users}
            try:
                profile_admin_user = str(st.secrets["admin"]["username"])
                if profile_admin_user:
                    profile_users.insert(0, profile_admin_user)
                    profile_roles[profile_admin_user] = "ผู้ดูแลระบบ"
            except Exception:
                pass
            profile_users = list(dict.fromkeys([u for u in profile_users if u]))
            profile_map = {d["username"]: d.get("display_name", "") for d in db.user_profiles.find({}, {"_id": 0, "username": 1, "display_name": 1})}
            editor_rows = [{"Username": u, "ประเภทบัญชี": profile_roles.get(u, "ช่าง"), "ชื่อแสดงผล": profile_map.get(u, "")} for u in profile_users]
            editor_key = f"user_profiles_editor_{st.session_state.get('profile_editor_ver', 0)}"
            edited_profiles = st.data_editor(
                pd.DataFrame(editor_rows),
                use_container_width=True,
                hide_index=True,
                disabled=["Username", "ประเภทบัญชี"],
                key=editor_key,
                column_config={"ชื่อแสดงผล": st.column_config.TextColumn("ชื่อแสดงผล", help="กรอกชื่อที่ต้องการให้แสดงแทน Username")},
            )
            if st.button("💾 บันทึกชื่อแสดงผลทั้งหมด", type="primary", key="save_all_display_names"):
                for _, profile_row in edited_profiles.iterrows():
                    username_value = str(profile_row["Username"])
                    display_value = str(profile_row.get("ชื่อแสดงผล", "") or "").strip()
                    if display_value:
                        db.user_profiles.update_one({"username": username_value}, {"$set": {"display_name": display_value}}, upsert=True)
                    else:
                        db.user_profiles.delete_one({"username": username_value})
                get_display_name_map.clear()
                st.session_state.profile_editor_ver = st.session_state.get("profile_editor_ver", 0) + 1
                done("บันทึกชื่อแสดงผลทั้งหมดแล้ว")
            st.markdown("---")
            col_t1, col_t2 = st.columns(2)
            with col_t1:
                st.markdown("**➕ เพิ่มบัญชีช่างใหม่ (รายบุคคล)**")
                with st.form("add_tech_form", clear_on_submit=True):
                    new_t_user = st.text_input("Username ช่าง")
                    new_t_pass = st.text_input("Password ช่าง", type="password")
                    if st.form_submit_button("สร้างบัญชีช่าง", type="primary"):
                        if new_t_user.strip() and new_t_pass.strip():
                            if not db.tech_users.find_one({"username": new_t_user}, {"_id": 1}):
                                t_id = get_next_sequence("tech_users_id")
                                db.tech_users.insert_one({"id": t_id, "username": new_t_user, "password": hash_user_password(new_t_pass)})
                                get_tech_users_df.clear()
                                done(f"สร้างบัญชีช่าง '{new_t_user}' สำเร็จ!")
                            else:
                                st.error("Username นี้มีอยู่ในระบบแล้ว")
                        else:
                            st.error("กรุณากรอกข้อมูลให้ครบถ้วน")

                st.markdown("---")
                st.markdown("**✏️ แก้ไข / ลบบัญชีช่างรายบุคคล**")
                tech_list_df = get_tech_users_df()
                if not tech_list_df.empty:
                    selected_tech_id = st.selectbox("เลือกบัญชีช่าง", tech_list_df['id'].astype(str) + " - " + tech_list_df['username'])
                    if selected_tech_id:
                        t_id_int = int(selected_tech_id.split(" - ")[0])
                        t_row = tech_list_df[tech_list_df['id'] == t_id_int].iloc[0]
                        with st.form(f"edit_tech_{t_id_int}"):
                            edit_u = st.text_input("Username", value=t_row['username'])
                            edit_p = st.text_input("Password ใหม่ (เว้นว่างหากไม่เปลี่ยน)", type="password")
                            col_tu1, col_tu2 = st.columns(2)
                            if col_tu1.form_submit_button("บันทึกการแก้ไข", type="primary"):
                                update_doc = {"username": edit_u}
                                if edit_p:
                                    update_doc["password"] = hash_user_password(edit_p)
                                db.tech_users.update_one({"id": t_id_int}, {"$set": update_doc})
                                get_tech_users_df.clear()
                                done("อัปเดตบัญชีช่างสำเร็จ!")
                            if col_tu2.form_submit_button("ลบบัญชีนี้"):
                                if db.tech_users.count_documents({}) <= 1:
                                    st.error("ต้องเหลือบัญชีช่างไว้อย่างน้อย 1 บัญชี")
                                else:
                                    db.tech_users.delete_one({"id": t_id_int})
                                    get_tech_users_df.clear()
                                    done("ลบบัญชีช่างเรียบร้อยแล้ว!")

            with col_t2:
                st.markdown("**📁 นำเข้ารายชื่อช่างจากไฟล์ .txt**")
                uploaded_tech_txt = st.file_uploader("เลือกไฟล์รายชื่อช่าง (.txt)", type=["txt"])
                if uploaded_tech_txt is not None:
                    content_str = uploaded_tech_txt.getvalue().decode("utf-8")
                    parsed_techs = parse_tech_txt_content(content_str)
                    st.info(f"ตรวจพบข้อมูลช่างในไฟล์จำนวน: **{len(parsed_techs)} บัญชี**")
                    if parsed_techs:
                        preview_df = pd.DataFrame(parsed_techs, columns=["Username", "Password"])
                        preview_df["Password"] = "••••••••"
                        st.dataframe(preview_df, use_container_width=True, hide_index=True)
                        if st.button("🚀 ยืนยันนำเข้าบัญชีช่างทั้งหมดลงฐานข้อมูล", type="primary"):
                            existing_users = {d["username"] for d in db.tech_users.find({}, {"username": 1, "_id": 0})}
                            success_count, dup_count = 0, 0
                            for u, p in parsed_techs:
                                if u in existing_users:
                                    dup_count += 1
                                else:
                                    db.tech_users.insert_one({"id": get_next_sequence("tech_users_id"), "username": u, "password": hash_user_password(p)})
                                    existing_users.add(u)
                                    success_count += 1
                            get_tech_users_df.clear()
                            done(f"นำเข้าสำเร็จ! เพิ่มใหม่ {success_count} บัญชี (ซ้ำ {dup_count} บัญชี)")

        with set_tab2:  # ตารางกะอยู่ใต้แท็บ 8.2 จัดการบัญชีช่างเท่านั้น
            st.markdown("---")
            st.markdown("#### 📅 ตารางกะช่าง & วันหยุดประจำสัปดาห์")
            st.caption("เปลี่ยนกะเดือนละ 2 รอบ: วันที่ 1-15 และ 16-สิ้นเดือน เลือกรอบที่จะตั้ง (รอบปัจจุบันมีผลตั้งแต่วันนี้) ประวัติเดิมถูกเก็บไว้ให้ตรวจย้อนหลังได้")
            _now_th = get_now_th()
            # รอบครึ่งเดือน: รอบปัจจุบัน + 3 รอบถัดไป -> (วันที่มีผล, ป้ายชื่อ)
            _periods, _p = [], _now_th.date().replace(day=1 if _now_th.day <= 15 else 16)
            for _i in range(4):
                _p_end = _p.replace(day=15) if _p.day == 1 else (_p.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
                _eff = _now_th.date() if _i == 0 else _p
                _periods.append((_eff.strftime("%Y-%m-%d"), f"{_p.day}-{_p_end.day}/{_p.month:02d}/{_p.year}" + (" (รอบปัจจุบัน มีผลตั้งแต่วันนี้)" if _i == 0 else "")))
                _p = _p_end + timedelta(days=1)
            roster_eff_s = st.selectbox("รอบกะที่จะตั้ง", [e for e, _ in _periods], index=1, key="roster_period",
                                        format_func=dict(_periods).get)
            tech_roster_df = get_tech_users_df()
            if tech_roster_df.empty:
                st.info("ยังไม่มีบัญชีช่าง กรุณาเพิ่มบัญชีช่างก่อนตั้งกะ")
            else:
                cur_roster = get_roster_on(roster_eff_s)  # แสดง/เทียบกับตารางของรอบที่เลือก
                shift_labels = {"": "ไม่กำหนดกะ"}
                shift_labels.update({k: f"{v[0]} {v[1]}-{v[2]} น." for k, v in SHIFT_WINDOWS.items()})
                off_labels = {"": "ไม่มีวันหยุดประจำ"}
                off_labels.update({str(i): WEEKDAY_TH[i] for i in range(7)})
                rows = []
                for _, tr in tech_roster_df.sort_values("username").iterrows():
                    u = tr["username"]
                    cr = cur_roster.get(u, {"shift": "", "off": None})
                    rows.append({
                        "Username": u,
                        "กะ": shift_labels[cr["shift"]],
                        "วันหยุดประจำสัปดาห์": off_labels["" if cr["off"] is None else str(cr["off"])],
                        "ชื่อช่างในกลุ่มไลน์": str(tr.get("line_name", "") or ""),
                        "LINE userId (ไม่บังคับ)": str(tr.get("line_user_id", "") or ""),
                    })
                roster_edit = st.data_editor(
                    pd.DataFrame(rows), hide_index=True, use_container_width=True, key="roster_editor_v1",
                    disabled=["Username"],
                    column_config={
                        "กะ": st.column_config.SelectboxColumn("กะ", options=list(shift_labels.values()), required=True),
                        "วันหยุดประจำสัปดาห์": st.column_config.SelectboxColumn("วันหยุดประจำสัปดาห์", options=list(off_labels.values()), required=True),
                        "ชื่อช่างในกลุ่มไลน์": st.column_config.TextColumn("ชื่อช่างในกลุ่มไลน์", help="ชื่อที่ใช้แท็กในข้อความแจ้งเตือน"),
                        "LINE userId (ไม่บังคับ)": st.column_config.TextColumn("LINE userId (ไม่บังคับ)", help="userId ของช่าง ใช้ส่งข้อความส่วนตัวถึงช่าง (ช่างต้องเป็นเพื่อนกับ OA) ดูได้จาก webhook.site หลังพิมพ์ในกลุ่ม"),
                    },
                )
                if st.button("💾 บันทึกตารางกะและวันหยุด", type="primary", key="save_roster"):
                    inv_shift = {v: k for k, v in shift_labels.items()}
                    inv_off = {v: k for k, v in off_labels.items()}
                    changed = 0
                    for _, er in roster_edit.iterrows():
                        u = er["Username"]
                        new_shift = inv_shift.get(er["กะ"], "")
                        off_raw = inv_off.get(er["วันหยุดประจำสัปดาห์"], "")
                        new_off = None if off_raw == "" else int(off_raw)
                        cr = cur_roster.get(u, {"shift": "", "off": None})
                        if new_shift != cr["shift"] or new_off != cr["off"]:
                            db.tech_roster.insert_one({"username": u, "shift": new_shift, "off_weekday": new_off,
                                                       "effective_from": roster_eff_s, "set_at": get_now_str()})
                            changed += 1
                        db.tech_users.update_one({"username": u}, {"$set": {
                            "line_name": str(er["ชื่อช่างในกลุ่มไลน์"]).strip(),
                            "line_user_id": str(er["LINE userId (ไม่บังคับ)"]).strip()}})
                    get_tech_users_df.clear()
                    log_audit("TECH_ROSTER_UPDATE", "tech_roster", detail=f"effective {roster_eff_s}, changed {changed} rows")
                    done(f"บันทึกแล้ว: เปลี่ยนกะ/วันหยุด {changed} รายการ มีผลตั้งแต่ {roster_eff_s}")

                st.markdown("**🧪 ทดสอบการแจ้งเตือนช่าง**")
                test_shift = st.selectbox("เลือกกะที่จะทดสอบ", list(SHIFT_WINDOWS.keys()), key="roster_test_shift",
                                          format_func=lambda k: SHIFT_WINDOWS[k][0])
                if st.button("📣 ส่งข้อความทดสอบถึงกลุ่มและช่างกะนี้", key="roster_test_btn"):
                    tg = on_duty_techs(test_shift, _now_th.strftime("%Y-%m-%d"), _now_th.weekday())
                    if not tg:
                        st.warning("ไม่มีช่างในกะนี้วันนี้ (หรือหยุดประจำสัปดาห์)")
                    else:
                        _c = get_iot_config()
                        _st, _sum = notify_shift_alert(SHIFT_WINDOWS[test_shift][0], SHIFT_WINDOWS[test_shift][1],
                                                       SHIFT_WINDOWS[test_shift][2], _now_th.strftime("%Y-%m-%d"), tg,
                                                       _c["line_token"], _c["line_group_id"], title="🧪 ทดสอบระบบแจ้งเตือน")
                        if _st == "alerted":
                            st.success(f"ส่งทดสอบแล้ว · {_sum}")
                        else:
                            st.error(f"ส่งไม่สำเร็จ · {_sum}")

            st.markdown("---")
            render_daily_roster_section()

        with set_tab3:
            st.markdown("#### 📡 ตั้งค่าการเชื่อมต่อ HiveMQ Cloud และ LINE OA")
            st.info("ข้อมูลเชื่อมต่ออ่านจาก App settings → Secrets ในส่วน [iot] เท่านั้น เพื่อไม่บันทึกข้อมูลลับลง MongoDB")
            cfg = get_iot_config()
            status_rows = [
                {"บริการ": "MQTT", "สถานะ": "ตั้งค่าแล้ว" if cfg["mqtt_server"] and cfg["mqtt_user"] and cfg["mqtt_pass"] else "ยังตั้งค่าไม่ครบ"},
                {"บริการ": "LINE", "สถานะ": "ตั้งค่าแล้ว" if cfg["line_token"] and cfg["line_group_id"] else "ยังตั้งค่าไม่ครบ"},
            ]
            st.dataframe(pd.DataFrame(status_rows), use_container_width=True, hide_index=True)
            if st.button("🔄 เชื่อมต่อ MQTT ใหม่", type="primary"):
                iot_mgr.connect()
                done("สั่งเชื่อมต่อ MQTT ใหม่แล้ว")

        with set_tab3:
            st.markdown("---")
            render_line_image_diagnostics()

        with set_tab4:
            st.markdown("#### 🖥️ มอนิเตอร์ข้อความ MQTT แบบสด (Live MQTT Broker Feed)")
            with st.form("custom_mqtt_pub"):
                cp1, cp2, cp3 = st.columns([1.2, 1.5, 0.8])
                custom_topic = cp1.text_input("Topic", value="esp8266/servo")
                custom_payload = cp2.text_input("Payload / Message", value="UP")
                if cp3.form_submit_button("📤 Publish", type="primary", use_container_width=True):
                    iot_mgr.publish(custom_topic, custom_payload)
                    log_audit("IOT_COMMAND", "MQTT", detail="Publish command requested")
                    st.toast(f"Published to {custom_topic}: {custom_payload}", icon="📡")
                    st.rerun()
            render_mqtt_feed()

        with set_tab5:
            st.markdown("#### 📜 ประวัติการแจ้งเตือนการส่งผลตรวจ (ล่าสุด 15 รายการ)")
            render_shift_alert_history()
            st.markdown("---")
            st.markdown("#### 📜 ประวัติการกระทำของผู้ใช้ (Audit Log)")
            st.caption("แสดงผู้กระทำ เวลา รายการ และค่าก่อน/หลัง เฉพาะการกระทำที่บันทึกในรุ่นนี้")
            render_audit_log()

        with set_tab6:
            st.markdown("#### 🗄️ ส่งออกข้อมูลสำรอง")
            st.caption("ไฟล์รวมข้อมูลอุปกรณ์ ประวัติยืม-คืน ผลตรวจ คำขอ บัญชีช่าง ชื่อแสดงผล การตั้งค่า Audit Log ประวัติอุปกรณ์ชำรุด ตารางเวรช่าง และประวัติ IoT (น้ำ/ไฟ/Servo) รวมรูปภาพที่เก็บในระบบด้วย")
            # ดึงข้อมูลเมื่อกดปุ่มเท่านั้น (ข้อมูลรวม iot_logs และรูปภาพอาจใหญ่ ไม่ควรโหลดทุกครั้งที่เปิดหน้า)
            if st.button("📦 เตรียมไฟล์สำรองข้อมูล", key="prepare_database_backup"):
                with st.spinner("กำลังรวบรวมข้อมูล..."):
                    backup_payload = make_database_backup()
                    st.session_state["database_backup_bytes"] = json_util.dumps(
                        backup_payload, ensure_ascii=False, indent=2).encode("utf-8")
                    st.session_state["database_backup_name"] = f"equipmentlist_backup_{get_now_th().strftime('%Y%m%d_%H%M%S')}.json"
            if st.session_state.get("database_backup_bytes"):
                st.download_button(
                    "⬇️ ดาวน์โหลดไฟล์สำรองข้อมูล",
                    data=st.session_state["database_backup_bytes"],
                    file_name=st.session_state["database_backup_name"],
                    mime="application/json",
                    key="download_database_backup",
                )

            st.markdown("#### ♻️ กู้คืนข้อมูลจากไฟล์สำรอง")
            st.warning("การกู้คืนจะแทนที่ข้อมูลในหมวดที่อยู่ในไฟล์สำรองทั้งหมด ควรดาวน์โหลดไฟล์สำรองปัจจุบันเก็บไว้ก่อน")
            uploaded_backup = st.file_uploader(
                "เลือกไฟล์สำรอง EquipmentList (.json)",
                type=["json"],
                key="restore_database_backup_file",
            )
            if uploaded_backup is not None:
                try:
                    backup_collections = validate_database_backup(json_util.loads(uploaded_backup.getvalue().decode("utf-8")))
                    preview_rows = [
                        {"หมวดข้อมูล": name,
                         "จำนวนรายการในไฟล์": len(backup_collections[name]) if name in backup_collections else "ไม่มีในไฟล์ (คงข้อมูลเดิม)"}
                        for name in BACKUP_COLLECTIONS
                    ]
                    st.dataframe(
                        pd.DataFrame(preview_rows).astype({"จำนวนรายการในไฟล์": str}),
                        use_container_width=True,
                        hide_index=True,
                    )
                    with st.form("restore_database_backup_form"):
                        confirm_restore = st.checkbox("ฉันเข้าใจว่าการกู้คืนจะแทนที่ข้อมูลปัจจุบัน")
                        restore_clicked = st.form_submit_button("♻️ ยืนยันกู้คืนข้อมูล", type="primary")
                    if restore_clicked:
                        if not confirm_restore:
                            st.error("กรุณาติ๊กยืนยันก่อนกู้คืนข้อมูล")
                        else:
                            try:
                                restore_database_backup(backup_collections)
                                refresh_items(images=True)
                                clear_tx_cache()
                                clear_req_cache()
                                clear_inspection_cache()
                                get_tech_users_df.clear()
                                get_settings_val.clear()
                                clear_defect_cache()
                                log_audit("DATABASE_RESTORE", "backup", detail=f"Restored backup created at {uploaded_backup.name}")
                                done("กู้คืนข้อมูลสำเร็จแล้ว")
                            except Exception as restore_error:
                                st.error(f"กู้คืนไม่สำเร็จ ระบบยกเลิกการเปลี่ยนแปลงแล้ว: {restore_error}")
                except Exception as backup_error:
                    st.error(f"อ่านไฟล์สำรองไม่ได้: {backup_error}")

# =====================================================================
#  ROLE 2: TECH VIEW (PURE INVENTORY ONLY - NO MQTT/DRAWER/WATER/FIRE)
# =====================================================================
elif st.session_state.role in TECH_ROLES:
    # ซ่อน Sidebar ของช่างทั้งหมด
    st.markdown("<style>section[data-testid='stSidebar']{display:none !important;}</style>", unsafe_allow_html=True)

    # ส่วนหัวของช่าง: ไม่มีป้าย MQTT, Drawer, Water, Fire ใดๆ ทั้งสิ้น
    st.markdown(f"""
    <div class="app-hero">
      <div>
        <div class="t">🛠️ ระบบเช็คสถานะอุปกรณ์เครื่องมือช่าง & สระว่ายน้ำ</div>
        <div class="s">ประจำวันที่ {get_now_str("%d/%m/%Y")}</div>
      </div>
      <div class="badge-row">
        <span class="status-pill-top info">👷 {esc(get_display_name(st.session_state.username))} ({esc(st.session_state.role)})<a class="logout-mini" href="?logout=1" target="_self" title="ออกจากระบบ">🚪 Logout</a></span>
      </div>
    </div>
    """, unsafe_allow_html=True)

    _lite = st.toggle("⚡ โหมดประหยัดพลังงาน (แนะนำสำหรับมือถือ/เครื่องไม่แรง)", value=True, key="tech_lite_mode",
                      help="เปิด: ปิดเอฟเฟกต์กระจกเบลอ/แอนิเมชั่นพื้นหลัง และแสดงเฉพาะหน้าที่เลือก (ปุ่มเมนูเหลือเฉพาะหน้าอื่น) "
                           "ปิด: กลับเป็นหน้าตาเดิม (กระจกเต็มรูปแบบ และแท็บครบทุกหน้า)")
    if _lite and not IS_MOBILE:  # มือถือใส่ LITE_CSS ไว้แล้วตั้งแต่ต้นหน้า
        st.markdown(LITE_CSS, unsafe_allow_html=True)

    if st.session_state.role == ROLE_TECH_SP:
        col_banner, col_btn_back = st.columns([3, 1])
        with col_banner:
            st.info("⭐ คุณเข้าใช้งานในสถานะ **ช่างประจำอาคารพิเศษ** (สิทธิ์พิเศษจากแอดมิน)")
        with col_btn_back:
            if st.button("🔙 สลับกลับเป็น 'ผู้ออกแบบ/ดูแลระบบ'", type="primary", use_container_width=True, key="banner_switch_back"):
                switch_role(ROLE_ADMIN)

    # KPI เฉพาะคลังอุปกรณ์เท่านั้น (ซ่อนการ์ด "กำลังถูกยืมอยู่" หากไม่มีรายการยืม)
    borrowed_kpi_html = ""
    if borrowed_cnt > 0:
        borrowed_kpi_html = f"""
      <div class="glass-kpi">
        <div class="top"><span class="lbl">กำลังถูกยืมอยู่</span><span class="ic-badge">📤</span></div>
        <div class="val"><span class="cnt" style="--n:{borrowed_cnt}"></span></div>
      </div>"""

    st.markdown(f"""
    <div class="kpi-grid">
      <div class="glass-kpi">
        <div class="top"><span class="lbl">รายการอุปกรณ์ทั้งหมด</span><span class="ic-badge">🛠️</span></div>
        <div class="val"><span class="cnt" style="--n:{len(items_df)}"></span></div>
      </div>
      <div class="glass-kpi">
        <div class="top"><span class="lbl">{abn_label}</span><span class="ic-badge">⚠️</span></div>
        <div class="val" style="color:{'#F87171' if abn_cnt else '#34D399'} !important;"><span class="cnt" style="--n:{abn_cnt}"></span></div>
      </div>{borrowed_kpi_html}
    </div>
    """, unsafe_allow_html=True)

    col_a1, col_a2 = st.columns(2)
    with col_a1:
        if abn_cnt:
            with st.expander(f"❌ {abn_title} ({abn_cnt} รายการ)"):
                abn_tech_display = abnormal_items[['name', 'category', 'status', 'quantity']].rename(columns={
                    'name': 'ชื่ออุปกรณ์', 'category': 'หมวดหมู่', 'status': 'สถานะ', 'quantity': 'จำนวน'
                })
                st.dataframe(abn_tech_display, hide_index=True, use_container_width=True)
        else:
            st.success("✅ อุปกรณ์ทุกชิ้นอยู่ในสภาพปกติ")
    with col_a2:
        if low_cnt:
            with st.expander(f"⚠️ อุปกรณ์ทั่วไปเหลือน้อย ({low_cnt} รายการ)"):
                low_tech_display = low_stock_items[['name', 'category', 'quantity']].rename(columns={
                    'name': 'ชื่ออุปกรณ์', 'category': 'หมวดหมู่', 'quantity': 'จำนวน'
                })
                st.dataframe(low_tech_display, hide_index=True, use_container_width=True)
        else:
            st.success("✅ อุปกรณ์ทั่วไปทุกชิ้นมีจำนวนเพียงพอ")

    # แจ้งเตือนรายการที่ถูกปรับลดจำนวนใน 7 วันล่าสุด (ถ้าไม่มีการปรับลดเลย จะไม่แสดงอะไร)
    reduced_rows = get_recent_reductions_cached(7)
    if reduced_rows:
        with st.expander(f"📉 มีการปรับลดจำนวนอุปกรณ์ใน 7 วันล่าสุด ({len(reduced_rows)} รายการ)"):
            st.dataframe(pd.DataFrame(reduced_rows), hide_index=True, use_container_width=True)

    if borrowed_cnt:
        with st.expander(f"📤 อุปกรณ์ที่กำลังถูกยืม ({borrowed_cnt} รายการ)"):
            st.dataframe(pd.DataFrame([{
                "อุปกรณ์": item_name_map.get(t["item_id"], "Unknown"),
                "จำนวนที่ยืม": t.get("quantity", 1),
                "ผู้ยืม": t.get("borrower_name"),
                "ผู้ให้ยืม": get_display_name(t.get("giver_name")),
                "วันที่ยืม": t.get("borrow_date"),
            } for t in active_borrows]), hide_index=True, use_container_width=True)

    def _tech_borrow_section():
        render_borrow_return_system()

    def _tech_defective_readonly_section():
        st.markdown("### 🔧 ทะเบียนอุปกรณ์ชำรุด (ดูข้อมูลอย่างเดียว)")
        st.caption("หน้านี้สำหรับตรวจสอบรายการและรูปภาพเท่านั้น การแก้ไข ซ่อม อนุมัติเบิก หรือเปลี่ยนสถานะทำได้โดย Admin เท่านั้น")
        render_defective_registry(False, ctx_key="tech_readonly_defects")

    def _tech_withdraw_section():
        st.markdown("### 📦 คำขอเพิ่มสต็อก (อุปกรณ์ช่างทั่วไป & อุปกรณ์สระว่ายน้ำ)")
        tools_requisition_df = items_df[
            ((items_df['category'] == 'อุปกรณ์ช่าง') & (items_df['subcategory'] == 'อุปกรณ์ช่างทั่วไป')) |
            (items_df['category'] == 'อุปกรณ์สระว่ายน้ำ')
        ] if not items_df.empty else pd.DataFrame()

        req_search_keyword = st.text_input("🔍 ค้นหาชื่ออุปกรณ์...", placeholder="พิมพ์ชื่ออุปกรณ์เพื่อค้นหา", key="req_general_search")
        if not tools_requisition_df.empty and req_search_keyword.strip():
            tools_requisition_df = tools_requisition_df[tools_requisition_df['name'].str.contains(req_search_keyword.strip(), case=False, na=False)]

        if not tools_requisition_df.empty:
            with st.form("requisition_request_form", clear_on_submit=True):
                item_dict = {f"{row['name']} (คงเหลือในคลัง: {row['quantity']} ชิ้น)": row['id']
                             for _, row in tools_requisition_df.iterrows()}
                sel_req_label = st.selectbox("เลือกอุปกรณ์ที่ต้องการเพิ่มจำนวน *", list(item_dict.keys()))
                req_qty = st.number_input("จำนวนที่ต้องการเพิ่มเข้าคลัง *", min_value=1, value=1)
                req_note = st.text_area("หมายเหตุ / เหตุผลที่ขอเพิ่ม *")

                if st.form_submit_button("📤 ส่งคำขอเบิกของ (รอผู้ออกแบบ/ดูแลระบบอนุมัติ)", type="primary"):
                    if req_note.strip():
                        req_selected_id = item_dict[sel_req_label]
                        db.requisition_requests.insert_one({
                            "id": get_next_sequence("requisition_requests_id"),
                            "tech_name": st.session_state.username, "item_id": req_selected_id,
                            "quantity": req_qty, "note": req_note, "status": "รออนุมัติ",
                            "request_date": get_now_str("%Y-%m-%d %H:%M"), "approval_date": None
                        })
                        clear_req_cache()
                        done(f"ส่งคำขอเบิกของ '{item_name_map.get(req_selected_id, '')}' จำนวน +{req_qty} ชิ้น เรียบร้อยแล้ว!")
                    else:
                        st.error("กรุณาระบุหมายเหตุหรือเหตุผลที่ขอเบิกของ")
        else:
            st.info("ไม่พบรายการอุปกรณ์ตามค้นหา")

        st.markdown("---")
        st.markdown("#### ⏳ คำขอที่รออนุมัติ")
        pending_list = get_pending_reqs()  # แคช 15 วินาที และล้างทันทีเมื่อมีการส่ง/อนุมัติคำขอ
        if pending_list:
            st.dataframe(pd.DataFrame([{
                "รหัส": r["id"], "ผู้ขอ": get_display_name(r.get("tech_name")),
                "ชื่ออุปกรณ์": item_name_map.get(r["item_id"], "Unknown"),
                "จำนวนที่ขอ": r.get("quantity"), "หมายเหตุ": r.get("note"),
                "วันที่ขอ": r.get("request_date"), "สถานะ": r.get("status")
            } for r in pending_list]), use_container_width=True, hide_index=True)
        else:
            st.info("ไม่มีคำขอที่รออนุมัติในขณะนี้")

        st.markdown("#### 📜 ประวัติคำขอเบิกของช่าง")
        render_req_history_table()  # ตารางเดียวกับ "ประวัติการอนุมัติคำขอ" ของแอดมิน

    def _tech_inspect_section():
        tech_category_choice = st.radio("เลือกหมวดหมู่การทำงาน", ["🔧 หมวดอุปกรณ์ช่าง", "🏊 หมวดอุปกรณ์สระว่ายน้ำ"], horizontal=True)
        st.markdown("---")
        _render_tech_inspection_tab(tech_category_choice)

    render_sections([("📋 ตรวจสอบอุปกรณ์", _tech_inspect_section), ("📦 เบิกอุปกรณ์", _tech_withdraw_section),
                     ("🔄 ระบบยืม-คืน อุปกรณ์", _tech_borrow_section),
                     ("🔧 รายการอุปกรณ์ชำรุด", _tech_defective_readonly_section)],
                    "tech_main_sel", _lite)