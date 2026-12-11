import time
import unicodedata

from flask import Blueprint, g, jsonify

from auth_utils import auth_required, get_patient_id
from db import query_all, query_one, transaction
from services.ai_service import predict
from utils import APIError, get_json


bp = Blueprint(
    "symptoms",
    __name__,
    url_prefix="/api",
)

MAX_SYMPTOMS_LENGTH = 2000

DISCLAIMER = (
    "اقتراح العيادة ليس تشخيصًا طبيًا. "
    "نتيجة الفرز التجريبي لا تثبت سلامة الحالة "
    "أو ملاءمة انتظار الموعد."
)

HIGH_SEVERITY_LEVELS = {"EMERGENCY", "URGENT", "HIGH", "SEVERE"}

MALE_VALUES = {"m", "male", "ذكر", "رجل"}
FEMALE_VALUES = {"f", "female", "أنثى", "انثى", "امرأة", "امراة"}

# نملأ هذه الخريطة فقط عندما تختلف أسماء النموذج
# عن name وname_ar في قاعدة البيانات.
CLINIC_TO_SPECIALTY_ID = {}


def normalize_gender(gender):
    """
    توحيد قيمة الجنس إلى 'male' أو 'female' أو None.
    """
    if not isinstance(gender, str):
        return None
    val = gender.strip().casefold()
    if val in MALE_VALUES:
        return "male"
    if val in FEMALE_VALUES:
        return "female"
    return None


def normalize_specialty_name(value):
    """
    توحيد شكلي محدود للمطابقة:
    Unicode والمسافات وحالة الأحرف.
    """
    if not isinstance(value, str):
        return ""

    value = unicodedata.normalize("NFKC", value)
    return " ".join(value.casefold().split())


def is_specialty_eligible(specialty, gender):
    """
    التحقق من أهلية التخصص حسب الجنس بناءً على الترقيم 1 إلى 13.
    استبعاد النساء والولادة (specialty_id = 1) إذا كان المريض ذكراً.
    """
    if not specialty:
        return False

    norm_gender = normalize_gender(gender)
    if norm_gender != "male":
        return True

    spec_id = (
        specialty.get("specialty_id")
        if isinstance(specialty, dict)
        else getattr(specialty, "specialty_id", None)
    )
    name_ar = normalize_specialty_name(
        specialty.get("name_ar")
        if isinstance(specialty, dict)
        else getattr(specialty, "name_ar", "")
    )
    name_en = normalize_specialty_name(
        specialty.get("name")
        if isinstance(specialty, dict)
        else getattr(specialty, "name", "")
    )

    if (
        spec_id == 1
        or name_ar == normalize_specialty_name("النساء والولادة")
        or "obstetrics" in name_en
        or "gynecology" in name_en
    ):
        return False

    return True


def filter_specialty_by_eligibility(specialties_list, gender):
    """
    فلترة قائمة تخصصات أو عيادات حسب أهلية الجنس.
    """
    if not specialties_list:
        return []

    return [
        item
        for item in specialties_list
        if is_specialty_eligible(item, gender)
    ]


def pick_fallback_specialty(specialties, gender):
    """
    اختيار تخصص بديل مؤهل من قاعدة البيانات عند عدم ملاءمة التخصص المقترح للجنس.
    """
    eligible = filter_specialty_by_eligibility(specialties, gender)
    if not eligible:
        raise APIError(
            "لا توجد تخصصات متاحة وملائمة لبيانات المريض الحالية.",
            409,
        )

    preferred_order = [
        "الغدد الصماء",
        "الطب النفسي",
        "العظام",
        "القلب",
        "الجهاز الهضمي",
    ]
    for name in preferred_order:
        for sp in eligible:
            if (sp.get("name_ar") or "").strip() == name:
                return sp

    return eligible[0]


