"""Dr. Guli Bekmurodovna — psychotherapy practice website (Flask)."""

import hmac
import json
import logging
import os
import re
import secrets
import sqlite3
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from functools import wraps

from flask import (
    Flask,
    Response,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_login import (
    LoginManager,
    UserMixin,
    current_user,
    login_required,
    login_user,
    logout_user,
)
from markupsafe import Markup, escape
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

import bot

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
log = logging.getLogger("practice")

# ---------- APP & CONFIG ----------

app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

IS_PRODUCTION = os.environ.get("APP_ENV", "").lower() == "production"

secret = os.environ.get("SECRET_KEY") or os.environ.get("SESSION_SECRET")
if not secret:
    if IS_PRODUCTION:
        raise RuntimeError("SECRET_KEY must be set in production.")
    secret = "dev-only-secret-key"
app.config.update(
    SECRET_KEY=secret,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=IS_PRODUCTION,
    REMEMBER_COOKIE_SECURE=IS_PRODUCTION,
    MAX_CONTENT_LENGTH=256 * 1024,
)

DATABASE = os.environ.get("DATABASE_PATH", os.path.join(BASE_DIR, "therapy.db"))
DOCTOR_PASSWORD = os.environ.get("DOCTOR_PASSWORD") or ("" if IS_PRODUCTION else "DrGuli2024")
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_IDS = {c.strip() for c in os.environ.get("TELEGRAM_CHAT_ID", "").split(",") if c.strip()}
# RENDER_EXTERNAL_URL is set automatically on Render.
SITE_URL = (os.environ.get("SITE_URL") or os.environ.get("RENDER_EXTERNAL_URL") or "").rstrip("/")
TASHKENT = timezone(timedelta(hours=5))  # Uzbekistan has no daylight saving time


def now_local():
    return datetime.now(TASHKENT)


def today_local():
    return now_local().date()

LANGUAGES = ("uz", "ru", "en")
DEFAULT_LANG = "uz"
TIME_SLOTS = ["09:00", "10:00", "11:00", "12:00", "14:00", "15:00", "16:00", "17:00"]
SESSION_TYPES = ("online", "in_person", "hybrid")
TOPICS = ("stress", "relationships", "anxiety", "self_esteem", "other")
STATUSES = ("scheduled", "completed", "cancelled")
MEDIA_TYPES = ("podcast", "radio", "video", "magazine")
CONTENT_TYPES = MEDIA_TYPES + ("advice",)
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

with open(os.path.join(BASE_DIR, "translations.json"), encoding="utf-8") as fh:
    TRANSLATIONS = json.load(fh)

login_manager = LoginManager(app)
login_manager.login_view = "patient_login"
login_manager.login_message = None


# ---------- DATABASE ----------


def get_db():
    if "db" not in g:
        conn = sqlite3.connect(DATABASE)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        g.db = conn
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


CONTENT_DIR = os.path.join(BASE_DIR, "content")
SEED_FILES = ("media.json", "articles.json", "advice.json")
# Which types go into which content file (used by the export buttons).
EXPORT_PARTS = {
    "media": ("podcast", "radio", "video"),
    "articles": ("magazine",),
    "advice": ("advice",),
}
OLD_PLACEHOLDER_TITLES = {"Understanding the body-mind connection", "Healthy relationships"}
MEDIA_COLUMNS = ("title_en", "title_uz", "title_ru", "description_en", "description_uz",
                 "description_ru", "link", "type", "duration", "published")


def load_seed_content(names=SEED_FILES):
    """Read the starter content from content/*.json (newest first in each file)."""
    rows = []
    for name in names:
        path = os.path.join(CONTENT_DIR, name)
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as fh:
            for item in json.load(fh):
                title, desc = item.get("title", {}), item.get("description", {})
                fallback = title.get("uz") or title.get("en") or title.get("ru") or ""
                rows.append((
                    title.get("en") or fallback, title.get("uz") or fallback,
                    title.get("ru") or fallback, desc.get("en", ""), desc.get("uz", ""),
                    desc.get("ru", ""), item.get("link", ""), item.get("type", "video"),
                    item.get("duration", ""), item.get("published", ""),
                ))
    return rows


def row_to_content(row):
    """Turn a magazines row back into the JSON format used in content/*.json."""
    item = {"type": row["type"], "link": row["link"] or ""}
    if row["duration"]:
        item["duration"] = row["duration"]
    if row["published"]:
        item["published"] = row["published"]
    item["title"] = {c: row[f"title_{c}"] for c in ("uz", "ru", "en")}
    item["description"] = {c: row[f"description_{c}"] or "" for c in ("uz", "ru", "en")}
    return item


def init_db():
    os.makedirs(os.path.dirname(DATABASE) or ".", exist_ok=True)
    db = sqlite3.connect(DATABASE)
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS patients (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            phone TEXT,
            password_hash TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS appointments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_name TEXT NOT NULL,
            patient_email TEXT NOT NULL,
            patient_phone TEXT NOT NULL,
            appointment_date TEXT NOT NULL,
            appointment_time TEXT NOT NULL,
            status TEXT DEFAULT 'scheduled',
            patient_id INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (patient_id) REFERENCES patients (id));
        CREATE TABLE IF NOT EXISTS session_notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            appointment_id INTEGER NOT NULL,
            patient_id INTEGER NOT NULL,
            notes TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (appointment_id) REFERENCES appointments (id),
            FOREIGN KEY (patient_id) REFERENCES patients (id));
        CREATE TABLE IF NOT EXISTS magazines (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title_en TEXT NOT NULL,
            title_uz TEXT NOT NULL,
            title_ru TEXT NOT NULL,
            description_en TEXT,
            description_uz TEXT,
            description_ru TEXT,
            link TEXT,
            type TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
        """
    )
    # Columns added after the first version of the site.
    existing = {r[1] for r in db.execute("PRAGMA table_info(appointments)")}
    for col, kind in (("session_type", "TEXT"), ("topic", "TEXT"), ("message", "TEXT"),
                      ("language", "TEXT"), ("telegram_chat_id", "INTEGER"),
                      ("confirmed", "INTEGER DEFAULT 0"), ("source", "TEXT DEFAULT 'site'")):
        if col not in existing:
            db.execute(f"ALTER TABLE appointments ADD COLUMN {col} {kind}")
    db.execute(
        """CREATE TABLE IF NOT EXISTS tg_users (
            chat_id INTEGER PRIMARY KEY,
            lang TEXT,
            tg_name TEXT,
            name TEXT,
            phone TEXT,
            state TEXT,
            data TEXT,
            is_admin INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"""
    )
    media_cols = {r[1] for r in db.execute("PRAGMA table_info(magazines)")}
    for col in ("duration", "published"):
        if col not in media_cols:
            db.execute(f"ALTER TABLE magazines ADD COLUMN {col} TEXT")
    # Drop the two placeholder items from the first version so real content can load.
    rows = db.execute("SELECT title_en, link FROM magazines").fetchall()
    if rows and all(t in OLD_PLACEHOLDER_TITLES and not link for t, link in rows):
        db.execute("DELETE FROM magazines")
        db.execute("DROP TABLE IF EXISTS content_seeded")
    # Each content file is loaded once per database, so a new file (say articles.json)
    # reaches an existing site, but items the doctor deleted don't come back.
    has_log = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='content_seeded'"
    ).fetchone()
    db.execute("CREATE TABLE IF NOT EXISTS content_seeded (name TEXT PRIMARY KEY)")
    if not has_log and db.execute("SELECT COUNT(*) FROM magazines").fetchone()[0]:
        # Databases filled by the previous version already hold these two files.
        db.executemany("INSERT OR IGNORE INTO content_seeded VALUES (?)",
                       [("media.json",), ("advice.json",)])
    done = {r[0] for r in db.execute("SELECT name FROM content_seeded")}
    todo = [n for n in SEED_FILES if n not in done and os.path.exists(os.path.join(CONTENT_DIR, n))]
    if todo:
        # Insert oldest first, so the first item in each file gets the highest id.
        db.executemany(
            f"INSERT INTO magazines ({', '.join(MEDIA_COLUMNS)}) VALUES ({', '.join('?' * len(MEDIA_COLUMNS))})",
            list(reversed(load_seed_content(todo))),
        )
        db.executemany("INSERT INTO content_seeded VALUES (?)", [(n,) for n in todo])
    db.commit()
    db.close()


init_db()


# ---------- USERS ----------


class User(UserMixin):
    def __init__(self, id, email, name, is_doctor=False):
        self.id = id
        self.email = email
        self.name = name
        self.is_doctor = is_doctor


DOCTOR_USER_ID = "doctor_admin"


def doctor_user():
    return User(DOCTOR_USER_ID, "", "Dr. Guli", is_doctor=True)


@login_manager.user_loader
def load_user(user_id):
    if not user_id:
        return None
    if str(user_id) == DOCTOR_USER_ID:
        return doctor_user()
    row = get_db().execute("SELECT * FROM patients WHERE id = ?", (user_id,)).fetchone()
    return User(row["id"], row["email"], row["name"]) if row else None


def doctor_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if not getattr(current_user, "is_doctor", False):
            return redirect(url_for("index"))
        return view(*args, **kwargs)

    return wrapped


# ---------- LANGUAGE ----------


def detect_language():
    requested = request.args.get("lang")
    if requested in LANGUAGES:
        session["language"] = requested
        return requested
    if session.get("language") in LANGUAGES:
        return session["language"]
    # First visit: always Uzbek, whatever the browser's language is.
    return DEFAULT_LANG


@app.before_request
def set_language():
    g.lang = detect_language()
    bot.ensure_started()


def translate(key, **kwargs):
    lang = getattr(g, "lang", DEFAULT_LANG)
    text = TRANSLATIONS.get(lang, {}).get(key) or TRANSLATIONS["en"].get(key) or key
    return text.format(**kwargs) if kwargs else text


def safe_next(default_endpoint="doctor_dashboard"):
    target = request.form.get("next", "")
    if target.startswith("/") and not target.startswith("//"):
        return target
    return url_for(default_endpoint)


def flash_t(key, category="success"):
    flash(key, category)  # translated at render time, in the visitor's language


# ---------- CSRF ----------


def csrf_token():
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_urlsafe(32)
    return session["_csrf"]


@app.before_request
def csrf_protect():
    if request.method == "POST" and request.endpoint != "telegram.webhook":
        token = request.form.get("_csrf", "")
        if not token or not hmac.compare_digest(token, session.get("_csrf", "")):
            abort(400)


# ---------- TEMPLATE HELPERS ----------


YOUTUBE_RE = re.compile(
    r"(?:youtube\.com/(?:watch\?(?:.*&)?v=|embed/|shorts/|live/)|youtu\.be/)([A-Za-z0-9_-]{11})"
)


def link_source(link):
    """Short, readable name of where a link points: "Telegram", "Kun.uz", ..."""
    host = urllib.parse.urlparse(link or "").netloc.lower()
    host = re.sub(r"^(www\.|m\.)", "", host)
    names = {"t.me": "Telegram", "kun.uz": "Kun.uz", "xabar.uz": "Xabar.uz", "zamin.uz": "Zamin.uz",
             "youtube.com": "YouTube", "youtu.be": "YouTube", "instagram.com": "Instagram"}
    return names.get(host, host)


def youtube_id(link):
    match = YOUTUBE_RE.search(link or "")
    return match.group(1) if match else None


NUMBERED_RE = re.compile(r"^\d+[.)] ")


@app.template_filter("rich")
def rich_text(text):
    """Plain text to HTML: blank lines split paragraphs, "- " and "1. " lines become lists."""
    out = []
    for block in re.split(r"\n\s*\n", (text or "").strip()):
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        if all(ln.startswith(("- ", "• ")) for ln in lines):
            items = "".join(f"<li>{escape(ln[2:])}</li>" for ln in lines)
            out.append(f"<ul>{items}</ul>")
        elif all(NUMBERED_RE.match(ln) for ln in lines):
            items = "".join(f"<li>{escape(NUMBERED_RE.sub('', ln))}</li>" for ln in lines)
            out.append(f"<ol>{items}</ol>")
        else:
            out.append("<p>" + "<br>".join(str(escape(ln)) for ln in lines) + "</p>")
    return Markup("".join(out))


@app.context_processor
def inject_helpers():
    def lang_url(code):
        args = request.args.to_dict()
        args["lang"] = code
        return url_for(request.endpoint or "index", **(request.view_args or {}), **args)

    def t_field(row, field):
        value = row[f"{field}_{g.lang}"] if f"{field}_{g.lang}" in row.keys() else None
        return value or row[f"{field}_en"] or ""

    def fmt_date(value):
        try:
            d = datetime.strptime(value, "%Y-%m-%d").date()
        except (TypeError, ValueError):
            return value
        month = translate("months").split(",")[d.month - 1]
        return f"{d.day} {month} {d.year}"

    return {
        "_": translate,
        "lang": g.get("lang", DEFAULT_LANG),
        "languages": LANGUAGES,
        "lang_url": lang_url,
        "csrf_token": csrf_token,
        "t_field": t_field,
        "fmt_date": fmt_date,
        "youtube_id": youtube_id,
        "link_source": link_source,
        "current_year": today_local().year,
        "bot_username": bot.username(),
        "site_url": SITE_URL or request.url_root.rstrip("/"),
    }


@app.after_request
def security_headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    if IS_PRODUCTION:
        resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    if request.path.startswith(("/patient", "/doctor")):
        resp.headers["Cache-Control"] = "no-store"
    return resp


# ---------- BOOKINGS (shared by the website and the Telegram bot) ----------


def create_appointment(name, email, phone, day, slot, session_type=None, topic=None, message="",
                       lang=DEFAULT_LANG, patient_id=None, telegram_chat_id=None, source="site"):
    db = get_db()
    if patient_id is None and email:
        row = db.execute("SELECT id FROM patients WHERE email = ?", (email,)).fetchone()
        patient_id = row["id"] if row else None
    cur = db.execute(
        """INSERT INTO appointments
           (patient_name, patient_email, patient_phone, appointment_date, appointment_time,
            patient_id, session_type, topic, message, language, telegram_chat_id, source)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            name, email or "", phone, day, slot, patient_id,
            session_type if session_type in SESSION_TYPES else None,
            topic if topic in TOPICS else None,
            message or "", lang, telegram_chat_id, source,
        ),
    )
    db.commit()
    bot.notify_new_booking(cur.lastrowid)
    return cur.lastrowid


