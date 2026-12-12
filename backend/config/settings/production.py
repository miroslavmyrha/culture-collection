"""Production settings. Startup refuses configurations that are unsafe to serve."""

from django.core.exceptions import ImproperlyConfigured

from config.env import env_bool, env_int, env_str
from config.settings.guards import (
    refuse_default_admin_path,
    refuse_open_hosts,
    refuse_weak_secret,
)

from .base import *  # noqa: F403
from .base import (
    ADMIN_PATH,
    ALLOWED_HOSTS,
    AUDIT_TIMESTAMP_AUTHORITY,
    DEFAULT_ADMIN_PATH,
    ERASURE_LIST,
    MFA_SECRET_KEY,
    MIDDLEWARE,
    SECRET_KEY,
    SECRET_KEY_FALLBACKS,
    TRUSTED_PROXIES,
    WEBAUTHN_ORIGINS,
    WEBAUTHN_RP_ID,
)

refuse_weak_secret("DJANGO_SECRET_KEY", SECRET_KEY)
for _fallback in SECRET_KEY_FALLBACKS:
    refuse_weak_secret("DJANGO_SECRET_KEY_FALLBACKS", _fallback)
if SECRET_KEY in SECRET_KEY_FALLBACKS:
    raise ImproperlyConfigured("DJANGO_SECRET_KEY must not also be listed in the fallbacks.")

refuse_open_hosts(ALLOWED_HOSTS)

# The second factor (#176): its own encryption key, and the origins keys are bound to.
refuse_weak_secret("MFA_SECRET_KEY", MFA_SECRET_KEY)
if not WEBAUTHN_ORIGINS or any(not o.startswith("https://") for o in WEBAUTHN_ORIGINS):
    raise ImproperlyConfigured("WEBAUTHN_ORIGINS must list the https origins the app is served on.")
if not WEBAUTHN_RP_ID:
    raise ImproperlyConfigured("WEBAUTHN_RP_ID must name the host the security keys bind to.")

refuse_default_admin_path(ADMIN_PATH, DEFAULT_ADMIN_PATH)

# A restore must replay the erasures made after its backup (#356): production keeps the list.
if not ERASURE_LIST:
    raise ImproperlyConfigured(
        "ERASURE_LIST must name the erasure list outside the database backup (docs/runbook.md)."
    )

# The fake authority's token is evidence of nothing (cultures/audit/timestamping.py).
if AUDIT_TIMESTAMP_AUTHORITY["BACKEND"].endswith("FakeAuthority"):
    raise ImproperlyConfigured(
        "AUDIT_TIMESTAMP_BACKEND must not be the fake timestamp authority: point it at a"
        " qualified trust service provider's client, or leave it unset to anchor nothing."
    )
# A real provider's client needs where to send and what to trust (#283): without them the
# job would only ever fail, or worse, trust whatever answered.
if AUDIT_TIMESTAMP_AUTHORITY["BACKEND"].endswith("Rfc3161Authority"):
    _timestamp = AUDIT_TIMESTAMP_AUTHORITY["OPTIONS"]
    if not str(_timestamp.get("url", "")).startswith("https://"):
        raise ImproperlyConfigured("AUDIT_TIMESTAMP_URL must be the provider's https URL.")
    if not _timestamp.get("ca_file"):
        raise ImproperlyConfigured("AUDIT_TIMESTAMP_CA_FILE must name the provider's roots.")

DEBUG = False
# manage.py seed_dev refuses to run (config/settings/local.py sets it on).
DEV_DATA_ALLOWED = False

# The app must connect as the runtime role (ADR 0005): /readyz fails otherwise.
# Turn it off only where the host gives the app no second role.
DB_RUNTIME_ROLE_REQUIRED = env_bool("DB_RUNTIME_ROLE_REQUIRED", default=True)

# __Host- cookies: Secure, Path=/, no Domain, so a sibling subdomain cannot set
# or shadow them. The SPA reads the CSRF token from __Host-csrftoken.
SESSION_COOKIE_NAME = "__Host-sessionid"
CSRF_COOKIE_NAME = "__Host-csrftoken"
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
KNOWN_DEVICE_COOKIE_NAME = "__Host-knowndevice"
KNOWN_DEVICE_COOKIE_SECURE = True

SECURE_SSL_REDIRECT = env_bool("DJANGO_SECURE_SSL_REDIRECT", default=True)
SECURE_HSTS_SECONDS = env_int("DJANGO_SECURE_HSTS_SECONDS", default=60 * 60 * 24 * 365)
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
# HSTS preload is a one-way decision per domain: enable it deliberately. Its
# reminder (security.W021) is silenced so `check --deploy --fail-level WARNING`
# can gate deploys on every other warning.
SECURE_HSTS_PRELOAD = env_bool("DJANGO_SECURE_HSTS_PRELOAD", default=False)
SILENCED_SYSTEM_CHECKS = ["security.W021"]

# The hop count of earlier versions trusted X-Forwarded-For from any client. A
# deploy that still sets it would now key every client on the proxy's address.
if env_str("DJANGO_NUM_PROXIES", ""):
    raise ImproperlyConfigured(
        "DJANGO_NUM_PROXIES is gone: list the proxies' addresses in DJANGO_TRUSTED_PROXIES."
    )

# One switch for the proxy: trust its scheme header, and require the list of
# proxies, or every client would share the proxy's address in throttles and login limits.
BEHIND_TLS_PROXY = env_bool("DJANGO_BEHIND_TLS_PROXY", default=False)
if BEHIND_TLS_PROXY:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    if not TRUSTED_PROXIES:
        raise ImproperlyConfigured(
            "DJANGO_BEHIND_TLS_PROXY is on: set DJANGO_TRUSTED_PROXIES to the addresses or "
            "networks of the proxies in front of the app."
        )

# Static files (the admin's) are collected at build with hashed names and compressed copies,
# and the app serves them itself: the image is read-only and the proxy cannot read the files
# collected into it. WhiteNoise goes right after SecurityMiddleware (its documented place), so
# the SSL redirect still applies. Only here: elsewhere runserver serves them and nothing is
# collected (WhiteNoise warns about a missing STATIC_ROOT).
WHITENOISE_MIDDLEWARE = "whitenoise.middleware.WhiteNoiseMiddleware"
_security = MIDDLEWARE.index("django.middleware.security.SecurityMiddleware")
MIDDLEWARE = [*MIDDLEWARE[: _security + 1], WHITENOISE_MIDDLEWARE, *MIDDLEWARE[_security + 1 :]]
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
