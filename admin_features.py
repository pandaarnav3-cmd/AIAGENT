"""PANDAOX Admin, Billing, Resume Builder, and Smart Career Path Knowledge Advisor."""

import hmac
import json
import os
import re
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
        "description": "For active students and developers who build daily.",
        "features": ["100 AI conversations / day", "AI Resume Builder", "Full Career Roadmap Advisor", "Priority support"],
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
        "description": "High-capacity daily limit for teams, placements, and heavy research.",
        "features": ["500 AI conversations / day", "All Pro features", "Custom daily limit support", "Dedicated admin management"],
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

    def get_settings() -> dict:
        doc = settings_col.find_one({"_id": "global"}) or {}
        merged = dict(DEFAULT_SETTINGS)
        merged.update(doc)
        return merged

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
        return {
            "slug": doc.get("slug", ""),
            "name": doc.get("name", ""),
            "price": doc.get("price", 0),
            "currency": doc.get("currency", "INR"),
            "cycle": doc.get("cycle", "month"),
            "daily_limit": int(doc.get("daily_limit", 20)),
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
            "plan_slug": user.get("plan_slug", "free"),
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
    @bp.get("/api/features")
    def public_features():
        s = get_settings()
        return jsonify(
            {
                "billing_enabled": bool(s.get("billing_enabled", True)),
                "resume_enabled": bool(s.get("resume_enabled", True)),
                "career_advisor_enabled": bool(s.get("career_advisor_enabled", True)),
                "study_planner_enabled": bool(s.get("study_planner_enabled", True)),
                "default_daily_limit": int(s.get("default_daily_limit", 20)),
                "billing_notice": s.get("billing_notice", ""),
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

        data = request.get_json(silent=True) or {}
        career_id = (data.get("career_id") or "").strip()
        custom_role = (data.get("custom_role") or "").strip()
        user_skills_raw = _parse_list_field(data.get("skills", []))
        with_ai_plan = bool(data.get("generate_roadmap", False))

        role_doc = None
        if career_id:
            oid = parse_object_id(career_id)
            if oid:
                role_doc = careers_col.find_one({"_id": oid, "active": True})

        if role_doc:
            required_skills = role_doc.get("skills", [])
            role_title = role_doc.get("title", "")
            category = role_doc.get("category", "")
            description = role_doc.get("description", "")
            projects = role_doc.get("projects", [])
            roadmap = role_doc.get("roadmap", [])
        elif custom_role:
            role_title = custom_role
            category = "Custom Role"
            description = ""
            required_skills = []
            projects = []
            roadmap = []
        else:
            return jsonify({"error": "Please select a career role or enter a target role."}), 400

        user_norm = {_norm_skill(x) for x in user_skills_raw if _norm_skill(x)}
        matched = []
        missing = []
        for req in required_skills:
            if _norm_skill(req) in user_norm:
                matched.append(req)
            else:
                missing.append(req)

        match_percent = int(round((len(matched) / len(required_skills)) * 100)) if required_skills else 0

        ai_roadmap = ""
        provider = ""
        if with_ai_plan or not role_doc:
            prompt = (
                f"You are PANDAOX, a Smart Career Path Knowledge Advisor helping a student.\n"
                f"Target Role: {role_title}\n"
                f"Student's Current Skills: {', '.join(user_skills_raw) if user_skills_raw else 'Beginner / None listed'}\n"
            )
            if required_skills:
                prompt += (
                    f"Core Role Skills: {', '.join(required_skills)}\n"
                    f"Already Matched Skills: {', '.join(matched) if matched else 'None yet'}\n"
                    f"Skill Gaps to Learn: {', '.join(missing) if missing else 'None — focus on mastery & projects'}\n"
                )
            prompt += (
                "\nCreate a concise, practical Markdown learning plan with:\n"
                "1. Key Skill Gaps to Prioritize\n"
                "2. A step-by-step 8-week learning roadmap\n"
                "3. 2–3 portfolio project ideas that prove readiness\n"
                "4. Practical study tips."
            )
            try:
                ai_roadmap, provider = generate_reply([{"role": "user", "content": prompt}], "study")
            except RuntimeError as exc:
                return jsonify({"error": str(exc)}), 502

        return jsonify(
            {
                "role_title": role_title,
                "category": category,
                "description": description,
                "required_skills": required_skills,
                "matched_skills": matched,
                "missing_skills": missing,
                "match_percent": match_percent,
                "projects": projects,
                "roadmap": roadmap,
                "ai_roadmap": ai_roadmap,
                "provider": provider,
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

        settings = get_settings()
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
                    "default_daily_limit": int(settings.get("default_daily_limit", 20)),
                    "billing_notice": settings.get("billing_notice", ""),
                    "resume_instructions": settings.get("resume_instructions", ""),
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
        return jsonify({"ok": True, "message": "User and all associated data were deleted."})

    # ---------- Admin Feature Settings ----------
    @bp.get("/api/admin/settings")
    @require_admin
    def admin_get_settings():
        s = get_settings()
        return jsonify(
            {
                "settings": {
                    "billing_enabled": bool(s.get("billing_enabled", True)),
                    "resume_enabled": bool(s.get("resume_enabled", True)),
                    "career_advisor_enabled": bool(s.get("career_advisor_enabled", True)),
                    "study_planner_enabled": bool(s.get("study_planner_enabled", True)),
                    "default_daily_limit": int(s.get("default_daily_limit", 20)),
                    "billing_notice": s.get("billing_notice", ""),
                    "resume_instructions": s.get("resume_instructions", ""),
                }
            }
        )

    @bp.put("/api/admin/settings")
    @require_admin
    def admin_update_settings():
        data = request.get_json(silent=True) or {}
        updates = {"updated_at": _utc_now()}
        for bool_key in ("billing_enabled", "resume_enabled", "career_advisor_enabled", "study_planner_enabled"):
            if bool_key in data:
                updates[bool_key] = bool(data[bool_key])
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

    def delete_user_data(oid):
        res = users_col.delete_one({"_id": oid})
        if res.deleted_count == 0:
            return False
        chats_col.delete_many({"user_id": oid})
        resumes_col.delete_many({"user_id": oid})
        usage_col.delete_many({"user_id": oid})
        payments_col.delete_many({"user_id": oid})
        return True

    return bp, {
        "ensure_feature_indexes_and_seed": ensure_feature_indexes_and_seed,
        "get_settings": get_settings,
        "is_user_unlimited": is_user_unlimited,
        "get_effective_daily_limit": get_effective_daily_limit,
        "get_today_usage": get_today_usage,
        "increment_today_usage": increment_today_usage,
        "delete_user_data": delete_user_data,
    }
