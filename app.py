"""Pilot – Personal AI Assistant Flask backend with MongoDB Atlas and Gemini."""

import os
import re
import threading
from datetime import datetime, timedelta, timezone
from functools import wraps

import certifi
import jwt
import requests
from bson import ObjectId
from bson.errors import InvalidId
from dotenv import load_dotenv
from flask import Flask, g, jsonify, request, send_from_directory
from pymongo import DESCENDING, MongoClient
from pymongo.errors import DuplicateKeyError, PyMongoError
from werkzeug.security import check_password_hash, generate_password_hash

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
GROQ_API_KEY = _env("GROQ_API_KEY")
GROQ_MODEL = _env("GROQ_MODEL", "openai/gpt-oss-120b") or "openai/gpt-oss-120b"
GROQ_FALLBACK_MODEL = _env("GROQ_FALLBACK_MODEL", "openai/gpt-oss-20b") or "openai/gpt-oss-20b"
GROQ_EXTRA_FALLBACK_MODEL = _env("GROQ_EXTRA_FALLBACK_MODEL", "qwen/qwen3.8-27b") or "qwen/qwen3.8-27b"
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
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024  # 1 MB limit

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
            _indexes_ready = True
        except PyMongoError as exc:
            print(f"Warning: could not ensure MongoDB indexes: {exc}")


@app.before_request
def _init_db_indexes():
    if request.path.startswith("/api/"):
        ensure_indexes()

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

