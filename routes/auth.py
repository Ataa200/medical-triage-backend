from flask import Blueprint, g, jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash
from auth_utils import auth_required, create_token
from db import query_one, transaction
from utils import EMAIL_RE, PHONE_RE, APIError, get_json, parse_date

bp = Blueprint("auth", __name__, url_prefix="/api")

@bp.post("/register")
def register():
    data = get_json()
    name = str(data.get("name") or "").strip()
    email = str(data.get("email") or "").strip().lower()
    password = str(data.get("password") or "")
    phone = str(data.get("phone") or "").strip() or None
    dob = data.get("date_of_birth") or None
    errors = {}
    if len(name) < 2 or len(name) > 120: errors["name"] = "Name must be 2-120 characters"
    if not EMAIL_RE.match(email) or len(email) > 190: errors["email"] = "Invalid email address"
    if len(password) < 8: errors["password"] = "Password must be at least 8 characters"
    if phone and not PHONE_RE.match(phone): errors["phone"] = "Invalid phone number"
    if dob:
        try: dob = parse_date(dob, "date_of_birth")
        except APIError as e: errors["date_of_birth"] = e.message
    if errors: raise APIError("Validation failed", 400, errors)
    if query_one("SELECT user_id FROM users WHERE email = %s", (email,)):
        raise APIError("This email is already registered", 409)
    with transaction() as cur:
        cur.execute("INSERT INTO users (name, email, password, role) VALUES (%s, %s, %s, 'patient')", (name, email, generate_password_hash(password)))
        user_id = cur.lastrowid
        cur.execute("INSERT INTO patients (user_id, phone, date_of_birth) VALUES (%s, %s, %s)", (user_id, phone, dob))
        patient_id = cur.lastrowid
    return jsonify({"message": "Registration successful", "token": create_token(user_id, "patient"),
                     "user": {"user_id": user_id, "patient_id": patient_id, "name": name, "email": email, "role": "patient"}}), 201

@bp.post("/login")
def login():
    data = get_json()
    email = str(data.get("email") or "").strip().lower()
    password = str(data.get("password") or "")
    if not email or not password: raise APIError("Email and password are required", 400)
    user = query_one("SELECT user_id, name, email, password, role FROM users WHERE email = %s", (email,))
    if not user or not check_password_hash(user["password"], password):
        raise APIError("Invalid email or password", 401)
    return jsonify({"message": "Login successful", "token": create_token(user["user_id"], user["role"]),
                     "user": {k: user[k] for k in ("user_id", "name", "email", "role")}})

@bp.get("/me")
@auth_required()
def me():
    return jsonify({"user": g.user})
