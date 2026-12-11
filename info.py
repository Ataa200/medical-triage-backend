"""
Endpoints معلومات عامة ثابتة عن المستشفى (أقسام / خدمات / أسئلة شائعة / تعليمات).
هذي بيانات للعرض فقط (Public GET)، منفصلة عن منطق التحليل والحجز.
نفس الصيغة المتفق عليها: id, name, location لكل سجل.
"""
from flask import Blueprint, jsonify
from db import query_all, query_one
from utils import APIError

bp = Blueprint("info", __name__, url_prefix="/api")


@bp.get("/departments")
def list_departments():
    rows = query_all("SELECT department_id AS id, name, name_ar, location, description FROM departments ORDER BY name")
    return jsonify(rows)


@bp.get("/departments/<int:department_id>")
def get_department(department_id):
    row = query_one("SELECT department_id AS id, name, name_ar, location, description FROM departments WHERE department_id = %s", (department_id,))
    if not row:
        raise APIError("Department not found", 404)
    return jsonify(row)


@bp.get("/services")
def list_services():
    rows = query_all(
        "SELECT sv.service_id AS id, sv.name, sv.name_ar, sv.description, "
        "sv.department_id, d.name AS department_name "
        "FROM services sv LEFT JOIN departments d ON d.department_id = sv.department_id ORDER BY sv.name"
    )
    return jsonify(rows)


@bp.get("/faq")
def list_faq():
    rows = query_all(
        "SELECT faq_id AS id, question, question_ar, answer, answer_ar "
        "FROM faqs ORDER BY sort_order, faq_id"
    )
    return jsonify(rows)


@bp.get("/instructions")
def list_instructions():
    rows = query_all(
        "SELECT instruction_id AS id, title, title_ar, content, content_ar "
        "FROM instructions ORDER BY sort_order, instruction_id"
    )
    return jsonify(rows)