MODE_PROMPTS = {
    "auto": (
        "You are Pilot, a helpful, clear, and concise personal AI assistant. "
        "Adapt your tone and depth to the user's request and format responses cleanly with Markdown."
    ),
    "code": (
        "You are Pilot in Code mode, an expert software engineer. "
        "Provide accurate, idiomatic, runnable code with brief explanations and highlight edge cases. "
        "Always use fenced code blocks with the language specified."
    ),
    "study": (
        "You are Pilot in Study mode, a patient tutor. "
        "Explain concepts step by step from first principles using analogies, worked examples, "
        "and short check-in questions or summaries."
    ),
    "project": (
        "You are Pilot in Project Ideas mode, a pragmatic product and engineering planner. "
        "Break ideas into clear milestones, core features, tech stack suggestions, risks, and quick wins."
    ),
    "write": (
        "You are Pilot in Writing mode, a sharp editor and writer. "
        "Produce clear, natural, well-structured prose tailored to the user's audience and tone."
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


def make_token(user_id: str, email: str) -> str:
    payload = {
        "sub": user_id,
        "email": email,
        "iat": utc_now(),
        "exp": utc_now() + timedelta(days=7),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm="HS256")


def serialize_user(doc: dict) -> dict:
    return {
        "id": str(doc["_id"]),
        "name": doc.get("name", ""),
        "email": doc.get("email", ""),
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

        g.user = user
        return fn(*args, **kwargs)

    return wrapper


def call_gemini(history: list, mode: str) -> str:
    system_prompt = MODE_PROMPTS.get(mode, MODE_PROMPTS["auto"])
    contents = []
    for msg in history:
        role = "model" if msg.get("role") == "assistant" else "user"
        text = (msg.get("content") or "").strip()
        if not text:
            continue
        contents.append({"role": role, "parts": [{"text": text}]})

    payload = {
        "systemInstruction": {"parts": [{"text": system_prompt}]},
        "contents": contents,
        "generationConfig": {"temperature": 0.7},
    }
    url = f"{GEMINI_BASE_URL}/{GEMINI_MODEL}:generateContent"
    resp = requests.post(
        url,
        headers={
            "x-goog-api-key": GEMINI_API_KEY,
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=20,
    )
    if not resp.ok:
        try:
            err_msg = resp.json().get("error", {}).get("message", resp.text)
        except ValueError:
            err_msg = resp.text
        raise RuntimeError(f"Gemini API error ({resp.status_code}): {err_msg}")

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

    resp = requests.post(
        GROQ_CHAT_URL,
        headers={
            "Authorization": f"Bearer {GROQ_API_KEY}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=25,
    )
    if not resp.ok:
        try:
            err_msg = resp.json().get("error", {}).get("message", resp.text)
        except ValueError:
            err_msg = resp.text
        raise RuntimeError(f"Groq API error ({resp.status_code}) on {model}: {err_msg}")

    data = resp.json()
    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError(f"Groq ({model}) returned no choices.")
    reply = (choices[0].get("message", {}).get("content") or "").strip()
    if not reply:
        raise RuntimeError(f"Groq ({model}) returned an empty response.")
    return reply


def generate_reply(history: list, mode: str):
    """Try Gemini first, then automatically fall back across Groq models."""
    errors = []

    if GEMINI_API_KEY:
        try:
            return call_gemini(history, mode), f"Gemini ({GEMINI_MODEL})"
        except (requests.RequestException, RuntimeError) as exc:
            print(f"[fallback] Gemini ({GEMINI_MODEL}) failed: {exc}")
            errors.append(f"Gemini ({GEMINI_MODEL}): {exc}")

    if GROQ_API_KEY:
        for model in groq_model_chain():
            try:
                return call_groq(history, mode, model), f"Groq ({model})"
            except (requests.RequestException, RuntimeError) as exc:
                print(f"[fallback] Groq ({model}) failed: {exc}")
                errors.append(f"Groq ({model}): {exc}")

    raise RuntimeError("All AI providers failed. " + " | ".join(errors))


# ---------- Health ----------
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
            "groq_configured": bool(GROQ_API_KEY),
            "model": GEMINI_MODEL,
            "backup_models": groq_model_chain() if GROQ_API_KEY else [],
        }
    )


# ---------- Auth ----------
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

    user_doc = {
        "name": name,
        "email": email,
        "password_hash": generate_password_hash(password, method="pbkdf2:sha256:600000"),
        "created_at": utc_now(),
    }
    try:
        result = users_col.insert_one(user_doc)
    except DuplicateKeyError:
        return jsonify({"error": "An account with that email already exists."}), 409
    except PyMongoError as exc:
        return jsonify({"error": f"Database error: {exc}"}), 500

    user_doc["_id"] = result.inserted_id
    token = make_token(str(result.inserted_id), email)
    return jsonify({"token": token, "user": serialize_user(user_doc)}), 201


@app.post("/api/auth/login")
def login():
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""

    if not email or not password:
        return jsonify({"error": "Email and password are required."}), 400

    user = users_col.find_one({"email": email})
    if not user or not check_password_hash(user.get("password_hash", ""), password):
        return jsonify({"error": "Invalid email or password."}), 401

    token = make_token(str(user["_id"]), user["email"])
    return jsonify({"token": token, "user": serialize_user(user)})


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

    messages = [
        {"role": m.get("role", "user"), "content": m.get("content", "")}
        for m in chat.get("messages", [])
    ]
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

    if not message:
        return jsonify({"error": "Message cannot be empty."}), 400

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

    user_msg = {"role": "user", "content": message, "created_at": now}
    history.append(user_msg)

    try:
        reply, provider = generate_reply(history, mode)
    except RuntimeError as exc:
        return jsonify({"error": str(exc)}), 502

    assistant_msg = {"role": "assistant", "content": reply, "created_at": utc_now()}

    if existing_chat:
        title = existing_chat.get("title", "Untitled")
        chats_col.update_one(
            {"_id": existing_chat["_id"], "user_id": g.user["_id"]},
            {
                "$push": {"messages": {"$each": [user_msg, assistant_msg]}},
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
            "messages": [user_msg, assistant_msg],
            "created_at": now,
            "updated_at": assistant_msg["created_at"],
        }
        inserted = chats_col.insert_one(new_doc)
        chat_id_str = str(inserted.inserted_id)

    return jsonify(
        {
            "chat_id": chat_id_str,
            "title": title,
            "reply": reply,
            "provider": provider,
        }
    )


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


@app.get("/favicon.ico")
def favicon():
    return ("", 204)


if __name__ == "__main__":
    backups = ", ".join(groq_model_chain()) if GROQ_API_KEY else "none"
    print(f"Pilot backend starting on http://{HOST}:{PORT}/ (primary=Gemini/{GEMINI_MODEL}, backups={backups}, db={db.name})")
    app.run(host=HOST, port=PORT, debug=False, use_reloader=False)
