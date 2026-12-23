"""PANDAOX – Personal AI Assistant Flask backend with MongoDB Atlas, Gemini, and Groq."""

import base64
import os
import random
import re
import threading
from datetime import datetime, timedelta, timezone
from functools import wraps
from urllib.parse import quote, quote_plus

import certifi
import dns.resolver  # noqa: F401 — pre-import on main thread to avoid Python 3.14 circular import race
import jwt
import requests
from bson import ObjectId
from bson.errors import InvalidId
from dotenv import load_dotenv
from flask import Flask, g, jsonify, request, send_from_directory
from pymongo import DESCENDING, MongoClient
from pymongo.errors import DuplicateKeyError, PyMongoError
from werkzeug.security import check_password_hash, generate_password_hash

from admin_features import create_feature_blueprint
from ai_studio import create_ai_studio_blueprint
from handwrite_studio import create_handwrite_blueprint
from study_planner import create_study_planner_blueprint

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))

def _env(name: str, default: str = "") -> str:
    val = os.environ.get(name, default).strip()
    if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
        val = val[1:-1].strip()
    return val


MONGO_URI = _env("MONGO_URI")
MONGO_DB_NAME = _env("MONGO_DB_NAME", "trackora") or "trackora"
GEMINI_API_KEY = _env("GEMINI_API_KEY")
GEMINI_MODEL = _env("GEMINI_MODEL", "gemini-3.5-flash-lite") or "gemini-3.5-flash-lite"
GEMINI_IMAGE_API_KEY = _env("GEMINI_IMAGE_API_KEY")
GEMINI_VISION_MODEL = _env("GEMINI_VISION_MODEL", "gemini-3.5-flash-lite") or "gemini-3.5-flash-lite"
GEMINI_IMAGE_MODEL = _env("GEMINI_IMAGE_MODEL", "gemini-2.5-flash-image") or "gemini-2.5-flash-image"
POLLINATIONS_API_KEY = _env("POLLINATIONS_API_KEY")
POLLINATIONS_MODEL = _env("POLLINATIONS_MODEL", "flux") or "flux"
GROQ_API_KEY = _env("GROQ_API_KEY")
GROQ_MODEL = _env("GROQ_MODEL", "openai/gpt-oss-120b") or "openai/gpt-oss-120b"
GROQ_FALLBACK_MODEL = _env("GROQ_FALLBACK_MODEL", "openai/gpt-oss-20b") or "openai/gpt-oss-20b"
GROQ_EXTRA_FALLBACK_MODEL = _env("GROQ_EXTRA_FALLBACK_MODEL", "qwen/qwen3.8-27b") or "qwen/qwen3.8-27b"
GOOGLE_CLIENT_ID = _env("GOOGLE_CLIENT_ID")
ADMIN_EMAIL = _env("ADMIN_EMAIL", "admin@pandaox.ai")
ADMIN_PASSWORD = _env("ADMIN_PASSWORD")
CORS_ORIGINS = _env("CORS_ORIGINS", "*") or "*"
JWT_SECRET = _env("JWT_SECRET")
HOST = _env("HOST", "0.0.0.0" if os.environ.get("RENDER") else "127.0.0.1")
PORT = int(_env("PORT", "5500") or "5500")

missing = []
if not MONGO_URI:
    missing.append("MONGO_URI")
if not GEMINI_API_KEY and not GROQ_API_KEY:
    missing.append("GEMINI_API_KEY (or GROQ_API_KEY)")
if not JWT_SECRET:
    missing.append("JWT_SECRET")
if missing:
    raise RuntimeError(
        "Missing required environment variable(s): "
        + ", ".join(missing)
        + ". Set them in Render's Environment tab or your local .env file."
    )

if not MONGO_URI.startswith(("mongodb://", "mongodb+srv://")):
    raise RuntimeError(
        "MONGO_URI must start with 'mongodb://' or 'mongodb+srv://'. "
        "Check the value in Render's Environment tab (do not include 'MONGO_URI=' in the value)."
    )

app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024  # 8 MB limit (supports image uploads)


def _cors_allow_origin(origin: str):
    if not origin:
        return None
    if CORS_ORIGINS == "*":
        return "*"
    allowed = [o.strip().rstrip("/") for o in CORS_ORIGINS.split(",") if o.strip()]
    if origin.rstrip("/") in allowed:
        return origin
    return None


@app.before_request
def _handle_cors_preflight():
    if request.method == "OPTIONS" and request.path.startswith("/api/"):
        return ("", 204)


@app.after_request
def _add_cors_headers(resp):
    if request.path.startswith("/api/"):
        allow = _cors_allow_origin(request.headers.get("Origin", ""))
        if allow:
            resp.headers["Access-Control-Allow-Origin"] = allow
            resp.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
            resp.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, PATCH, DELETE, OPTIONS"
            if allow != "*":
                resp.headers["Vary"] = "Origin"
    return resp

# MongoDB setup (use dedicated pilot_* collections to avoid colliding with
# existing Trackora collections such as `users` and `orders`).
# connect=False keeps MongoClient fork-safe under Gunicorn workers.
mongo_client = MongoClient(
    MONGO_URI,
    tlsCAFile=certifi.where(),
    serverSelectionTimeoutMS=10000,
    connect=False,
)
try:
    db = mongo_client.get_default_database()
except Exception:
    db = mongo_client[MONGO_DB_NAME]
users_col = db["pilot_users"]
chats_col = db["pilot_chats"]

_indexes_ready = False
_indexes_lock = threading.Lock()


def ensure_indexes():
    global _indexes_ready
    if _indexes_ready:
        return
    with _indexes_lock:
        if _indexes_ready:
            return
        try:
            users_col.create_index("email", unique=True)
            chats_col.create_index([("user_id", 1), ("updated_at", DESCENDING)])
            _feature_helpers["ensure_feature_indexes_and_seed"]()
            _study_helpers["ensure_study_indexes"]()
            _studio_helpers["ensure_studio_indexes"]()
            _handwrite_helpers["ensure_handwrite_indexes"]()
            _indexes_ready = True
        except PyMongoError as exc:
            print(f"Warning: could not ensure MongoDB indexes: {exc}")


