"""PANDAOX Study Planner + 12-hour AM/PM scheduling + 5-min reminder & FCM push."""

import json
import os
import threading
import time
from datetime import datetime, timedelta, timezone

from flask import Blueprint, Response, g, jsonify, request
from pymongo import ASCENDING, DESCENDING
from pymongo.errors import PyMongoError


def _app_tz():
    try:
        offset_min = int(os.environ.get("APP_TZ_OFFSET_MINUTES", "330"))
    except ValueError:
        offset_min = 330  # IST (+05:30)
    return timezone(timedelta(minutes=offset_min))


def _local_now():
    return datetime.now(_app_tz())


def _today_key():
    return _local_now().strftime("%Y-%m-%d")


def _to_24h(hour_12: int, minute: int, meridiem: str):
    mer = (meridiem or "AM").strip().upper()
    if hour_12 < 1 or hour_12 > 12 or minute < 0 or minute > 59 or mer not in ("AM", "PM"):
        return None
    h24 = 0 if (hour_12 == 12 and mer == "AM") else (12 if (hour_12 == 12 and mer == "PM") else (hour_12 + 12 if mer == "PM" else hour_12))
    return h24, minute


def _format_12h(hour_24: int, minute: int) -> str:
    mer = "AM" if hour_24 < 12 else "PM"
    h12 = hour_24 % 12
    if h12 == 0:
        h12 = 12
    return f"{h12}:{minute:02d} {mer}"


