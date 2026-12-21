"""อ่านไฟล์ Excel "ตารางกำหนดวันปฏิบัติงานล่วงหน้า" (1 ชีต = 1 เดือน) เป็นรหัสกะรายวันของช่างแต่ละคน

รูปแบบชีตที่รองรับ:
  - แถวหัว (ราวแถว 3): "ประจำเดือน <เดือนไทย> พ.ศ. <ปี>"  -> ชีตที่ไม่มีแถวนี้ (เช่น "นข") จะถูกข้าม
  - แถวหัวตาราง: ... | ชื่อ-นามสกุล | ... | 1 | 2 | ... | 31 | (คอลัมน์เกินหลังวันสุดท้ายจะถูกตัด)
  - แถวช่าง: ชื่อในคอลัมน์ "ชื่อ-นามสกุล" และรหัสกะใต้คอลัมน์วันที่ (แถวว่าง/ชื่อวัน/หมายเหตุท้ายชีตถูกข้าม)
ไฟล์นี้ห้าม import streamlit
"""
import calendar
import re

import openpyxl

THAI_MONTHS = {"มกราคม": 1, "กุมภาพันธ์": 2, "มีนาคม": 3, "เมษายน": 4, "พฤษภาคม": 5, "มิถุนายน": 6,
               "กรกฎาคม": 7, "สิงหาคม": 8, "กันยายน": 9, "ตุลาคม": 10, "พฤศจิกายน": 11, "ธันวาคม": 12}
MONTH_RE = re.compile(r"ประจำเดือน\s*([ก-๙]+)\s*พ\.?\s*ศ\.?\s*(\d{4})")


def norm_code(v):
    """รหัสในช่อง -> ข้อความมาตรฐาน (1.0 -> "1", "OFF" -> "off", ว่าง -> "")"""
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = str(v).strip()
    return {"off": "off", "wfh": "WFH"}.get(s.lower(), s)


def norm_name(v):
    return re.sub(r"\s+", " ", str(v or "")).strip()


def _as_day(v):
    try:
        f = float(str(v).strip())
        return int(f) if f.is_integer() else None
    except (TypeError, ValueError):
        return None


def parse_sheet(rows):
    """rows = ค่าทุกแถวของชีต (list of tuple) คืน dict เดือนนั้น หรือ None ถ้าไม่ใช่ชีตตารางกะ"""
    year = month = None
    for r in rows[:8]:
        m = MONTH_RE.search(" ".join(str(c) for c in r if c is not None))
        if m and m.group(1) in THAI_MONTHS:
            month, year = THAI_MONTHS[m.group(1)], int(m.group(2)) - 543  # พ.ศ. -> ค.ศ.
            break
    if not month:
        return None
    ndays = calendar.monthrange(year, month)[1]
    for hi, r in enumerate(rows[:20]):
        name_col = next((i for i, c in enumerate(r) if re.sub(r"\s", "", str(c or "")) == "ชื่อ-นามสกุล"), None)
        if name_col is not None:
            break
    else:
        return None
    day_cols, want = {}, 1
    for i in range(name_col + 1, len(rows[hi])):
        if want > ndays:
            break  # ตัดคอลัมน์เกินหลังวันสุดท้าย (เช่น "31 31" หรือวันของเดือนถัดไป)
        d = _as_day(rows[hi][i])
        if d == want:
            day_cols[d] = i
            want += 1
        elif day_cols:
            break
    if len(day_cols) != ndays:
        return None
    people = []
    for r in rows[hi + 1:]:
        name = norm_name(r[name_col] if name_col < len(r) else "")
        if not name:
            continue
        codes = {d: norm_code(r[c] if c < len(r) else None) for d, c in day_cols.items()}
        if sum(1 for v in codes.values() if v) >= ndays // 2:  # แถวหมายเหตุ/ลงชื่อท้ายชีตมีรหัสไม่ครบ -> ข้าม
            people.append({"name": name, "codes": codes})
    return {"year": year, "month": month, "days": ndays, "people": people}


def parse_workbook(file):
    """คืนรายการเดือนในไฟล์: [{"sheet", "year", "month", "days", "people": [{"name", "codes": {วัน: รหัส}}]}]"""
    wb = openpyxl.load_workbook(file, read_only=True, data_only=True)
    out = []
    for ws in wb.worksheets:
        parsed = parse_sheet([tuple(r) for r in ws.iter_rows(values_only=True)])
        if parsed and parsed["people"]:
            parsed["sheet"] = ws.title
            out.append(parsed)
    wb.close()
    return sorted(out, key=lambda m: (m["year"], m["month"]))
