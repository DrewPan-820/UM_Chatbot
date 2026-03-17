"""
Django settings for um_application_chatbox project.

留学申请答疑 Agentic RAG 聊天机器人 - 后端服务配置
"""

import os
from pathlib import Path

# ---------------------------------------------------------------------------
# 基础路径
# ---------------------------------------------------------------------------
BASE_DIR: Path = Path(__file__).resolve().parent.parent

# ---------------------------------------------------------------------------
# 安全 & 调试
# ---------------------------------------------------------------------------
SECRET_KEY: str = os.getenv(
    "DJANGO_SECRET_KEY",
    "django-insecure-change-me-in-production-!@#$%^&*()",
)

DEBUG: bool = os.getenv("DJANGO_DEBUG", "True").lower() in ("true", "1", "yes")

ALLOWED_HOSTS: list[str] = os.getenv("DJANGO_ALLOWED_HOSTS", "*").split(",")
ADMIN_INVITE_CODE: str = os.getenv("ADMIN_INVITE_CODE", "")

# 用户画像提取策略（可通过 env 调整）
PROFILE_LOW_CONFIDENCE_THRESHOLD: float = float(
    os.getenv("PROFILE_LOW_CONFIDENCE_THRESHOLD", "0.7"),
)
PROFILE_PARSE_TIMEOUT_SECONDS: int = int(
    os.getenv("PROFILE_PARSE_TIMEOUT_SECONDS", "45"),
)
PROFILE_REQUIRED_FIELDS: list[str] = [
    f.strip()
    for f in os.getenv(
        "PROFILE_REQUIRED_FIELDS",
        "",
    ).split(",")
    if f.strip()
]

# ---------------------------------------------------------------------------
# 已安装应用
# ---------------------------------------------------------------------------
INSTALLED_APPS: list[str] = [
    # Django 内置
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # 第三方
    "rest_framework",
    "rest_framework.authtoken",
    "corsheaders",
    # 本项目 App
    "chat_api",
]

# ---------------------------------------------------------------------------
# 中间件
# ---------------------------------------------------------------------------
MIDDLEWARE: list[str] = [
    "corsheaders.middleware.CorsMiddleware",
    "core_server.middleware.RequestLogMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

# ---------------------------------------------------------------------------
# URL & WSGI / ASGI
# ---------------------------------------------------------------------------
ROOT_URLCONF: str = "core_server.urls"
WSGI_APPLICATION: str = "core_server.wsgi.application"
ASGI_APPLICATION: str = "core_server.asgi.application"

# ---------------------------------------------------------------------------
# 模板
# ---------------------------------------------------------------------------
TEMPLATES: list[dict] = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

# ---------------------------------------------------------------------------
# 数据库 (此项目以 RAG 为核心，使用轻量 SQLite 即可)
# ---------------------------------------------------------------------------
DATABASES: dict = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}

# ---------------------------------------------------------------------------
# 密码校验
# ---------------------------------------------------------------------------
AUTH_PASSWORD_VALIDATORS: list[dict] = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# ---------------------------------------------------------------------------
# 国际化
# ---------------------------------------------------------------------------
LANGUAGE_CODE: str = "zh-hans"
TIME_ZONE: str = "Asia/Shanghai"
USE_I18N: bool = True
USE_TZ: bool = True

# ---------------------------------------------------------------------------
# 静态文件
# ---------------------------------------------------------------------------
STATIC_URL: str = "static/"

DEFAULT_AUTO_FIELD: str = "django.db.models.BigAutoField"

# ---------------------------------------------------------------------------
# Django REST Framework
# ---------------------------------------------------------------------------
REST_FRAMEWORK: dict = {
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
    ],
    "DEFAULT_PARSER_CLASSES": [
        "rest_framework.parsers.JSONParser",
        "rest_framework.parsers.MultiPartParser",
        "rest_framework.parsers.FormParser",
    ],
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.TokenAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.AllowAny",
    ],
}

# ---------------------------------------------------------------------------
# 文件上传
# ---------------------------------------------------------------------------
MEDIA_URL: str = "media/"
MEDIA_ROOT: Path = BASE_DIR / "media"

# ---------------------------------------------------------------------------
# CORS (开发阶段全部放行，生产环境务必收紧)
# ---------------------------------------------------------------------------
CORS_ALLOW_ALL_ORIGINS: bool = DEBUG

# ---------------------------------------------------------------------------
# 日志
# ---------------------------------------------------------------------------
LOG_DIR: Path = BASE_DIR / "logs"
LOG_DIR.mkdir(exist_ok=True)
LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO").upper()

LOGGING: dict = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "verbose",
            "level": LOG_LEVEL,
        },
        "app_file": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": str(LOG_DIR / "app.log"),
            "maxBytes": 5 * 1024 * 1024,  # 5MB
            "backupCount": 3,
            "formatter": "verbose",
            "level": LOG_LEVEL,
            "encoding": "utf-8",
        },
        "error_file": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": str(LOG_DIR / "error.log"),
            "maxBytes": 5 * 1024 * 1024,  # 5MB
            "backupCount": 3,
            "formatter": "verbose",
            "level": "ERROR",
            "encoding": "utf-8",
        },
    },
    "loggers": {
        # 根日志：兜底
        "": {
            "handlers": ["console", "app_file", "error_file"],
            "level": LOG_LEVEL,
        },
        # 请求日志（中间件）
        "request": {
            "handlers": ["console", "app_file"],
            "level": LOG_LEVEL,
            "propagate": False,
        },
        # 业务日志
        "chat_api": {
            "handlers": ["console", "app_file", "error_file"],
            "level": LOG_LEVEL,
            "propagate": False,
        },
        "rag_engine": {
            "handlers": ["console", "app_file", "error_file"],
            "level": LOG_LEVEL,
            "propagate": False,
        },
    },
}