# ---------- SIMPLE LOGIN THROTTLE ----------

_attempts = {}


def too_many_attempts(key, limit=8, window=600):
    now = time.time()
    hits = [t for t in _attempts.get(key, []) if now - t < window]
    _attempts[key] = hits
    return len(hits) >= limit


def record_attempt(key):
    _attempts.setdefault(key, []).append(time.time())


# ---------- TELEGRAM BOT ----------

app.register_blueprint(bot.bp)
bot.setup(
    token=TELEGRAM_BOT_TOKEN,
    admin_chat_ids=TELEGRAM_CHAT_IDS,
    doctor_password=DOCTOR_PASSWORD,
    base_url=SITE_URL if SITE_URL.startswith("https://") else "",
    get_db=get_db,
    translations=TRANSLATIONS,
    languages=LANGUAGES,
    time_slots=TIME_SLOTS,
    session_types=SESSION_TYPES,
    topics=TOPICS,
    today_local=today_local,
    now_local=now_local,
    create_appointment=create_appointment,
)


# ---------- PUBLIC PAGES ----------


@app.route("/")
def index():
    db = get_db()
    media_items = db.execute(
        "SELECT * FROM magazines WHERE type != 'advice' ORDER BY id DESC LIMIT 3"
    ).fetchall()
    advice_items = db.execute(
        "SELECT * FROM magazines WHERE type = 'advice' ORDER BY id DESC LIMIT 3"
    ).fetchall()
    return render_template("index.html", media_items=media_items, advice_items=advice_items,
                           exercise_of_day=exercise_of_day())


