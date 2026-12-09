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
# 지금은 이 PC에서만 사용
ALLOWED_HOSTS = ["127.0.0.1", "localhost"]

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
REPORT_MODEL = env("REPORT_MODEL") or "qwen2.5:7b"  # 리포트 해설 (느려도 되는 대신 문장이 나은 모델)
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
        # 자동 수집이 공고를 저장하는 동안(구간당 수십 초까지) 화면 저장이 바로 실패하지 않게 기다림
        "OPTIONS": {"timeout": 30},
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "ko-kr"
TIME_ZONE = "Asia/Seoul"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "pipeline:home"
LOGOUT_REDIRECT_URL = "login"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# 초안 같이 쓰기: 작성자를 포함해 한 초안에 참여할 수 있는 최대 인원
DRAFT_MAX_PARTICIPANTS = 4
