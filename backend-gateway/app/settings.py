import os
from urllib.parse import urlsplit

PRODUCTION = os.getenv("RETAILX_ENV") == "production"
DEMO_SECRET = "retailiq-demo-jwt-secret-change-this-value-2026-32chars-plus"
DEMO_EMAILS = frozenset({"analyst@retail.ai", "manager@retail.ai"})

JWT_SECRET = os.getenv("JWT_SECRET", DEMO_SECRET)
if PRODUCTION and (len(JWT_SECRET) < 32 or "demo" in JWT_SECRET.lower() or "replace" in JWT_SECRET.lower()):
    raise RuntimeError("Production requires a unique JWT_SECRET of at least 32 characters.")

_raw_origins = os.getenv("CORS_ORIGINS", "" if PRODUCTION else "*")
CORS_ORIGINS = [origin.strip() for origin in _raw_origins.split(",") if origin.strip()]
if PRODUCTION:
    for origin in CORS_ORIGINS:
        parts = urlsplit(origin)
        if (parts.scheme != "https" or not parts.hostname or parts.username or parts.password
                or parts.path or parts.query or parts.fragment or "*" in origin):
            raise RuntimeError("Production CORS_ORIGINS must contain exact HTTPS origins.")
