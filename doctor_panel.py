from flask import Blueprint, g, jsonify, request
from auth_utils import auth_required, get_doctor_id
from db import execute, query_all, query_one, transaction
from services import appointment_service as svc
from utils import APIError, get_json, parse_date

bp = Blueprint("doctor_panel", __name__, url_prefix="/api/doctor")

@bp.get("/profile")
@auth_required("doctor")
def profile():
    doctor_id = get_doctor_id(g.user["user_id"])
    doctor = query_one(
        "SELECT d.doctor_id, d.name, d.rating, s.name AS specialty, s.name_ar AS specialty_ar, c.clinic_name, c.location AS clinic_location "
        "FROM doctors d JOIN specialties s ON s.specialty_id = d.specialty_id LEFT JOIN clinics c ON c.clinic_id = d.clinic_id WHERE d.doctor_id = %s",
        (doctor_id,))
    return jsonify({"doctor": doctor})

@bp.get("/appointments")
@auth_required("doctor")
def my_appointments():
    doctor_id = get_doctor_id(g.user["user_id"])
    rows = svc.list_appointments(doctor_id=doctor_id, status=request.args.get("status"), date=request.args.get("date"))
    return jsonify({"appointments": rows})

@bp.put("/appointments/<int:appointment_id>/complete")
@auth_required("doctor")
def complete(appointment_id):
    doctor_id = get_doctor_id(g.user["user_id"])
    appt = svc.get_appointment(appointment_id)
    if not appt or appt["doctor_id"] != doctor_id: raise APIError("Appointment not found", 404)
    if appt["status"] != "confirmed": raise APIError(f"Appointment is already {appt['status']}", 409)
    execute("UPDATE appointments SET status = 'completed' WHERE appointment_id = %s", (appointment_id,))
    return jsonify({"message": "Appointment marked as completed", "appointment": svc.get_appointment(appointment_id)})

@bp.get("/slots")
@auth_required("doctor")
def my_slots():
    doctor_id = get_doctor_id(g.user["user_id"])
    sql = "SELECT slot_id, slot_date, start_time, end_time, status FROM availability WHERE doctor_id = %s"
    params = [doctor_id]
    if request.args.get("date"): sql += " AND slot_date = %s"; params.append(parse_date(request.args["date"]))
    else: sql += " AND slot_date >= CURDATE()"
    sql += " ORDER BY slot_date, start_time"
    return jsonify({"slots": query_all(sql, params)})

@bp.post("/slots")
@auth_required("doctor")
def add_slots():
    doctor_id = get_doctor_id(g.user["user_id"])
    items = svc.build_slot_items(get_json())
    created = svc.create_slots(doctor_id, items)
    return jsonify({"message": f"{len(created)} slot(s) created", "slot_ids": created}), 201

@bp.delete("/slots/<int:slot_id>")
@auth_required("doctor")
def delete_slot(slot_id):
    doctor_id = get_doctor_id(g.user["user_id"])
    with transaction() as cur:
        cur.execute("SELECT status FROM availability WHERE slot_id = %s AND doctor_id = %s FOR UPDATE", (slot_id, doctor_id))
        slot = cur.fetchone()
        if not slot: raise APIError("Slot not found", 404)
        if slot["status"] == "booked": raise APIError("Booked slots cannot be deleted; cancel the appointment first", 409)
        cur.execute("DELETE FROM availability WHERE slot_id = %s", (slot_id,))
    return jsonify({"message": "Slot deleted"})
