"""PANDAOX Admin, Billing, Resume Builder, and Smart Career Path Knowledge Advisor."""

import hmac
import json
import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from functools import wraps

import jwt
from bson import ObjectId
from flask import Blueprint, g, jsonify, request
from pymongo import DESCENDING
from pymongo.errors import DuplicateKeyError, PyMongoError

DEFAULT_SETTINGS = {
    "_id": "global",
    "billing_enabled": True,
    "resume_enabled": True,
    "career_advisor_enabled": True,
    "study_planner_enabled": True,
    "ppt_maker_enabled": True,
    "docs_maker_enabled": True,
    "mindmap_enabled": True,
    "qpaper_enabled": True,
    "handwrite_enabled": True,
    "qa_convert_enabled": True,
    "ppt_default_limit": 5,
    "docs_default_limit": 10,
    "career_default_limit": 10,
    "mindmap_default_limit": 10,
    "qpaper_default_limit": 10,
    "maintenance_mode": False,
    "maintenance_message": "We are currently performing scheduled maintenance and repairs. Please check back shortly.",
    "require_policy_acceptance": True,
    "privacy_policy": (
        "We collect only the information needed to operate your PANDAOX account (name, email, saved chats, documents, "
        "presentations, study plans, and optional notification tokens). Your data is stored securely in our database "
        "and is never sold to third parties. You may permanently delete your account and all associated data anytime "
        "from Settings."
    ),
    "terms_policy": (
        "By creating a PANDAOX account, you agree to use the AI assistant, Study Planner, PPT Maker, Docs Maker, "
        "and Career Advisor responsibly and lawfully. Usage limits and plan features are managed by the administrator "
        "and may be updated as needed. AI-generated outputs should always be reviewed before official or academic submission."
    ),
    "sync_version": 1,
    "default_daily_limit": 20,
    "billing_notice": "Choose a plan that fits your daily learning and building goals. Contact admin to activate paid upgrades.",
    "resume_instructions": (
        "Create a clean, ATS-friendly, well-structured resume in Markdown using strong action verbs, "
        "quantified achievements where supported, and clear sections (Summary, Skills, Experience, Projects, Education). "
        "Do not invent fake employers, degrees, or dates."
    ),
    "admin_token_version": 0,
}

DEFAULT_PLANS = [
    {
        "slug": "free",
        "name": "Free Starter",
        "price": 0,
        "currency": "INR",
        "cycle": "month",
        "daily_limit": 20,
        "doc_convert_enabled": False,
        "doc_convert_limit": 0,
        "career_limit": 5,
        "mindmap_limit": 0,
        "qpaper_limit": 0,
        "handwrite_limit": 0,
        "description": "Great for exploring PANDAOX, study help, and basic career discovery.",
        "features": ["20 AI conversations / day", "Gemini + Groq fallback", "Chat history saved", "Career Skill Advisor"],
        "active": True,
        "order": 1,
    },
    {
        "slug": "pro",
        "name": "Pro Builder",
        "price": 299,
        "currency": "INR",
        "cycle": "month",
        "daily_limit": 100,
        "doc_convert_enabled": True,
        "doc_convert_limit": 10,
        "career_limit": 20,
        "mindmap_limit": 15,
        "qpaper_limit": 15,
        "handwrite_limit": 10,
        "description": "For active students and developers who build daily.",
        "features": ["100 AI conversations / day", "AI Resume Builder", "10 Q&A → DOCX/PDF conversions", "Full Career Roadmap Advisor", "Priority support"],
        "active": True,
        "order": 2,
    },
    {
        "slug": "enterprise",
        "name": "Max Unlimited",
        "price": 799,
        "currency": "INR",
        "cycle": "month",
        "daily_limit": 500,
        "doc_convert_enabled": True,
        "doc_convert_limit": 20,
        "career_limit": 50,
        "mindmap_limit": -1,
        "qpaper_limit": -1,
        "handwrite_limit": -1,
        "description": "High-capacity daily limit for teams, placements, and heavy research.",
        "features": ["500 AI conversations / day", "20 Q&A → DOCX/PDF conversions", "All Pro features", "Custom daily limit support", "Dedicated admin management"],
        "active": True,
        "order": 3,
    },
]

DEFAULT_CAREERS = [
    {
        "title": "Full-Stack Web Developer",
        "category": "Software Engineering",
        "description": "Build end-to-end web applications covering responsive interfaces, REST APIs, databases, and cloud deployment.",
        "skills": ["HTML", "CSS", "JavaScript", "React", "Node.js", "Python", "Flask", "REST APIs", "SQL", "MongoDB", "Git", "Authentication", "Cloud Deployment"],
        "projects": [
            "Personal task & habit tracker with authentication",
            "E-commerce storefront with cart and admin dashboard",
            "Real-time chat app deployed on Render / Vercel",
        ],
        "roadmap": [
            "Phase 1: Core web fundamentals (HTML, CSS, JavaScript, Git)",
            "Phase 2: Frontend framework (React) & responsive UI design",
            "Phase 3: Backend APIs (Flask/Node.js), authentication & MongoDB/SQL",
            "Phase 4: Deployment, CI/CD, security basics & portfolio projects",
        ],
        "active": True,
    },
    {
        "title": "Data Scientist",
        "category": "Data & Analytics",
        "description": "Analyze data, uncover patterns, build predictive models, and communicate insights for real-world decisions.",
        "skills": ["Python", "SQL", "Statistics", "Probability", "Pandas", "NumPy", "Data Visualization", "Matplotlib", "Scikit-learn", "Machine Learning", "Feature Engineering", "Storytelling"],
        "projects": [
            "Exploratory data analysis dashboard on public datasets",
            "Customer churn prediction model with evaluation metrics",
            "Movie or product recommendation engine",
        ],
        "roadmap": [
            "Phase 1: Python, SQL, statistics & probability foundations",
            "Phase 2: Data wrangling & visualization (Pandas, NumPy, Matplotlib)",
            "Phase 3: Supervised & unsupervised ML with Scikit-learn",
            "Phase 4: End-to-end capstone projects & communicating insights",
        ],
        "active": True,
    },
    {
        "title": "AI / ML Engineer",
        "category": "Artificial Intelligence",
        "description": "Design, train, evaluate, and deploy machine learning models and LLM-powered AI agents into production apps.",
        "skills": ["Python", "Linear Algebra", "Statistics", "PyTorch", "Machine Learning", "Deep Learning", "NLP", "LLMs", "Prompt Engineering", "RAG", "Vector Databases", "FastAPI", "Docker", "MLOps"],
        "projects": [
            "RAG document Q&A assistant using embeddings",
            "Image classifier deployed behind a REST API",
            "Multi-provider AI agent with fallback & logging",
        ],
        "roadmap": [
            "Phase 1: Python, linear algebra, calculus & core ML algorithms",
            "Phase 2: Deep learning with PyTorch & NLP fundamentals",
            "Phase 3: LLMs, prompt engineering, RAG & evaluation",
            "Phase 4: API serving, Docker, monitoring & MLOps deployment",
        ],
        "active": True,
    },
    {
        "title": "Cybersecurity Analyst",
        "category": "Security",
        "description": "Protect systems, networks, and web applications by identifying vulnerabilities, monitoring threats, and hardening defenses.",
        "skills": ["Networking", "Linux", "TCP/IP", "HTTP", "OWASP Top 10", "Web Security", "SIEM", "Firewalls", "Cryptography", "Python", "Incident Response", "Vulnerability Scanning"],
        "projects": [
            "Home lab SIEM monitoring dashboard with alert rules",
            "OWASP Top 10 audit report on a practice app",
            "Automated log analyzer script in Python",
        ],
        "roadmap": [
            "Phase 1: Networking, Linux CLI, TCP/IP & security fundamentals",
            "Phase 2: Web security & OWASP Top 10 vulnerabilities",
            "Phase 3: Defensive tools (SIEM, firewalls, log analysis, scanning)",
            "Phase 4: Incident response playbooks, CTFs & certification prep",
        ],
        "active": True,
    },
    {
        "title": "Cloud & DevOps Engineer",
        "category": "Infrastructure",
        "description": "Automate builds, deployments, scaling, monitoring, and cloud infrastructure for reliable production systems.",
        "skills": ["Linux", "Git", "Docker", "Kubernetes", "CI/CD", "GitHub Actions", "AWS", "Terraform", "Networking", "Monitoring", "Shell Scripting", "Security Basics"],
        "projects": [
            "Containerized Flask + MongoDB app with CI/CD pipeline",
            "Infrastructure-as-Code setup using Terraform",
            "Production monitoring & uptime alert dashboard",
        ],
        "roadmap": [
            "Phase 1: Linux, shell scripting, Git & core networking",
            "Phase 2: Containers with Docker & CI/CD (GitHub Actions)",
            "Phase 3: Cloud platform (AWS/GCP/Render) & Terraform",
            "Phase 4: Kubernetes basics, observability & reliability engineering",
        ],
        "active": True,
    },
]

SLUG_RE = re.compile(r"[^a-z0-9-]+")


def _app_tz():
    try:
        offset_min = int(os.environ.get("APP_TZ_OFFSET_MINUTES", "330"))
    except ValueError:
        offset_min = 330  # Default IST (+05:30)
    return timezone(timedelta(minutes=offset_min))


def _utc_now():
    return datetime.now(timezone.utc)


def _local_now():
    return datetime.now(_app_tz())


def _today_key():
    """Date bucket in app local timezone so daily usage resets cleanly at 12:00 AM midnight."""
    return _local_now().strftime("%Y-%m-%d")