# Self-help exercises; each has a template in templates/exercises/<id>.html.
EXERCISES = ("breath", "pmr")


def exercise_of_day(day=None):
    """A different exercise on the home page each day (Tashkent time)."""
    day = day or today_local()
    return EXERCISES[day.toordinal() % len(EXERCISES)]


@app.route("/exercises")
def exercises():
    return render_template("exercises.html")


@app.route("/about")
def about():
    return render_template("about.html")


@app.route("/appointment", methods=["GET", "POST"])
def appointment():
    form = request.form if request.method == "POST" else {}
    errors = []

    if request.method == "POST":
        name = form.get("name", "").strip()[:120]
        email = form.get("email", "").strip().lower()[:200]
        phone = form.get("phone", "").strip()[:40]
        day = form.get("date", "").strip()
        slot = form.get("time", "").strip()
        session_type = form.get("session_type", "")
        topic = form.get("topic", "")
        message = form.get("message", "").strip()[:2000]

        if form.get("website"):  # honeypot field, invisible to people
            return redirect(url_for("appointment"))

        if not all([name, email, phone, day, slot]):
            errors.append("err_required")
        if email and not EMAIL_RE.match(email):
            errors.append("err_email")
        try:
            chosen = datetime.strptime(day, "%Y-%m-%d").date() if day else None
        except ValueError:
            chosen = None
            errors.append("err_required")
        if chosen and chosen < today_local():
            errors.append("err_date_past")
        if chosen and chosen.weekday() >= 5:
            errors.append("err_weekend")
        if slot and slot not in TIME_SLOTS:
            errors.append("err_required")

        db = get_db()
        if not errors:
            taken = db.execute(
                """SELECT 1 FROM appointments WHERE appointment_date = ?
                   AND appointment_time = ? AND status != 'cancelled'""",
                (day, slot),
            ).fetchone()
            if taken:
                errors.append("err_slot_taken")

        if not errors:
            patient_id = None
            if current_user.is_authenticated and not current_user.is_doctor:
                patient_id = current_user.id
            create_appointment(
                name, email, phone, day, slot, session_type, topic, message,
                lang=g.lang, patient_id=patient_id,
            )
            return redirect(url_for("appointment_thanks", d=day, t=slot))

    prefill = {}
    if not form and current_user.is_authenticated and not current_user.is_doctor:
        row = get_db().execute(
            "SELECT name, email, phone FROM patients WHERE id = ?", (current_user.id,)
        ).fetchone()
        prefill = dict(row) if row else {}

    return render_template(
        "appointment.html",
        form=form or prefill,
        errors=list(dict.fromkeys(errors)),
        time_slots=TIME_SLOTS,
        session_types=SESSION_TYPES,
        topics=TOPICS,
        min_date=today_local().isoformat(),
    ), (400 if errors else 200)


