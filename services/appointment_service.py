from datetime import datetime, timedelta
from db import query_all, query_one, transaction
from utils import APIError, now_local, parse_date, parse_time, require_int, slot_start

APPOINTMENT_SELECT = """
SELECT a.appointment_id, a.status, a.appointment_date, av.start_time, av.end_time,
       a.created_at, a.slot_id,
       p.patient_id, up.name AS patient_name, p.phone AS patient_phone,
       d.doctor_id, d.name AS doctor_name,
       s.specialty_id, s.name AS specialty, s.name_ar AS specialty_ar,
       c.clinic_name, c.location AS clinic_location,
       sy.symptom_text
FROM appointments a
JOIN patients p ON p.patient_id = a.patient_id
JOIN users up ON up.user_id = p.user_id
JOIN doctors d ON d.doctor_id = a.doctor_id
JOIN specialties s ON s.specialty_id = a.specialty_id
LEFT JOIN clinics c ON c.clinic_id = d.clinic_id
JOIN availability av ON av.slot_id = a.slot_id
LEFT JOIN symptoms sy ON sy.symptom_id = a.symptom_id
"""

def get_appointment(appointment_id):
    return query_one(APPOINTMENT_SELECT + " WHERE a.appointment_id = %s", (appointment_id,))

def list_appointments(patient_id=None, doctor_id=None, status=None, date=None):
    sql = APPOINTMENT_SELECT + " WHERE 1=1"
    params = []
    if patient_id is not None:
        sql += " AND a.patient_id = %s"; params.append(patient_id)
    if doctor_id is not None:
        sql += " AND a.doctor_id = %s"; params.append(doctor_id)
    if status:
        if status not in ("confirmed", "cancelled", "completed"):
            raise APIError("Invalid status filter", 400)
        sql += " AND a.status = %s"; params.append(status)
    if date:
        sql += " AND a.appointment_date = %s"; params.append(parse_date(date))
    sql += " ORDER BY a.appointment_date DESC, av.start_time DESC"
    return query_all(sql, params)

def create_appointment(patient_id, slot_id, doctor_id=None, symptom_id=None):
    slot_id = require_int(slot_id, "slot_id")
    with transaction() as cur:
        cur.execute("SELECT slot_id, doctor_id, slot_date, start_time, status FROM availability WHERE slot_id = %s FOR UPDATE", (slot_id,))
        slot = cur.fetchone()
        if not slot:
            raise APIError("Time slot not found", 404)
        if doctor_id is not None and require_int(doctor_id, "doctor_id") != slot["doctor_id"]:
            raise APIError("This slot does not belong to the selected doctor", 400)
        if slot["status"] != "available":
            raise APIError("This time slot is already booked", 409)
        if slot_start(slot["slot_date"], slot["start_time"]) <= now_local():
            raise APIError("This time slot is in the past", 400)
        cur.execute(
            "SELECT specialty_id FROM doctors WHERE doctor_id = %s AND is_deleted = 0 FOR UPDATE",
            (slot["doctor_id"],),
        )
        doctor = cur.fetchone()
        if not doctor:
            raise APIError("Doctor not found", 404)
        if symptom_id is not None:
            symptom_id = require_int(symptom_id, "symptom_id")
            cur.execute("SELECT symptom_id FROM symptoms WHERE symptom_id = %s AND patient_id = %s", (symptom_id, patient_id))
            if not cur.fetchone():
                raise APIError("Invalid symptom_id", 400)
        cur.execute(
            "SELECT a.appointment_id FROM appointments a JOIN availability av ON av.slot_id = a.slot_id "
            "WHERE a.patient_id = %s AND a.status = 'confirmed' AND av.slot_date = %s AND av.start_time = %s",
            (patient_id, slot["slot_date"], slot["start_time"]),
        )
        if cur.fetchone():
            raise APIError("You already have an appointment at this time", 409)
        cur.execute(
            "INSERT INTO appointments (patient_id, doctor_id, slot_id, specialty_id, symptom_id, appointment_date, status) "
            "VALUES (%s, %s, %s, %s, %s, %s, 'confirmed')",
            (patient_id, slot["doctor_id"], slot_id, doctor["specialty_id"], symptom_id, slot["slot_date"]),
        )
        appointment_id = cur.lastrowid
        cur.execute("UPDATE availability SET status = 'booked' WHERE slot_id = %s", (slot_id,))
    return get_appointment(appointment_id)

