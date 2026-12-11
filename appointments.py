from flask import Blueprint, g, jsonify, request
from auth_utils import auth_required, get_doctor_id, get_patient_id
from db import execute, query_all, query_one
from services import appointment_service as svc
from utils import APIError, get_json

bp = Blueprint("appointments", __name__, url_prefix="/api")


def _scope_for_current_user():
    role = g.user["role"]
    if role == "patient":
        return {"patient_id": get_patient_id(g.user["user_id"])}
    if role == "doctor":
        return {"doctor_id": get_doctor_id(g.user["user_id"])}
    return {}


@bp.post("/appointments")
@auth_required("patient")
def book():
    data = get_json()
    if data.get("slot_id") is None:
        raise APIError("slot_id is required", 400)
    patient_id = get_patient_id(g.user["user_id"])
    appointment = svc.create_appointment(
        patient_id=patient_id,
        slot_id=data["slot_id"],
        doctor_id=data.get("doctor_id"),
        symptom_id=data.get("symptom_id"),
    )
    return jsonify({"message": "Appointment confirmed", "appointment": appointment}), 201


@bp.get("/appointments")
@auth_required()
def list_my_appointments():
    scope = _scope_for_current_user()
    rows = svc.list_appointments(
        status=request.args.get("status"),
        date=request.args.get("date"),
        **scope,
    )
    active_rows = [row for row in rows if row.get("is_deleted", 0) == 0]
    return jsonify({"appointments": active_rows})


@bp.get("/patient/medical-profile")
@auth_required("patient")
def get_patient_medical_profile():
    patient_id = get_patient_id(g.user["user_id"])
    if not patient_id:
        raise APIError("Patient profile not found", 404)

    row = query_one(
        "SELECT p.patient_id, p.chronic_diseases, p.allergies "
        "FROM patients p JOIN users u ON u.user_id = p.user_id "
        "WHERE p.patient_id = %s AND p.is_deleted = 0 AND u.is_deleted = 0",
        (patient_id,),
    )
    if not row:
        raise APIError("Patient not found", 404)

    return jsonify({
        "patient_id": row["patient_id"],
        "chronic_diseases": row.get("chronic_diseases") or "",
        "allergies": row.get("allergies") or "",
    }), 200


@bp.put("/patient/medical-profile")
@auth_required("patient")
def update_patient_medical_profile():
    patient_id = get_patient_id(g.user["user_id"])
    if not patient_id:
        raise APIError("Patient profile not found", 404)

    active_patient = query_one(
        "SELECT p.patient_id FROM patients p JOIN users u ON u.user_id = p.user_id "
        "WHERE p.patient_id = %s AND p.is_deleted = 0 AND u.is_deleted = 0",
        (patient_id,),
    )
    if not active_patient:
        raise APIError("Patient not found", 404)

    data = get_json()
    chronic_diseases = (data.get("chronic_diseases") or "").strip()
    allergies = (data.get("allergies") or "").strip()

    execute(
        "UPDATE patients SET chronic_diseases = %s, allergies = %s WHERE patient_id = %s AND is_deleted = 0",
        (chronic_diseases or None, allergies or None, patient_id),
    )

    return jsonify({
        "message": "Medical profile updated",
        "patient_id": patient_id,
        "chronic_diseases": chronic_diseases,
        "allergies": allergies,
    }), 200