def _reminder_12h(hour_24: int, minute: int) -> str:
    total = (hour_24 * 60 + minute - 5) % (24 * 60)
    return _format_12h(total // 60, total % 60)


def _firebase_env_config() -> dict:
    return {
        "apiKey": os.environ.get("FIREBASE_API_KEY", "").strip(),
        "authDomain": os.environ.get("FIREBASE_AUTH_DOMAIN", "").strip(),
        "projectId": os.environ.get("FIREBASE_PROJECT_ID", "").strip(),
        "storageBucket": os.environ.get("FIREBASE_STORAGE_BUCKET", "").strip(),
        "messagingSenderId": os.environ.get("FIREBASE_MESSAGING_SENDER_ID", "").strip(),
        "appId": os.environ.get("FIREBASE_APP_ID", "").strip(),
        "measurementId": os.environ.get("FIREBASE_MEASUREMENT_ID", "").strip(),
    }


def _send_fcm_push(tokens: list, title: str, body: str) -> int:
    """Send FCM push using FIREBASE_SERVICE_ACCOUNT_JSON if configured & firebase_admin installed."""
    raw_sa = os.environ.get("FIREBASE_SERVICE_ACCOUNT_JSON", "").strip()
    if not raw_sa or not tokens:
        return 0
    try:
        import firebase_admin
        from firebase_admin import credentials, messaging

        if not firebase_admin._apps:
            sa_dict = json.loads(raw_sa)
            firebase_admin.initialize_app(credentials.Certificate(sa_dict))

        # WebpushFCMOptions.link requires a full HTTPS URL; relative "/" raises ValueError.
        public_url = os.environ.get("PUBLIC_APP_URL", "https://aiagent-is2z.onrender.com/").strip()
        if not public_url.startswith("https://"):
            public_url = ""
        icon_url = (public_url.rstrip("/") + "/assets/icon-192.png") if public_url else "/assets/icon-192.png"

        sent = 0
        now_ms = int(time.time() * 1000)
        notif_tag = f"pandaox-study-{now_ms}"
        for tok in tokens:
            try:
                webpush_kwargs = {
                    "headers": {"Urgency": "high", "TTL": "300"},
                    "notification": messaging.WebpushNotification(
                        title=title,
                        body=body,
                        icon=icon_url,
                        badge=icon_url,
                        require_interaction=True,
                        silent=False,
                        vibrate=[250, 120, 250, 120, 400],
                        tag=notif_tag,
                        renotify=True,
                        timestamp_millis=now_ms,
                    ),
                }
                if public_url:
                    webpush_kwargs["fcm_options"] = messaging.WebpushFCMOptions(link=public_url)

                msg = messaging.Message(
                    notification=messaging.Notification(title=title, body=body),
                    data={"title": title, "body": body, "url": public_url or "/"},
                    webpush=messaging.WebpushConfig(**webpush_kwargs),
                    token=tok,
                )
                messaging.send(msg)
                sent += 1
            except Exception as exc:
                print(f"[fcm] Failed to send push to token: {exc}")
        return sent
    except Exception as exc:
        print(f"[fcm] Firebase Admin push unavailable: {exc}")
        return 0


def create_study_planner_blueprint(
    *,
    db,
    users_col,
    require_auth,
    parse_object_id,
    get_settings,
    is_user_unlimited,
):
    bp = Blueprint("study_planner", __name__)
    plans_col = db["pilot_study_plans"]
    fcm_col = db["pilot_fcm_tokens"]

    def ensure_study_indexes():
        try:
            plans_col.create_index([("user_id", ASCENDING), ("hour_24", ASCENDING), ("minute", ASCENDING)])
            fcm_col.create_index("token", unique=True)
            fcm_col.create_index("user_id")
        except PyMongoError as exc:
            print(f"Warning: study planner index error: {exc}")

    def can_use_weekly(user: dict) -> bool:
        if user.get("study_weekly_bypass"):
            return True
        if is_user_unlimited(user):
            return True
        if str(user.get("payment_status", "")).lower() == "paid":
            return True
        return False

    def serialize_plan(doc: dict, today_key: str) -> dict:
        h24 = int(doc.get("hour_24", 0))
        minute = int(doc.get("minute", 0))
        completed_dates = doc.get("completed_dates") or []
        return {
            "id": str(doc["_id"]),
            "title": doc.get("title", ""),
            "schedule_type": doc.get("schedule_type", "today"),
            "date_key": doc.get("date_key"),
            "hour_24": h24,
            "minute": minute,
            "time_12h": _format_12h(h24, minute),
            "reminder_12h": _reminder_12h(h24, minute),
            "completed_today": today_key in completed_dates,
            "notified_today": doc.get("last_notified_date") == today_key,
            "created_at": doc["created_at"].isoformat() if doc.get("created_at") else None,
        }

    def is_plan_due_soon(doc: dict, now_local: datetime) -> bool:
        """True when plan is for today (or weekly) and scheduled time is 0..5 minutes ahead."""
        today_key = now_local.strftime("%Y-%m-%d")
        if doc.get("last_notified_date") == today_key:
            return False
        if doc.get("schedule_type") == "today" and doc.get("date_key") != today_key:
            return False
        if today_key in (doc.get("completed_dates") or []):
            return False

        target = now_local.replace(
            hour=int(doc.get("hour_24", 0)),
            minute=int(doc.get("minute", 0)),
            second=0,
            microsecond=0,
        )
        diff_sec = (target - now_local).total_seconds()
        # Trigger starting 5 minutes before scheduled time (up to 60s past start if tab just opened)
        return -60 <= diff_sec <= 300

    # ---------- Firebase public config & dynamic Service Worker (no keys in static files!) ----------
    @bp.get("/api/firebase-config")
    def firebase_config():
        cfg = _firebase_env_config()
        vapid = os.environ.get("FIREBASE_VAPID_KEY", "").strip()
        sa = os.environ.get("FIREBASE_SERVICE_ACCOUNT_JSON", "").strip()
        configured = bool(cfg.get("apiKey") and cfg.get("projectId") and cfg.get("messagingSenderId"))
        return jsonify(
            {
                "enabled": configured,
                "config": cfg if configured else {},
                "vapid_key": vapid,
                "fcm_ready": bool(configured and vapid),
                "server_push_ready": bool(configured and sa),
            }
        )

    @bp.get("/firebase-messaging-sw.js")
    def firebase_sw():
        cfg = _firebase_env_config()
        if not (cfg.get("apiKey") and cfg.get("projectId")):
            return Response("// Firebase not configured\n", mimetype="application/javascript")
        js = f"""importScripts('https://www.gstatic.com/firebasejs/10.14.1/firebase-app-compat.js');
importScripts('https://www.gstatic.com/firebasejs/10.14.1/firebase-messaging-compat.js');
firebase.initializeApp({json.dumps(cfg)});
const messaging = firebase.messaging();
messaging.onBackgroundMessage((payload) => {{
  const title = (payload.notification && payload.notification.title) || (payload.data && payload.data.title) || 'PANDAOX Study Reminder';
  const body = (payload.notification && payload.notification.body) || (payload.data && payload.data.body) || 'Your scheduled study time starts soon!';
  self.registration.showNotification(title, {{
    body,
    icon: '/assets/icon-192.png',
    badge: '/assets/icon-192.png',
    requireInteraction: true,
    silent: false,
    vibrate: [250, 120, 250, 120, 400],
    tag: 'pandaox-study-' + Date.now(),
    renotify: true,
    timestamp: Date.now(),
    data: {{ url: '/' }},
  }});
}});
self.addEventListener('notificationclick', (event) => {{
  event.notification.close();
  event.waitUntil(
    self.clients.matchAll({{ type: 'window', includeUncontrolled: true }}).then((list) => {{
      for (const client of list) {{
        if ('focus' in client) return client.focus();
      }}
      if (self.clients.openWindow) return self.clients.openWindow('/');
    }})
  );
}});
"""
        return Response(js, mimetype="application/javascript", headers={"Service-Worker-Allowed": "/"})

    # ---------- Study Planner User APIs ----------
    @bp.get("/api/study-planner")
    @require_auth
    def list_study_plans():
        s = get_settings()
        today_key = _today_key()
        docs = list(
            plans_col.find(
                {
                    "user_id": g.user["_id"],
                    "$or": [{"schedule_type": "weekly"}, {"date_key": today_key}],
                }
            ).sort([("hour_24", ASCENDING), ("minute", ASCENDING)])
        )
        cfg = _firebase_env_config()
        vapid = os.environ.get("FIREBASE_VAPID_KEY", "").strip()
        sa = os.environ.get("FIREBASE_SERVICE_ACCOUNT_JSON", "").strip()
        return jsonify(
            {
                "study_planner_enabled": bool(s.get("study_planner_enabled", True)),
                "can_use_weekly": can_use_weekly(g.user),
                "today_key": today_key,
                "plans": [serialize_plan(d, today_key) for d in docs],
                "fcm_tokens_count": fcm_col.count_documents({"user_id": g.user["_id"]}),
                "firebase_configured": bool(cfg.get("apiKey") and cfg.get("projectId")),
                "fcm_ready": bool(cfg.get("apiKey") and vapid),
                "server_push_ready": bool(cfg.get("apiKey") and sa),
            }
        )

    @bp.post("/api/study-planner")
    @require_auth
    def create_study_plan():
        s = get_settings()
        if not s.get("study_planner_enabled", True):
            return jsonify({"error": "Study Planner is currently disabled by the administrator."}), 403

        data = request.get_json(silent=True) or {}
        title = (data.get("title") or "").strip()
        schedule_type = (data.get("schedule_type") or "today").strip().lower()
        if schedule_type not in ("today", "weekly"):
            schedule_type = "today"

        if not title:
            return jsonify({"error": "Please enter a study topic or subject name."}), 400
        if len(title) > 120:
            title = title[:120]

        if schedule_type == "weekly" and not can_use_weekly(g.user):
            return (
                jsonify(
                    {
                        "error": (
                            "All-day Weekly Study Plans require an active subscription plan "
                            "(or ask the admin to grant Weekly Planner access). You can still schedule Today's plan for free!"
                        ),
                        "upgrade_required": True,
                    }
                ),
                402,
            )

        try:
            hour_12 = int(data.get("hour", 0))
            minute = int(data.get("minute", 0))
        except (TypeError, ValueError):
            return jsonify({"error": "Please choose a valid hour and minute."}), 400

        converted = _to_24h(hour_12, minute, data.get("meridiem", "AM"))
        if not converted:
            return jsonify({"error": "Time must be in valid 12-hour format (1–12 hour, 00–59 min, AM/PM)."}), 400

        h24, m24 = converted
        today_key = _today_key()
        now_utc = datetime.now(timezone.utc)
        doc = {
            "user_id": g.user["_id"],
            "title": title,
            "schedule_type": schedule_type,
            "date_key": today_key if schedule_type == "today" else None,
            "hour_24": h24,
            "minute": m24,
            "completed_dates": [],
            "last_notified_date": None,
            "created_at": now_utc,
            "updated_at": now_utc,
        }
        ins = plans_col.insert_one(doc)
        doc["_id"] = ins.inserted_id
        return jsonify({"plan": serialize_plan(doc, today_key), "message": "Study plan saved!"}), 201

    @bp.patch("/api/study-planner/<plan_id>")
    @require_auth
    def update_study_plan(plan_id):
        oid = parse_object_id(plan_id)
        doc = plans_col.find_one({"_id": oid, "user_id": g.user["_id"]}) if oid else None
        if not doc:
            return jsonify({"error": "Study plan not found."}), 404

        data = request.get_json(silent=True) or {}
        today_key = _today_key()
        if "completed" in data:
            if data["completed"]:
                plans_col.update_one({"_id": oid}, {"$addToSet": {"completed_dates": today_key}})
            else:
                plans_col.update_one({"_id": oid}, {"$pull": {"completed_dates": today_key}})
        updated = plans_col.find_one({"_id": oid})
        return jsonify({"plan": serialize_plan(updated, today_key)})

    @bp.delete("/api/study-planner/<plan_id>")
    @require_auth
    def delete_study_plan(plan_id):
        oid = parse_object_id(plan_id)
        if not oid:
            return jsonify({"error": "Study plan not found."}), 404
        res = plans_col.delete_one({"_id": oid, "user_id": g.user["_id"]})
        if res.deleted_count == 0:
            return jsonify({"error": "Study plan not found."}), 404
        return jsonify({"ok": True})

    @bp.post("/api/study-planner/fcm-token")
    @require_auth
    def register_fcm_token():
        data = request.get_json(silent=True) or {}
        token = (data.get("token") or "").strip()
        if not token or len(token) < 20:
            return jsonify({"error": "Invalid notification token."}), 400
        fcm_col.update_one(
            {"token": token},
            {"$set": {"user_id": g.user["_id"], "token": token, "updated_at": datetime.now(timezone.utc)}},
            upsert=True,
        )
        return jsonify({"ok": True, "message": "Push notifications enabled for this device!"})

    @bp.delete("/api/study-planner/fcm-token")
    @require_auth
    def remove_fcm_token():
        data = request.get_json(silent=True) or {}
        token = (data.get("token") or "").strip()
        if token:
            fcm_col.delete_one({"user_id": g.user["_id"], "token": token})
        else:
            fcm_col.delete_many({"user_id": g.user["_id"]})
        return jsonify({"ok": True, "message": "Push notifications disabled for this device."})

    @bp.post("/api/study-planner/check-reminders")
    @require_auth
    def check_reminders():
        """Return due study reminders (within 5 min of scheduled IST time) for live browser notification."""
        now_local = _local_now()
        today_key = now_local.strftime("%Y-%m-%d")
        docs = list(
            plans_col.find(
                {
                    "user_id": g.user["_id"],
                    "$or": [{"schedule_type": "weekly"}, {"date_key": today_key}],
                }
            )
        )
        due = []
        for d in docs:
            if is_plan_due_soon(d, now_local):
                plans_col.update_one({"_id": d["_id"]}, {"$set": {"last_notified_date": today_key}})
                t12 = _format_12h(int(d.get("hour_24", 0)), int(d.get("minute", 0)))
                msg = f"Your study time scheduled on time: {t12} — {d.get('title', 'Study session')} (starts in 5 min!)"
                due.append({"id": str(d["_id"]), "title": "PANDAOX Study Reminder", "body": msg, "time_12h": t12})

                # Also dispatch FCM push if server service account is configured
                toks = [x["token"] for x in fcm_col.find({"user_id": g.user["_id"]}, {"token": 1})]
                if toks:
                    _send_fcm_push(toks, "PANDAOX Study Reminder", msg)

        return jsonify({"reminders": due})

    def _background_reminder_tick():
        raw_sa = os.environ.get("FIREBASE_SERVICE_ACCOUNT_JSON", "").strip()
        if not raw_sa:
            return
        now_local = _local_now()
        today_key = now_local.strftime("%Y-%m-%d")
        docs = list(plans_col.find({"$or": [{"schedule_type": "weekly"}, {"date_key": today_key}]}))
        for d in docs:
            if is_plan_due_soon(d, now_local):
                plans_col.update_one({"_id": d["_id"]}, {"$set": {"last_notified_date": today_key}})
                toks = [x["token"] for x in fcm_col.find({"user_id": d["user_id"]}, {"token": 1})]
                if toks:
                    t12 = _format_12h(int(d.get("hour_24", 0)), int(d.get("minute", 0)))
                    msg = f"Your study time scheduled on time: {t12} — {d.get('title', 'Study session')} (starts in 5 min!)"
                    _send_fcm_push(toks, "PANDAOX Study Reminder", msg)

    def start_reminder_worker():
        def loop():
            # Let the main thread finish startup & MongoDB SRV resolution before first poll.
            time.sleep(5)
            while True:
                try:
                    _background_reminder_tick()
                except Exception as exc:
                    print(f"[study-worker] error: {exc}")
                time.sleep(10)

        t = threading.Thread(target=loop, daemon=True)
        t.start()

    def delete_user_study_data(uid):
        plans_col.delete_many({"user_id": uid})
        fcm_col.delete_many({"user_id": uid})

    return bp, {
        "ensure_study_indexes": ensure_study_indexes,
        "delete_user_study_data": delete_user_study_data,
        "start_reminder_worker": start_reminder_worker,
        "can_use_weekly": can_use_weekly,
    }