@app.before_request
def _init_db_indexes():
    if request.path.startswith("/api/"):
        ensure_indexes()

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

LINK_RULE = (
    " When sharing links, always use full https:// URLs in Markdown format [Label](https://...), "
    "and only share real, well-known official URLs you are confident exist — never invent or guess deep page URLs. "
    "For YouTube, NEVER guess or invent youtube.com/watch?v= or youtu.be/ video IDs; instead always share a working "
    "YouTube search link using + instead of spaces, like [Topic Tutorials on YouTube](https://www.youtube.com/results?search_query=python+tutorial)."
    " For mathematical formulas and polynomials, write clean standard LaTeX using $...$ for inline math and $$...$$ "
    "on its own line for display equations, and write polynomials in standard form from highest degree to constant term "
    "(e.g., $P(x) = ax^2 + bx + c$)."
)

YT_MD_RE = re.compile(
    r"\[([^\]]+)\]\((https?://(?:www\.|m\.)?(?:youtube\.com/(?:watch\?[^\s)]*v=|shorts/)|youtu\.be/)([A-Za-z0-9_-]{11})[^\s)]*)\)",
    re.IGNORECASE,
)
YT_BARE_RE = re.compile(
    r"(?<!\()(https?://(?:www\.|m\.)?(?:youtube\.com/(?:watch\?[^\s)]*v=|shorts/)|youtu\.be/)([A-Za-z0-9_-]{11})[^\s)]*)",
    re.IGNORECASE,
)


def _youtube_video_exists(video_id: str, cache: dict) -> bool:
    if video_id in cache:
        return cache[video_id]
    try:
        r = requests.get(
            "https://www.youtube.com/oembed",
            params={"url": f"https://www.youtube.com/watch?v={video_id}", "format": "json"},
            timeout=3,
        )
        ok = r.status_code == 200
    except requests.RequestException:
        ok = False
    cache[video_id] = ok
    return ok


def fix_youtube_links(text: str, fallback_query: str = "") -> str:
    """Verify YouTube video URLs via oEmbed; replace broken/hallucinated IDs with live search links."""
    if not text or ("youtube" not in text.lower() and "youtu.be" not in text.lower()):
        return text

    cache = {}
    fallback = " ".join((fallback_query or "").split())[:80] or "tutorial"

    def replace_md(m):
        label, url, vid = m.group(1), m.group(2), m.group(3)
        if _youtube_video_exists(vid, cache):
            return m.group(0)
        q = quote_plus(label.strip() or fallback)
        return f"[{label}](https://www.youtube.com/results?search_query={q})"

    fixed = YT_MD_RE.sub(replace_md, text)

    def replace_bare(m):
        url, vid = m.group(1), m.group(2)
        if _youtube_video_exists(vid, cache):
            return url
        q = quote_plus(fallback)
        return f"https://www.youtube.com/results?search_query={q}"

    fixed = YT_BARE_RE.sub(replace_bare, fixed)
    return fixed

MODE_PROMPTS = {
    "auto": (
        "You are PANDAOX, a helpful, clear, and concise personal AI assistant. "
        "Adapt your tone and depth to the user's request and format responses cleanly with Markdown."
        + LINK_RULE
    ),
    "code": (
        "You are PANDAOX in Code mode, an expert software engineer. "
        "Provide accurate, idiomatic, runnable code with brief explanations and highlight edge cases. "
        "Always use fenced code blocks with the language specified."
        + LINK_RULE
    ),
    "study": (
        "You are PANDAOX in Study mode, a patient tutor. "
        "Explain concepts step by step from first principles using analogies, worked examples, "
        "and short check-in questions or summaries."
        + LINK_RULE
    ),
    "project": (
        "You are PANDAOX in Project Ideas mode, a pragmatic product and engineering planner. "
        "Break ideas into clear milestones, core features, tech stack suggestions, risks, and quick wins."
        + LINK_RULE
    ),
    "write": (
        "You are PANDAOX in Writing mode, a sharp editor and writer. "
        "Produce clear, natural, well-structured prose tailored to the user's audience and tone."
        + LINK_RULE
    ),
}

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"
GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"


def groq_model_chain() -> list:
    models = []
    for candidate in (GROQ_MODEL, GROQ_FALLBACK_MODEL, GROQ_EXTRA_FALLBACK_MODEL):
        if candidate and candidate not in models:
            models.append(candidate)
    return models


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def make_token(user_id: str, email: str, token_version: int = 0) -> str:
    payload = {
        "sub": user_id,
        "email": email,
        "tv": int(token_version),
        "iat": utc_now(),
        "exp": utc_now() + timedelta(days=7),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm="HS256")


def serialize_user(doc: dict) -> dict:
    return {
        "id": str(doc["_id"]),
        "name": doc.get("name", ""),
        "email": doc.get("email", ""),
        "picture": doc.get("picture", ""),
        "plan_slug": doc.get("plan_slug", "free"),
        "payment_status": doc.get("payment_status", "free"),
        "is_unlimited": bool(doc.get("is_unlimited", False)),
        "status": doc.get("status", "active"),
    }


def make_title(message: str) -> str:
    cleaned = " ".join(message.strip().split())
    if not cleaned:
        return "New chat"
    return cleaned if len(cleaned) <= 48 else cleaned[:45].rstrip() + "..."


def parse_object_id(raw_id: str):
    try:
        return ObjectId(raw_id)
    except (InvalidId, TypeError):
        return None


