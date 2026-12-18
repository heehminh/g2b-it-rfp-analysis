"""
Django 설정

비밀값(SECRET_KEY, 공공데이터포털 인증키)은 저장소 루트의 .env 에서 읽습니다.
.env 는 git 에 올리지 않습니다. 형식은 .env.example 참고.
"""
import os
import sys
import urllib.parse
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_env(path: Path) -> None:
    """KEY=VALUE 형식의 .env 를 읽어 환경변수에 없을 때만 채운다."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env(BASE_DIR / ".env")


def env(name: str, default: str | None = None, required: bool = False) -> str:
    v = os.environ.get(name, default)
    if required and not v:
        raise ImproperlyConfigured(f".env 에 {name} 가 없습니다. .env.example 을 참고하세요.")
    return v or ""


SECRET_KEY = env("DJANGO_SECRET_KEY", required=True)
DEBUG = env("DJANGO_DEBUG", "1") == "1"
# 기본은 이 PC에서만 사용. 다른 PC에서 열 때만 .env 의 DJANGO_ALLOWED_HOSTS 에 쉼표로 추가 (예: rfp.example.go.kr)
ALLOWED_HOSTS = ["127.0.0.1", "localhost"] + [h.strip() for h in env("DJANGO_ALLOWED_HOSTS").split(",") if h.strip()]

# 공공데이터포털 인증키: 포털의 Encoding 키를 넣어도 이중 인코딩되지 않도록 디코딩
DATA_GO_KR_KEY = urllib.parse.unquote(env("DATA_GO_KR_KEY"))

# 우리 기관명: 초안 점검에서 '다른 기관 이름' 경고에서 제외 (저장소에 기관명을 남기지 않도록 .env 에서 읽음)
OUR_ORG = env("OUR_ORG")
# 초안 문체 기준 (비우면 작성 예시 문체). 예: org:<기관명>, notice:<공고번호>
STYLE_REF = env("STYLE_REF")

# 로컬 AI (Ollama, 이 PC에서 실행): 제안요청서 문장 쓰기 (llm_draft)
OLLAMA_URL = env("OLLAMA_URL") or "http://127.0.0.1:11434"  # .env 에 빈 값으로 있어도 기본값
LLM_MODEL = env("LLM_MODEL") or "qwen2.5:7b"  # qwen3:4b 는 Ollama 0.40 에서 think=False 를 무시하고 영어로 생각만 길게 써서 안 씀
EMBED_MODEL = env("EMBED_MODEL") or "bge-m3"
OLLAMA_KEEP_ALIVE = env("OLLAMA_KEEP_ALIVE") or "30m"  # 마지막 호출 뒤 모델을 메모리에 두는 시간 (다시 올리는 데 5~10초)
ASK_MODEL = env("ASK_MODEL") or "gemma4:e4b"  # AI 에게 묻기(/ask/) 용어 답변. qwen2.5:7b 는 용어 뜻을 지어내는 일이 있어 gemma4 (pipeline/ask.py)
# 리포트 해설. 2026-12-18 qwen2.5:7b → ASK_MODEL: qwen 이 줄어든 키워드를 'RFP 반영 검토'로 쓰는 일이 있었음 (작업지시서 T-13)
REPORT_MODEL = env("REPORT_MODEL") or ASK_MODEL
# 테스트 중에는 로컬 AI 를 부르지 않음 (켜져 있어도 느리고 결과가 매번 달라짐)
LLM_ENABLED = env("LLM_ENABLED", "1") not in ("0", "false", "False") and "test" not in sys.argv[1:2]
# 요구사항 의미 검색 색인 (SQLite 파일, pipeline/vectors.py). 지워도 embed_requirements 로 다시 만들 수 있음
VECTOR_DB = BASE_DIR / "vectors.sqlite3"

# 캐시: default 는 메모리(같이 쓰기 접속 표시 등, 서버를 다시 켜면 비워짐).
# persist 는 파일에 둬서 서버를 다시 켜도 남음 — 계산이 오래 걸리는 화면(업계 동향 용어 × 제안요청서 약 8초)용.
# 테스트 중에는 파일을 남기지 않도록 메모리
CACHES = {
    "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"},
    "persist": ({"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "persist"}
                if "test" in sys.argv[1:2] else
                {"BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
                 "LOCATION": str(BASE_DIR / "05_산출물" / "cache"), "OPTIONS": {"MAX_ENTRIES": 200}}),
}

# 직접 등록(업로드): 파일 1개 최대 크기, 허용 확장자
UPLOAD_MAX_MB = 50
UPLOAD_EXTENSIONS = {".hwp", ".hwpx", ".pdf"}

# 데이터 폴더 (모두 git 제외)
RAW_DIR = BASE_DIR / "01_데이터수집" / "raw"
RFP_DIR = BASE_DIR / "03_RFP수집"
REQ_DIR = BASE_DIR / "04_요구사항분석"
OUTPUT_DIR = BASE_DIR / "05_산출물"


INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "pipeline",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
        # 자동 수집이 공고를 저장하는 동안(구간당 수십 초까지) 화면 저장이 바로 실패하지 않게 기다림.
        # 제안요청서 한꺼번에 받기·기사 받기가 함께 돌 때 긴 읽기(받을 공고 고르기 등)에 막혀 30초로는 모자라 120초
        # WAL(2026-12-17): 읽기가 쓰기를 막지 않음 — 제안요청서 한꺼번에 받기가 DB 를 오래 읽는 동안 기사 저장이 'database is locked' 로 죽던 것.
        # IMMEDIATE: atomic 블록이 시작할 때 쓰기 잠금을 잡음. WAL 에서 '읽다가 쓰기'로 올리는 트랜잭션은 그사이 다른 쓰기가 있으면
        # 기다리지 않고 바로 실패하므로 필요. 백업은 파일 복사 대신 manage.py backup_db (-wal 파일 내용까지 담음)
        "OPTIONS": {"timeout": 120, "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;",
                    "transaction_mode": "IMMEDIATE"},
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
# 테스트 중에만 빠른 비밀번호 해시 (기본 PBKDF2 는 한 번에 약 0.3초 → 계정을 만들고 로그인하는 테스트마다 수 초).
# 실제 서버는 Django 기본(PBKDF2)을 그대로 씀
if "test" in sys.argv[1:2]:
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

# 화면에서 올린 PDF 의 표 모양 글(store.layout_later)을 백그라운드로 만듦 (무거운 PDF 는 수십 초).
# 테스트에서는 테스트 트랜잭션 밖의 스레드가 DB 를 쓰지 않도록 그 자리에서 만듦
LAYOUT_BACKGROUND = "test" not in sys.argv[1:2]

LANGUAGE_CODE = "ko-kr"
TIME_ZONE = "Asia/Seoul"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"

# ---- 로그인 세션·보안 (점검표: SECURITY.md) ----
# 세션은 DB 에 저장, 로그인 후 12시간이 지나면 만료(사용 중에도 연장하지 않음 — 열어 둔 같이 쓰기 화면이 세션을 붙들지 않도록)
SESSION_COOKIE_AGE = int(env("SESSION_HOURS") or 12) * 3600
SESSION_COOKIE_HTTPONLY = True       # 스크립트에서 세션 쿠키를 못 읽게
SESSION_COOKIE_SAMESITE = "Lax"      # 다른 사이트에서 온 POST 에는 쿠키를 안 보냄
CSRF_COOKIE_HTTPONLY = True          # 화면의 JS 는 csrf 쿠키를 읽지 않음(폼의 토큰만 씀)
CSRF_COOKIE_SAMESITE = "Lax"
X_FRAME_OPTIONS = "DENY"             # 다른 사이트가 화면을 iframe 에 넣지 못하게
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
# 로그인 연속 실패 잠금 (pipeline/auth.py): 같은 사번+접속 주소에서 LOGIN_MAX_FAILS 번 틀리면 LOGIN_LOCK_MINUTES 분 동안 막음
LOGIN_MAX_FAILS = 5
LOGIN_LOCK_MINUTES = 15
# HTTPS 로 서비스할 때만 .env 에 DJANGO_HTTPS=1 (HTTP 로 쓰는 중에 켜면 로그인이 안 됨)
if env("DJANGO_HTTPS") == "1":
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_SSL_REDIRECT = True
    SECURE_HSTS_SECONDS = 31536000
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https") if env("DJANGO_BEHIND_PROXY") == "1" else None

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "pipeline:home"
LOGOUT_REDIRECT_URL = "login"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# 초안 같이 쓰기: 작성자를 포함해 한 초안에 참여할 수 있는 최대 인원
DRAFT_MAX_PARTICIPANTS = 4
