from flask import Blueprint, g, jsonify, request
from werkzeug.security import generate_password_hash
from auth_utils import auth_required
from db import execute, query_all, query_one, transaction
from services import appointment_service as svc
from utils import EMAIL_RE, APIError, get_json, require_int

bp = Blueprint("admin", __name__, url_prefix="/api/admin")


@bp.get("/stats")
@auth_required("admin")
def stats():
    row = query_one(
        "SELECT "
        "(SELECT COUNT(*) FROM patients p JOIN users u ON u.user_id = p.user_id WHERE p.is_deleted = 0 AND u.is_deleted = 0) AS patients, "
        "(SELECT COUNT(*) FROM doctors WHERE is_deleted = 0) AS doctors, "
        "(SELECT COUNT(*) FROM clinics WHERE is_deleted = 0) AS clinics, "
        "(SELECT COUNT(*) FROM specialties WHERE is_deleted = 0) AS specialties, "
        "(SELECT COUNT(*) FROM appointments WHERE is_deleted = 0) AS appointments, "
        "(SELECT COUNT(*) FROM appointments WHERE status='confirmed' AND is_deleted = 0) AS confirmed_appointments"
    )
    return jsonify({"stats": row})


@bp.get("/users")
@auth_required("admin")
def list_users():
    sql = "SELECT user_id, name, email, role, created_at FROM users WHERE is_deleted = 0"
    params = []
    role = request.args.get("role")
    if role:
        if role not in ("patient", "doctor", "admin"):
            raise APIError("Invalid role", 400)
        sql += " AND role = %s"
        params.append(role)
    return jsonify({"users": query_all(sql + " ORDER BY created_at DESC", params)})


@bp.delete("/users/<int:user_id>")
@auth_required("admin")
def delete_user(user_id):
    if user_id == g.user["user_id"]:
        raise APIError("You cannot delete your own account", 400)
    with transaction() as cur:
        cur.execute(
            "UPDATE users SET is_deleted = 1 WHERE user_id = %s AND is_deleted = 0",
            (user_id,),
        )
        if cur.rowcount == 0:
            raise APIError("User not found", 404)
        cur.execute(
            "UPDATE patients SET is_deleted = 1 WHERE user_id = %s AND is_deleted = 0",
            (user_id,),
        )
    return jsonify({"message": "User soft deleted successfully"})


@bp.get("/patients")
@auth_required("admin")
def list_patients():
    rows = query_all(
        "SELECT p.patient_id, u.user_id, u.name, u.email, p.phone, p.date_of_birth, u.created_at "
        "FROM patients p JOIN users u ON u.user_id = p.user_id "
        "WHERE p.is_deleted = 0 AND u.is_deleted = 0 "
        "ORDER BY u.created_at DESC"
    )
    return jsonify({"patients": rows})


@bp.post("/patients")
@auth_required("admin")
def add_patient():
    data = get_json()
    name = str(data.get("name") or "").strip()
    email = str(data.get("email") or "").strip().lower()
    password = str(data.get("password") or "")
    errors = {}
    if len(name) < 2:
        errors["name"] = "Name is required"
    if not EMAIL_RE.match(email):
        errors["email"] = "Invalid email address"
    if len(password) < 6:
        errors["password"] = "Password must be at least 6 characters"
    if errors:
        raise APIError("Validation failed", 400, errors)

    if query_one("SELECT user_id FROM users WHERE email = %s AND is_deleted = 0", (email,)):
        raise APIError("Email already exists", 409)

    with transaction() as cur:
        cur.execute(
            "INSERT INTO users (name, email, password, role, is_deleted) VALUES (%s, %s, %s, 'patient', 0)",
            (name, email, generate_password_hash(password)),
        )
        user_id = cur.lastrowid
        cur.execute(
            "INSERT INTO patients (user_id, phone, date_of_birth, is_deleted) VALUES (%s, %s, %s, 0)",
            (user_id, data.get("phone"), data.get("date_of_birth")),
        )
        patient_id = cur.lastrowid

    return jsonify({"message": "Patient created", "patient_id": patient_id, "user_id": user_id}), 201