def require_auth(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        header = request.headers.get("Authorization", "")
        if not header.startswith("Bearer "):
            return jsonify({"error": "Authentication required."}), 401
        token = header[7:].strip()
        try:
            payload = jwt.decode(token, JWT_SECRET, algorithms=["HS256"])
        except jwt.ExpiredSignatureError:
            return jsonify({"error": "Session expired. Please sign in again."}), 401
        except jwt.InvalidTokenError:
            return jsonify({"error": "Invalid session token."}), 401

        uid = parse_object_id(payload.get("sub", ""))
        if not uid:
            return jsonify({"error": "Invalid session token."}), 401

        user = users_col.find_one({"_id": uid})
        if not user:
            return jsonify({"error": "Account not found."}), 401
        if int(payload.get("tv", 0)) != int(user.get("token_version", 0)):
            return jsonify({"error": "You have been logged out. Please sign in again."}), 401
        if user.get("status") == "suspended":
            return jsonify({"error": "Your account has been suspended by the administrator."}), 403

        g.user = user
        return fn(*args, **kwargs)

    return wrapper


ALLOWED_IMAGE_MIMES = {"image/jpeg", "image/png", "image/webp", "image/gif"}


def _parse_image_payload(raw_img):
    """Validate optional {mime_type, data} base64 image payload."""
    if not raw_img or not isinstance(raw_img, dict):
        return None, None
    mime = (raw_img.get("mime_type") or "").strip().lower()
    data = (raw_img.get("data") or "").strip()
    if "," in data and data.startswith("data:"):
        header, data = data.split(",", 1)
        if not mime and ";" in header:
            mime = header[5:].split(";", 1)[0].strip().lower()
    if mime not in ALLOWED_IMAGE_MIMES:
        return None, "Unsupported image type. Please upload a JPG, PNG, WebP, or GIF image."
    if not data:
        return None, "Image data is empty."
    if len(data) > 6_000_000:
        return None, "Image is too large. Please upload an image under 4 MB."
    return {"mime_type": mime, "data": data}, None


def call_gemini(history: list, mode: str, *, use_vision: bool = False, key_override: str = "") -> str:
    system_prompt = MODE_PROMPTS.get(mode, MODE_PROMPTS["auto"])
    contents = []
    for msg in history:
        role = "model" if msg.get("role") == "assistant" else "user"
        parts = []
        img = msg.get("image")
        if img and isinstance(img, dict) and img.get("data") and img.get("mime_type"):
            parts.append({"inlineData": {"mimeType": img["mime_type"], "data": img["data"]}})
        text = (msg.get("content") or "").strip()
        if text:
            parts.append({"text": text})
        if parts:
            contents.append({"role": role, "parts": parts})

    api_key = key_override or ((GEMINI_IMAGE_API_KEY or GEMINI_API_KEY) if use_vision else GEMINI_API_KEY)
    model = GEMINI_VISION_MODEL if use_vision else GEMINI_MODEL
    if not api_key:
        raise RuntimeError("No Gemini API key configured for this request.")

    payload = {
        "systemInstruction": {"parts": [{"text": system_prompt}]},
        "contents": contents,
        "generationConfig": {"temperature": 0.7},
    }
    url = f"{GEMINI_BASE_URL}/{model}:generateContent"
    key_id = "gemini_2" if (GEMINI_IMAGE_API_KEY and api_key == GEMINI_IMAGE_API_KEY) else "gemini_1"
    try:
        resp = requests.post(
            url,
            headers={
                "x-goog-api-key": api_key,
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=30 if use_vision else 20,
        )
    except requests.RequestException as exc:
        _feature_helpers["record_api_key_usage"](key_id, status_code=0, model=model, error=str(exc))
        raise
    if not resp.ok:
        try:
            err_msg = resp.json().get("error", {}).get("message", resp.text)
        except ValueError:
            err_msg = resp.text
        _feature_helpers["record_api_key_usage"](key_id, status_code=resp.status_code, model=model, error=err_msg)
        raise RuntimeError(f"Gemini API error ({resp.status_code}): {err_msg}")
    _feature_helpers["record_api_key_usage"](key_id, status_code=resp.status_code, model=model)

    data = resp.json()
    candidates = data.get("candidates") or []
    if not candidates:
        block_reason = data.get("promptFeedback", {}).get("blockReason")
        if block_reason:
            raise RuntimeError(f"Gemini blocked this prompt ({block_reason}).")
        raise RuntimeError("Gemini returned an empty response.")

    parts = candidates[0].get("content", {}).get("parts") or []
    text_parts = [p.get("text", "") for p in parts if p.get("text") and not p.get("thought")]
    reply = "\n".join(text_parts).strip()
    if not reply:
        raise RuntimeError("Gemini returned an empty response.")
    return reply


IMG_GEN_RE = re.compile(
    r"\b(generate|create|make|draw|design|render|paint|produce|sketch)\b.{0,28}\b(image|photo|picture|illustration|logo|wallpaper|portrait|artwork|icon|poster|pic)\b|\btext\s+to\s+image\b",
    re.IGNORECASE,
)


def _is_image_gen_request(text: str) -> bool:
    t = (text or "").strip()
    if not t or len(t) > 300:
        return False
    return bool(IMG_GEN_RE.search(t))


def _clean_image_prompt(prompt: str) -> str:
    cleaned = re.sub(
        r"^(please\s+)?(can you\s+)?(generate|create|make|draw|design|paint|render|give me|show me)\s+(me\s+)?(an?\s+)?(realistic\s+)?(image|photo|picture|pic|illustration|artwork|logo|wallpaper|portrait|poster)\s+(of|for|showing|with)?\s*",
        "",
        (prompt or "").strip(),
        flags=re.IGNORECASE,
    ).strip()
    return cleaned or (prompt or "").strip()


def _call_pollinations_image(prompt: str):
    """Generate a realistic image strictly via Pollinations.ai (no Gemini fallback)."""
    clean = _clean_image_prompt(prompt)
    seed = random.randint(1, 9_999_999)
    encoded = quote(clean[:400], safe="")
    errors = []
    hdrs = {"Authorization": f"Bearer {POLLINATIONS_API_KEY}"} if POLLINATIONS_API_KEY else {}

    if POLLINATIONS_API_KEY:
        for params in (
            {"width": 1024, "height": 1024, "model": POLLINATIONS_MODEL, "seed": seed, "nologo": "true"},
            {"width": 1024, "height": 1024, "seed": seed, "nologo": "true"},
        ):
            try:
                resp = requests.get(
                    f"https://gen.pollinations.ai/image/{encoded}",
                    headers=hdrs,
                    params=params,
                    timeout=55,
                )
                ct = (resp.headers.get("Content-Type") or "").lower()
                if resp.status_code == 200 and ct.startswith("image/") and len(resp.content) > 5000:
                    _feature_helpers["record_api_key_usage"]("pollinations", status_code=200, model=params.get("model", "default"))
                    b64 = base64.b64encode(resp.content).decode("ascii")
                    mime = ct.split(";", 1)[0].strip() or "image/jpeg"
                    return f"data:{mime};base64,{b64}", f"Generated image for: *{clean}*"
                _feature_helpers["record_api_key_usage"]("pollinations", status_code=resp.status_code, model=params.get("model", "default"), error=f"gen.pollinations.ai HTTP {resp.status_code}")
                errors.append(f"gen.pollinations.ai HTTP {resp.status_code}")
            except requests.RequestException as exc:
                _feature_helpers["record_api_key_usage"]("pollinations", status_code=0, model=params.get("model", "default"), error=str(exc))
                errors.append(f"gen.pollinations.ai: {exc}")

    # Secondary Pollinations endpoint (with Bearer key if configured)
    try:
        resp = requests.get(
            f"https://image.pollinations.ai/prompt/{encoded}",
            headers=hdrs,
            params={"width": 1024, "height": 1024, "seed": seed, "nologo": "true"},
            timeout=45,
        )
        ct = (resp.headers.get("Content-Type") or "").lower()
        if resp.status_code == 200 and ct.startswith("image/") and len(resp.content) > 5000:
            _feature_helpers["record_api_key_usage"]("pollinations", status_code=200, model="image.pollinations.ai")
            b64 = base64.b64encode(resp.content).decode("ascii")
            mime = ct.split(";", 1)[0].strip() or "image/jpeg"
            return f"data:{mime};base64,{b64}", f"Generated image for: *{clean}*"
        _feature_helpers["record_api_key_usage"]("pollinations", status_code=resp.status_code, model="image.pollinations.ai", error=f"image.pollinations.ai HTTP {resp.status_code}")
        errors.append(f"image.pollinations.ai HTTP {resp.status_code}")
    except requests.RequestException as exc:
        _feature_helpers["record_api_key_usage"]("pollinations", status_code=0, model="image.pollinations.ai", error=str(exc))
        errors.append(f"image.pollinations.ai: {exc}")

    hint = " (Make sure POLLINATIONS_API_KEY is set in environment variables.)" if not POLLINATIONS_API_KEY else ""
    raise RuntimeError("Pollinations error: " + " | ".join(errors) + hint)


def call_gemini_image(prompt: str):
    """Image generation uses Pollinations.ai only (no Gemini image generation)."""
    return _call_pollinations_image(prompt)


def call_groq(history: list, mode: str, model: str) -> str:
    system_prompt = MODE_PROMPTS.get(mode, MODE_PROMPTS["auto"])
    messages = [{"role": "system", "content": system_prompt}]
    for msg in history:
        role = "assistant" if msg.get("role") == "assistant" else "user"
        text = (msg.get("content") or "").strip()
        if not text:
            continue
        messages.append({"role": role, "content": text})

    payload = {
        "model": model,
        "messages": messages,
        "temperature": 0.7,
    }
    if "gpt-oss" in model:
        payload["reasoning_effort"] = "low"

    try:
        resp = requests.post(
            GROQ_CHAT_URL,
            headers={
                "Authorization": f"Bearer {GROQ_API_KEY}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=25,
        )
    except requests.RequestException as exc:
        _feature_helpers["record_api_key_usage"]("groq_1", status_code=0, model=model, error=str(exc))
        raise
    if not resp.ok:
        try:
            err_msg = resp.json().get("error", {}).get("message", resp.text)
        except ValueError:
            err_msg = resp.text
        _feature_helpers["record_api_key_usage"]("groq_1", status_code=resp.status_code, model=model, error=err_msg, headers=resp.headers)
        raise RuntimeError(f"Groq API error ({resp.status_code}) on {model}: {err_msg}")
    _feature_helpers["record_api_key_usage"]("groq_1", status_code=resp.status_code, model=model, headers=resp.headers)

    data = resp.json()
    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError(f"Groq ({model}) returned no choices.")
    reply = (choices[0].get("message", {}).get("content") or "").strip()
    if not reply:
        raise RuntimeError(f"Groq ({model}) returned an empty response.")
    return reply


def _gemini_key_chain() -> list:
    keys = []
    for k in (GEMINI_API_KEY, GEMINI_IMAGE_API_KEY):
        if k and k not in keys:
            keys.append(k)
    return keys


def generate_reply(history: list, mode: str):
    """Try Gemini Key #1, then Gemini Key #2, then automatically fall back across Groq models."""
    errors = []

    for idx, key in enumerate(_gemini_key_chain(), start=1):
        try:
            return call_gemini(history, mode, key_override=key), f"Gemini #{idx} ({GEMINI_MODEL})"
        except (requests.RequestException, RuntimeError) as exc:
            print(f"[fallback] Gemini #{idx} ({GEMINI_MODEL}) failed: {exc}")
            errors.append(f"Gemini #{idx} ({GEMINI_MODEL}): {exc}")

    if GROQ_API_KEY:
        for model in groq_model_chain():
            try:
                return call_groq(history, mode, model), f"Groq ({model})"
            except (requests.RequestException, RuntimeError) as exc:
                print(f"[fallback] Groq ({model}) failed: {exc}")
                errors.append(f"Groq ({model}): {exc}")

    raise RuntimeError("All AI providers failed. " + " | ".join(errors))


# ---------- Health ----------
@app.get("/health")
@app.get("/api/health")
def health():
    try:
        mongo_client.admin.command("ping")
        db_status = "connected"
    except PyMongoError as exc:
        return jsonify({"ok": False, "database": f"error: {exc}", "model": GEMINI_MODEL}), 500
    return jsonify(
        {
            "ok": True,
            "database": db_status,
            "db_name": db.name,
            "primary_provider": f"Gemini ({GEMINI_MODEL})" if GEMINI_API_KEY else f"Groq ({GROQ_MODEL})",
            "gemini_configured": bool(GEMINI_API_KEY),
            "gemini_text_keys_count": len(_gemini_key_chain()),
            "image_key_configured": bool(POLLINATIONS_API_KEY or GEMINI_IMAGE_API_KEY),
            "pollinations_configured": bool(POLLINATIONS_API_KEY),
            "vision_configured": bool(GEMINI_IMAGE_API_KEY or GEMINI_API_KEY),
            "groq_configured": bool(GROQ_API_KEY),
            "google_configured": bool(GOOGLE_CLIENT_ID),
            "model": GEMINI_MODEL,
            "vision_model": GEMINI_VISION_MODEL,
            "image_model": POLLINATIONS_MODEL if POLLINATIONS_API_KEY else GEMINI_IMAGE_MODEL,
            "backup_models": groq_model_chain() if GROQ_API_KEY else [],
        }
    )


@app.get("/api/config")
def public_config():
    return jsonify(
        {
            "google_client_id": GOOGLE_CLIENT_ID,
            "google_enabled": bool(GOOGLE_CLIENT_ID),
        }
    )


# ---------- Auth ----------
@app.post("/api/auth/check-email")
def check_email():
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    if not EMAIL_RE.match(email):
        return jsonify({"error": "Please enter a valid email address."}), 400

    user = users_col.find_one({"email": email}, {"password_hash": 1, "google_sub": 1})
    if not user:
        return jsonify({"exists": False, "has_password": False, "has_google": False})
    return jsonify(
        {
            "exists": True,
            "has_password": bool(user.get("password_hash")),
            "has_google": bool(user.get("google_sub")),
        }
    )


@app.post("/api/auth/google")
def google_auth():
    if not GOOGLE_CLIENT_ID:
        return (
            jsonify(
                {
                    "error": (
                        "Google Sign-In is not configured yet. "
                        "Add GOOGLE_CLIENT_ID to .env (and Render Environment Variables)."
                    )
                }
            ),
            503,
        )

    data = request.get_json(silent=True) or {}
    credential = (data.get("credential") or "").strip()
    access_token = (data.get("access_token") or "").strip()

    if not credential and not access_token:
        return jsonify({"error": "Missing Google sign-in token."}), 400

    if access_token:
        # Verify access_token belongs to our exact GOOGLE_CLIENT_ID and read verified profile.
        try:
            ti = requests.get(
                "https://oauth2.googleapis.com/tokeninfo",
                params={"access_token": access_token},
                timeout=10,
            )
            if not ti.ok:
                return jsonify({"error": "Invalid or expired Google access token."}), 401
            ti_info = ti.json()
            if ti_info.get("aud") != GOOGLE_CLIENT_ID and ti_info.get("azp") != GOOGLE_CLIENT_ID:
                return jsonify({"error": "Google token audience mismatch."}), 401
            try:
                expires_in = int(ti_info.get("expires_in", 0))
            except (TypeError, ValueError):
                expires_in = 0
            if expires_in <= 0:
                return jsonify({"error": "Google sign-in token has expired."}), 401

            ui = requests.get(
                "https://www.googleapis.com/oauth2/v3/userinfo",
                headers={"Authorization": f"Bearer {access_token}"},
                timeout=10,
            )
            if not ui.ok:
                return jsonify({"error": "Could not load Google account profile."}), 401
            info = ui.json()
        except requests.RequestException as exc:
            return jsonify({"error": f"Could not verify Google token: {exc}"}), 502

        if str(info.get("email_verified", "")).lower() != "true":
            return jsonify({"error": "Your Google email address is not verified."}), 401
    else:
        try:
            resp = requests.get(
                "https://oauth2.googleapis.com/tokeninfo",
                params={"id_token": credential},
                timeout=10,
            )
        except requests.RequestException as exc:
            return jsonify({"error": f"Could not verify Google token: {exc}"}), 502

        if not resp.ok:
            return jsonify({"error": "Invalid or expired Google sign-in token."}), 401

        info = resp.json()
        if info.get("aud") != GOOGLE_CLIENT_ID:
            return jsonify({"error": "Google token audience mismatch."}), 401
        if info.get("iss") not in ("accounts.google.com", "https://accounts.google.com"):
            return jsonify({"error": "Invalid Google token issuer."}), 401
        if str(info.get("email_verified", "")).lower() != "true":
            return jsonify({"error": "Your Google email address is not verified."}), 401

        try:
            exp = int(info.get("exp", 0))
        except (TypeError, ValueError):
            exp = 0
        if exp <= int(utc_now().timestamp()):
            return jsonify({"error": "Google sign-in token has expired."}), 401

    email = (info.get("email") or "").strip().lower()
    google_sub = (info.get("sub") or "").strip()
    if not email or not google_sub:
        return jsonify({"error": "Google profile is missing required account details."}), 400

    name = (info.get("name") or email.split("@")[0]).strip()
    picture = (info.get("picture") or "").strip()

    user = users_col.find_one({"email": email})
    status_code = 200
    now = utc_now()
    if user:
        if user.get("status") == "suspended":
            return jsonify({"error": "Your account has been suspended by the administrator."}), 403
        updates = {"is_online": True, "last_login_at": now, "last_active_at": now}
        if not user.get("google_sub"):
            updates["google_sub"] = google_sub
        if picture and user.get("picture") != picture:
            updates["picture"] = picture
        if name and not user.get("name"):
            updates["name"] = name
        users_col.update_one({"_id": user["_id"]}, {"$set": updates})
        user.update(updates)
    else:
        s_pol = _feature_helpers["get_settings"]()
        if bool(s_pol.get("require_policy_acceptance", True)) and not bool(data.get("accepted_policies", False)):
            return jsonify(
                {
                    "requires_policy_acceptance": True,
                    "error": "Please read and accept both the Privacy Policy and Terms & Policies to create your account.",
                    "privacy_policy": s_pol.get("privacy_policy", ""),
                    "terms_policy": s_pol.get("terms_policy", ""),
                }
            ), 428
        user_doc = {
            "name": name,
            "email": email,
            "google_sub": google_sub,
            "picture": picture,
            "auth_provider": "google",
            "token_version": 0,
            "is_online": True,
            "status": "active",
            "plan_slug": "free",
            "payment_status": "free",
            "daily_limit_override": None,
            "policies_accepted_at": now if data.get("accepted_policies") else None,
            "last_login_at": now,
            "last_active_at": now,
            "created_at": now,
        }
        try:
            result = users_col.insert_one(user_doc)
            user_doc["_id"] = result.inserted_id
            user = user_doc
            status_code = 201
        except DuplicateKeyError:
            user = users_col.find_one({"email": email})
            if not user:
                return jsonify({"error": "Could not create account. Please try again."}), 500
        except PyMongoError as exc:
            return jsonify({"error": f"Database error: {exc}"}), 500

    token = make_token(str(user["_id"]), user["email"], user.get("token_version", 0))
    return jsonify({"token": token, "user": serialize_user(user)}), status_code


@app.post("/api/auth/register")
def register():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""

    if not name:
        return jsonify({"error": "Name is required."}), 400
    if not EMAIL_RE.match(email):
        return jsonify({"error": "Please enter a valid email address."}), 400
    if len(password) < 8:
        return jsonify({"error": "Password must be at least 8 characters."}), 400

    existing = users_col.find_one({"email": email}, {"google_sub": 1, "password_hash": 1})
    if existing:
        if existing.get("google_sub") and not existing.get("password_hash"):
            return jsonify({"error": "This email is already registered with Google Sign-In (no password required). Please click Continue with Google."}), 409
        return jsonify({"error": "This email is already registered. Each email can only be registered once."}), 409

    s_pol = _feature_helpers["get_settings"]()
    if bool(s_pol.get("require_policy_acceptance", True)) and not bool(data.get("accepted_policies", False)):
        return jsonify(
            {
                "requires_policy_acceptance": True,
                "error": "Please read and accept both the Privacy Policy and Terms & Policies to create your account.",
                "privacy_policy": s_pol.get("privacy_policy", ""),
                "terms_policy": s_pol.get("terms_policy", ""),
            }
        ), 428

    now = utc_now()
    user_doc = {
        "name": name,
        "email": email,
        "password_hash": generate_password_hash(password, method="pbkdf2:sha256:600000"),
        "token_version": 0,
        "is_online": True,
        "is_unlimited": False,
        "status": "active",
        "plan_slug": "free",
        "payment_status": "free",
        "daily_limit_override": None,
        "policies_accepted_at": now if data.get("accepted_policies") else None,
        "last_login_at": now,
        "last_active_at": now,
        "created_at": now,
    }
    try:
        result = users_col.insert_one(user_doc)
    except DuplicateKeyError:
        return jsonify({"error": "An account with that email already exists."}), 409
    except PyMongoError as exc:
        return jsonify({"error": f"Database error: {exc}"}), 500

    user_doc["_id"] = result.inserted_id
    token = make_token(str(result.inserted_id), email, 0)
    return jsonify({"token": token, "user": serialize_user(user_doc)}), 201


@app.post("/api/auth/login")
def login():
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""

    if not email or not password:
        return jsonify({"error": "Email and password are required."}), 400

    user = users_col.find_one({"email": email})
    if user and user.get("google_sub") and not user.get("password_hash"):
        return jsonify({"error": "This account uses Google Sign-In. Please click Continue with Google."}), 401
    if not user or not check_password_hash(user.get("password_hash", ""), password):
        return jsonify({"error": "Invalid email or password."}), 401
    if user.get("status") == "suspended":
        return jsonify({"error": "Your account has been suspended by the administrator."}), 403

    now = utc_now()
    users_col.update_one(
        {"_id": user["_id"]},
        {"$set": {"is_online": True, "last_login_at": now, "last_active_at": now}},
    )
    user["is_online"] = True
    token = make_token(str(user["_id"]), user["email"], user.get("token_version", 0))
    return jsonify({"token": token, "user": serialize_user(user)})


@app.post("/api/auth/logout")
@require_auth
def logout_user():
    """Revoke all active session tokens for this user in MongoDB."""
    now = utc_now()
    users_col.update_one(
        {"_id": g.user["_id"]},
        {
            "$inc": {"token_version": 1},
            "$set": {"is_online": False, "last_logout_at": now},
        },
    )
    return jsonify({"ok": True, "message": "You have been logged out across all sessions."})


@app.delete("/api/auth/account")
@require_auth
def delete_own_account():
    """Permanently delete the signed-in user and all of their data."""
    data = request.get_json(silent=True) or {}
    confirmation = (data.get("confirmation") or "").strip().upper()
    if confirmation != "DELETE":
        return jsonify({"error": "Type DELETE to permanently delete your account."}), 400

    deleted = _feature_helpers["delete_user_data"](g.user["_id"])
    if not deleted:
        return jsonify({"error": "Account not found."}), 404
    _study_helpers["delete_user_study_data"](g.user["_id"])
    _studio_helpers["delete_user_studio_data"](g.user["_id"])
    _handwrite_helpers["delete_user_handwrite_data"](g.user["_id"])
    return jsonify({"ok": True, "message": "Your account and all saved data have been permanently deleted."})


@app.get("/api/auth/me")
@require_auth
def me():
    return jsonify({"user": serialize_user(g.user)})


# ---------- Chats ----------
@app.get("/api/chats")
@require_auth
def list_chats():
    cursor = chats_col.find(
        {"user_id": g.user["_id"]},
        {"title": 1, "updated_at": 1},
    ).sort("updated_at", DESCENDING)
    chats = [{"id": str(doc["_id"]), "title": doc.get("title", "Untitled")} for doc in cursor]
    return jsonify({"chats": chats})


@app.get("/api/chats/<chat_id>")
@require_auth
def get_chat(chat_id):
    oid = parse_object_id(chat_id)
    if not oid:
        return jsonify({"error": "Chat not found."}), 404

    chat = chats_col.find_one({"_id": oid, "user_id": g.user["_id"]})
    if not chat:
        return jsonify({"error": "Chat not found."}), 404

    messages = []
    for m in chat.get("messages", []):
        item = {"role": m.get("role", "user"), "content": m.get("content", "")}
        if m.get("image_url"):
            item["image_url"] = m["image_url"]
        messages.append(item)
    return jsonify({"id": str(chat["_id"]), "title": chat.get("title", "Untitled"), "messages": messages})


@app.delete("/api/chats/<chat_id>")
@require_auth
def delete_chat(chat_id):
    oid = parse_object_id(chat_id)
    if not oid:
        return jsonify({"error": "Chat not found."}), 404

    result = chats_col.delete_one({"_id": oid, "user_id": g.user["_id"]})
    if result.deleted_count == 0:
        return jsonify({"error": "Chat not found."}), 404
    return jsonify({"ok": True})


@app.post("/api/chat")
@require_auth
def chat():
    data = request.get_json(silent=True) or {}
    raw_chat_id = data.get("chat_id")
    message = (data.get("message") or "").strip()
    mode = (data.get("mode") or "auto").strip().lower()
    if mode not in MODE_PROMPTS:
        mode = "auto"

    parsed_img, img_err = _parse_image_payload(data.get("image"))
    if img_err:
        return jsonify({"error": img_err}), 400

    if not message and not parsed_img:
        return jsonify({"error": "Message cannot be empty."}), 400
    if not message and parsed_img:
        message = "Describe and explain this image clearly."

    # Check if admin granted this user Unlimited access
    unlimited = _feature_helpers["is_user_unlimited"](g.user)
    daily_limit = -1 if unlimited else _feature_helpers["get_effective_daily_limit"](g.user)
    used_today = _feature_helpers["get_today_usage"](g.user["_id"])

    if not unlimited and daily_limit >= 0 and used_today >= daily_limit:
        return (
            jsonify(
                {
                    "error": (
                        f"You reached your daily limit of {daily_limit} conversation(s). "
                        "Open Billing to view upgrade plans or ask the admin for Unlimited access."
                    ),
                    "limit_reached": True,
                    "daily_limit": daily_limit,
                    "used_today": used_today,
                }
            ),
            429,
        )

    now = utc_now()
    existing_chat = None
    history = []

    if raw_chat_id:
        oid = parse_object_id(raw_chat_id)
        if not oid:
            return jsonify({"error": "Chat not found."}), 404
        existing_chat = chats_col.find_one({"_id": oid, "user_id": g.user["_id"]})
        if not existing_chat:
            return jsonify({"error": "Chat not found."}), 404
        history = list(existing_chat.get("messages", []))

        # Standard (non-unlimited) users can ask up to 2 questions per conversation.
        user_turns = sum(1 for m in history if m.get("role") == "user")
        if not unlimited and user_turns >= 2:
            return (
                jsonify(
                    {
                        "error": "New chat limit reached (2 questions per chat). Start a new chat to continue, or ask the admin for Unlimited access.",
                        "chat_limit_reached": True,
                        "limit_reached": True,
                    }
                ),
                429,
            )

    user_msg = {"role": "user", "content": message, "created_at": now}
    if parsed_img:
        user_msg["image"] = parsed_img
        user_msg["image_url"] = f"data:{parsed_img['mime_type']};base64,{parsed_img['data']}"
    history.append(user_msg)

    generated_image_url = None
    try:
        if parsed_img:
            reply = call_gemini(history, mode, use_vision=True)
            provider = f"Gemini Vision ({GEMINI_VISION_MODEL})"
        elif _is_image_gen_request(message):
            generated_image_url, caption = call_gemini_image(message)
            reply = caption or "Here is your generated image."
            provider = f"Gemini Image ({GEMINI_IMAGE_MODEL})"
        else:
            reply, provider = generate_reply(history, mode)
    except requests.RequestException as exc:
        return jsonify({"error": str(exc)}), 502
    except RuntimeError as exc:
        code = 429 if "quota" in str(exc).lower() else 502
        return jsonify({"error": str(exc)}), code

    reply = fix_youtube_links(reply, fallback_query=message)

    _feature_helpers["increment_today_usage"](g.user["_id"])
    users_col.update_one({"_id": g.user["_id"]}, {"$set": {"last_active_at": utc_now(), "is_online": True}})

    # Avoid duplicating huge raw base64 twice in MongoDB; keep image_url for display.
    user_msg_store = {"role": "user", "content": message, "created_at": now}
    if parsed_img:
        user_msg_store["image_url"] = f"data:{parsed_img['mime_type']};base64,{parsed_img['data']}"

    assistant_msg = {"role": "assistant", "content": reply, "created_at": utc_now()}
    if generated_image_url:
        assistant_msg["image_url"] = generated_image_url

    if existing_chat:
        title = existing_chat.get("title", "Untitled")
        chats_col.update_one(
            {"_id": existing_chat["_id"], "user_id": g.user["_id"]},
            {
                "$push": {"messages": {"$each": [user_msg_store, assistant_msg]}},
                "$set": {"updated_at": assistant_msg["created_at"], "mode": mode},
            },
        )
        chat_id_str = str(existing_chat["_id"])
    else:
        title = make_title(message)
        new_doc = {
            "user_id": g.user["_id"],
            "title": title,
            "mode": mode,
            "messages": [user_msg_store, assistant_msg],
            "created_at": now,
            "updated_at": assistant_msg["created_at"],
        }
        inserted = chats_col.insert_one(new_doc)
        chat_id_str = str(inserted.inserted_id)

    resp_body = {
        "chat_id": chat_id_str,
        "title": title,
        "reply": reply,
        "used_today": used_today + 1,
        "daily_limit": daily_limit,
        "is_unlimited": unlimited,
    }
    if generated_image_url:
        resp_body["image_url"] = generated_image_url
    return jsonify(resp_body)


@app.post("/api/image")
@require_auth
def generate_image():
    """Generate an image using GEMINI_IMAGE_API_KEY and save it to chat history."""
    data = request.get_json(silent=True) or {}
    prompt = (data.get("prompt") or data.get("message") or "").strip()
    raw_chat_id = data.get("chat_id")
    if not prompt:
        return jsonify({"error": "Please enter a description for the image you want to create."}), 400

    unlimited = _feature_helpers["is_user_unlimited"](g.user)
    daily_limit = -1 if unlimited else _feature_helpers["get_effective_daily_limit"](g.user)
    used_today = _feature_helpers["get_today_usage"](g.user["_id"])
    if not unlimited and daily_limit >= 0 and used_today >= daily_limit:
        return (
            jsonify(
                {
                    "error": f"You reached your daily limit of {daily_limit} conversation(s).",
                    "limit_reached": True,
                    "daily_limit": daily_limit,
                    "used_today": used_today,
                }
            ),
            429,
        )

    try:
        image_url, caption = call_gemini_image(prompt)
    except requests.RequestException as exc:
        return jsonify({"error": f"Could not reach image service: {exc}"}), 502
    except RuntimeError as exc:
        code = 429 if "quota" in str(exc).lower() else 502
        return jsonify({"error": str(exc)}), code

    now = utc_now()
    user_msg_store = {"role": "user", "content": f"Generate image: {prompt}", "created_at": now}
    assistant_msg = {
        "role": "assistant",
        "content": caption or "Here is your generated image.",
        "image_url": image_url,
        "created_at": utc_now(),
    }

    existing_chat = None
    if raw_chat_id:
        oid = parse_object_id(raw_chat_id)
        if oid:
            existing_chat = chats_col.find_one({"_id": oid, "user_id": g.user["_id"]})

    if existing_chat:
        title = existing_chat.get("title", "Untitled")
        chats_col.update_one(
            {"_id": existing_chat["_id"], "user_id": g.user["_id"]},
            {
                "$push": {"messages": {"$each": [user_msg_store, assistant_msg]}},
                "$set": {"updated_at": assistant_msg["created_at"]},
            },
        )
        chat_id_str = str(existing_chat["_id"])
    else:
        title = make_title(f"Image: {prompt}")
        ins = chats_col.insert_one(
            {
                "user_id": g.user["_id"],
                "title": title,
                "mode": "image",
                "messages": [user_msg_store, assistant_msg],
                "created_at": now,
                "updated_at": assistant_msg["created_at"],
            }
        )
        chat_id_str = str(ins.inserted_id)

    _feature_helpers["increment_today_usage"](g.user["_id"])
    return jsonify(
        {
            "chat_id": chat_id_str,
            "title": title,
            "reply": assistant_msg["content"],
            "image_url": image_url,
            "used_today": used_today + 1,
            "daily_limit": daily_limit,
            "is_unlimited": unlimited,
        }
    )


# Register Admin, Billing, Resume Builder & Smart Career Path Knowledge Advisor blueprint
_features_bp, _feature_helpers = create_feature_blueprint(
    db=db,
    users_col=users_col,
    chats_col=chats_col,
    require_auth=require_auth,
    generate_reply=generate_reply,
    parse_object_id=parse_object_id,
    jwt_secret=JWT_SECRET,
    admin_email=ADMIN_EMAIL,
    admin_password=ADMIN_PASSWORD,
)
app.register_blueprint(_features_bp)

# Register Study Planner + Firebase Cloud Messaging blueprint
_study_bp, _study_helpers = create_study_planner_blueprint(
    db=db,
    users_col=users_col,
    require_auth=require_auth,
    parse_object_id=parse_object_id,
    get_settings=_feature_helpers["get_settings"],
    is_user_unlimited=_feature_helpers["is_user_unlimited"],
)
app.register_blueprint(_study_bp)
_study_helpers["start_reminder_worker"]()

def _extract_text_from_image(mime_type: str, b64_data: str) -> str:
    """Use Gemini Vision to transcribe syllabus / study notes from an uploaded image."""
    history = [
        {
            "role": "user",
            "content": "Extract and transcribe all readable syllabus text, headings, topics, and bullet points from this image accurately. Return plain text only.",
            "image": {"mime_type": mime_type, "data": b64_data},
        }
    ]
    return call_gemini(history, "study", use_vision=True)


# Register AI Studio blueprint (AI PPT Maker, AI Docs Maker, Mind Map, Question Paper, Q&A Converter)
_studio_bp, _studio_helpers = create_ai_studio_blueprint(
    db=db,
    users_col=users_col,
    require_auth=require_auth,
    generate_reply=generate_reply,
    parse_object_id=parse_object_id,
    get_settings=_feature_helpers["get_settings"],
    get_plan_map=_feature_helpers["get_plan_map"],
    call_image_fn=_call_pollinations_image,
    extract_image_text_fn=_extract_text_from_image,
    record_api_usage_fn=_feature_helpers["record_api_key_usage"],
)
app.register_blueprint(_studio_bp)

# Register AI HandWrite Studio blueprint (Personal Handwriting Font & Document Converter)
_handwrite_bp, _handwrite_helpers = create_handwrite_blueprint(
    db=db,
    require_auth=require_auth,
    get_settings=_feature_helpers["get_settings"],
    get_plan_map=_feature_helpers["get_plan_map"],
    extract_image_text_fn=_extract_text_from_image,
)
app.register_blueprint(_handwrite_bp)


# ---------- Static frontend ----------
@app.get("/")
def serve_index():
    return send_from_directory(BASE_DIR, "index.html")


@app.get("/css/<path:filename>")
def serve_css(filename):
    return send_from_directory(os.path.join(BASE_DIR, "css"), filename)


@app.get("/js/<path:filename>")
def serve_js(filename):
    return send_from_directory(os.path.join(BASE_DIR, "js"), filename)


@app.get("/assets/<path:filename>")
def serve_assets(filename):
    return send_from_directory(os.path.join(BASE_DIR, "assets"), filename)


@app.get("/favicon.ico")
def favicon():
    return send_from_directory(os.path.join(BASE_DIR, "assets"), "pandaox-logo.jpg", mimetype="image/jpeg")


@app.get("/manifest.webmanifest")
def pwa_manifest():
    return send_from_directory(BASE_DIR, "manifest.webmanifest", mimetype="application/manifest+json")


@app.get("/sw.js")
def pwa_sw():
    resp = send_from_directory(BASE_DIR, "sw.js", mimetype="application/javascript")
    resp.headers["Service-Worker-Allowed"] = "/"
    resp.headers["Cache-Control"] = "no-cache"
    return resp


if __name__ == "__main__":
    backups = ", ".join(groq_model_chain()) if GROQ_API_KEY else "none"
    print(f"PANDAOX backend starting on http://{HOST}:{PORT}/ (primary=Gemini/{GEMINI_MODEL}, backups={backups}, db={db.name})")
    app.run(host=HOST, port=PORT, debug=False, use_reloader=False)
