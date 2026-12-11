import re
from datetime import datetime, date, time, timedelta
from zoneinfo import ZoneInfo
from flask import request
from config import Config

class APIError(Exception):
    def __init__(self, message, status=400, errors=None):
        super().__init__(message)
        self.message = message
        self.status = status
        self.errors = errors

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_RE = re.compile(r"^\+?\d{8,15}$")

def now_local():
    try:
        return datetime.now(ZoneInfo(Config.TIMEZONE)).replace(tzinfo=None)
    except Exception:
        return datetime.now()

def get_json():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise APIError("JSON body is required", 400)
    return data

def parse_date(value, field="date"):
    try:
        return datetime.strptime(str(value), "%Y-%m-%d").date()
    except (ValueError, TypeError):
        raise APIError(f"Invalid {field}, expected YYYY-MM-DD", 400)

def parse_time(value, field="time"):
    for fmt in ("%H:%M", "%H:%M:%S"):
        try:
            return datetime.strptime(str(value), fmt).time()
        except (ValueError, TypeError):
            continue
    raise APIError(f"Invalid {field}, expected HH:MM", 400)

def require_int(value, field):
    try:
        return int(value)
    except (ValueError, TypeError):
        raise APIError(f"{field} must be an integer", 400)

def to_timedelta(value):
    if isinstance(value, timedelta):
        return value
    if isinstance(value, time):
        return timedelta(hours=value.hour, minutes=value.minute, seconds=value.second)
    raise ValueError("Unsupported time value")

def slot_start(slot_date, start_time):
    return datetime.combine(slot_date, datetime.min.time()) + to_timedelta(start_time)
