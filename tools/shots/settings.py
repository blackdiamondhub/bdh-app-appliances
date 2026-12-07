"""Screenshot server settings (not packaged): the app on Django's runserver with fixtures.

``?fx=<fixture>&as=admin|guest&clock=day|night`` pick the data, the role and the hub time; the choice
sticks in a cookie so the page's own fetches (charts, rev) see the same state.
"""
from pathlib import Path

import bdh_sdk

from tests_settings import *  # noqa: F401,F403

DEBUG = True
ALLOWED_HOSTS = ["*"]
ROOT_URLCONF = "tools.shots.urls"
MIDDLEWARE = ["tools.shots.middleware.ShotMiddleware", "django.middleware.csrf.CsrfViewMiddleware"]
STATICFILES_DIRS = [Path(bdh_sdk.__file__).parent / "runtime" / "static"]
TIME_ZONE = "America/Vancouver"
