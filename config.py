import os
from pathlib import Path
from dotenv import load_dotenv

# تحميل ملف .env من مجلد backend إن وُجد دون كسر متغيرات البيئة السحابية (مثل Hugging Face Secrets)
ENV_PATH = Path(__file__).resolve().parent / ".env"
load_dotenv(dotenv_path=ENV_PATH, override=False)


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-secret-change-me")
    JWT_EXPIRE_HOURS = int(os.getenv("JWT_EXPIRE_HOURS", "12"))

    # إعدادات قاعدة البيانات (الافتراضي محلي، وتُستبدل تلقائياً بقيم Aiven عبر متغيرات البيئة)
    DB_HOST = os.getenv("DB_HOST", "127.0.0.1")
    DB_PORT = int(os.getenv("DB_PORT", "3307"))
    DB_USER = os.getenv("DB_USER", "root")
    DB_PASSWORD = os.getenv("DB_PASSWORD", "")
    DB_NAME = os.getenv("DB_NAME", "medical_triage")
    DB_POOL_SIZE = int(os.getenv("DB_POOL_SIZE", "10"))

    # إعدادات SSL لقاعدة Aiven (تُفعّل تلقائياً إذا لم يكن المضيف محلياً)
    DB_SSL_MODE = os.getenv("DB_SSL_MODE", "").strip().upper()
    DB_SSL_CA = os.getenv("DB_SSL_CA", "").strip()

    @classmethod
    def is_local_db(cls) -> bool:
        return cls.DB_HOST in ("127.0.0.1", "localhost")

    @classmethod
    def ssl_required(cls) -> bool:
        if cls.DB_SSL_MODE in ("REQUIRED", "VERIFY_CA", "VERIFY_IDENTITY", "TRUE", "1"):
            return True
        if cls.DB_SSL_MODE in ("DISABLED", "FALSE", "0"):
            return False
        return not cls.is_local_db()

    CORS_ORIGINS = [
        o.strip()
        for o in os.getenv("CORS_ORIGINS", "*").split(",")
        if o.strip()
    ]
    TIMEZONE = os.getenv("APP_TIMEZONE", "Asia/Riyadh")
    MODEL_PATH = os.getenv("MODEL_PATH", "")
    MODEL_VERSION = os.getenv("MODEL_VERSION", "rule-based-v1")