@app.route("/appointment/thanks")
def appointment_thanks():
    return render_template(
        "appointment_thanks.html",
        day=request.args.get("d", ""),
        slot=request.args.get("t", ""),
    )


@app.route("/appointment/taken")
def taken_slots():
    """Return the times already requested for a given date (JSON)."""
    day = request.args.get("date", "")
    rows = get_db().execute(
        """SELECT appointment_time FROM appointments
           WHERE appointment_date = ? AND status != 'cancelled'""",
        (day,),
    ).fetchall()
    return {"taken": [r["appointment_time"] for r in rows]}


@app.route("/media")
def media():
    q = request.args.get("q", "").strip()
    filter_type = request.args.get("type", "").strip().lower()
    db = get_db()
    counts = dict(db.execute(
        "SELECT type, COUNT(*) FROM magazines WHERE type != 'advice' GROUP BY type"
    ).fetchall())
    sql, params = "SELECT * FROM magazines WHERE type != 'advice'", []
    if filter_type in MEDIA_TYPES:
        sql += " AND type = ?"
        params.append(filter_type)
    if q:
        sql += """ AND (title_en LIKE ? OR title_uz LIKE ? OR title_ru LIKE ?
                   OR description_en LIKE ? OR description_uz LIKE ? OR description_ru LIKE ?)"""
        params.extend([f"%{q}%"] * 6)
    sql += " ORDER BY id DESC"
    content = db.execute(sql, params).fetchall()
    # Only show filter chips for types that have something in them.
    types = [m for m in MEDIA_TYPES if counts.get(m) or m == filter_type]
    return render_template(
        "media.html", content=content, q=q, filter_type=filter_type, media_types=types,
        counts=counts,
    )


