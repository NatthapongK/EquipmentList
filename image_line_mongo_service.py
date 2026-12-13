import base64
from datetime import datetime, timezone
import hashlib
import os
from typing import Any
import requests
from pymongo import MongoClient


def _normalize_image_bytes(image_data: bytes | str) -> bytes:
    """แปลงข้อมูลรูปภาพที่รับมา (bytes, base64 string หรือ data:image/...;base64,...) ให้เป็น raw bytes"""
    if isinstance(image_data, (bytes, bytearray)):
        return bytes(image_data)

    if isinstance(image_data, str):
        raw = image_data.strip()
        if "," in raw and raw.lower().startswith("data:"):
            raw = raw.split(",", 1)[1]
        return base64.b64decode(raw, validate=False)

    raise TypeError("image_data ต้องเป็น bytes หรือ str (base64)")


def upload_image_to_imgbb(
    image_data: bytes | str,
    api_key: str,
    name: str = "inspection",
    expiration_sec: int | None = None,
    timeout: int = 25,
) -> dict[str, Any]:
    """อัปโหลดรูปขึ้น ImgBB แล้วคืนข้อมูล URL สาธารณะที่ตรวจสอบ Content-Type แล้ว"""
    if not api_key:
        raise ValueError("ยังไม่ได้ตั้งค่า IMGBB_API_KEY")

    image_bytes = _normalize_image_bytes(image_data)
    if not image_bytes:
        raise ValueError("ข้อมูลรูปภาพว่างเปล่า")

    payload: dict[str, Any] = {
        "key": api_key,
        "image": base64.b64encode(image_bytes).decode("utf-8"),
        "name": name,
    }
    if expiration_sec is not None:
        payload["expiration"] = int(expiration_sec)

    resp = requests.post("https://api.imgbb.com/1/upload", data=payload, timeout=timeout)
    resp.raise_for_status()
    result = resp.json()

    if not result.get("success") or not isinstance(result.get("data"), dict):
        raise RuntimeError(f"อัปโหลดรูปไปที่ ImgBB ไม่สำเร็จ: {result}")

    data = result["data"]
    image_url = data.get("url") or data.get("display_url")
    if not image_url or not str(image_url).startswith("https://"):
        raise RuntimeError(f"ไม่ได้รับ URL รูปแบบ https:// จาก ImgBB: {data}")

    # ตรวจสอบว่าปลายทางตอบกลับเป็นไฟล์รูปภาพจริง (image/*) ไม่ใช่หน้า HTML
    head = requests.head(image_url, timeout=15, allow_redirects=True)
    content_type = head.headers.get("Content-Type", "").lower()
    if not content_type.startswith("image/"):
        # บางโฮสต์ไม่รองรับ HEAD ให้ลอง GET แบบ stream เฉพาะ header/byte แรก
        get_check = requests.get(image_url, timeout=15, stream=True, allow_redirects=True)
        try:
            content_type = get_check.headers.get("Content-Type", "").lower()
        finally:
            get_check.close()
        if not content_type.startswith("image/"):
            raise RuntimeError(f"URL ที่ได้ไม่ใช่รูปภาพ (Content-Type={content_type}): {image_url}")

    return {
        "url": image_url,
        "display_url": data.get("display_url", image_url),
        "thumb_url": data.get("thumb", {}).get("url") if isinstance(data.get("thumb"), dict) else None,
        "delete_url": data.get("delete_url"),
        "content_type": content_type,
        "sha256": hashlib.sha256(image_bytes).hexdigest(),
        "size_bytes": len(image_bytes),
    }