def resolve_specialty(model_label, gender=None):
    """
    تحويل اسم العيادة الناتج من النموذج
    إلى تخصص محدد في قاعدة البيانات، مع تحويل تلقائي لتخصص بديل مؤهل إذا لزم.
    """
    if not isinstance(model_label, str) or not model_label.strip():
        raise APIError(
            "النموذج لم يُرجع اسم عيادة صالحًا.",
            502,
        )

    model_label = model_label.strip()
    specialties = query_all(
        """
        SELECT specialty_id, name, name_ar, description
        FROM specialties
        ORDER BY specialty_id
        """
    )

    configured_id = CLINIC_TO_SPECIALTY_ID.get(model_label)

    if configured_id is not None:
        if (
            not isinstance(configured_id, int)
            or isinstance(configured_id, bool)
            or configured_id <= 0
        ):
            raise APIError(
                "إعداد خريطة العيادات غير صالح.",
                500,
            )

        specialty = next(
            (s for s in specialties if s.get("specialty_id") == configured_id),
            None,
        )

        if not specialty:
            raise APIError(
                "معرف التخصص الموجود في خريطة العيادات "
                "غير موجود في قاعدة البيانات.",
                500,
            )

        if is_specialty_eligible(specialty, gender):
            return specialty

        return pick_fallback_specialty(specialties, gender)

    target = normalize_specialty_name(model_label)

    matches = [
        specialty
        for specialty in specialties
        if (
            normalize_specialty_name(specialty.get("name")) == target
            or normalize_specialty_name(specialty.get("name_ar")) == target
        )
    ]

    if len(matches) == 1:
        matched = matches[0]
        if is_specialty_eligible(matched, gender):
            return matched
        return pick_fallback_specialty(specialties, gender)

    if len(matches) > 1:
        eligible_matches = filter_specialty_by_eligibility(matches, gender)
        if eligible_matches:
            return eligible_matches[0]
        return pick_fallback_specialty(specialties, gender)

    raise APIError(
        "لم نجد مطابقة لعيادة النموذج في جدول specialties. "
        "يلزم إعداد خريطة أسماء العيادات قبل الحجز.",
        409,
    )


def get_patient_demographics(patient_id):
    """
    محاولة جلب جنس وعمر المريض بأمان إن كانت الأعمدة موجودة.
    """
    try:
        row = query_one(
            "SELECT * FROM patients WHERE patient_id = %s",
            (patient_id,),
        )
        if not row:
            row = query_one(
                "SELECT * FROM patients WHERE id = %s",
                (patient_id,),
            )
        if isinstance(row, dict):
            gender = (
                row.get("gender")
                or row.get("sex")
                or row.get("patient_gender")
            )
            age = row.get("age")

            if not gender and row.get("user_id") is not None:
                u_row = query_one(
                    "SELECT * FROM users WHERE user_id = %s",
                    (row.get("user_id"),),
                )
                if not u_row:
                    u_row = query_one(
                        "SELECT * FROM users WHERE id = %s",
                        (row.get("user_id"),),
                    )
                if isinstance(u_row, dict):
                    gender = u_row.get("gender") or u_row.get("sex")

            return gender, age
    except Exception:
        pass
    return None, None


