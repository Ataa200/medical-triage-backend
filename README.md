# AI Medical Triage - Backend (Flask + MySQL)

## Running the Application (Local & Production)

```bash
python -m venv venv && source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                  # Update DB_*, SECRET_KEY, CORS_ORIGINS, and AI_ASSESS_URL
mysql -u root -p < database/schema.sql                # Create the database and 9 core tables
python seed.py                                        # Seed sample data (optional)

# Local development (default port in app.py is 7860)
PORT=7860 python app.py                               # http://localhost:7860

# Production (Render / Hosting)
gunicorn app:app --bind 0.0.0.0:$PORT --timeout 120

# Testing
pytest                                                # Unit tests without database
RUN_DB_TESTS=1 pytest                                 # Include database & booking endpoint tests
```

Demo Accounts: `admin@hospital.com / Admin@1234` , `doctor1@hospital.com / Doctor@1234`

## Required Environment Variables (`.env`)

Make sure to configure the following variables in your `.env` file or hosting dashboard:

* **Database (MySQL):** `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`
* **Security & CORS:** `SECRET_KEY`, `CORS_ORIGINS` (comma-separated allowed origins)
* **Server:** `PORT` (default: `7860`)
* **AI Service Integration:** `AI_ASSESS_URL`, `AI_TIMEOUT_SECONDS`

## Authentication, Limits & Error Handling

* **Authentication:** All protected endpoints require the header: `Authorization: Bearer <token>`.
* **Error Format:** `{"error": "...", "details": {...}}` with automatic MySQL error handling (`409` for duplicate entries or foreign-key constraints in use, `400` for invalid references, `500` for database errors).
* **Request Size Limit:** **1 MB** (`MAX_CONTENT_LENGTH = 1024 * 1024`).
* **CORS Settings:** Allowed origins are loaded from `Config.CORS_ORIGINS`. `supports_credentials` is enabled only when the origin is not `*`.
* **JSON Encoding:** Supports Arabic characters directly (`ensure_ascii = False`) and automatically formats dates, times, timedeltas, and `Decimal` values.

## Core Endpoints (Triage & Booking System)

| Method | Path | Role |
| :--- | :--- | :--- |
| GET | `/api/health` | Public (server health check) |
| POST | `/api/register` | Public |
| POST | `/api/login` | Public |
| GET | `/api/me` | Any authenticated user |
| GET | `/api/specialties` | Public |
| POST | `/api/analyze` | patient |
| GET | `/api/symptoms/history` | patient |
| GET | `/api/doctors` | Any authenticated user |
| GET | `/api/slots/doctor/<id>` | Any authenticated user |
| POST/GET/PUT | `/api/appointments...` | patient / doctor / admin |
| GET/POST/PUT/DELETE | `/api/doctor/...` | doctor |
| GET/POST/PUT/DELETE | `/api/admin/...` | admin |

## AI Service Integration

The Flask backend (`app.py`) does not load or run the AI model weights locally inside the same process. Instead, it forwards symptom analysis requests to an external, standalone **AI Service (FastAPI / MARBERTv2)** using the following environment variables:

* `AI_ASSESS_URL`: Target endpoint URL for the triage/assessment service.
* `AI_TIMEOUT_SECONDS`: Request timeout in seconds.