@app.route("/advice")
def advice():
    items = get_db().execute(
        "SELECT * FROM magazines WHERE type = 'advice' ORDER BY id DESC"
    ).fetchall()
    return render_template("advice.html", items=items)


# ---------- PATIENTS ----------


@app.route("/patient/login", methods=["GET", "POST"])
def patient_login():
    if current_user.is_authenticated:
        return redirect(
            url_for("doctor_dashboard" if current_user.is_doctor else "patient_dashboard")
        )

    active = request.args.get("tab", "login")
    if request.method == "POST":
        action = request.form.get("action")
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        db = get_db()

        if action == "register":
            active = "register"
            name = request.form.get("name", "").strip()[:120]
            phone = request.form.get("phone", "").strip()[:40]
            if not name or not EMAIL_RE.match(email) or len(password) < 8:
                flash_t("err_register_required", "error")
            elif db.execute("SELECT 1 FROM patients WHERE email = ?", (email,)).fetchone():
                flash_t("err_exists", "error")
                active = "login"
            else:
                cur = db.execute(
                    "INSERT INTO patients (name, email, phone, password_hash) VALUES (?,?,?,?)",
                    (name, email, phone, generate_password_hash(password)),
                )
                # Link earlier bookings made with the same email.
                db.execute(
                    "UPDATE appointments SET patient_id = ? WHERE patient_email = ? AND patient_id IS NULL",
                    (cur.lastrowid, email),
                )
                db.commit()
                login_user(User(cur.lastrowid, email, name))
                flash_t("ok_registered")
                return redirect(url_for("patient_dashboard"))

        elif action == "login":
            key = f"patient:{request.remote_addr}"
            if too_many_attempts(key):
                flash_t("err_too_many", "error")
            else:
                row = db.execute("SELECT * FROM patients WHERE email = ?", (email,)).fetchone()
                if row and check_password_hash(row["password_hash"], password):
                    login_user(User(row["id"], row["email"], row["name"]))
                    return redirect(url_for("patient_dashboard"))
                record_attempt(key)
                flash_t("err_login", "error")

    return render_template("patient_login.html", active=active)