# جلب السجل الطبي والمواعيد السابقة للمريض المسجل حالياً عبر الـ Token
@bp.get("/patient/history")
@auth_required("patient")
def get_patient_history():
    patient_id = get_patient_id(g.user["user_id"])
    if not patient_id:
        raise APIError("Patient profile not found", 404)

    profile = query_one(
        "SELECT p.chronic_diseases, p.allergies "
        "FROM patients p JOIN users u ON u.user_id = p.user_id "
        "WHERE p.patient_id = %s AND p.is_deleted = 0 AND u.is_deleted = 0",
        (patient_id,),
    ) or {}

    history_query = """
        SELECT
            a.appointment_id,
            a.appointment_date,
            av.start_time AS time,
            a.status,
            d.name AS doctor_name,
            COALESCE(s.name_ar, s.name) AS specialty_name,
            sy.symptom_text AS symptom_text
        FROM appointments a
        LEFT JOIN availability av ON av.slot_id = a.slot_id
        JOIN doctors d ON a.doctor_id = d.doctor_id AND d.is_deleted = 0
        LEFT JOIN specialties s ON a.specialty_id = s.specialty_id AND COALESCE(s.is_deleted, 0) = 0
        LEFT JOIN symptoms sy ON sy.symptom_id = a.symptom_id
        WHERE a.patient_id = %s AND COALESCE(a.is_deleted, 0) = 0
        ORDER BY a.appointment_date DESC, av.start_time DESC, a.appointment_id DESC
    """
    records = query_all(history_query, (patient_id,))

    return jsonify({
        "status": "success",
        "patient_id": patient_id,
        "chronic_diseases": profile.get("chronic_diseases") or "",
        "allergies": profile.get("allergies") or "",
        "history": records,
    }), 200


# جلب الأمراض المزمنة والحساسية والأعراض للمريض من قِبل الطبيب المرتبط بمواعيده فقط
@bp.get("/doctor/patient-profile/<int:patient_id>")
@auth_required("doctor")
def get_doctor_patient_profile(patient_id):
    doctor_id = get_doctor_id(g.user["user_id"])
    if not doctor_id:
        raise APIError("Doctor profile not found", 404)

    has_link = query_one(
        "SELECT 1 FROM appointments WHERE patient_id = %s AND doctor_id = %s AND COALESCE(is_deleted, 0) = 0 LIMIT 1",
        (patient_id, doctor_id),
    )
    if not has_link:
        raise APIError("You do not have permission to view this patient's medical profile", 403)

    row = query_one(
        """
        SELECT
            p.patient_id,
            u.name AS patient_name,
            p.date_of_birth,
            p.chronic_diseases,
            p.allergies
        FROM patients p
        JOIN users u ON u.user_id = p.user_id
        WHERE p.patient_id = %s AND p.is_deleted = 0 AND u.is_deleted = 0
        """,
        (patient_id,),
    )
    if not row:
        raise APIError("Patient not found", 404)

    recent_symptoms = query_all(
        """
        SELECT
            a.appointment_id,
            a.appointment_date,
            a.status,
            sy.symptom_text
        FROM appointments a
        LEFT JOIN symptoms sy ON sy.symptom_id = a.symptom_id
        WHERE a.patient_id = %s AND a.doctor_id = %s AND COALESCE(a.is_deleted, 0) = 0
        ORDER BY a.appointment_date DESC, a.appointment_id DESC
        LIMIT 10
        """,
        (patient_id, doctor_id),
    )

    return jsonify({
        "patient_id": row["patient_id"],
        "patient_name": row.get("patient_name") or "",
        "date_of_birth": str(row["date_of_birth"]) if row.get("date_of_birth") else None,
        "chronic_diseases": row.get("chronic_diseases") or "",
        "allergies": row.get("allergies") or "",
        "recent_symptoms": recent_symptoms,
    }), 200


@bp.get("/appointments/<int:appointment_id>")
@auth_required()
def get_one(appointment_id):
    appt = svc.get_appointment(appointment_id)
    if not appt or appt.get("is_deleted", 0) == 1:
        raise APIError("Appointment not found", 404)
    scope = _scope_for_current_user()
    if scope.get("patient_id") not in (None, appt["patient_id"]) or scope.get("doctor_id") not in (None, appt["doctor_id"]):
        raise APIError("You do not have permission to view this appointment", 403)
    return jsonify({"appointment": appt})


@bp.put("/appointments/<int:appointment_id>/cancel")
@auth_required()
def cancel(appointment_id):
    scope = _scope_for_current_user()
    appt = svc.cancel_appointment(appointment_id, g.user, **scope)
    return jsonify({"message": "Appointment cancelled", "appointment": appt})