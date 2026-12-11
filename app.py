import logging
import os
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from flask import Flask, jsonify
from flask.json.provider import DefaultJSONProvider
from flask_cors import CORS
from mysql.connector import errors as mysql_errors
from werkzeug.exceptions import HTTPException
from config import Config
from utils import APIError

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("triage")


class AppJSONProvider(DefaultJSONProvider):
    ensure_ascii = False
    sort_keys = False

    @staticmethod
    def default(o):
        if isinstance(o, datetime):
            return o.strftime("%Y-%m-%d %H:%M:%S")
        if isinstance(o, date):
            return o.isoformat()
        if isinstance(o, timedelta):
            minutes = int(o.total_seconds() // 60)
            return f"{minutes // 60:02d}:{minutes % 60:02d}"
        if isinstance(o, time):
            return o.strftime("%H:%M")
        if isinstance(o, Decimal):
            return float(o)
        return DefaultJSONProvider.default(o)


def create_app():
    app = Flask(__name__)
    app.config["SECRET_KEY"] = Config.SECRET_KEY
    app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024
    app.json = AppJSONProvider(app)

    cors_origins = Config.CORS_ORIGINS if Config.CORS_ORIGINS else ["*"]
    allow_creds = "*" not in cors_origins

    CORS(
        app,
        resources={r"/api/*": {"origins": cors_origins}},
        allow_headers=["Content-Type", "Authorization"],
        methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        supports_credentials=allow_creds,
    )

    from routes import admin, appointments, auth, doctor_panel, doctors, info, symptoms

    for module in (auth, symptoms, doctors, appointments, doctor_panel, admin, info):
        app.register_blueprint(module.bp)

    @app.get("/api/health")
    def health():
        return jsonify({"status": "ok"})

    @app.errorhandler(APIError)
    def handle_api_error(e):
        body = {"error": e.message}
        if e.errors:
            body["details"] = e.errors
        return jsonify(body), e.status

    @app.errorhandler(mysql_errors.IntegrityError)
    def handle_integrity(e):
        if e.errno == 1062:
            return jsonify({"error": "Duplicate entry, this record already exists"}), 409
        if e.errno == 1451:
            return jsonify({"error": "This record is in use and cannot be deleted"}), 409
        if e.errno == 1452:
            return jsonify({"error": "Invalid reference to a related record"}), 400
        log.exception("Integrity error")
        return jsonify({"error": "Invalid data"}), 400

    @app.errorhandler(mysql_errors.Error)
    def handle_db(e):
        log.exception("Database error")
        return jsonify({"error": "Database error, please try again later"}), 500

    @app.errorhandler(HTTPException)
    def handle_http(e):
        return jsonify({"error": e.description}), e.code

    @app.errorhandler(Exception)
    def handle_unexpected(e):
        log.exception("Unexpected error")
        return jsonify({"error": "Internal server error"}), 500

    return app


app = create_app()

if __name__ == "__main__":
    from routes import appointments

    port = int(os.getenv("PORT", "7860"))

    print("\n========== BACKEND DIAGNOSTICS ==========", flush=True)
    print("APP FILE:", os.path.abspath(__file__), flush=True)
    print("APPOINTMENTS FILE:", appointments.__file__, flush=True)
    print("PORT:", port, flush=True)
    print("\nREGISTERED ROUTES:", flush=True)
    for rule in sorted(app.url_map.iter_rules(), key=lambda item: item.rule):
        methods = ", ".join(sorted(rule.methods - {"HEAD", "OPTIONS"}))
        print(f"{methods:12} {rule.rule} -> {rule.endpoint}", flush=True)
    print("========================================\n", flush=True)

    app.run(
        host="0.0.0.0",
        port=port,
        debug=False,
        use_reloader=False,
    )