@bp.put("/patients/<int:patient_id>")
@auth_required("admin")
def update_patient(patient_id):
    data = get_json()
    patient_row = query_one(
        "SELECT p.patient_id, p.user_id FROM patients p "
        "JOIN users u ON u.user_id = p.user_id "
        "WHERE p.patient_id = %s AND p.is_deleted = 0 AND u.is_deleted = 0",
        (patient_id,),
    )
    if not patient_row:
        raise APIError("Patient not found", 404)

    user_id = patient_row["user_id"]
    user_updates, user_params = [], []
    patient_updates, patient_params = [], []

    if "name" in data:
        name = str(data.get("name") or "").strip()
        if len(name) < 2:
            raise APIError("Name is required", 400)
        user_updates.append("name = %s")
        user_params.append(name)

    if "email" in data:
        email = str(data.get("email") or "").strip().lower()
        if not EMAIL_RE.match(email):
            raise APIError("Invalid email address", 400)
        existing = query_one(
            "SELECT user_id FROM users WHERE email = %s AND user_id != %s AND is_deleted = 0",
            (email, user_id),
        )
        if existing:
            raise APIError("Email already exists", 409)
        user_updates.append("email = %s")
        user_params.append(email)

    if "password" in data and data.get("password"):
        password = str(data.get("password"))
        if len(password) < 6:
            raise APIError("Password must be at least 6 characters", 400)
        user_updates.append("password = %s")
        user_params.append(generate_password_hash(password))

    if "phone" in data:
        patient_updates.append("phone = %s")
        patient_params.append(data.get("phone"))

    if "date_of_birth" in data:
        patient_updates.append("date_of_birth = %s")
        patient_params.append(data.get("date_of_birth"))

    if not user_updates and not patient_updates:
        raise APIError("Nothing to update", 400)

    with transaction() as cur:
        if user_updates:
            cur.execute(
                f"UPDATE users SET {', '.join(user_updates)} WHERE user_id = %s AND is_deleted = 0",
                (*user_params, user_id),
            )
        if patient_updates:
            cur.execute(
                f"UPDATE patients SET {', '.join(patient_updates)} WHERE patient_id = %s AND is_deleted = 0",
                (*patient_params, patient_id),
            )

    return jsonify({"message": "Patient updated"})


@bp.delete("/patients/<int:patient_id>")
@auth_required("admin")
def delete_patient(patient_id):
    patient_row = query_one(
        "SELECT patient_id, user_id FROM patients WHERE patient_id = %s AND is_deleted = 0",
        (patient_id,),
    )
    if not patient_row:
        raise APIError("Patient not found", 404)

    with transaction() as cur:
        cur.execute(
            "UPDATE patients SET is_deleted = 1 WHERE patient_id = %s AND is_deleted = 0",
            (patient_id,),
        )
        cur.execute(
            "UPDATE users SET is_deleted = 1 WHERE user_id = %s AND is_deleted = 0",
            (patient_row["user_id"],),
        )

    return jsonify({"message": "Patient soft deleted successfully"})


@bp.get("/doctors")
@auth_required("admin")
def list_doctors():
    rows = query_all(
        "SELECT d.doctor_id, u.user_id, d.name, u.email, d.rating, s.specialty_id, s.name AS specialty, "
        "c.clinic_id, c.clinic_name FROM doctors d "
        "JOIN users u ON u.user_id = d.user_id AND u.is_deleted = 0 "
        "JOIN specialties s ON s.specialty_id = d.specialty_id AND s.is_deleted = 0 "
        "LEFT JOIN clinics c ON c.clinic_id = d.clinic_id AND c.is_deleted = 0 "
        "WHERE d.is_deleted = 0 ORDER BY d.name"
    )
    return jsonify({"doctors": rows})


@bp.post("/doctors")
@auth_required("admin")
def add_doctor():
    data = get_json()
    name = str(data.get("name") or "").strip()
    email = str(data.get("email") or "").strip().lower()
    password = str(data.get("password") or "")
    errors = {}
    if len(name) < 2:
        errors["name"] = "Name is required"
    if not EMAIL_RE.match(email):
        errors["email"] = "Invalid email address"
    if len(password) < 8:
        errors["password"] = "Password must be at least 8 characters"
    if data.get("specialty_id") is None:
        errors["specialty_id"] = "specialty_id is required"
    if errors:
        raise APIError("Validation failed", 400, errors)
    specialty_id = require_int(data["specialty_id"], "specialty_id")
    clinic_id = require_int(data["clinic_id"], "clinic_id") if data.get("clinic_id") is not None else None
    rating = float(data.get("rating", 0) or 0)
    if not 0 <= rating <= 5:
        raise APIError("rating must be between 0 and 5", 400)
    with transaction() as cur:
        cur.execute(
            "INSERT INTO users (name, email, password, role, is_deleted) VALUES (%s, %s, %s, 'doctor', 0)",
            (name, email, generate_password_hash(password)),
        )
        user_id = cur.lastrowid
        cur.execute(
            "INSERT INTO doctors (user_id, specialty_id, clinic_id, name, rating, is_deleted) VALUES (%s,%s,%s,%s,%s, 0)",
            (user_id, specialty_id, clinic_id, name, rating),
        )
        doctor_id = cur.lastrowid
    return jsonify({"message": "Doctor created", "doctor_id": doctor_id, "user_id": user_id}), 201