def _next_midnight_iso():
    now_local = _local_now()
    next_mid = (now_local + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return next_mid.isoformat()


def _iso(val):
    if isinstance(val, datetime):
        if val.tzinfo is None:
            val = val.replace(tzinfo=timezone.utc)
        return val.isoformat()
    return val


def _json_bytes(obj) -> int:
    try:
        return len(json.dumps(obj, default=str).encode("utf-8"))
    except Exception:
        return 0


def _norm_skill(s: str) -> str:
    return re.sub(r"[^a-z0-9+#.]", "", (s or "").lower())


def _parse_list_field(val):
    if isinstance(val, list):
        return [str(x).strip() for x in val if str(x).strip()]
    if isinstance(val, str):
        parts = re.split(r"[\n,]+", val)
        return [p.strip() for p in parts if p.strip()]
    return []


def _slugify(text: str) -> str:
    return SLUG_RE.sub("-", (text or "").strip().lower()).strip("-")


def create_feature_blueprint(
    *,
    db,
    users_col,
    chats_col,
    require_auth,
    generate_reply,
    parse_object_id,
    jwt_secret: str,
    admin_email: str,
    admin_password: str,
):
    bp = Blueprint("features_admin", __name__)

    settings_col = db["pilot_settings"]
    plans_col = db["pilot_plans"]
    payments_col = db["pilot_payments"]
    careers_col = db["pilot_careers"]
    resumes_col = db["pilot_resumes"]
    usage_col = db["pilot_usage"]

    def ensure_feature_indexes_and_seed():
        try:
            plans_col.create_index("slug", unique=True)
            usage_col.create_index([("user_id", 1), ("date", 1)], unique=True)
            resumes_col.create_index([("user_id", 1), ("created_at", DESCENDING)])
            payments_col.create_index([("user_id", 1), ("created_at", DESCENDING)])
            careers_col.create_index("title", unique=True)
        except PyMongoError as exc:
            print(f"Warning: feature index error: {exc}")

        try:
            if not settings_col.find_one({"_id": "global"}):
                settings_col.insert_one(dict(DEFAULT_SETTINGS))
            if plans_col.count_documents({}) == 0:
                now = _utc_now()
                plans_col.insert_many([{**p, "created_at": now, "updated_at": now} for p in DEFAULT_PLANS])
            if careers_col.count_documents({}) == 0:
                now = _utc_now()
                careers_col.insert_many([{**c, "created_at": now, "updated_at": now} for c in DEFAULT_CAREERS])
        except PyMongoError as exc:
            print(f"Warning: seed error: {exc}")

    _settings_lock = threading.Lock()
    _settings_cache = {"ts": 0.0, "doc": None}

    def get_settings(force_refresh: bool = False) -> dict:
        now = time.monotonic()
        with _settings_lock:
            if not force_refresh and _settings_cache["doc"] is not None and (now - _settings_cache["ts"]) < 1.0:
                return dict(_settings_cache["doc"])
        doc = settings_col.find_one({"_id": "global"}) or {}
        merged = dict(DEFAULT_SETTINGS)
        merged.update(doc)
        with _settings_lock:
            _settings_cache["doc"] = dict(merged)
            _settings_cache["ts"] = now
        return merged

    def bump_sync():
        try:
            settings_col.update_one(
                {"_id": "global"},
                {"$inc": {"sync_version": 1}, "$set": {"sync_updated_at": _utc_now()}},
                upsert=True,
            )
        except PyMongoError:
            pass
        with _settings_lock:
            _settings_cache["doc"] = None
            _settings_cache["ts"] = 0.0

    @bp.after_request
    def _auto_bump_admin_sync(resp):
        if (
            request.path.startswith("/api/admin/")
            and request.method in ("POST", "PUT", "PATCH", "DELETE")
            and resp.status_code < 400
            and request.path not in ("/api/admin/login", "/api/admin/logout")
        ):
            bump_sync()
        return resp

    def get_plan_map() -> dict:
        return {p["slug"]: p for p in plans_col.find({})}

    def is_user_unlimited(user: dict, plan_map=None) -> bool:
        if user.get("is_unlimited"):
            return True
        if plan_map is None:
            plan_map = get_plan_map()
        slug = user.get("plan_slug") or "free"
        plan = plan_map.get(slug)
        if plan and isinstance(plan.get("daily_limit"), (int, float)) and int(plan["daily_limit"]) < 0:
            return True
        return False

    def get_effective_daily_limit(user: dict, settings=None, plan_map=None) -> int:
        if plan_map is None:
            plan_map = get_plan_map()
        if is_user_unlimited(user, plan_map=plan_map):
            return -1
        override = user.get("daily_limit_override")
        if isinstance(override, (int, float)) and int(override) >= 0:
            return int(override)
        if settings is None:
            settings = get_settings()
        slug = user.get("plan_slug") or "free"
        plan = plan_map.get(slug)
        if plan and isinstance(plan.get("daily_limit"), (int, float)):
            return int(plan["daily_limit"])
        return int(settings.get("default_daily_limit", 20))

    def get_today_usage(user_id) -> int:
        doc = usage_col.find_one({"user_id": user_id, "date": _today_key()})
        return int(doc.get("count", 0)) if doc else 0

    def increment_today_usage(user_id):
        usage_col.update_one(
            {"user_id": user_id, "date": _today_key()},
            {"$inc": {"count": 1}, "$set": {"updated_at": _utc_now()}},
            upsert=True,
        )

    def make_admin_token(version: int) -> str:
        now = _utc_now()
        payload = {
            "sub": admin_email,
            "role": "admin",
            "atv": version,
            "iat": now,
            "exp": now + timedelta(days=3),
        }
        return jwt.encode(payload, jwt_secret, algorithm="HS256")

    def require_admin(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            header = request.headers.get("Authorization", "")
            if not header.startswith("Bearer "):
                return jsonify({"error": "Admin authentication required."}), 401
            token = header[7:].strip()
            try:
                payload = jwt.decode(token, jwt_secret, algorithms=["HS256"])
            except jwt.ExpiredSignatureError:
                return jsonify({"error": "Admin session expired. Please log in again."}), 401
            except jwt.InvalidTokenError:
                return jsonify({"error": "Invalid admin session token."}), 401

            if payload.get("role") != "admin":
                return jsonify({"error": "Admin access required."}), 403

            settings = get_settings()
            if int(payload.get("atv", 0)) != int(settings.get("admin_token_version", 0)):
                return jsonify({"error": "Admin session has been logged out. Please sign in again."}), 401

            g.admin_email = payload.get("sub", admin_email)
            return fn(*args, **kwargs)

        return wrapper

    def serialize_plan(doc: dict) -> dict:
        slug = doc.get("slug", "")
        raw_enabled = doc.get("doc_convert_enabled")
        if raw_enabled is None:
            raw_enabled = slug in ("pro", "enterprise")
        raw_limit = doc.get("doc_convert_limit")
        if raw_limit is None:
            raw_limit = 20 if slug == "enterprise" else (10 if slug == "pro" else 0)
        raw_career_lim = doc.get("career_limit")
        if raw_career_lim is None:
            raw_career_lim = 50 if slug == "enterprise" else (20 if slug == "pro" else 5)
        raw_mm_lim = doc.get("mindmap_limit")
        if raw_mm_lim is None:
            raw_mm_lim = -1 if slug == "enterprise" else (15 if slug == "pro" else 0)
        raw_qp_lim = doc.get("qpaper_limit")
        if raw_qp_lim is None:
            raw_qp_lim = -1 if slug == "enterprise" else (15 if slug == "pro" else 0)
        raw_hw_lim = doc.get("handwrite_limit")
        if raw_hw_lim is None:
            raw_hw_lim = -1 if slug == "enterprise" else (10 if slug == "pro" else 0)
        return {
            "slug": slug,
            "name": doc.get("name", ""),
            "price": doc.get("price", 0),
            "currency": doc.get("currency", "INR"),
            "cycle": doc.get("cycle", "month"),
            "daily_limit": int(doc.get("daily_limit", 20)),
            "doc_convert_enabled": bool(raw_enabled),
            "doc_convert_limit": int(raw_limit),
            "career_limit": int(raw_career_lim),
            "mindmap_limit": int(raw_mm_lim),
            "qpaper_limit": int(raw_qp_lim),
            "handwrite_limit": int(raw_hw_lim),
            "description": doc.get("description", ""),
            "features": doc.get("features", []),
            "active": bool(doc.get("active", True)),
            "order": int(doc.get("order", 99)),
        }

    def serialize_career(doc: dict) -> dict:
        return {
            "id": str(doc["_id"]),
            "title": doc.get("title", ""),
            "category": doc.get("category", "General"),
            "description": doc.get("description", ""),
            "skills": doc.get("skills", []),
            "projects": doc.get("projects", []),
            "roadmap": doc.get("roadmap", []),
            "active": bool(doc.get("active", True)),
        }

    def serialize_payment(doc: dict, user_map=None) -> dict:
        uid = doc.get("user_id")
        uid_str = str(uid) if uid else ""
        uinfo = (user_map or {}).get(uid_str, {})
        return {
            "id": str(doc["_id"]),
            "user_id": uid_str,
            "user_name": uinfo.get("name") or doc.get("user_name", ""),
            "user_email": uinfo.get("email") or doc.get("user_email", ""),
            "plan_slug": doc.get("plan_slug", "free"),
            "amount": doc.get("amount", 0),
            "currency": doc.get("currency", "INR"),
            "status": doc.get("status", "paid"),
            "note": doc.get("note", ""),
            "expires_at": _iso(doc.get("expires_at")),
            "created_at": _iso(doc.get("created_at")),
        }

    def compute_user_stats(user: dict, settings=None, plan_map=None) -> dict:
        uid = user["_id"]
        chats = list(chats_col.find({"user_id": uid}, {"title": 1, "messages": 1, "updated_at": 1}))
        chats_count = len(chats)
        messages_count = sum(len(c.get("messages", [])) for c in chats)
        chat_bytes = _json_bytes(chats)

        resumes = list(resumes_col.find({"user_id": uid}, {"title": 1, "content": 1, "inputs": 1}))
        resumes_count = len(resumes)
        resume_bytes = _json_bytes(resumes)

        user_bytes = _json_bytes(user)
        total_bytes = user_bytes + chat_bytes + resume_bytes

        used_today = get_today_usage(uid)
        unlimited = is_user_unlimited(user, plan_map=plan_map)
        effective_limit = -1 if unlimited else get_effective_daily_limit(user, settings=settings, plan_map=plan_map)

        pm = plan_map if plan_map is not None else get_plan_map()
        pslug = user.get("plan_slug", "free")
        pdoc = pm.get(pslug) or {}
        conv_used = db["pilot_doc_conversions"].count_documents({"user_id": uid})
        conv_ov = user.get("doc_convert_override")
        if isinstance(conv_ov, (int, float)):
            conv_enabled = int(conv_ov) != 0
            conv_limit = int(conv_ov)
        else:
            conv_enabled = bool(pdoc.get("doc_convert_enabled", pslug in ("pro", "enterprise")))
            raw_cl = pdoc.get("doc_convert_limit")
            conv_limit = int(raw_cl) if raw_cl is not None else (20 if pslug == "enterprise" else (10 if pslug == "pro" else 0))

        s_eff = settings if settings is not None else get_settings()
        su_doc = db["pilot_studio_usage"].find_one({"user_id": uid}) or {}
        su_daily = (su_doc.get("daily") or {}).get(_today_key()) or {}
        ppt_ov = user.get("ppt_limit_override")
        docs_ov = user.get("docs_limit_override")
        cr_ov = user.get("career_limit_override")
        mm_ov = user.get("mindmap_limit_override")
        qp_ov = user.get("qpaper_limit_override")
        hw_ov = user.get("handwrite_limit_override")
        ppt_lim = int(ppt_ov) if isinstance(ppt_ov, (int, float)) else int(s_eff.get("ppt_default_limit", 5))
        docs_lim = int(docs_ov) if isinstance(docs_ov, (int, float)) else int(s_eff.get("docs_default_limit", 10))
        raw_plan_mm = pdoc.get("mindmap_limit")
        plan_mm_lim = int(raw_plan_mm) if isinstance(raw_plan_mm, (int, float)) else (-1 if pslug == "enterprise" else (15 if pslug == "pro" else 0))
        mm_lim = int(mm_ov) if isinstance(mm_ov, (int, float)) else (-1 if unlimited else plan_mm_lim)
        raw_plan_qp = pdoc.get("qpaper_limit")
        plan_qp_lim = int(raw_plan_qp) if isinstance(raw_plan_qp, (int, float)) else (-1 if pslug == "enterprise" else (15 if pslug == "pro" else 0))
        qp_lim = int(qp_ov) if isinstance(qp_ov, (int, float)) else (-1 if unlimited else plan_qp_lim)
        raw_plan_hw = pdoc.get("handwrite_limit")
        plan_hw_lim = int(raw_plan_hw) if isinstance(raw_plan_hw, (int, float)) else (-1 if pslug == "enterprise" else (10 if pslug == "pro" else 0))
        hw_lim = int(hw_ov) if isinstance(hw_ov, (int, float)) else (-1 if unlimited else plan_hw_lim)
        raw_plan_cr = pdoc.get("career_limit")
        plan_cr_lim = int(raw_plan_cr) if isinstance(raw_plan_cr, (int, float)) else (50 if pslug == "enterprise" else (20 if pslug == "pro" else 5))
        cr_lim = int(cr_ov) if isinstance(cr_ov, (int, float)) else plan_cr_lim

        return {
            "id": str(uid),
            "name": user.get("name", ""),
            "email": user.get("email", ""),
            "picture": user.get("picture", ""),
            "auth_provider": "google" if user.get("google_sub") and not user.get("password_hash") else ("both" if user.get("google_sub") else "email"),
            "status": user.get("status", "active"),
            "is_online": bool(user.get("is_online", False)),
            "is_unlimited": unlimited,
            "study_weekly_bypass": bool(user.get("study_weekly_bypass", False)),
            "doc_convert_override": conv_ov,
            "doc_convert_enabled": conv_enabled,
            "doc_convert_limit": conv_limit,
            "doc_conversions_used": conv_used,
            "ppt_limit_override": ppt_ov,
            "ppt_limit": ppt_lim,
            "ppt_used": int(su_doc.get("ppt_used", 0)),
            "docs_limit_override": docs_ov,
            "docs_limit": docs_lim,
            "docs_used": int(su_doc.get("docs_used", 0)),
            "career_limit_override": cr_ov,
            "career_limit": cr_lim,
            "career_used": int(su_doc.get("career_used", 0)),
            "mindmap_limit_override": mm_ov,
            "mindmap_limit": mm_lim,
            "mindmap_used": int(su_daily.get("mindmap_used", 0)),
            "mindmap_used_total": int(su_doc.get("mindmap_used", 0)),
            "qpaper_limit_override": qp_ov,
            "qpaper_limit": qp_lim,
            "qpaper_used": int(su_daily.get("qpaper_used", 0)),
            "qpaper_used_total": int(su_doc.get("qpaper_used", 0)),
            "handwrite_limit_override": hw_ov,
            "handwrite_limit": hw_lim,
            "handwrite_used": int(su_daily.get("handwrite_used", 0)),
            "handwrite_used_total": int(su_doc.get("handwrite_used", 0)),
            "plan_slug": pslug,
            "payment_status": user.get("payment_status", "free"),
            "daily_limit_override": user.get("daily_limit_override"),
            "effective_daily_limit": effective_limit,
            "used_today": used_today,
            "chats_count": chats_count,
            "messages_count": messages_count,
            "resumes_count": resumes_count,
            "study_plans_count": db["pilot_study_plans"].count_documents({"user_id": uid}),
            "storage_bytes": total_bytes,
            "chat_storage_bytes": chat_bytes,
            "resume_storage_bytes": resume_bytes,
            "plan_expires_at": _iso(user.get("plan_expires_at")),
            "created_at": _iso(user.get("created_at")),
            "last_login_at": _iso(user.get("last_login_at")),
            "last_logout_at": _iso(user.get("last_logout_at")),
            "last_active_at": _iso(user.get("last_active_at")),
        }

    # ---------- Public feature flags & billing ----------
    def _public_settings_payload(s: dict) -> dict:
        return {
            "version": int(s.get("sync_version", 1)),
            "billing_enabled": bool(s.get("billing_enabled", True)),
            "resume_enabled": bool(s.get("resume_enabled", True)),
            "career_advisor_enabled": bool(s.get("career_advisor_enabled", True)),
            "study_planner_enabled": bool(s.get("study_planner_enabled", True)),
            "ppt_maker_enabled": bool(s.get("ppt_maker_enabled", True)),
            "docs_maker_enabled": bool(s.get("docs_maker_enabled", True)),
            "mindmap_enabled": bool(s.get("mindmap_enabled", True)),
            "qpaper_enabled": bool(s.get("qpaper_enabled", True)),
            "handwrite_enabled": bool(s.get("handwrite_enabled", True)),
            "qa_convert_enabled": bool(s.get("qa_convert_enabled", True)),
            "maintenance_mode": bool(s.get("maintenance_mode", False)),
            "maintenance_message": str(s.get("maintenance_message") or DEFAULT_SETTINGS["maintenance_message"]),
            "require_policy_acceptance": bool(s.get("require_policy_acceptance", True)),
            "privacy_policy": str(s.get("privacy_policy") or DEFAULT_SETTINGS["privacy_policy"]),
            "terms_policy": str(s.get("terms_policy") or DEFAULT_SETTINGS["terms_policy"]),
            "default_daily_limit": int(s.get("default_daily_limit", 20)),
            "billing_notice": s.get("billing_notice", ""),
            "updated_at": _iso(s.get("updated_at") or s.get("sync_updated_at")),
        }

    @bp.get("/api/features")
    def public_features():
        return jsonify(_public_settings_payload(get_settings()))

    @bp.get("/api/sync")
    def public_realtime_sync():
        s = get_settings()
        payload = _public_settings_payload(s)
        payload["server_time"] = _iso(_utc_now())
        payload["user_sync"] = None
        payload["session_revoked"] = False

        header = request.headers.get("Authorization", "")
        if header.startswith("Bearer "):
            tok = header[7:].strip()
            try:
                decoded = jwt.decode(tok, jwt_secret, algorithms=["HS256"])
                if decoded.get("role") == "admin":
                    return jsonify(payload)
                uid = parse_object_id(decoded.get("sub", ""))
                user = users_col.find_one({"_id": uid}) if uid else None
                if not user:
                    payload["session_revoked"] = True
                    payload["revoked_reason"] = "Your account was deleted or is no longer available."
                    return jsonify(payload)
                if user.get("status") == "suspended":
                    payload["session_revoked"] = True
                    payload["revoked_reason"] = "Your account has been suspended by the administrator."
                    return jsonify(payload)
                if int(decoded.get("tv", 0)) != int(user.get("token_version", 0)) or user.get("is_online") is False:
                    payload["session_revoked"] = True
                    payload["revoked_reason"] = "You have been logged out. Please sign in again."
                    return jsonify(payload)

                plan_map = get_plan_map()
                latest_chat = chats_col.find_one(
                    {"user_id": uid},
                    {"updated_at": 1, "messages": 1},
                    sort=[("updated_at", DESCENDING)],
                )
                chats_count = chats_col.count_documents({"user_id": uid})
                study_col = db["pilot_study_plans"]
                study_docs = list(
                    study_col.find(
                        {"user_id": uid},
                        {"updated_at": 1, "completed_dates": 1, "hour_24": 1, "minute": 1, "title": 1},
                    )
                )
                study_stamp = "|".join(
                    sorted(
                        f"{d['_id']}:{d.get('title','')}:{d.get('hour_24',0)}:{d.get('minute',0)}:{len(d.get('completed_dates') or [])}:{_iso(d.get('updated_at')) or ''}"
                        for d in study_docs
                    )
                )
                resumes_count = resumes_col.count_documents({"user_id": uid})
                daily_limit = get_effective_daily_limit(user, settings=s, plan_map=plan_map)
                is_unlim = is_user_unlimited(user, plan_map=plan_map)
                payload["user_sync"] = {
                    "name": user.get("name", ""),
                    "plan_slug": user.get("plan_slug") or "free",
                    "payment_status": user.get("payment_status") or "free",
                    "is_unlimited": is_unlim,
                    "study_weekly_bypass": bool(user.get("study_weekly_bypass", False)),
                    "daily_limit": None if is_unlim else daily_limit,
                    "used_today": get_today_usage(uid),
                    "chats_count": chats_count,
                    "chats_updated_at": _iso(latest_chat.get("updated_at")) if latest_chat else None,
                    "active_chat_msgs": len(latest_chat.get("messages") or []) if latest_chat else 0,
                    "resumes_count": resumes_count,
                    "study_count": len(study_docs),
                    "study_stamp": study_stamp,
                }
            except jwt.PyJWTError:
                pass
        return jsonify(payload)

    @bp.get("/api/admin/sync")
    @require_admin
    def admin_realtime_sync():
        s = get_settings()
        latest_user = users_col.find_one({}, {"last_active_at": 1, "updated_at": 1}, sort=[("last_active_at", DESCENDING)])
        latest_chat = chats_col.find_one({}, {"updated_at": 1}, sort=[("updated_at", DESCENDING)])
        latest_resume = resumes_col.find_one({}, {"created_at": 1}, sort=[("created_at", DESCENDING)])
        latest_payment = payments_col.find_one({}, {"created_at": 1}, sort=[("created_at", DESCENDING)])
        return jsonify(
            {
                "sync_version": int(s.get("sync_version", 1)),
                "maintenance_mode": bool(s.get("maintenance_mode", False)),
                "maintenance_message": str(s.get("maintenance_message") or DEFAULT_SETTINGS["maintenance_message"]),
                "users_count": users_col.count_documents({}),
                "online_users": users_col.count_documents({"is_online": True}),
                "chats_count": chats_col.count_documents({}),
                "resumes_count": resumes_col.count_documents({}),
                "payments_count": payments_col.count_documents({}),
                "careers_count": careers_col.count_documents({}),
                "plans_count": plans_col.count_documents({}),
                "latest_user_at": _iso((latest_user or {}).get("last_active_at") or (latest_user or {}).get("updated_at")),
                "latest_chat_at": _iso((latest_chat or {}).get("updated_at")),
                "latest_resume_at": _iso((latest_resume or {}).get("created_at")),
                "latest_payment_at": _iso((latest_payment or {}).get("created_at")),
            }
        )

    @bp.get("/api/billing/plans")
    def public_billing_plans():
        s = get_settings()
        plans = [serialize_plan(p) for p in plans_col.find({"active": True}).sort("order", 1)]
        account = None

        header = request.headers.get("Authorization", "")
        if header.startswith("Bearer "):
            try:
                payload = jwt.decode(header[7:].strip(), jwt_secret, algorithms=["HS256"])
                uid = parse_object_id(payload.get("sub", ""))
                user = users_col.find_one({"_id": uid}) if uid else None
                if user and int(payload.get("tv", 0)) == int(user.get("token_version", 0)):
                    plan_map = get_plan_map()
                    unlimited = is_user_unlimited(user, plan_map=plan_map)
                    limit = -1 if unlimited else get_effective_daily_limit(user, settings=s, plan_map=plan_map)
                    used = get_today_usage(uid)
                    account = {
                        "plan_slug": user.get("plan_slug", "free"),
                        "payment_status": user.get("payment_status", "free"),
                        "is_unlimited": unlimited,
                        "daily_limit": limit,
                        "used_today": used,
                        "remaining_today": None if unlimited else max(0, limit - used),
                        "resets_at": _next_midnight_iso(),
                        "reset_label": "Resets daily at 12:00 AM IST",
                        "plan_expires_at": _iso(user.get("plan_expires_at")),
                    }
            except jwt.InvalidTokenError:
                pass

        return jsonify(
            {
                "billing_enabled": bool(s.get("billing_enabled", True)),
                "billing_notice": s.get("billing_notice", ""),
                "plans": plans,
                "account": account,
            }
        )

    @bp.get("/api/usage")
    @require_auth
    def my_usage():
        s = get_settings()
        plan_map = get_plan_map()
        unlimited = is_user_unlimited(g.user, plan_map=plan_map)
        limit = -1 if unlimited else get_effective_daily_limit(g.user, settings=s, plan_map=plan_map)
        used = get_today_usage(g.user["_id"])
        return jsonify(
            {
                "date": _today_key(),
                "used_today": used,
                "is_unlimited": unlimited,
                "daily_limit": limit,
                "remaining_today": None if unlimited else max(0, limit - used),
                "resets_at": _next_midnight_iso(),
                "reset_label": "Resets daily at 12:00 AM IST",
                "chat_question_limit": None if unlimited else 2,
                "plan_slug": g.user.get("plan_slug", "free"),
                "payment_status": g.user.get("payment_status", "free"),
            }
        )

    # ---------- Resume Builder (user-facing, admin-controlled) ----------
    @bp.get("/api/resume/list")
    @require_auth
    def list_resumes():
        docs = resumes_col.find({"user_id": g.user["_id"]}).sort("created_at", DESCENDING)
        items = [
            {
                "id": str(d["_id"]),
                "title": d.get("title", "Untitled Resume"),
                "content": d.get("content", ""),
                "target_role": (d.get("inputs") or {}).get("target_role", ""),
                "created_at": _iso(d.get("created_at")),
            }
            for d in docs
        ]
        return jsonify({"resumes": items})

    @bp.post("/api/resume/generate")
    @require_auth
    def generate_resume():
        s = get_settings()
        if not s.get("resume_enabled", True):
            return jsonify({"error": "Resume Builder is currently disabled by the administrator."}), 403

        data = request.get_json(silent=True) or {}
        full_name = (data.get("full_name") or g.user.get("name") or "").strip()
        email = (data.get("email") or g.user.get("email") or "").strip()
        phone = (data.get("phone") or "").strip()
        location = (data.get("location") or "").strip()
        target_role = (data.get("target_role") or "").strip()
        summary = (data.get("summary") or "").strip()
        skills = (data.get("skills") or "").strip()
        experience = (data.get("experience") or "").strip()
        projects = (data.get("projects") or "").strip()
        education = (data.get("education") or "").strip()

        if not full_name or not target_role:
            return jsonify({"error": "Please enter your full name and target job role."}), 400

        prompt = (
            f"{s.get('resume_instructions', DEFAULT_SETTINGS['resume_instructions'])}\n\n"
            f"Candidate Details:\n"
            f"- Full Name: {full_name}\n"
            f"- Email: {email}\n"
            f"- Phone: {phone or 'Not provided'}\n"
            f"- Location: {location or 'Not provided'}\n"
            f"- Target Role: {target_role}\n"
            f"- Summary / Goal: {summary or 'Not provided'}\n"
            f"- Skills: {skills or 'Not provided'}\n"
            f"- Experience: {experience or 'Fresher / No formal experience listed'}\n"
            f"- Projects: {projects or 'Not provided'}\n"
            f"- Education: {education or 'Not provided'}\n\n"
            "Output ONLY the polished Markdown resume (no intro or outro commentary)."
        )

        try:
            content, provider = generate_reply([{"role": "user", "content": prompt}], "write")
        except RuntimeError as exc:
            return jsonify({"error": str(exc)}), 502

        title = f"{target_role} – {full_name}"
        doc = {
            "user_id": g.user["_id"],
            "title": title,
            "content": content,
            "provider": provider,
            "inputs": {
                "full_name": full_name,
                "email": email,
                "phone": phone,
                "location": location,
                "target_role": target_role,
                "summary": summary,
                "skills": skills,
                "experience": experience,
                "projects": projects,
                "education": education,
            },
            "created_at": _utc_now(),
        }
        res = resumes_col.insert_one(doc)
        return jsonify(
            {
                "id": str(res.inserted_id),
                "title": title,
                "content": content,
                "provider": provider,
                "created_at": _iso(doc["created_at"]),
            }
        ), 201

    @bp.delete("/api/resume/<resume_id>")
    @require_auth
    def delete_my_resume(resume_id):
        oid = parse_object_id(resume_id)
        if not oid:
            return jsonify({"error": "Resume not found."}), 404
        res = resumes_col.delete_one({"_id": oid, "user_id": g.user["_id"]})
        if res.deleted_count == 0:
            return jsonify({"error": "Resume not found."}), 404
        return jsonify({"ok": True})

    # ---------- Smart Career Path Knowledge Advisor (user-facing, admin-controlled) ----------
    @bp.get("/api/careers")
    def public_careers():
        s = get_settings()
        roles = [serialize_career(c) for c in careers_col.find({"active": True}).sort("title", 1)]
        return jsonify({"career_advisor_enabled": bool(s.get("career_advisor_enabled", True)), "careers": roles})

    @bp.post("/api/careers/analyze")
    @require_auth
    def analyze_career():
        s = get_settings()
        if not s.get("career_advisor_enabled", True):
            return jsonify({"error": "Smart Career Path Knowledge Advisor is currently disabled by the administrator."}), 403

        # Enforce Career Advisor usage limit: per-user override -> assigned plan limit -> global default
        su_col = db["pilot_studio_usage"]
        su_doc = su_col.find_one({"user_id": g.user["_id"]}) or {}
        used = int(su_doc.get("career_used", 0))
        ov = g.user.get("career_limit_override")
        if isinstance(ov, (int, float)):
            limit = int(ov)
        else:
            pslug_c = g.user.get("plan_slug") or "free"
            pdoc = get_plan_map().get(pslug_c) or {}
            raw_plan_lim = pdoc.get("career_limit")
            limit = int(raw_plan_lim) if isinstance(raw_plan_lim, (int, float)) else (50 if pslug_c == "enterprise" else (20 if pslug_c == "pro" else 5))
        if limit == 0:
            return jsonify({"error": "Career & Skill Advisor usage is turned off for your account. Contact admin to enable it."}), 403
        if limit > 0 and used >= limit:
            return jsonify({"error": f"You have reached your Career & Skill Advisor limit ({used} / {limit}). Contact admin for more access."}), 429

        data = request.get_json(silent=True) or {}
        custom_role = (data.get("custom_role") or data.get("role") or "").strip()
        if not custom_role:
            return jsonify({"error": "Please enter your target career role (e.g., Data Scientist, Cloud Engineer, UI/UX Designer)."}), 400
        user_skills_raw = _parse_list_field(data.get("skills", []))
        with_ai_plan = bool(data.get("generate_roadmap", True))

        # AI dynamically calculates required skills, matched skills, gaps, score, roadmap & projects!
        prompt = (
            "You are PANDAOX, an expert Smart Career Path Knowledge Advisor.\n"
            f"Target Career Role: {custom_role}\n"
            f"User's Current Skills: {', '.join(user_skills_raw) if user_skills_raw else 'None listed (beginner)'}\n\n"
            "Analyze the role and compare it accurately against the user's current skills.\n"
            "Return STRICT JSON ONLY (no markdown prose outside JSON):\n"
            "{\n"
            '  "role_title": "Clean Role Name",\n'
            '  "category": "Field / Industry",\n'
            '  "description": "1-2 sentence overview of the role",\n'
            '  "required_skills": ["Skill 1", "Skill 2", "... 8 to 12 core skills"],\n'
            '  "matched_skills": ["Exact skills from required_skills the user already has"],\n'
            '  "missing_skills": ["Exact skills from required_skills the user still needs to learn"],\n'
            '  "match_percent": 0,\n'
            '  "roadmap": ["Phase 1: ...", "Phase 2: ...", "Phase 3: ...", "Phase 4: ..."],\n'
            '  "projects": ["Hands-on project 1", "Hands-on project 2", "Hands-on project 3"]\n'
            "}\n"
            "Compute match_percent honestly as round(len(matched_skills)/len(required_skills)*100)."
        )
        try:
            raw, provider = generate_reply([{"role": "user", "content": prompt}], "study")
            clean = raw.strip()
            if clean.startswith("```"):
                clean = re.sub(r"^```(?:json)?\s*", "", clean, flags=re.IGNORECASE)
                clean = re.sub(r"\s*```$", "", clean)
            m = re.search(r"\{[\s\S]*\}", clean)
            parsed = json.loads(m.group(0) if m else clean)
        except Exception as exc:
            return jsonify({"error": f"Could not analyze career role: {exc}"}), 502

        required_skills = [str(x).strip() for x in (parsed.get("required_skills") or []) if str(x).strip()]
        user_norm = {_norm_skill(x) for x in user_skills_raw if _norm_skill(x)}
        matched = [str(x).strip() for x in (parsed.get("matched_skills") or []) if str(x).strip()]
        if not matched and required_skills and user_norm:
            matched = [r for r in required_skills if _norm_skill(r) in user_norm]
        matched_norm = {_norm_skill(x) for x in matched}
        missing = [str(x).strip() for x in (parsed.get("missing_skills") or []) if str(x).strip()]
        if not missing and required_skills:
            missing = [r for r in required_skills if _norm_skill(r) not in matched_norm]
        match_percent = int(round((len(matched) / len(required_skills)) * 100)) if required_skills else int(parsed.get("match_percent", 0) or 0)
        match_percent = max(0, min(100, match_percent))

        ai_roadmap = ""
        if with_ai_plan:
            rm_prompt = (
                f"Create a concise, actionable Markdown 8-week learning plan for becoming a **{parsed.get('role_title', custom_role)}**.\n"
                f"Already knows: {', '.join(matched) if matched else 'Starting from scratch'}\n"
                f"Needs to learn: {', '.join(missing) if missing else 'Advanced mastery & portfolio polish'}\n"
                "Include weekly milestones, best free resources to study, and practical interview/portfolio tips."
            )
            try:
                ai_roadmap, provider = generate_reply([{"role": "user", "content": rm_prompt}], "study")
            except Exception:
                ai_roadmap = ""

        # Record usage ONLY after successful generation
        su_col.update_one(
            {"user_id": g.user["_id"]},
            {"$inc": {"career_used": 1}, "$set": {"updated_at": _utc_now()}},
            upsert=True,
        )
        new_used = used + 1
        quota = {
            "enabled": True,
            "can_use": True if limit < 0 else (new_used < limit),
            "is_unlimited": limit < 0,
            "limit": limit,
            "used": new_used,
            "remaining": None if limit < 0 else max(0, limit - new_used),
        }

        return jsonify(
            {
                "role_title": str(parsed.get("role_title") or custom_role),
                "category": str(parsed.get("category") or "AI-Analyzed Role"),
                "description": str(parsed.get("description") or ""),
                "required_skills": required_skills,
                "matched_skills": matched,
                "missing_skills": missing,
                "match_percent": match_percent,
                "projects": [str(x).strip() for x in (parsed.get("projects") or []) if str(x).strip()],
                "roadmap": [str(x).strip() for x in (parsed.get("roadmap") or []) if str(x).strip()],
                "ai_roadmap": ai_roadmap,
                "provider": provider,
                "quota": quota,
            }
        )

    # ---------- Admin Auth ----------
    @bp.post("/api/admin/login")
    def admin_login():
        data = request.get_json(silent=True) or {}
        email = (data.get("email") or "").strip().lower()
        password = data.get("password") or ""

        if not admin_email or not admin_password:
            return jsonify({"error": "Admin credentials are not configured on the server (ADMIN_EMAIL / ADMIN_PASSWORD)."}), 503

        email_ok = hmac.compare_digest(email, admin_email.lower())
        pass_ok = hmac.compare_digest(password, admin_password)
        if not (email_ok and pass_ok):
            return jsonify({"error": "Invalid admin user ID or password."}), 401

        settings = get_settings(force_refresh=True)
        token = make_admin_token(int(settings.get("admin_token_version", 0)))
        return jsonify({"token": token, "admin": {"email": admin_email, "role": "admin"}})

    @bp.post("/api/admin/logout")
    @require_admin
    def admin_logout():
        settings_col.update_one(
            {"_id": "global"},
            {"$inc": {"admin_token_version": 1}, "$set": {"admin_last_logout_at": _utc_now()}},
            upsert=True,
        )
        return jsonify({"ok": True, "message": "Admin session logged out on the server."})

    @bp.get("/api/admin/me")
    @require_admin
    def admin_me():
        return jsonify({"admin": {"email": g.admin_email, "role": "admin"}})

    # ---------- Admin Overview ----------
    @bp.get("/api/admin/overview")
    @require_admin
    def admin_overview():
        settings = get_settings()
        plan_map = get_plan_map()
        users = list(users_col.find({}))
        stats = [compute_user_stats(u, settings=settings, plan_map=plan_map) for u in users]

        total_users = len(stats)
        online_users = sum(1 for u in stats if u["is_online"])
        suspended_users = sum(1 for u in stats if u["status"] == "suspended")
        total_chats = sum(u["chats_count"] for u in stats)
        total_messages = sum(u["messages_count"] for u in stats)
        total_resumes = sum(u["resumes_count"] for u in stats)
        total_storage_bytes = sum(u["storage_bytes"] for u in stats)
        messages_today = sum(u["used_today"] for u in stats)

        paid_payments = list(payments_col.find({"status": "paid"}))
        total_revenue = round(sum(float(p.get("amount", 0) or 0) for p in paid_payments), 2)

        return jsonify(
            {
                "kpis": {
                    "total_users": total_users,
                    "online_users": online_users,
                    "suspended_users": suspended_users,
                    "total_chats": total_chats,
                    "total_messages": total_messages,
                    "total_resumes": total_resumes,
                    "total_storage_bytes": total_storage_bytes,
                    "messages_today": messages_today,
                    "total_revenue": total_revenue,
                    "active_plans": plans_col.count_documents({"active": True}),
                    "total_careers": careers_col.count_documents({}),
                },
                "settings": {
                    "billing_enabled": bool(settings.get("billing_enabled", True)),
                    "resume_enabled": bool(settings.get("resume_enabled", True)),
                    "career_advisor_enabled": bool(settings.get("career_advisor_enabled", True)),
                    "study_planner_enabled": bool(settings.get("study_planner_enabled", True)),
                    "ppt_maker_enabled": bool(settings.get("ppt_maker_enabled", True)),
                    "docs_maker_enabled": bool(settings.get("docs_maker_enabled", True)),
                    "mindmap_enabled": bool(settings.get("mindmap_enabled", True)),
                    "qpaper_enabled": bool(settings.get("qpaper_enabled", True)),
                    "handwrite_enabled": bool(settings.get("handwrite_enabled", True)),
                    "qa_convert_enabled": bool(settings.get("qa_convert_enabled", True)),
                    "ppt_default_limit": int(settings.get("ppt_default_limit", 5)),
                    "docs_default_limit": int(settings.get("docs_default_limit", 10)),
                    "career_default_limit": int(settings.get("career_default_limit", 10)),
                    "mindmap_default_limit": int(settings.get("mindmap_default_limit", 10)),
                    "qpaper_default_limit": int(settings.get("qpaper_default_limit", 10)),
                    "maintenance_mode": bool(settings.get("maintenance_mode", False)),
                    "maintenance_message": str(settings.get("maintenance_message") or DEFAULT_SETTINGS["maintenance_message"]),
                    "require_policy_acceptance": bool(settings.get("require_policy_acceptance", True)),
                    "privacy_policy": str(settings.get("privacy_policy") or DEFAULT_SETTINGS["privacy_policy"]),
                    "terms_policy": str(settings.get("terms_policy") or DEFAULT_SETTINGS["terms_policy"]),
                    "sync_version": int(settings.get("sync_version", 1)),
                    "default_daily_limit": int(settings.get("default_daily_limit", 20)),
                    "billing_notice": settings.get("billing_notice", ""),
                    "resume_instructions": settings.get("resume_instructions", ""),
                    "updated_at": _iso(settings.get("updated_at")),
                },
                "top_storage_users": sorted(stats, key=lambda x: x["storage_bytes"], reverse=True)[:5],
            }
        )

    # ---------- Admin Users ----------
    @bp.get("/api/admin/users")
    @require_admin
    def admin_list_users():
        settings = get_settings()
        plan_map = get_plan_map()
        q = (request.args.get("q") or "").strip().lower()
        users = list(users_col.find({}).sort("created_at", DESCENDING))
        items = []
        for u in users:
            row = compute_user_stats(u, settings=settings, plan_map=plan_map)
            if q and q not in row["name"].lower() and q not in row["email"].lower():
                continue
            items.append(row)
        return jsonify({"users": items})

    @bp.patch("/api/admin/users/<user_id>")
    @require_admin
    def admin_update_user(user_id):
        oid = parse_object_id(user_id)
        if not oid:
            return jsonify({"error": "User not found."}), 404
        user = users_col.find_one({"_id": oid})
        if not user:
            return jsonify({"error": "User not found."}), 404

        data = request.get_json(silent=True) or {}
        updates = {}
        inc = {}

        if "name" in data:
            name = (data.get("name") or "").strip()
            if not name:
                return jsonify({"error": "Name cannot be empty."}), 400
            updates["name"] = name

        if "plan_slug" in data:
            slug = _slugify(str(data.get("plan_slug") or "free")) or "free"
            updates["plan_slug"] = slug

        if "payment_status" in data:
            pstatus = str(data.get("payment_status") or "free").lower()
            if pstatus not in ("free", "paid", "pending", "expired", "failed"):
                return jsonify({"error": "Invalid payment status."}), 400
            updates["payment_status"] = pstatus

        if "status" in data:
            ustatus = str(data.get("status") or "active").lower()
            if ustatus not in ("active", "suspended"):
                return jsonify({"error": "Invalid account status."}), 400
            updates["status"] = ustatus
            if ustatus == "suspended":
                inc["token_version"] = 1
                updates["is_online"] = False
                updates["last_logout_at"] = _utc_now()

        if "is_unlimited" in data:
            updates["is_unlimited"] = bool(data.get("is_unlimited"))

        if "study_weekly_bypass" in data:
            updates["study_weekly_bypass"] = bool(data.get("study_weekly_bypass"))

        if "doc_convert_override" in data:
            raw_dc = data.get("doc_convert_override")
            if raw_dc is None or raw_dc == "":
                updates["doc_convert_override"] = None
            else:
                try:
                    dc_val = int(raw_dc)
                    if dc_val < -1:
                        raise ValueError()
                except (TypeError, ValueError):
                    return jsonify({"error": "Document conversion override must be -1 (Unlimited), 0 (Disabled), or a positive integer."}), 400
                updates["doc_convert_override"] = dc_val

        for ov_key in ("ppt_limit_override", "docs_limit_override", "career_limit_override", "mindmap_limit_override", "qpaper_limit_override", "handwrite_limit_override"):
            if ov_key in data:
                raw_ov = data.get(ov_key)
                if raw_ov is None or raw_ov == "":
                    updates[ov_key] = None
                else:
                    try:
                        ov_val = int(raw_ov)
                        if ov_val < -1:
                            raise ValueError()
                    except (TypeError, ValueError):
                        return jsonify({"error": f"{ov_key} must be -1 (Unlimited), 0 (Off), or a positive integer."}), 400
                    updates[ov_key] = ov_val

        if "daily_limit_override" in data:
            raw_limit = data.get("daily_limit_override")
            if raw_limit is None or raw_limit == "":
                updates["daily_limit_override"] = None
            else:
                try:
                    val = int(raw_limit)
                    if val < 0:
                        raise ValueError()
                except (TypeError, ValueError):
                    return jsonify({"error": "Daily limit must be 0 or a positive integer."}), 400
                updates["daily_limit_override"] = val

        if "plan_expires_at" in data:
            raw_exp = data.get("plan_expires_at")
            if not raw_exp:
                updates["plan_expires_at"] = None
            else:
                try:
                    updates["plan_expires_at"] = datetime.fromisoformat(str(raw_exp).replace("Z", "+00:00"))
                except ValueError:
                    return jsonify({"error": "Invalid expiry date format."}), 400

        if data.get("force_logout"):
            inc["token_version"] = inc.get("token_version", 0) + 1
            updates["is_online"] = False
            updates["last_logout_at"] = _utc_now()

        ops = {}
        if updates:
            ops["$set"] = updates
        if inc:
            ops["$inc"] = inc
        if ops:
            users_col.update_one({"_id": oid}, ops)

        updated = users_col.find_one({"_id": oid})
        return jsonify({"user": compute_user_stats(updated), "message": "User updated successfully."})

    @bp.post("/api/admin/users/<user_id>/force-logout")
    @require_admin
    def admin_force_logout_user(user_id):
        oid = parse_object_id(user_id)
        if not oid:
            return jsonify({"error": "User not found."}), 404
        res = users_col.update_one(
            {"_id": oid},
            {"$inc": {"token_version": 1}, "$set": {"is_online": False, "last_logout_at": _utc_now()}},
        )
        if res.matched_count == 0:
            return jsonify({"error": "User not found."}), 404
        return jsonify({"ok": True, "message": "User has been signed out from all active sessions in the database."})

    @bp.delete("/api/admin/users/<user_id>")
    @require_admin
    def admin_delete_user(user_id):
        oid = parse_object_id(user_id)
        if not oid:
            return jsonify({"error": "User not found."}), 404
        res = users_col.delete_one({"_id": oid})
        if res.deleted_count == 0:
            return jsonify({"error": "User not found."}), 404
        chats_col.delete_many({"user_id": oid})
        resumes_col.delete_many({"user_id": oid})
        usage_col.delete_many({"user_id": oid})
        payments_col.delete_many({"user_id": oid})
        db["pilot_study_plans"].delete_many({"user_id": oid})
        db["pilot_fcm_tokens"].delete_many({"user_id": oid})
        db["pilot_presentations"].delete_many({"user_id": oid})
        db["pilot_documents"].delete_many({"user_id": oid})
        db["pilot_translations"].delete_many({"user_id": oid})
        db["pilot_doc_conversions"].delete_many({"user_id": oid})
        db["pilot_studio_usage"].delete_many({"user_id": oid})
        db["pilot_mindmaps"].delete_many({"user_id": oid})
        db["pilot_question_papers"].delete_many({"user_id": oid})
        return jsonify({"ok": True, "message": "User and all associated data were deleted."})

    # ---------- Admin Feature Settings ----------
    @bp.get("/api/admin/settings")
    @require_admin
    def admin_get_settings():
        s = get_settings(force_refresh=True)
        return jsonify(
            {
                "settings": {
                    "billing_enabled": bool(s.get("billing_enabled", True)),
                    "resume_enabled": bool(s.get("resume_enabled", True)),
                    "career_advisor_enabled": bool(s.get("career_advisor_enabled", True)),
                    "study_planner_enabled": bool(s.get("study_planner_enabled", True)),
                    "ppt_maker_enabled": bool(s.get("ppt_maker_enabled", True)),
                    "docs_maker_enabled": bool(s.get("docs_maker_enabled", True)),
                    "mindmap_enabled": bool(s.get("mindmap_enabled", True)),
                    "qpaper_enabled": bool(s.get("qpaper_enabled", True)),
                    "handwrite_enabled": bool(s.get("handwrite_enabled", True)),
                    "qa_convert_enabled": bool(s.get("qa_convert_enabled", True)),
                    "ppt_default_limit": int(s.get("ppt_default_limit", 5)),
                    "docs_default_limit": int(s.get("docs_default_limit", 10)),
                    "career_default_limit": int(s.get("career_default_limit", 10)),
                    "mindmap_default_limit": int(s.get("mindmap_default_limit", 10)),
                    "qpaper_default_limit": int(s.get("qpaper_default_limit", 10)),
                    "maintenance_mode": bool(s.get("maintenance_mode", False)),
                    "maintenance_message": str(s.get("maintenance_message") or DEFAULT_SETTINGS["maintenance_message"]),
                    "require_policy_acceptance": bool(s.get("require_policy_acceptance", True)),
                    "privacy_policy": str(s.get("privacy_policy") or DEFAULT_SETTINGS["privacy_policy"]),
                    "terms_policy": str(s.get("terms_policy") or DEFAULT_SETTINGS["terms_policy"]),
                    "sync_version": int(s.get("sync_version", 1)),
                    "default_daily_limit": int(s.get("default_daily_limit", 20)),
                    "billing_notice": s.get("billing_notice", ""),
                    "resume_instructions": s.get("resume_instructions", ""),
                    "updated_at": _iso(s.get("updated_at")),
                }
            }
        )

    @bp.put("/api/admin/settings")
    @require_admin
    def admin_update_settings():
        data = request.get_json(silent=True) or {}
        updates = {"updated_at": _utc_now()}
        for bool_key in (
            "billing_enabled",
            "resume_enabled",
            "career_advisor_enabled",
            "study_planner_enabled",
            "ppt_maker_enabled",
            "docs_maker_enabled",
            "mindmap_enabled",
            "qpaper_enabled",
            "handwrite_enabled",
            "qa_convert_enabled",
            "maintenance_mode",
            "require_policy_acceptance",
        ):
            if bool_key in data:
                updates[bool_key] = bool(data[bool_key])
        if "privacy_policy" in data:
            pp = str(data["privacy_policy"] or "").strip()
            updates["privacy_policy"] = pp[:12000] if pp else DEFAULT_SETTINGS["privacy_policy"]
        if "terms_policy" in data:
            tp = str(data["terms_policy"] or "").strip()
            updates["terms_policy"] = tp[:12000] if tp else DEFAULT_SETTINGS["terms_policy"]
        for lim_key in ("ppt_default_limit", "docs_default_limit", "career_default_limit", "mindmap_default_limit", "qpaper_default_limit"):
            if lim_key in data:
                try:
                    lval = int(data[lim_key])
                    if lval < -1:
                        raise ValueError()
                    updates[lim_key] = lval
                except (TypeError, ValueError):
                    return jsonify({"error": f"{lim_key} must be -1 (Unlimited), 0 (Off), or a positive integer."}), 400
        if "maintenance_message" in data:
            msg = str(data["maintenance_message"] or "").strip()
            updates["maintenance_message"] = (msg[:500] if msg else DEFAULT_SETTINGS["maintenance_message"])
        if "default_daily_limit" in data:
            try:
                val = int(data["default_daily_limit"])
                if val < 1:
                    raise ValueError()
                updates["default_daily_limit"] = val
            except (TypeError, ValueError):
                return jsonify({"error": "Default daily limit must be at least 1."}), 400
        if "billing_notice" in data:
            updates["billing_notice"] = str(data["billing_notice"] or "").strip()
        if "resume_instructions" in data:
            updates["resume_instructions"] = str(data["resume_instructions"] or "").strip()

        settings_col.update_one({"_id": "global"}, {"$set": updates}, upsert=True)
        bump_sync()
        return admin_get_settings()

    # ---------- Admin Billing Plans ----------
    @bp.get("/api/admin/plans")
    @require_admin
    def admin_list_plans():
        plans = [serialize_plan(p) for p in plans_col.find({}).sort("order", 1)]
        return jsonify({"plans": plans})

    @bp.post("/api/admin/plans")
    @require_admin
    def admin_create_plan():
        data = request.get_json(silent=True) or {}
        name = (data.get("name") or "").strip()
        slug = _slugify(data.get("slug") or name)
        if not name or not slug:
            return jsonify({"error": "Plan name is required."}), 400
        try:
            price = float(data.get("price", 0) or 0)
            daily_limit = int(data.get("daily_limit", 20))
            order = int(data.get("order", 10))
        except (TypeError, ValueError):
            return jsonify({"error": "Price, daily limit, and order must be valid numbers."}), 400
        if daily_limit < 0 or price < 0:
            return jsonify({"error": "Price and daily limit cannot be negative."}), 400

        doc = {
            "slug": slug,
            "name": name,
            "price": price,
            "currency": (data.get("currency") or "INR").strip().upper(),
            "cycle": (data.get("cycle") or "month").strip().lower(),
            "daily_limit": daily_limit,
            "doc_convert_enabled": bool(data.get("doc_convert_enabled", False)),
            "doc_convert_limit": max(-1, int(data.get("doc_convert_limit", 0) or 0)),
            "career_limit": max(-1, int(data.get("career_limit", 10) if data.get("career_limit") is not None else 10)),
            "mindmap_limit": max(-1, int(data.get("mindmap_limit", 0) if data.get("mindmap_limit") is not None else 0)),
            "qpaper_limit": max(-1, int(data.get("qpaper_limit", 0) if data.get("qpaper_limit") is not None else 0)),
            "handwrite_limit": max(-1, int(data.get("handwrite_limit", 0) if data.get("handwrite_limit") is not None else 0)),
            "description": (data.get("description") or "").strip(),
            "features": _parse_list_field(data.get("features", [])),
            "active": bool(data.get("active", True)),
            "order": order,
            "created_at": _utc_now(),
            "updated_at": _utc_now(),
        }
        try:
            plans_col.insert_one(doc)
        except DuplicateKeyError:
            return jsonify({"error": f"A plan with slug '{slug}' already exists."}), 409
        return jsonify({"plan": serialize_plan(doc)}), 201

    @bp.put("/api/admin/plans/<slug>")
    @require_admin
    def admin_update_plan(slug):
        slug = _slugify(slug)
        existing = plans_col.find_one({"slug": slug})
        if not existing:
            return jsonify({"error": "Plan not found."}), 404
        data = request.get_json(silent=True) or {}
        updates = {"updated_at": _utc_now()}
        if "name" in data:
            updates["name"] = (data.get("name") or "").strip() or existing["name"]
        if "price" in data:
            updates["price"] = max(0.0, float(data.get("price", 0) or 0))
        if "currency" in data:
            updates["currency"] = (data.get("currency") or "INR").strip().upper()
        if "cycle" in data:
            updates["cycle"] = (data.get("cycle") or "month").strip().lower()
        if "daily_limit" in data:
            updates["daily_limit"] = max(0, int(data.get("daily_limit", 20)))
        if "doc_convert_enabled" in data:
            updates["doc_convert_enabled"] = bool(data.get("doc_convert_enabled"))
        if "doc_convert_limit" in data:
            try:
                updates["doc_convert_limit"] = max(-1, int(data.get("doc_convert_limit", 0)))
            except (TypeError, ValueError):
                return jsonify({"error": "Document conversion limit must be -1 (Unlimited), 0, or a positive integer."}), 400
        if "career_limit" in data:
            try:
                updates["career_limit"] = max(-1, int(data.get("career_limit", 10)))
            except (TypeError, ValueError):
                return jsonify({"error": "Career Advisor limit must be -1 (Unlimited), 0, or a positive integer."}), 400
        for pfield, plabel in (("mindmap_limit", "Mind Map"), ("qpaper_limit", "Question Paper"), ("handwrite_limit", "HandWrite Studio")):
            if pfield in data:
                try:
                    updates[pfield] = max(-1, int(data.get(pfield, 0)))
                except (TypeError, ValueError):
                    return jsonify({"error": f"{plabel} limit must be -1 (Unlimited), 0, or a positive integer."}), 400
        if "description" in data:
            updates["description"] = (data.get("description") or "").strip()
        if "features" in data:
            updates["features"] = _parse_list_field(data.get("features", []))
        if "active" in data:
            updates["active"] = bool(data.get("active"))
        if "order" in data:
            updates["order"] = int(data.get("order", existing.get("order", 99)))
        plans_col.update_one({"slug": slug}, {"$set": updates})
        return jsonify({"plan": serialize_plan(plans_col.find_one({"slug": slug}))})

    @bp.delete("/api/admin/plans/<slug>")
    @require_admin
    def admin_delete_plan(slug):
        slug = _slugify(slug)
        res = plans_col.delete_one({"slug": slug})
        if res.deleted_count == 0:
            return jsonify({"error": "Plan not found."}), 404
        return jsonify({"ok": True})

    # ---------- Admin Payments ----------
    @bp.get("/api/admin/payments")
    @require_admin
    def admin_list_payments():
        user_map = {str(u["_id"]): {"name": u.get("name", ""), "email": u.get("email", "")} for u in users_col.find({}, {"name": 1, "email": 1})}
        docs = payments_col.find({}).sort("created_at", DESCENDING).limit(200)
        return jsonify({"payments": [serialize_payment(d, user_map) for d in docs]})

    @bp.post("/api/admin/payments")
    @require_admin
    def admin_record_payment():
        data = request.get_json(silent=True) or {}
        uid = parse_object_id(data.get("user_id", ""))
        user = users_col.find_one({"_id": uid}) if uid else None
        if not user:
            return jsonify({"error": "Select a valid user."}), 404

        plan_slug = _slugify(data.get("plan_slug") or "pro") or "pro"
        status = str(data.get("status") or "paid").lower()
        if status not in ("paid", "pending", "failed", "refunded", "expired", "free"):
            return jsonify({"error": "Invalid payment status."}), 400
        try:
            amount = float(data.get("amount", 0) or 0)
        except (TypeError, ValueError):
            return jsonify({"error": "Amount must be a valid number."}), 400

        expires_at = None
        if data.get("expires_at"):
            try:
                expires_at = datetime.fromisoformat(str(data["expires_at"]).replace("Z", "+00:00"))
            except ValueError:
                return jsonify({"error": "Invalid expiry date format."}), 400
        elif status == "paid":
            expires_at = _utc_now() + timedelta(days=30)

        doc = {
            "user_id": user["_id"],
            "user_name": user.get("name", ""),
            "user_email": user.get("email", ""),
            "plan_slug": plan_slug,
            "amount": amount,
            "currency": (data.get("currency") or "INR").strip().upper(),
            "status": status,
            "note": (data.get("note") or "").strip(),
            "expires_at": expires_at,
            "created_at": _utc_now(),
        }
        ins = payments_col.insert_one(doc)
        doc["_id"] = ins.inserted_id

        # Also sync user's plan and payment status cleanly
        user_updates = {"payment_status": status}
        if status == "paid":
            user_updates["plan_slug"] = plan_slug
            user_updates["plan_expires_at"] = expires_at
        elif data.get("apply_plan"):
            user_updates["plan_slug"] = plan_slug
        users_col.update_one({"_id": user["_id"]}, {"$set": user_updates})

        return jsonify({"payment": serialize_payment(doc)}), 201

    @bp.patch("/api/admin/payments/<payment_id>")
    @require_admin
    def admin_update_payment(payment_id):
        oid = parse_object_id(payment_id)
        existing = payments_col.find_one({"_id": oid}) if oid else None
        if not existing:
            return jsonify({"error": "Payment record not found."}), 404
        data = request.get_json(silent=True) or {}
        updates = {}
        if "status" in data:
            status = str(data.get("status") or "paid").lower()
            if status not in ("paid", "pending", "failed", "refunded", "expired", "free"):
                return jsonify({"error": "Invalid payment status."}), 400
            updates["status"] = status
        if "amount" in data:
            updates["amount"] = float(data.get("amount", 0) or 0)
        if "note" in data:
            updates["note"] = (data.get("note") or "").strip()
        if updates:
            payments_col.update_one({"_id": oid}, {"$set": updates})
            if "status" in updates:
                users_col.update_one({"_id": existing["user_id"]}, {"$set": {"payment_status": updates["status"]}})
        return jsonify({"payment": serialize_payment(payments_col.find_one({"_id": oid}))})

    @bp.delete("/api/admin/payments/<payment_id>")
    @require_admin
    def admin_delete_payment(payment_id):
        oid = parse_object_id(payment_id)
        if not oid:
            return jsonify({"error": "Payment not found."}), 404
        res = payments_col.delete_one({"_id": oid})
        if res.deleted_count == 0:
            return jsonify({"error": "Payment not found."}), 404
        return jsonify({"ok": True})

    # ---------- Admin Smart Career Path Advisor CRUD ----------
    @bp.get("/api/admin/careers")
    @require_admin
    def admin_list_careers():
        docs = careers_col.find({}).sort("title", 1)
        return jsonify({"careers": [serialize_career(c) for c in docs]})

    @bp.post("/api/admin/careers")
    @require_admin
    def admin_create_career():
        data = request.get_json(silent=True) or {}
        title = (data.get("title") or "").strip()
        if not title:
            return jsonify({"error": "Role title is required."}), 400
        doc = {
            "title": title,
            "category": (data.get("category") or "General").strip(),
            "description": (data.get("description") or "").strip(),
            "skills": _parse_list_field(data.get("skills", [])),
            "projects": _parse_list_field(data.get("projects", [])),
            "roadmap": _parse_list_field(data.get("roadmap", [])),
            "active": bool(data.get("active", True)),
            "created_at": _utc_now(),
            "updated_at": _utc_now(),
        }
        try:
            ins = careers_col.insert_one(doc)
        except DuplicateKeyError:
            return jsonify({"error": f"Career role '{title}' already exists."}), 409
        doc["_id"] = ins.inserted_id
        return jsonify({"career": serialize_career(doc)}), 201

    @bp.put("/api/admin/careers/<career_id>")
    @require_admin
    def admin_update_career(career_id):
        oid = parse_object_id(career_id)
        existing = careers_col.find_one({"_id": oid}) if oid else None
        if not existing:
            return jsonify({"error": "Career role not found."}), 404
        data = request.get_json(silent=True) or {}
        updates = {"updated_at": _utc_now()}
        for k in ("title", "category", "description"):
            if k in data:
                updates[k] = (data.get(k) or "").strip()
        for k in ("skills", "projects", "roadmap"):
            if k in data:
                updates[k] = _parse_list_field(data.get(k, []))
        if "active" in data:
            updates["active"] = bool(data.get("active"))
        careers_col.update_one({"_id": oid}, {"$set": updates})
        return jsonify({"career": serialize_career(careers_col.find_one({"_id": oid}))})

    @bp.delete("/api/admin/careers/<career_id>")
    @require_admin
    def admin_delete_career(career_id):
        oid = parse_object_id(career_id)
        if not oid:
            return jsonify({"error": "Career role not found."}), 404
        res = careers_col.delete_one({"_id": oid})
        if res.deleted_count == 0:
            return jsonify({"error": "Career role not found."}), 404
        return jsonify({"ok": True})

    # ---------- Admin Resumes Overview ----------
    @bp.get("/api/admin/resumes")
    @require_admin
    def admin_list_resumes():
        user_map = {str(u["_id"]): {"name": u.get("name", ""), "email": u.get("email", "")} for u in users_col.find({}, {"name": 1, "email": 1})}
        docs = resumes_col.find({}, {"content": 1, "title": 1, "user_id": 1, "inputs": 1, "provider": 1, "created_at": 1}).sort("created_at", DESCENDING).limit(100)
        items = []
        for d in docs:
            uid_str = str(d.get("user_id", ""))
            uinfo = user_map.get(uid_str, {})
            items.append(
                {
                    "id": str(d["_id"]),
                    "user_name": uinfo.get("name", "Unknown"),
                    "user_email": uinfo.get("email", ""),
                    "title": d.get("title", "Untitled"),
                    "target_role": (d.get("inputs") or {}).get("target_role", ""),
                    "provider": d.get("provider", ""),
                    "size_bytes": len((d.get("content") or "").encode("utf-8")),
                    "created_at": _iso(d.get("created_at")),
                }
            )
        return jsonify({"resumes": items})

    @bp.delete("/api/admin/resumes/<resume_id>")
    @require_admin
    def admin_delete_resume(resume_id):
        oid = parse_object_id(resume_id)
        if not oid:
            return jsonify({"error": "Resume not found."}), 404
        res = resumes_col.delete_one({"_id": oid})
        if res.deleted_count == 0:
            return jsonify({"error": "Resume not found."}), 404
        return jsonify({"ok": True})

    api_keys_col = db["pilot_api_key_usage"]

    def _mask_key(val: str) -> str:
        s = (val or "").strip()
        if not s:
            return "Not set"
        return f"••••{s[-4:]}" if len(s) >= 4 else "••••"

    def record_api_key_usage(
        key_id: str,
        *,
        status_code: int = 200,
        model: str = "",
        error: str = "",
        headers=None,
    ):
        """Record per-API-key request counts, errors, and live provider rate-limit headers."""
        try:
            today = _today_key()
            ok = 200 <= int(status_code or 0) < 400
            inc_doc = {
                "requests_total": 1,
                f"daily.{today}.requests": 1,
            }
            if not ok:
                inc_doc["errors_total"] = 1
                inc_doc[f"daily.{today}.errors"] = 1
                if int(status_code or 0) == 429:
                    inc_doc["rate_limits_429"] = 1
                    inc_doc[f"daily.{today}.rate_limits_429"] = 1

            set_doc = {
                "last_status": int(status_code or 0),
                "last_used_at": _utc_now(),
                "last_model": (model or "")[:120],
                "last_error": ("" if ok else (error or f"HTTP {status_code}"))[:300],
            }
            if headers:
                rl = {}
                for hdr_key, out_key in (
                    ("x-ratelimit-limit-requests", "limit_requests"),
                    ("x-ratelimit-remaining-requests", "remaining_requests"),
                    ("x-ratelimit-reset-requests", "reset_requests"),
                    ("x-ratelimit-limit-tokens", "limit_tokens"),
                    ("x-ratelimit-remaining-tokens", "remaining_tokens"),
                    ("x-ratelimit-reset-tokens", "reset_tokens"),
                ):
                    v = headers.get(hdr_key)
                    if v is not None and str(v).strip() != "":
                        rl[out_key] = str(v).strip()
                if rl:
                    set_doc["rate_limit"] = rl

            api_keys_col.update_one(
                {"_id": key_id},
                {"$inc": inc_doc, "$set": set_doc},
                upsert=True,
            )
        except Exception as exc:
            print(f"[api-key-track] {key_id} err: {exc}")

    @bp.get("/api/admin/api-keys")
    @require_admin
    def admin_api_keys_status():
        today = _today_key()
        docs = {d["_id"]: d for d in api_keys_col.find({})}
        specs = [
            {
                "id": "gemini_1",
                "env": "GEMINI_API_KEY",
                "provider": "Google Gemini",
                "tools": "Primary Chat, Docs Maker, PPT Maker, Career Advisor, Resume",
                "limit_type": "App Tracked (429 detected; Google API has no quota header)",
                "raw": os.environ.get("GEMINI_API_KEY", ""),
            },
            {
                "id": "gemini_2",
                "env": "GEMINI_IMAGE_API_KEY",
                "provider": "Google Gemini #2",
                "tools": "Backup Chat & Vision / Syllabus Image OCR",
                "limit_type": "App Tracked (429 detected; Google API has no quota header)",
                "raw": os.environ.get("GEMINI_IMAGE_API_KEY", ""),
            },
            {
                "id": "groq_1",
                "env": "GROQ_API_KEY",
                "provider": "Groq",
                "tools": "Backup Chat, Docs Maker, PPT Maker, Career Advisor",
                "limit_type": "Live Provider Headers (RPM / TPM / Remaining)",
                "raw": os.environ.get("GROQ_API_KEY", ""),
            },
            {
                "id": "groq_2",
                "env": "GROQ_API_KEY_2",
                "provider": "Groq #2",
                "tools": "AI Mind Map & Diagram, AI Question Paper (Dedicated)",
                "limit_type": "Live Provider Headers (RPM / TPM / Remaining)",
                "raw": os.environ.get("GROQ_API_KEY_2", ""),
            },
            {
                "id": "pollinations",
                "env": "POLLINATIONS_API_KEY",
                "provider": "Pollinations.ai",
                "tools": "Image Generation Only",
                "limit_type": "App Tracked (HTTP 402 / error status)",
                "raw": os.environ.get("POLLINATIONS_API_KEY", ""),
            },
        ]
        items = []
        for sp in specs:
            d = docs.get(sp["id"]) or {}
            daily = (d.get("daily") or {}).get(today) or {}
            items.append(
                {
                    "id": sp["id"],
                    "env": sp["env"],
                    "provider": sp["provider"],
                    "tools": sp["tools"],
                    "limit_type": sp["limit_type"],
                    "configured": bool((sp["raw"] or "").strip()),
                    "masked_key": _mask_key(sp["raw"]),
                    "requests_today": int(daily.get("requests", 0)),
                    "errors_today": int(daily.get("errors", 0)),
                    "requests_total": int(d.get("requests_total", 0)),
                    "errors_total": int(d.get("errors_total", 0)),
                    "rate_limits_429": int(d.get("rate_limits_429", 0)),
                    "last_status": d.get("last_status"),
                    "last_model": d.get("last_model", ""),
                    "last_error": d.get("last_error", ""),
                    "last_used_at": _iso(d.get("last_used_at")),
                    "rate_limit": d.get("rate_limit") or {},
                }
            )
        return jsonify({"date": today, "keys": items})

    def delete_user_data(oid):
        res = users_col.delete_one({"_id": oid})
        if res.deleted_count == 0:
            return False
        chats_col.delete_many({"user_id": oid})
        resumes_col.delete_many({"user_id": oid})
        usage_col.delete_many({"user_id": oid})
        payments_col.delete_many({"user_id": oid})
        db["handwriting_profiles"].delete_many({"user_id": oid})
        db["handwriting_conversions"].delete_many({"user_id": oid})
        return True

    return bp, {
        "ensure_feature_indexes_and_seed": ensure_feature_indexes_and_seed,
        "get_settings": get_settings,
        "get_plan_map": get_plan_map,
        "is_user_unlimited": is_user_unlimited,
        "get_effective_daily_limit": get_effective_daily_limit,
        "get_today_usage": get_today_usage,
        "increment_today_usage": increment_today_usage,
        "record_api_key_usage": record_api_key_usage,
        "delete_user_data": delete_user_data,
    }
