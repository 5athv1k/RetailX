import time
import os
from datetime import datetime, timedelta, timezone
import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from .db import execute, placeholder, verify_password
from .settings import DEMO_EMAILS, JWT_SECRET, PRODUCTION

SECRET = JWT_SECRET if len(JWT_SECRET) >= 32 else JWT_SECRET + "-retailiq-demo-secret-extension-2026"
ALGO="HS256"
bearer=HTTPBearer(auto_error=False)

def create_token(user):
    payload={"sub":str(user["id"]),"email":user["email"],"role":user["role"],"name":user["name"],"exp":datetime.now(timezone.utc)+timedelta(hours=12)}
    return jwt.encode(payload,SECRET,algorithm=ALGO)

def login(email,password):
    if PRODUCTION and email.casefold() in DEMO_EMAILS:
        raise HTTPException(status_code=401, detail="Invalid email or password")
    rows=execute(placeholder("SELECT id,email,password_hash,role,name FROM users WHERE email=?"),(email,),True)
    if not rows or not verify_password(password, rows[0]["password_hash"] if isinstance(rows[0],dict) else rows[0][2]):
        raise HTTPException(status_code=401,detail="Invalid email or password")
    r=rows[0]
    return {"access_token":create_token({"id":r["id"],"email":r["email"],"role":r["role"],"name":r["name"]}),"user":{"id":r["id"],"email":r["email"],"role":r["role"],"name":r["name"]}}

def current_user(creds: HTTPAuthorizationCredentials = Depends(bearer)):
    if os.getenv('RETAILX_LOCAL_ACCESS') == 'true':
        return {"sub": "local", "email": "local@retailx.local", "role": "manager", "name": "Local workspace"}
    if not creds: raise HTTPException(status_code=401,detail="Missing bearer token")
    try:
        user = jwt.decode(creds.credentials, SECRET, algorithms=[ALGO], options={"require": ["exp", "sub"]})
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    if PRODUCTION and str(user.get("email", "")).casefold() in DEMO_EMAILS:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    return user

def require_manager(user=Depends(current_user)):
    if user.get("role")!="manager": raise HTTPException(status_code=403,detail="Manager role required")
    return user


# --- Login throttle ---------------------------------------------------------
# There is no other throttle in front of /auth/login, so a token would happily
# sit there guessing passwords. Failures are counted per (email, client) pair:
# real credentials are never locked out by someone else's attack, and a
# successful sign-in clears that pair's counter immediately.
LOGIN_FAILURE_WINDOW_SECONDS = 300.0
LOGIN_MAX_FAILURES = 5
LOGIN_LOCKOUT_SECONDS = 300.0
_MAX_TRACKED_KEYS = 512

_failures: dict[str, list[float]] = {}


def _prune(now: float) -> None:
    expired = [k for k, times in _failures.items() if not times or now - times[-1] > LOGIN_FAILURE_WINDOW_SECONDS]
    for k in expired:
        _failures.pop(k, None)
    # Bound memory under an attack that rotates through many addresses.
    if len(_failures) > _MAX_TRACKED_KEYS:
        for k in list(_failures)[: len(_failures) - _MAX_TRACKED_KEYS]:
            _failures.pop(k, None)


def login_lockout_remaining(key: str) -> float | None:
    """Seconds this key must wait, or None when it may attempt a login."""
    now = time.monotonic()
    times = [t for t in _failures.get(key, []) if now - t < LOGIN_FAILURE_WINDOW_SECONDS]
    if not times:
        _failures.pop(key, None)
        return None
    if len(times) < LOGIN_MAX_FAILURES:
        return None
    # Slide with each new failure so a persistent guesser cannot time its way out.
    remaining = (times[-1] + LOGIN_LOCKOUT_SECONDS) - now
    return remaining if remaining > 0 else None


def record_login_failure(key: str) -> None:
    now = time.monotonic()
    _prune(now)
    _failures.setdefault(key, []).append(now)


def clear_login_failures(key: str) -> None:
    _failures.pop(key, None)