@bp.put("/doctors/<int:doctor_id>")
@auth_required("admin")
def update_doctor(doctor_id):
    data = get_json()
    fields, params = [], []
    for col in ("name", "specialty_id", "clinic_id", "rating"):
        if col in data:
            fields.append(f"{col} = %s")
            params.append(data[col])
    if not fields:
        raise APIError("Nothing to update", 400)
    with transaction() as cur:
        cur.execute(
            f"UPDATE doctors SET {', '.join(fields)} WHERE doctor_id = %s AND is_deleted = 0",
            (*params, doctor_id),
        )
        if "name" in data:
            cur.execute(
                "UPDATE users u JOIN doctors d ON d.user_id = u.user_id SET u.name = %s WHERE d.doctor_id = %s AND u.is_deleted = 0",
                (data["name"], doctor_id),
            )
    if not query_one("SELECT doctor_id FROM doctors WHERE doctor_id = %s AND is_deleted = 0", (doctor_id,)):
        raise APIError("Doctor not found", 404)
    return jsonify({"message": "Doctor updated"})


@bp.delete("/doctors/<int:doctor_id>")
@auth_required("admin")
def delete_doctor(doctor_id):
    doctor = query_one("SELECT doctor_id FROM doctors WHERE doctor_id = %s AND is_deleted = 0", (doctor_id,))
    if not doctor:
        raise APIError("Doctor not found", 404)

    execute("UPDATE doctors SET is_deleted = 1 WHERE doctor_id = %s", (doctor_id,))
    return jsonify({"message": "Doctor soft deleted successfully"})


@bp.post("/specialties")
@auth_required("admin")
def add_specialty():
    data = get_json()
    name = str(data.get("name") or "").strip()
    if not name:
        raise APIError("name is required", 400)
    sid, _ = execute(
        "INSERT INTO specialties (name, name_ar, description, is_deleted) VALUES (%s,%s,%s, 0)",
        (name, data.get("name_ar"), data.get("description")),
    )
    return jsonify({"message": "Specialty created", "specialty_id": sid}), 201


@bp.put("/specialties/<int:specialty_id>")
@auth_required("admin")
def update_specialty(specialty_id):
    data = get_json()
    fields = [c for c in ("name", "name_ar", "description") if c in data]
    if not fields:
        raise APIError("Nothing to update", 400)
    _, count = execute(
        f"UPDATE specialties SET {', '.join(f'{c} = %s' for c in fields)} WHERE specialty_id = %s AND is_deleted = 0",
        (*[data[c] for c in fields], specialty_id),
    )
    if not count:
        raise APIError("Specialty not found", 404)
    return jsonify({"message": "Specialty updated"})


@bp.delete("/specialties/<int:specialty_id>")
@auth_required("admin")
def delete_specialty(specialty_id):
    _, count = execute(
        "UPDATE specialties SET is_deleted = 1 WHERE specialty_id = %s AND is_deleted = 0",
        (specialty_id,),
    )
    if not count:
        raise APIError("Specialty not found", 404)
    return jsonify({"message": "Specialty soft deleted successfully"})


@bp.get("/clinics")
@auth_required("admin")
def list_clinics():
    rows = query_all(
        "SELECT c.clinic_id, c.clinic_name, c.location, c.description, s.specialty_id, s.name AS specialty "
        "FROM clinics c JOIN specialties s ON s.specialty_id = c.specialty_id AND s.is_deleted = 0 "
        "WHERE c.is_deleted = 0 ORDER BY c.clinic_name"
    )
    return jsonify({"clinics": rows})


