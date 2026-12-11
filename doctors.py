from flask import Blueprint, jsonify, request
from auth_utils import auth_required
from db import query_all, query_one
from utils import APIError, now_local, parse_date, require_int

bp = Blueprint("doctors", __name__, url_prefix="/api")


@bp.get("/specialties")
def list_specialties():
    return jsonify({
        "specialties": query_all(
            "SELECT specialty_id, name, name_ar, description FROM specialties WHERE is_deleted = 0 ORDER BY name"
        )
    })


@bp.get("/doctors")
@auth_required()
def list_doctors():
    sql = (
        "SELECT d.doctor_id, d.name, d.rating, s.specialty_id, s.name AS specialty, s.name_ar AS specialty_ar, "
        "c.clinic_id, c.clinic_name, c.location AS clinic_location, "
        "(SELECT COUNT(*) FROM availability av WHERE av.doctor_id = d.doctor_id AND av.status = 'available' "
        " AND TIMESTAMP(av.slot_date, av.start_time) > %s) AS available_slots "
        "FROM doctors d "
        "JOIN specialties s ON s.specialty_id = d.specialty_id AND COALESCE(s.is_deleted, 0) = 0 "
        "LEFT JOIN clinics c ON c.clinic_id = d.clinic_id AND COALESCE(c.is_deleted, 0) = 0 "
        "WHERE d.is_deleted = 0"
    )
    params = [now_local()]
    specialty = request.args.get("specialty")
    if specialty:
        sql += " AND d.specialty_id = %s"
        params.append(require_int(specialty, "specialty"))
    sql += " ORDER BY d.rating DESC, d.name"
    return jsonify({"doctors": query_all(sql, params)})


@bp.get("/doctors/<int:doctor_id>")
@auth_required()
def get_doctor(doctor_id):
    doctor = query_one(
        "SELECT d.doctor_id, d.name, d.rating, s.specialty_id, s.name AS specialty, s.name_ar AS specialty_ar, "
        "c.clinic_name, c.location AS clinic_location "
        "FROM doctors d "
        "JOIN specialties s ON s.specialty_id = d.specialty_id AND COALESCE(s.is_deleted, 0) = 0 "
        "LEFT JOIN clinics c ON c.clinic_id = d.clinic_id AND COALESCE(c.is_deleted, 0) = 0 "
        "WHERE d.doctor_id = %s AND d.is_deleted = 0",
        (doctor_id,),
    )
    if not doctor:
        raise APIError("Doctor not found", 404)
    return jsonify({"doctor": doctor})


@bp.get("/slots/doctor/<int:doctor_id>")
@auth_required()
def doctor_slots(doctor_id):
    if not query_one("SELECT doctor_id FROM doctors WHERE doctor_id = %s AND is_deleted = 0", (doctor_id,)):
        raise APIError("Doctor not found", 404)
    sql = "SELECT slot_id, slot_date, start_time, end_time, status FROM availability WHERE doctor_id = %s AND TIMESTAMP(slot_date, start_time) > %s"
    params = [doctor_id, now_local()]
    day = request.args.get("date")
    if day:
        sql += " AND slot_date = %s"
        params.append(parse_date(day))
    if request.args.get("available_only") in ("1", "true"):
        sql += " AND status = 'available'"
    sql += " ORDER BY slot_date, start_time"
    return jsonify({"doctor_id": doctor_id, "slots": query_all(sql, params)})