@bp.post("/analyze")
@auth_required("patient")
def analyze():
    data = get_json()

    if not isinstance(data, dict):
        raise APIError(
            "يجب إرسال كائن JSON.",
            400,
        )

    text = data.get("symptoms")

    if not isinstance(text, str):
        raise APIError(
            "يرجى إرسال وصف الأعراض في الحقل symptoms كنص.",
            400,
        )

    text = text.strip()

    if len(text) < 3:
        raise APIError(
            "يرجى وصف الأعراض بثلاثة أحرف على الأقل.",
            400,
        )

    if len(text) > MAX_SYMPTOMS_LENGTH:
        raise APIError(
            f"وصف الأعراض طويل جدًا؛ الحد الأقصى "
            f"{MAX_SYMPTOMS_LENGTH} حرف.",
            400,
        )

    patient_id = get_patient_id(g.user["user_id"])

    if not patient_id:
        raise APIError(
            "لم نجد ملف المريض المرتبط بالحساب.",
            404,
        )

    gender, age = get_patient_demographics(patient_id)

    started = time.perf_counter()

    # التخصص ونتيجة التقييم يأتيان من خدمة الخادم،
    # ولا نأخذهما من مدخلات المتصفح.
    result = predict(
        text=text,
        gender=gender,
        age=age,
        patient_id=patient_id,
    )

    triage = dict(result["triage"])
    level = str(triage.get("triage_level", "")).strip().upper()
    is_urgent = bool(result.get("urgent")) or level in {"EMERGENCY", "URGENT"}
    high_severity = is_urgent or (level in HIGH_SEVERITY_LEVELS)

    triage["triage_level"] = level
    triage["urgent"] = is_urgent
    triage["high_severity"] = high_severity

    specialty = None
    clinic = None

    # المسار الطارئ لا ينشئ توقع تخصص للحجز العادي.
    if level != "EMERGENCY":
        specialty = resolve_specialty(result["specialty"], gender=gender)

        clinic = query_one(
            """
            SELECT clinic_id, clinic_name, location
            FROM clinics
            WHERE specialty_id = %s
            ORDER BY clinic_id
            LIMIT 1
            """,
            (specialty["specialty_id"],),
        )

    with transaction() as cur:
        cur.execute(
            """
            INSERT INTO symptoms (
                patient_id,
                symptom_text
            )
            VALUES (%s, %s)
            """,
            (patient_id, text),
        )

        symptom_id = cur.lastrowid

        if specialty is not None:
            cur.execute(
                """
                INSERT INTO predictions (
                    symptom_id,
                    specialty_id,
                    confidence,
                    model_version
                )
                VALUES (%s, %s, %s, %s)
                """,
                (
                    symptom_id,
                    specialty["specialty_id"],
                    result.get("confidence"),
                    result["model_version"],
                ),
            )

    elapsed = round(time.perf_counter() - started, 3)

    return jsonify({
        "symptom_id": symptom_id,
        "symptoms_saved": True,
        "prediction_saved": specialty is not None,
        "triage_saved": False,
        "specialty": specialty,
        "clinic": clinic,
        "clinic_suggestion": (
            specialty["name_ar"]
            if specialty is not None
            else None
        ),
        "confidence": result.get("confidence"),
        "model_version": result["model_version"],
        "triage": triage,
        "triage_level": level,
        "high_severity": high_severity,
        "triage_method": result["triage_method"],
        "answers_summary": result.get("answers_summary"),
        "urgent": is_urgent,
        "urgent_message": (
            triage.get("message")
            if level in {"EMERGENCY", "URGENT"}
            else None
        ),
        "diagnosis": None,
        "booking": None,
        "prototype_only": True,
        "disclaimer": DISCLAIMER,
        "processing_time_sec": elapsed,
    })


@bp.get("/symptoms/history")
@auth_required("patient")
def history():
    patient_id = get_patient_id(g.user["user_id"])

    if not patient_id:
        raise APIError(
            "لم نجد ملف المريض المرتبط بالحساب.",
            404,
        )

    rows = query_all(
        """
        SELECT
            sy.symptom_id,
            sy.symptom_text,
            sy.created_at,
            s.specialty_id,
            s.name AS specialty,
            s.name_ar AS specialty_ar,
            pr.confidence,
            pr.model_version
        FROM symptoms sy
        LEFT JOIN predictions pr
            ON pr.symptom_id = sy.symptom_id
        LEFT JOIN specialties s
            ON s.specialty_id = pr.specialty_id
        WHERE sy.patient_id = %s
        ORDER BY sy.created_at DESC, sy.symptom_id DESC
        LIMIT 50
        """,
        (patient_id,),
    )

    return jsonify({
        "history": rows,
    })