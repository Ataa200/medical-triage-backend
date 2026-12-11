from datetime import datetime, timedelta, timezone
from functools import wraps
import jwt
from flask import g, request
from config import Config
from db import query_one
from utils import APIError

def create_token(user_id, role):
    now = datetime.now(timezone.utc)
    payload = {"sub": str(user_id), "role": role, "iat": now, "exp": now + timedelta(hours=Config.JWT_EXPIRE_HOURS)}
    return jwt.encode(payload, Config.SECRET_KEY, algorithm="HS256")

def auth_required(*roles):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            header = request.headers.get("Authorization", "")
            if not header.startswith("Bearer "):
                raise APIError("Authentication token is missing", 401)
            try:
                payload = jwt.decode(header[7:], Config.SECRET_KEY, algorithms=["HS256"])
                user_id = int(payload["sub"])
            except jwt.ExpiredSignatureError:
                raise APIError("Token has expired, please log in again", 401)
            except (jwt.InvalidTokenError, KeyError, ValueError):
                raise APIError("Invalid token", 401)
            user = query_one("SELECT user_id, name, email, role FROM users WHERE user_id = %s", (user_id,))
            if not user:
                raise APIError("User no longer exists", 401)
            if roles and user["role"] not in roles:
                raise APIError("You do not have permission to access this resource", 403)
            g.user = user
            return fn(*args, **kwargs)
        return wrapper
    return decorator

def get_patient_id(user_id):
    row = query_one("SELECT patient_id FROM patients WHERE user_id = %s", (user_id,))
    if not row:
        raise APIError("Patient profile not found", 403)
    return row["patient_id"]

def get_doctor_id(user_id):
    row = query_one("SELECT doctor_id FROM doctors WHERE user_id = %s", (user_id,))
    if not row:
        raise APIError("Doctor profile not found", 403)
    return row["doctor_id"]