def save_image_record_to_mongo(
    collection,
    doc_filter: dict[str, Any],
    upload_info: dict[str, Any],
    extra_fields: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """บันทึก URL รูปและข้อมูลที่เกี่ยวข้องลง MongoDB"""
    now = datetime.now(timezone.utc)
    entry = {
        "url": upload_info["url"],
        "display_url": upload_info.get("display_url", upload_info["url"]),
        "thumb_url": upload_info.get("thumb_url"),
        "delete_url": upload_info.get("delete_url"),
        "content_type": upload_info.get("content_type"),
        "sha256": upload_info.get("sha256"),
        "size_bytes": upload_info.get("size_bytes"),
        "uploaded_at": now,
    }

    set_payload: dict[str, Any] = {
        "latest_image_url": upload_info["url"],
        "updated_at": now,
    }
    if extra_fields:
        set_payload.update(extra_fields)

    collection.update_one(
        doc_filter,
        {
            "$set": set_payload,
            "$push": {"image_records": entry},
        },
        upsert=True,
    )
    return entry


def push_line_notification(
    channel_access_token: str,
    to_id: str,
    text_message: str,
    image_urls: list[str] | None = None,
    timeout: int = 20,
) -> list[str]:
    """ส่งข้อความและรูปภาพเข้า LINE Messaging API (จำกัดสูงสุด 5 messages ต่อครั้ง)"""
    if not channel_access_token:
        raise ValueError("ยังไม่ได้ตั้งค่า LINE_CHANNEL_ACCESS_TOKEN")
    if not to_id:
        raise ValueError("ยังไม่ได้ระบุ LINE target ID (to)")

    messages: list[dict[str, Any]] = []
    if text_message:
        messages.append({"type": "text", "text": text_message[:4900]})

    warnings: list[str] = []
    for raw_url in (image_urls or []):
        if len(messages) >= 5:
            warnings.append("ส่งรูปได้สูงสุดรวมกับข้อความไม่เกิน 5 ข้อความต่อรอบ")
            break
        url = str(raw_url).strip()
        if not url.startswith("https://"):
            warnings.append(f"ข้าม URL ที่ไม่ใช่ https://: {url}")
            continue
        messages.append({
            "type": "image",
            "originalContentUrl": url,
            "previewImageUrl": url,
        })

    if not messages:
        raise ValueError("ไม่มีข้อความหรือรูปภาพสำหรับส่งเข้า LINE")

    headers = {
        "Authorization": f"Bearer {channel_access_token}",
        "Content-Type": "application/json",
    }
    payload = {
        "to": to_id,
        "messages": messages,
    }

    resp = requests.post(
        "https://api.line.me/v2/bot/message/push",
        headers=headers,
        json=payload,
        timeout=timeout,
    )
    if resp.status_code >= 400:
        raise RuntimeError(f"LINE Push API error ({resp.status_code}): {resp.text}")

    return warnings


def process_and_notify(
    images: list[bytes | str],
    text_message: str,
    doc_filter: dict[str, Any],
    mongo_collection,
    imgbb_api_key: str,
    line_token: str,
    line_to_id: str,
    name_prefix: str = "report",
    extra_mongo_fields: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """ขั้นตอนเดียวครบ: อัปโหลดรูป -> บันทึก URL ลง MongoDB -> ส่งแจ้งเตือนเข้า LINE"""
    uploaded_urls: list[str] = []
    errors: list[str] = []

    for idx, img in enumerate(images, start=1):
        try:
            info = upload_image_to_imgbb(
                image_data=img,
                api_key=imgbb_api_key,
                name=f"{name_prefix}_{idx}",
            )
            save_image_record_to_mongo(
                collection=mongo_collection,
                doc_filter=doc_filter,
                upload_info=info,
                extra_fields=extra_mongo_fields,
            )
            uploaded_urls.append(info["url"])
        except Exception as exc:
            errors.append(f"รูปที่ {idx}: {exc}")

    line_warnings: list[str] = []
    line_sent = False
    if uploaded_urls or text_message:
        try:
            line_warnings = push_line_notification(
                channel_access_token=line_token,
                to_id=line_to_id,
                text_message=text_message,
                image_urls=uploaded_urls,
            )
            line_sent = True
        except Exception as exc:
            errors.append(f"ส่ง LINE ไม่สำเร็จ: {exc}")

    return {
        "uploaded_urls": uploaded_urls,
        "line_sent": line_sent,
        "line_warnings": line_warnings,
        "errors": errors,
    }


def get_mongo_collection(
    mongo_uri: str | None = None,
    db_name: str = "maintenance_db",
    collection_name: str = "equipment_reports",
):
    """สร้างการเชื่อมต่อ MongoDB collection สำหรับเรียกใช้ในสคริปต์"""
    uri = mongo_uri or os.getenv("MONGO_URI", "")
    if not uri:
        raise ValueError("ยังไม่ได้ระบุ MONGO_URI")
    client = MongoClient(uri, serverSelectionTimeoutMS=10000)
    return client[db_name][collection_name]


if __name__ == "__main__":
    # ตัวอย่างเรียกใช้งานเมื่อรันไฟล์ตรง ๆ (ดึงค่าจาก Environment Variables)
    IMGBB_KEY = os.getenv("IMGBB_API_KEY", "")
    LINE_TOKEN = os.getenv("LINE_CHANNEL_ACCESS_TOKEN", "")
    LINE_TO = os.getenv("LINE_TO_ID", "")
    MONGO_URI = os.getenv("MONGO_URI", "")
    DB_NAME = os.getenv("MONGO_DB_NAME", "equipment_db")
    COL_NAME = os.getenv("MONGO_COLLECTION_NAME", "inspections")

    sample_path = os.getenv("SAMPLE_IMAGE_PATH", "")
    if sample_path and os.path.exists(sample_path):
        with open(sample_path, "rb") as f:
            img_bytes = f.read()

        col = get_mongo_collection(MONGO_URI, DB_NAME, COL_NAME)
        res = process_and_notify(
            images=[img_bytes],
            text_message="แจ้งเตือนตรวจเช็กอุปกรณ์และแนบรูปภาพ",
            doc_filter={"report_code": "TEST-001"},
            mongo_collection=col,
            imgbb_api_key=IMGBB_KEY,
            line_token=LINE_TOKEN,
            line_to_id=LINE_TO,
            name_prefix="test_report",
            extra_mongo_fields={"status": "submitted"},
        )
        print("ผลลัพธ์:", res)
    else:
        print("โหลดโมดูล image_line_mongo_service.py พร้อมใช้งาน (ตั้งค่า SAMPLE_IMAGE_PATH เพื่อทดสอบรันตรง)")