@app.route("/patient/dashboard")
@login_required
def patient_dashboard():
    if current_user.is_doctor:
        return redirect(url_for("doctor_dashboard"))
    appointments = get_db().execute(
        """SELECT a.*, sn.notes FROM appointments a
           LEFT JOIN session_notes sn ON a.id = sn.appointment_id
           WHERE a.patient_id = ?
           ORDER BY a.appointment_date DESC, a.appointment_time DESC""",
        (current_user.id,),
    ).fetchall()
    today = today_local().isoformat()
    upcoming = [a for a in appointments if a["status"] == "scheduled" and a["appointment_date"] >= today]
    past = [a for a in appointments if a not in upcoming]
    return render_template(
        "patient_dashboard.html", appointments=appointments, upcoming=upcoming, past=past
    )


@app.route("/patient/logout")
def patient_logout():
    logout_user()
    return redirect(url_for("index"))


# ---------- DOCTOR ----------


@app.route("/doctor/login", methods=["GET", "POST"])
def doctor_login():
    if current_user.is_authenticated and current_user.is_doctor:
        return redirect(url_for("doctor_dashboard"))
    if request.method == "POST":
        key = f"doctor:{request.remote_addr}"
        password = request.form.get("password", "")
        if too_many_attempts(key, limit=5):
            flash_t("err_too_many", "error")
        elif DOCTOR_PASSWORD and hmac.compare_digest(password, DOCTOR_PASSWORD):
            login_user(doctor_user())
            return redirect(url_for("doctor_dashboard"))
        else:
            record_attempt(key)
            flash_t("err_doctor_pw", "error")
    return render_template("doctor_login.html")