@bp.post("/clinics")
@auth_required("admin")
def add_clinic():
    data = get_json()
    name = str(data.get("clinic_name") or "").strip()
    if not name or data.get("specialty_id") is None:
        raise APIError("clinic_name and specialty_id are required", 400)
    cid, _ = execute(
        "INSERT INTO clinics (specialty_id, clinic_name, location, description, is_deleted) VALUES (%s,%s,%s,%s, 0)",
        (require_int(data["specialty_id"], "specialty_id"), name, data.get("location"), data.get("description")),
    )
    return jsonify({"message": "Clinic created", "clinic_id": cid}), 201


@bp.put("/clinics/<int:clinic_id>")
@auth_required("admin")
def update_clinic(clinic_id):
    data = get_json()
    fields = [c for c in ("clinic_name", "location", "description", "specialty_id") if c in data]
    if not fields:
        raise APIError("Nothing to update", 400)
    _, count = execute(
        f"UPDATE clinics SET {', '.join(f'{c} = %s' for c in fields)} WHERE clinic_id = %s AND is_deleted = 0",
        (*[data[c] for c in fields], clinic_id),
    )
    if not count:
        raise APIError("Clinic not found", 404)
    return jsonify({"message": "Clinic updated"})


@bp.delete("/clinics/<int:clinic_id>")
@auth_required("admin")
def delete_clinic(clinic_id):
    _, count = execute(
        "UPDATE clinics SET is_deleted = 1 WHERE clinic_id = %s AND is_deleted = 0",
        (clinic_id,),
    )
    if not count:
        raise APIError("Clinic not found", 404)
    return jsonify({"message": "Clinic soft deleted successfully"})


@bp.post("/slots")
@auth_required("admin")
def add_slots():
    data = get_json()
    doctor_id = require_int(data.get("doctor_id"), "doctor_id")
    if not query_one("SELECT doctor_id FROM doctors WHERE doctor_id = %s AND is_deleted = 0", (doctor_id,)):
        raise APIError("Doctor not found", 404)
    created = svc.create_slots(doctor_id, svc.build_slot_items(data))
    return jsonify({"message": f"{len(created)} slot(s) created", "slot_ids": created}), 201


@bp.get("/appointments")
@auth_required("admin")
def all_appointments():
    rows = svc.list_appointments(status=request.args.get("status"), date=request.args.get("date"))
    active_rows = [app for app in rows if app.get("is_deleted", 0) == 0]
    return jsonify({"appointments": active_rows})


@bp.delete("/appointments/<int:appointment_id>")
@auth_required("admin")
def delete_appointment(appointment_id):
    appointment = query_one("SELECT appointment_id FROM appointments WHERE appointment_id = %s AND is_deleted = 0", (appointment_id,))
    if not appointment:
        raise APIError("Appointment not found", 404)

    execute("UPDATE appointments SET is_deleted = 1 WHERE appointment_id = %s", (appointment_id,))
    return jsonify({"message": "Appointment soft deleted successfully"})


# ---------- Departments / Services / FAQ / Instructions (admin management) ----------
@bp.post("/departments")
@auth_required("admin")
def add_department():
    data = get_json()
    name = str(data.get("name") or "").strip()
    if not name:
        raise APIError("name is required", 400)
    did, _ = execute(
        "INSERT INTO departments (name, name_ar, location, description) VALUES (%s,%s,%s,%s)",
        (name, data.get("name_ar"), data.get("location"), data.get("description")),
    )
    return jsonify({"message": "Department created", "department_id": did}), 201


@bp.put("/departments/<int:department_id>")
@auth_required("admin")
def update_department(department_id):
    data = get_json()
    fields = [c for c in ("name", "name_ar", "location", "description") if c in data]
    if not fields:
        raise APIError("Nothing to update", 400)
    _, count = execute(
        f"UPDATE departments SET {', '.join(f'{c} = %s' for c in fields)} WHERE department_id = %s",
        (*[data[c] for c in fields], department_id),
    )
    if not count:
        raise APIError("Department not found", 404)
    return jsonify({"message": "Department updated"})


@bp.delete("/departments/<int:department_id>")
@auth_required("admin")
def delete_department(department_id):
    _, count = execute("DELETE FROM departments WHERE department_id = %s", (department_id,))
    if not count:
        raise APIError("Department not found", 404)
    return jsonify({"message": "Department deleted"})


