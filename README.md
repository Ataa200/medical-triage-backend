# AI Medical Triage - Backend (Flask + MySQL)

## التشغيل
```bash
python -m venv venv && source venv/bin/activate      # ويندوز: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                  # عدلي DB_PASSWORD و SECRET_KEY
mysql -u root -p < database/schema.sql                 # ينشئ الداتابيس والجداول
python seed.py                                         # بيانات تجريبية
python app.py                                          # http://localhost:5000
pytest                                                 # اختبارات بدون داتابيس
RUN_DB_TESTS=1 pytest                                  # + اختبار الحجز والـ endpoints العامة
```
حسابات التجربة: `admin@hospital.com / Admin@1234` ، `doctor1@hospital.com / Doctor@1234`

## المصادقة
كل الطلبات المحمية تحتاج: `Authorization: Bearer <token>`. الأخطاء بصيغة `{"error": "...", "details": {...}}`.

## Endpoints الأساسية (نظام الحجز)
| Method | Path | الدور |
|---|---|---|
| POST | /api/register | عام |
| POST | /api/login | عام |
| GET | /api/me | أي مسجل |
| GET | /api/specialties | عام |
| POST | /api/analyze | patient |
| GET | /api/symptoms/history | patient |
| GET | /api/doctors | أي مسجل |
| GET | /api/slots/doctor/<id> | أي مسجل |
| POST/GET/PUT | /api/appointments... | patient/doctor/admin |
| GET/POST/PUT/DELETE | /api/doctor/... | doctor |
| GET/POST/PUT/DELETE | /api/admin/... | admin |

## Endpoints معلومات عامة (إضافية، Public)
نفس الصيغة اللي اتفقتوا عليها بالتوثيق (`id, name, location`)، بدون توكن:

| Function | Method | Endpoint | Response |
|---|---|---|---|
| Get Departments | GET | /api/departments | `[{id, name, name_ar, location, description}]` |
| Get Department | GET | /api/departments/{id} | `{id, name, name_ar, location, description}` |
| Get Services | GET | /api/services | `[{id, name, name_ar, description, department_id, department_name}]` |
| Get FAQ | GET | /api/faq | `[{id, question, question_ar, answer, answer_ar}]` |
| Get Instructions | GET | /api/instructions | `[{id, title, title_ar, content, content_ar}]` |

مثال:
```
GET /api/departments
```
يرجع:
```json
[
  {"id": 1, "name": "Nursing", "name_ar": "التمريض", "location": "Ground Floor", "description": "..."}
]
```

إدارتها (إضافة/تعديل/حذف) من الأدمن فقط: `POST/PUT/DELETE /api/admin/departments`, `/services`, `/faq`, `/instructions`.

## ربط موديل الـ AI
النظام يستخدم حاليًا قواعد مؤقتة (`services/ai_service.py`). لما يجهز الموديل الحقيقي، حطي مساره في `.env` عبر `MODEL_PATH` وفعّلي `scikit-learn` و`joblib` بـ requirements.txt.