@app.route("/doctor/dashboard")
@doctor_required
def doctor_dashboard():
    view = request.args.get("view", "active")
    where = {
        "active": "a.status = 'scheduled'",
        "completed": "a.status = 'completed'",
        "cancelled": "a.status = 'cancelled'",
    }.get(view, "1=1")
    order = "ASC" if view == "active" else "DESC"
    db = get_db()
    appointments = db.execute(
        f"""SELECT a.*, p.name AS patient_registered_name, sn.notes
            FROM appointments a
            LEFT JOIN patients p ON a.patient_id = p.id
            LEFT JOIN session_notes sn ON a.id = sn.appointment_id
            WHERE {where}
            ORDER BY a.appointment_date {order}, a.appointment_time {order}"""
    ).fetchall()
    patients = db.execute(
        """SELECT p.*, COUNT(a.id) AS sessions FROM patients p
           LEFT JOIN appointments a ON a.patient_id = p.id
           GROUP BY p.id ORDER BY p.created_at DESC"""
    ).fetchall()
    today = today_local().isoformat()
    stats = db.execute(
        """SELECT
             SUM(status = 'scheduled' AND appointment_date >= ?) AS upcoming,
             SUM(status = 'scheduled' AND appointment_date = ?) AS today,
             SUM(status = 'completed') AS completed
           FROM appointments""",
        (today, today),
    ).fetchone()
    return render_template(
        "doctor_dashboard.html",
        appointments=appointments,
        patients=patients,
        stats=stats,
        view=view,
        today=today,
    )


@app.route("/doctor/appointment/<int:appointment_id>/status", methods=["POST"])
@doctor_required
def update_appointment_status(appointment_id):
    status = request.form.get("status")
    if status in STATUSES:
        db = get_db()
        db.execute("UPDATE appointments SET status = ? WHERE id = ?", (status, appointment_id))
        db.commit()
        if status in ("cancelled", "completed"):
            bot.notify_patient_status(appointment_id, status)
        flash_t("ok_status")
    return redirect(safe_next())


@app.route("/doctor/appointment/<int:appointment_id>/confirm", methods=["POST"])
@doctor_required
def confirm_appointment(appointment_id):
    db = get_db()
    db.execute("UPDATE appointments SET confirmed = 1 WHERE id = ?", (appointment_id,))
    db.commit()
    bot.notify_patient_status(appointment_id, "confirmed")
    flash_t("ok_status")
    return redirect(safe_next())


@app.route("/doctor/add-note/<int:appointment_id>", methods=["POST"])
@doctor_required
def add_note(appointment_id):
    notes = request.form.get("notes", "").strip()
    back = safe_next()
    if not notes:
        flash_t("err_notes_empty", "error")
        return redirect(back)
    db = get_db()
    appt = db.execute("SELECT * FROM appointments WHERE id = ?", (appointment_id,)).fetchone()
    if not appt or not appt["patient_id"]:
        flash_t("err_notes_unregistered", "error")
        return redirect(back)
    if db.execute("SELECT 1 FROM session_notes WHERE appointment_id = ?", (appointment_id,)).fetchone():
        db.execute("UPDATE session_notes SET notes = ? WHERE appointment_id = ?", (notes, appointment_id))
    else:
        db.execute(
            "INSERT INTO session_notes (appointment_id, patient_id, notes) VALUES (?,?,?)",
            (appointment_id, appt["patient_id"], notes),
        )
    db.commit()
    flash_t("ok_notes")
    return redirect(back)


def fetch_youtube_title(link):
    """Ask YouTube for a video's title, so pasting a link is enough."""
    url = "https://www.youtube.com/oembed?format=json&url=" + urllib.parse.quote(link, safe="")
    try:
        with urllib.request.urlopen(url, timeout=6) as resp:
            return (json.loads(resp.read().decode("utf-8")).get("title") or "").strip()[:200]
    except Exception:  # network errors, private videos, bad links
        log.info("Could not fetch a YouTube title for %s", link)
        return ""


