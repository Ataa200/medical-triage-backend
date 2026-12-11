import os
import pytest
from app import app
from services.ai_service import predict

@pytest.fixture
def client():
    app.config["TESTING"] = True
    return app.test_client()

@pytest.mark.parametrize("text,expected", [
    ("بطني يعورني وعندي غثيان", "Gastroenterology"),
    ("أشعر بألم في صدري", "Cardiology"),
    ("عندي طفح جلدي", "Dermatology"),
    ("عندي صداع شديد", "Neurology"),
    ("كتمة عندي وكحة", "Pulmonology"),
    ("my stomach hurts and nausea", "Gastroenterology"),
    ("كلام غير مفهوم", "General Medicine"),
])
def test_predict(text, expected):
    result = predict(text)
    assert result["specialty"] == expected
    assert 0 <= result["confidence"] <= 1

def test_urgent_flag():
    assert predict("عندي ضيق تنفس شديد")["urgent"] is True
    assert predict("عندي صداع خفيف")["urgent"] is False

def test_health(client):
    assert client.get("/api/health").get_json() == {"status": "ok"}

def test_register_validation(client):
    r = client.post("/api/register", json={"name": "a", "email": "bad", "password": "123"})
    assert r.status_code == 400
    assert set(r.get_json()["details"]) >= {"name", "email", "password"}

def test_login_missing_fields(client):
    assert client.post("/api/login", json={}).status_code == 400

@pytest.mark.parametrize("path", ["/api/analyze", "/api/appointments", "/api/doctors", "/api/admin/stats", "/api/doctor/profile"])
def test_protected_routes_need_token(client, path):
    assert client.open(path, method="POST" if path == "/api/analyze" else "GET").status_code == 401

# الـ endpoints الجديدة (public, بدون توكن)
@pytest.mark.skipif(not os.getenv("RUN_DB_TESTS"), reason="needs MySQL + seed data")
def test_public_info_endpoints(client):
    r = client.get("/api/departments")
    assert r.status_code == 200
    departments = r.get_json()
    assert isinstance(departments, list) and departments
    assert set(departments[0]) >= {"id", "name", "location"}

    dep_id = departments[0]["id"]
    r = client.get(f"/api/departments/{dep_id}")
    assert r.status_code == 200 and r.get_json()["id"] == dep_id
    assert client.get("/api/departments/999999").status_code == 404

    assert client.get("/api/services").status_code == 200
    assert client.get("/api/faq").status_code == 200
    assert client.get("/api/instructions").status_code == 200

@pytest.mark.skipif(not os.getenv("RUN_DB_TESTS"), reason="needs MySQL + seed data")
def test_full_booking_flow(client):
    import uuid
    email = f"t{uuid.uuid4().hex[:8]}@test.com"
    r = client.post("/api/register", json={"name": "Test User", "email": email, "password": "Password123", "phone": "0501234567"})
    assert r.status_code == 201
    h = {"Authorization": f"Bearer {r.get_json()['token']}"}

    r = client.post("/api/analyze", json={"symptoms": "بطني يعورني وعندي غثيان"}, headers=h)
    assert r.status_code == 200
    body = r.get_json()
    assert body["specialty"]["name"] == "Gastroenterology"

    doctors = client.get(f"/api/doctors?specialty={body['specialty']['specialty_id']}", headers=h).get_json()["doctors"]
    assert doctors
    doctor_id = doctors[0]["doctor_id"]

    slots = client.get(f"/api/slots/doctor/{doctor_id}?available_only=1", headers=h).get_json()["slots"]
    slot_id = slots[0]["slot_id"]

    r = client.post("/api/appointments", json={"slot_id": slot_id, "doctor_id": doctor_id, "symptom_id": body["symptom_id"]}, headers=h)
    assert r.status_code == 201
    appt_id = r.get_json()["appointment"]["appointment_id"]

    assert client.post("/api/appointments", json={"slot_id": slot_id}, headers=h).status_code == 409
    assert client.get("/api/admin/stats", headers=h).status_code == 403
    assert client.put(f"/api/appointments/{appt_id}/cancel", headers=h).status_code == 200
    assert client.post("/api/appointments", json={"slot_id": slot_id}, headers=h).status_code == 201
