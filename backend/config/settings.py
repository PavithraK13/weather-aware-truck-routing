import os
from pathlib import Path
BASE_DIR = Path(__file__).resolve().parent.parent
DEBUG = os.getenv("DEBUG") == "1"
INSTALLED_APPS = ["planner.apps.PlannerConfig"]
SECRET_KEY = os.getenv("SECRET_KEY", "dev-only")
ALLOWED_HOSTS = ["*"]
ROOT_URLCONF = "config.urls"
MIDDLEWARE = ["whitenoise.middleware.WhiteNoiseMiddleware"]
DIST = BASE_DIR.parent / "frontend" / "dist"
WHITENOISE_ROOT = DIST if DIST.exists() else None
WHITENOISE_INDEX_FILE = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