@app.route("/doctor/media", methods=["GET", "POST"])
@doctor_required
def manage_media():
    db = get_db()
    if request.method == "POST":
        f = request.form
        media_id = f.get("id")
        media_type = f.get("type", "video").strip().lower()
        if media_type not in CONTENT_TYPES:
            media_type = "video"
        link = f.get("link", "").strip()
        if link and not link.startswith(("http://", "https://")):
            link = "https://" + link
        values = [
            f.get("title_en", "").strip(), f.get("title_uz", "").strip(), f.get("title_ru", "").strip(),
            f.get("description_en", "").strip(), f.get("description_uz", "").strip(),
            f.get("description_ru", "").strip(), link, media_type,
            f.get("duration", "").strip()[:12],
            f.get("published", "").strip() if DATE_RE.match(f.get("published", "").strip()) else "",
        ]
        if not any(values[:3]) and youtube_id(link):
            values[:3] = [fetch_youtube_title(link)] * 3
        if not any(values[:3]):
            flash_t("err_media_title", "error")
            return redirect(url_for("manage_media", media_id=media_id or None))
        # Fill empty titles with whichever language was provided.
        fallback = next(v for v in values[:3] if v)
        values[:3] = [v or fallback for v in values[:3]]
        if media_id:
            db.execute(
                """UPDATE magazines SET title_en=?, title_uz=?, title_ru=?, description_en=?,
                   description_uz=?, description_ru=?, link=?, type=?, duration=?, published=?
                   WHERE id=?""",
                (*values, media_id),
            )
            flash_t("ok_media_updated")
        else:
            db.execute(
                f"INSERT INTO magazines ({', '.join(MEDIA_COLUMNS)}) "
                f"VALUES ({', '.join('?' * len(MEDIA_COLUMNS))})",
                values,
            )
            flash_t("ok_media_added")
        db.commit()
        return redirect(url_for("manage_media"))

    edit_id = request.args.get("media_id")
    edit_item = (
        db.execute("SELECT * FROM magazines WHERE id = ?", (edit_id,)).fetchone() if edit_id else None
    )
    items = db.execute("SELECT * FROM magazines ORDER BY id DESC").fetchall()
    return render_template(
        "doctor_media.html", items=items, edit_item=edit_item, media_types=CONTENT_TYPES
    )


@app.route("/doctor/media/export.json")
@doctor_required
def export_media():
    """Download media.json, articles.json or advice.json, same format as the files in content/."""
    part = request.args.get("part", "media")
    if part not in EXPORT_PARTS:
        part = "media"
    types = EXPORT_PARTS[part]
    rows = get_db().execute(
        f"SELECT * FROM magazines WHERE type IN ({', '.join('?' * len(types))}) ORDER BY id DESC",
        types,
    ).fetchall()
    body = json.dumps([row_to_content(r) for r in rows], ensure_ascii=False, indent=2) + "\n"
    return Response(
        body, mimetype="application/json",
        headers={"Content-Disposition": f"attachment; filename={part}.json"},
    )


@app.route("/doctor/media/<int:media_id>/delete", methods=["POST"])
@doctor_required
def delete_media(media_id):
    db = get_db()
    db.execute("DELETE FROM magazines WHERE id = ?", (media_id,))
    db.commit()
    flash_t("ok_media_deleted")
    return redirect(url_for("manage_media"))


@app.route("/doctor/logout")
def doctor_logout():
    logout_user()
    return redirect(url_for("index"))


# ---------- SEO & ERRORS ----------


@app.route("/robots.txt")
def robots():
    base = SITE_URL or request.url_root.rstrip("/")
    body = f"User-agent: *\nDisallow: /patient/\nDisallow: /doctor/\nSitemap: {base}/sitemap.xml\n"
    return Response(body, mimetype="text/plain")


@app.route("/sitemap.xml")
def sitemap():
    base = SITE_URL or request.url_root.rstrip("/")
    urls = []
    for endpoint in ("index", "about", "appointment", "media", "advice", "exercises"):
        for code in LANGUAGES:
            urls.append(f"<url><loc>{base}{url_for(endpoint)}?lang={code}</loc></url>")
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' + "".join(urls) + "</urlset>"
    )
    return Response(xml, mimetype="application/xml")


@app.route("/healthz")
def healthz():
    return {"ok": True, "bot": bot.status()}


@app.errorhandler(404)
def not_found(e):
    return render_template("404.html"), 404


@app.errorhandler(400)
def bad_request(e):
    flash_t("err_expired", "error")
    return redirect(request.referrer or url_for("index"))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5050)), debug=not IS_PRODUCTION)