def cancel_appointment(appointment_id, user, patient_id=None, doctor_id=None):
    with transaction() as cur:
        cur.execute(
            "SELECT a.appointment_id, a.patient_id, a.doctor_id, a.slot_id, a.status, av.slot_date, av.start_time "
            "FROM appointments a JOIN availability av ON av.slot_id = a.slot_id WHERE a.appointment_id = %s FOR UPDATE",
            (appointment_id,),
        )
        appt = cur.fetchone()
        if not appt:
            raise APIError("Appointment not found", 404)
        role = user["role"]
        if role == "patient" and appt["patient_id"] != patient_id:
            raise APIError("You can only cancel your own appointments", 403)
        if role == "doctor" and appt["doctor_id"] != doctor_id:
            raise APIError("You can only cancel your own appointments", 403)
        if appt["status"] != "confirmed":
            raise APIError(f"Appointment is already {appt['status']}", 409)
        if slot_start(appt["slot_date"], appt["start_time"]) <= now_local():
            raise APIError("Past appointments cannot be cancelled", 400)
        cur.execute("UPDATE appointments SET status = 'cancelled' WHERE appointment_id = %s", (appointment_id,))
        cur.execute("UPDATE availability SET status = 'available' WHERE slot_id = %s", (appt["slot_id"],))
    return get_appointment(appointment_id)

MAX_SLOTS_PER_REQUEST = 200

def build_slot_items(data):
    if isinstance(data.get("slots"), list):
        items = data["slots"]
    elif "from" in data and "to" in data:
        day = parse_date(data.get("date"))
        start = datetime.combine(day, parse_time(data["from"], "from"))
        end = datetime.combine(day, parse_time(data["to"], "to"))
        step = require_int(data.get("duration_minutes", 30), "duration_minutes")
        if step < 5 or step > 240:
            raise APIError("duration_minutes must be between 5 and 240", 400)
        items = []
        cursor = start
        while cursor + timedelta(minutes=step) <= end:
            nxt = cursor + timedelta(minutes=step)
            items.append({"date": day.isoformat(), "start_time": cursor.strftime("%H:%M"), "end_time": nxt.strftime("%H:%M")})
            cursor = nxt
    else:
        items = [data]
    if not items:
        raise APIError("No slots to create", 400)
    if len(items) > MAX_SLOTS_PER_REQUEST:
        raise APIError(f"Maximum {MAX_SLOTS_PER_REQUEST} slots per request", 400)
    return items

def create_slots(doctor_id, items):
    parsed = []
    for item in items:
        if not isinstance(item, dict):
            raise APIError("Invalid slot item", 400)
        day = parse_date(item.get("date"))
        start = parse_time(item.get("start_time"), "start_time")
        end = parse_time(item.get("end_time"), "end_time")
        if end <= start:
            raise APIError("end_time must be after start_time", 400)
        if slot_start(day, start) <= now_local():
            raise APIError(f"Slot {day} {start:%H:%M} is in the past", 400)
        parsed.append((day, start, end))
    created = []
    with transaction() as cur:
        for day, start, end in parsed:
            cur.execute(
                "SELECT slot_id FROM availability WHERE doctor_id = %s AND slot_date = %s AND start_time < %s AND end_time > %s",
                (doctor_id, day, end, start),
            )
            if cur.fetchone():
                raise APIError(f"Slot {day} {start:%H:%M}-{end:%H:%M} overlaps an existing slot", 409)
            cur.execute(
                "INSERT INTO availability (doctor_id, slot_date, start_time, end_time, status) VALUES (%s, %s, %s, %s, 'available')",
                (doctor_id, day, start, end),
            )
            created.append(cur.lastrowid)
    return created