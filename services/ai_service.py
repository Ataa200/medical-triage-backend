import os
import json
import logging
import socket
from http.client import HTTPException as HTTPClientError
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from utils import APIError


log = logging.getLogger(__name__)

# عنوان ثابت لخدمة النموذج المحلية (FastAPI على المنفذ 8000)
AI_ASSESS_URL = os.getenv(
    "AI_ASSESS_URL",
    "http://127.0.0.1:8000/assess",
)


AI_TIMEOUT_SECONDS = 60

ALLOWED_TRIAGE_LEVELS = {
    "EMERGENCY",
    "URGENT",
    "CLINICAL_REVIEW",
    "NEEDSINFO",
    "ROUTINE",
}


def predict(text, gender=None, age=None, patient_id=None):
    """
    استدعاء خدمة MARBERTv2 والترياج على المنفذ 8000.

    لا يوجد انتقال تلقائي إلى الكلمات المفتاحية
    أو إلى تخصص احتياطي عند فشل الخدمة.
    """
    if not isinstance(text, str) or not text.strip():
        raise APIError(
            "يرجى كتابة وصف الأعراض.",
            400,
        )

    payload = {
        "question": text.strip(),
        # لا توجد أسئلة منظمة في صفحة المريض الجديدة.
        # القيم غير المعروفة لا تتحول إلى False.
        "answers": {},
    }

    if gender is not None:
        payload["gender"] = gender
    if age is not None:
        payload["age"] = age
    if patient_id is not None:
        payload["patient_id"] = patient_id

    body = json.dumps(
        payload,
        ensure_ascii=False,
    ).encode("utf-8")

    request = Request(
        AI_ASSESS_URL,
        data=body,
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "Accept": "application/json",
        },
        method="POST",
    )

    try:
        with urlopen(
            request,
            timeout=AI_TIMEOUT_SECONDS,
        ) as response:
            raw = response.read().decode("utf-8")

    except HTTPError as exc:
        log.warning(
            "AI service returned HTTP %s",
            exc.code,
        )
        raise APIError(
            "خدمة التقييم رفضت الطلب أو واجهت خطأ. "
            "راجعي نافذة تشغيل FastAPI.",
            502,
        ) from exc

    except (TimeoutError, socket.timeout) as exc:
        log.warning("AI service timed out")
        raise APIError(
            "انتهت مهلة انتظار خدمة التقييم. "
            "يرجى المحاولة لاحقًا.",
            504,
        ) from exc

    except URLError as exc:
        log.warning("AI service connection failed")
        raise APIError(
            "تعذر الاتصال بخدمة التقييم. "
            "تأكدي من تشغيل FastAPI على المنفذ 8000.",
            503,
        ) from exc

    except (OSError, HTTPClientError) as exc:
        log.warning("AI service transport error")
        raise APIError(
            "حدث خطأ أثناء الاتصال بخدمة التقييم.",
            502,
        ) from exc

    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError) as exc:
        raise APIError(
            "خدمة التقييم أعادت استجابة غير صالحة.",
            502,
        ) from exc

    if not isinstance(data, dict):
        raise APIError(
            "صيغة استجابة خدمة التقييم غير متوقعة.",
            502,
        )

    if data.get("model") != "MARBERTv2":
        raise APIError(
            "الخدمة المتصلة لا تعرّف نموذجها باسم MARBERTv2. "
            "راجعي عنوان الخدمة وملف main.py.",
            502,
        )

    triage = data.get("triage")
    if not isinstance(triage, dict):
        raise APIError(
            "استجابة خدمة التقييم لا تحتوي بيانات triage.",
            502,
        )

    raw_level = triage.get("triage_level")
    if not isinstance(raw_level, str) or not raw_level.strip():
        raise APIError(
            "استجابة خدمة التقييم لا تحتوي triage_level صالحًا.",
            502,
        )

    level = raw_level.strip().upper()
    if level not in ALLOWED_TRIAGE_LEVELS:
        raise APIError(
            f"مستوى الفرز غير معروف من خدمة التقييم: {level}",
            502,
        )

    triage_normalized = dict(triage)
    triage_normalized["triage_level"] = level

    specialty = data.get("clinic_suggestion")
    if level != "EMERGENCY" and (not isinstance(specialty, str) or not specialty.strip()):
        raise APIError(
            "خدمة التقييم لم ترجع اقتراح عيادة صالحًا.",
            502,
        )

    urgent = bool(data.get("urgent")) or level in {"EMERGENCY", "URGENT"}

    return {
        "specialty": specialty.strip() if isinstance(specialty, str) else None,
        "confidence": data.get("confidence"),
        "model_version": data.get("model_version") or "MARBERTv2",
        "triage": triage_normalized,
        "triage_method": data.get("triage_method") or "experimental_rules",
        "answers_summary": data.get("answers_summary"),
        "urgent": urgent,
    }