@bp.post("/services")
@auth_required("admin")
def add_service():
    data = get_json()
    name = str(data.get("name") or "").strip()
    if not name:
        raise APIError("name is required", 400)
    sid, _ = execute(
        "INSERT INTO services (name, name_ar, description, department_id) VALUES (%s,%s,%s,%s)",
        (name, data.get("name_ar"), data.get("description"), data.get("department_id")),
    )
    return jsonify({"message": "Service created", "service_id": sid}), 201


@bp.put("/services/<int:service_id>")
@auth_required("admin")
def update_service(service_id):
    data = get_json()
    fields = [c for c in ("name", "name_ar", "description", "department_id") if c in data]
    if not fields:
        raise APIError("Nothing to update", 400)
    _, count = execute(
        f"UPDATE services SET {', '.join(f'{c} = %s' for c in fields)} WHERE service_id = %s",
        (*[data[c] for c in fields], service_id),
    )
    if not count:
        raise APIError("Service not found", 404)
    return jsonify({"message": "Service updated"})


@bp.delete("/services/<int:service_id>")
@auth_required("admin")
def delete_service(service_id):
    _, count = execute("DELETE FROM services WHERE service_id = %s", (service_id,))
    if not count:
        raise APIError("Service not found", 404)
    return jsonify({"message": "Service deleted"})


@bp.post("/faq")
@auth_required("admin")
def add_faq():
    data = get_json()
    question = str(data.get("question") or "").strip()
    answer = str(data.get("answer") or "").strip()
    if not question or not answer:
        raise APIError("question and answer are required", 400)
    fid, _ = execute(
        "INSERT INTO faqs (question, question_ar, answer, answer_ar, sort_order) VALUES (%s,%s,%s,%s,%s)",
        (question, data.get("question_ar"), answer, data.get("answer_ar"), int(data.get("sort_order", 0))),
    )
    return jsonify({"message": "FAQ created", "faq_id": fid}), 201


@bp.put("/faq/<int:faq_id>")
@auth_required("admin")
def update_faq(faq_id):
    data = get_json()
    fields = [c for c in ("question", "question_ar", "answer", "answer_ar", "sort_order") if c in data]
    if not fields:
        raise APIError("Nothing to update", 400)
    _, count = execute(
        f"UPDATE faqs SET {', '.join(f'{c} = %s' for c in fields)} WHERE faq_id = %s",
        (*[data[c] for c in fields], faq_id),
    )
    if not count:
        raise APIError("FAQ not found", 404)
    return jsonify({"message": "FAQ updated"})


@bp.delete("/faq/<int:faq_id>")
@auth_required("admin")
def delete_faq(faq_id):
    _, count = execute("DELETE FROM faqs WHERE faq_id = %s", (faq_id,))
    if not count:
        raise APIError("FAQ not found", 404)
    return jsonify({"message": "FAQ deleted"})


@bp.post("/instructions")
@auth_required("admin")
def add_instruction():
    data = get_json()
    title = str(data.get("title") or "").strip()
    content = str(data.get("content") or "").strip()
    if not title or not content:
        raise APIError("title and content are required", 400)
    iid, _ = execute(
        "INSERT INTO instructions (title, title_ar, content, content_ar, sort_order) VALUES (%s,%s,%s,%s,%s)",
        (title, data.get("title_ar"), content, data.get("content_ar"), int(data.get("sort_order", 0))),
    )
    return jsonify({"message": "Instruction created", "instruction_id": iid}), 201


@bp.put("/instructions/<int:instruction_id>")
@auth_required("admin")
def update_instruction(instruction_id):
    data = get_json()
    fields = [c for c in ("title", "title_ar", "content", "content_ar", "sort_order") if c in data]
    if not fields:
        raise APIError("Nothing to update", 400)
    _, count = execute(
        f"UPDATE instructions SET {', '.join(f'{c} = %s' for c in fields)} WHERE instruction_id = %s",
        (*[data[c] for c in fields], instruction_id),
    )
    if not count:
        raise APIError("Instruction not found", 404)
    return jsonify({"message": "Instruction updated"})


@bp.delete("/instructions/<int:instruction_id>")
@auth_required("admin")
def delete_instruction(instruction_id):
    _, count = execute("DELETE FROM instructions WHERE instruction_id = %s", (instruction_id,))
    if not count:
        raise APIError("Instruction not found", 404)
    return jsonify({"message": "Instruction deleted"})