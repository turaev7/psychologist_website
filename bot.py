"""Telegram bot for the practice.

Patients: choose a language, book a session step by step with buttons, see and cancel
their bookings, read about the practice and get contact details.
Therapist: receives every new booking (from the site or the bot) with buttons to
confirm, cancel or mark it completed; can list today's and upcoming sessions.

Runs in webhook mode inside the Flask app: Telegram POSTs updates to /telegram/webhook.
"""

import hashlib
import hmac
import json
import logging
import threading
import urllib.error
import urllib.request
from datetime import timedelta

from flask import Blueprint, abort, request

log = logging.getLogger("practice.bot")
bp = Blueprint("telegram", __name__)

PHONE_DISPLAY = "+998 97 330 56 81"
PHONE_TEL = "+998973305681"
EMAIL = "guliturayeva@psychologist.com"
INSTAGRAM = "https://instagram.com/dr.guli_bekmurodova"
BOOKING_DAYS_AHEAD = 21

# Filled in by setup() from app.py, to avoid a circular import.
D = {}


def clean_token(raw):
    """Forgive common paste mistakes: spaces, quotes, a 'bot' prefix."""
    t = (raw or "").strip().strip("'\"").strip()
    if t.lower().startswith("bot") and ":" in t:
        t = t[3:]
    return t


def setup(**deps):
    """deps: token, admin_chat_ids, doctor_password, base_url, get_db, translations,
    languages, time_slots, session_types, topics, today_local, now_local, create_appointment"""
    deps["token"] = clean_token(deps.get("token"))
    D.update(deps)
    D["status"] = "starting" if deps["token"] else "off: TELEGRAM_BOT_TOKEN is empty"
    D["last_error"] = ""
    D["secret"] = hashlib.sha256(("webhook:" + deps["token"]).encode()).hexdigest()[:48] if deps["token"] else ""
    D["username"] = ""
    D.pop("_boot_pid", None)
    if deps["token"]:
        ensure_started()
    else:
        log.warning("Telegram bot: TELEGRAM_BOT_TOKEN is empty; bot is OFF")


_boot_lock = threading.Lock()


def ensure_started():
    """Connect to Telegram and set the webhook once per process. gunicorn may import
    the app in one process and serve requests from forked workers, where a thread
    started at import time does not exist, so each worker checks on its first request."""
    if not enabled():
        return
    import os
    with _boot_lock:
        if D.get("_boot_pid") == os.getpid():
            return
        D["_boot_pid"] = os.getpid()
        D["status"] = "starting"
    threading.Thread(target=_bootstrap, daemon=True).start()


def status():
    """Safe-to-show bot state for /healthz (never includes the token)."""
    return {"status": D.get("status", "off"), "username": D.get("username", ""),
            "last_error": D.get("last_error", "")}


def enabled():
    return bool(D.get("token"))


def username():
    """Bot @username for links. Looked up lazily in each worker process, because
    gunicorn may fork workers after the startup thread ran in the master."""
    if not D.get("username") and enabled():
        import time
        if time.time() - D.get("_last_lookup", 0) > 60:
            D["_last_lookup"] = time.time()
            threading.Thread(target=_lookup_username, daemon=True).start()
    return D.get("username", "")


def _lookup_username():
    me = api("getMe")
    if isinstance(me, dict):
        D["username"] = me.get("username", "")


# ---------- Telegram API ----------


def api(method, **params):
    if not enabled():
        return None
    data = json.dumps({k: v for k, v in params.items() if v is not None}).encode()
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{D['token']}/{method}",
        data=data,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            body = json.load(resp)
            return body.get("result")
    except urllib.error.HTTPError as exc:
        try:
            detail = json.load(exc).get("description", "")
        except Exception:
            detail = ""
        D["last_error"] = f"{method}: HTTP {exc.code} {detail}".strip()
        log.warning("Telegram %s failed: HTTP %s %s", method, exc.code, detail)
        return None
    except Exception as exc:
        D["last_error"] = f"{method}: {type(exc).__name__}"
        log.warning("Telegram %s failed: %s", method, type(exc).__name__)
        return None


def api_async(method, **params):
    threading.Thread(target=api, args=(method,), kwargs=params, daemon=True).start()


def _bootstrap():
    import os
    import time
    me = None
    for attempt in range(6):  # Telegram can be briefly unreachable while the instance boots
        me = api("getMe")
        if me or "HTTP 401" in D.get("last_error", "") or "HTTP 404" in D.get("last_error", ""):
            break
        time.sleep(5 * (attempt + 1))
    if not me:
        D["status"] = "error: token rejected or Telegram unreachable"
        log.warning("Telegram bot: token rejected or Telegram unreachable; bot is OFF")
        return
    D["username"] = me.get("username", "")
    D["status"] = "connected"
    log.warning("Telegram bot: connected as @%s", D["username"])
    if D.get("base_url"):
        url = D["base_url"].rstrip("/") + "/telegram/webhook"
        # Several workers start at once and set the same webhook; when Telegram
        # rate-limits one of them (HTTP 429), wait and try again.
        hooked = False
        for attempt in range(5):
            if api("setWebhook", url=url, secret_token=D["secret"],
                   allowed_updates=["message", "callback_query"], drop_pending_updates=False):
                hooked = True
                break
            time.sleep(2 * (attempt + 1) + (attempt == 0) * (os.getpid() % 3))
        if hooked:
            D["status"] = "connected, webhook set"
            log.warning("Telegram bot: webhook set to %s", url)
        else:
            D["status"] = "error: could not set webhook"
    else:
        D["status"] = "connected, but no https site URL, so no webhook"
    for code in D["languages"]:
        api("setMyCommands", language_code=code, commands=[
            {"command": "start", "description": tr(code, "tg_cmd_start")},
            {"command": "book", "description": tr(code, "tg_cmd_book")},
            {"command": "mine", "description": tr(code, "tg_cmd_mine")},
            {"command": "language", "description": tr(code, "tg_cmd_lang")},
        ])


# ---------- Helpers ----------


def tr(lang, key, **kw):
    t = D["translations"]
    text = t.get(lang, {}).get(key) or t["en"].get(key) or key
    return text.format(**kw) if kw else text


def db():
    return D["get_db"]()


def user_row(chat_id):
    return db().execute("SELECT * FROM tg_users WHERE chat_id = ?", (chat_id,)).fetchone()


def ensure_user(chat_id, tg_user):
    row = user_row(chat_id)
    if not row:
        lang = "uz"  # everyone starts in Uzbek; "🌐 Til" switches to Russian or English
        db().execute(
            "INSERT INTO tg_users (chat_id, lang, tg_name, state, data) VALUES (?,?,?,?,?)",
            (chat_id, lang, full_name(tg_user), "", "{}"),
        )
        db().commit()
        row = user_row(chat_id)
    return row


def full_name(tg_user):
    tg_user = tg_user or {}
    return " ".join(p for p in (tg_user.get("first_name"), tg_user.get("last_name")) if p).strip()


def set_state(chat_id, state, data=None):
    db().execute(
        "UPDATE tg_users SET state = ?, data = ? WHERE chat_id = ?",
        (state, json.dumps(data or {}, ensure_ascii=False), chat_id),
    )
    db().commit()


def get_data(row):
    try:
        return json.loads(row["data"] or "{}")
    except ValueError:
        return {}


def is_admin(chat_id):
    if str(chat_id) in D["admin_chat_ids"]:
        return True
    row = user_row(chat_id)
    return bool(row and row["is_admin"])


def admin_chats():
    ids = set(D["admin_chat_ids"])
    for r in db().execute("SELECT chat_id FROM tg_users WHERE is_admin = 1"):
        ids.add(str(r["chat_id"]))
    return [i for i in ids if i]


def admin_lang(chat_id):
    row = user_row(int(chat_id)) if str(chat_id).lstrip("-").isdigit() else None
    return (row["lang"] if row and row["lang"] else "uz")


def fmt_day(lang, iso, with_weekday=True):
    from datetime import date as _date
    d = _date.fromisoformat(iso)
    month = tr(lang, "months").split(",")[d.month - 1]
    wd = tr(lang, "weekdays_short").split(",")[d.weekday()]
    return f"{wd}, {d.day} {month}" if with_weekday else f"{d.day} {month} {d.year}"


def kb(rows):
    return {"inline_keyboard": rows}


def btn(text, data):
    return {"text": text, "callback_data": data}


def main_keyboard(lang, admin=False):
    rows = [
        [{"text": tr(lang, "tg_btn_book")}],
        [{"text": tr(lang, "tg_btn_mine")}, {"text": tr(lang, "tg_btn_about")}],
        [{"text": tr(lang, "tg_btn_contact")}, {"text": tr(lang, "tg_btn_lang")}],
    ]
    if admin:
        rows.insert(0, [{"text": tr(lang, "tg_btn_today")}, {"text": tr(lang, "tg_btn_upcoming")}])
    return {"keyboard": rows, "resize_keyboard": True, "is_persistent": True}


def send(chat_id, text, markup=None):
    return api("sendMessage", chat_id=chat_id, text=text, reply_markup=markup,
               parse_mode="HTML", disable_web_page_preview=True)


def edit(chat_id, message_id, text, markup=None):
    res = api("editMessageText", chat_id=chat_id, message_id=message_id, text=text,
              reply_markup=markup, parse_mode="HTML", disable_web_page_preview=True)
    if res is None:  # message too old or identical: just send a new one
        send(chat_id, text, markup)


def esc(s):
    return (str(s or "")).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def menu_labels(key):
    return {tr(code, key) for code in D["languages"]}


# ---------- Booking helpers ----------


def free_slots(day_iso):
    taken = {
        r["appointment_time"]
        for r in db().execute(
            "SELECT appointment_time FROM appointments WHERE appointment_date = ? AND status != 'cancelled'",
            (day_iso,),
        )
    }
    slots = [s for s in D["time_slots"] if s not in taken]
    if day_iso == D["today_local"]().isoformat():
        now = D["now_local"]().strftime("%H:%M")
        slots = [s for s in slots if s > now]
    return slots


def bookable_days():
    days, d = [], D["today_local"]()
    for _ in range(BOOKING_DAYS_AHEAD):
        if d.weekday() < 5 and free_slots(d.isoformat()):
            days.append(d.isoformat())
        d += timedelta(days=1)
    return days[:10]


def label_for(lang, field, value):
    if not value:
        return "—"
    prefix = "appointment_session_type_" if field == "format" else "appointment_topic_"
    return tr(lang, prefix + value)


# ---------- Screens ----------


def show_language_picker(chat_id, message_id=None):
    markup = kb([[btn("O‘zbekcha", "lang:uz"), btn("Русский", "lang:ru"), btn("English", "lang:en")]])
    text = tr("uz", "tg_choose_lang")
    if message_id:
        edit(chat_id, message_id, text, markup)
    else:
        send(chat_id, text, markup)


def show_welcome(chat_id, lang):
    admin = is_admin(chat_id)
    send(chat_id, tr(lang, "tg_welcome"), main_keyboard(lang, admin))
    send(chat_id, tr(lang, "tg_welcome_hint"), kb([[btn(tr(lang, "tg_btn_book"), "m:book")]]))


def show_dates(chat_id, lang, message_id=None):
    days = bookable_days()
    if not days:
        set_state(chat_id, "")
        return send(chat_id, tr(lang, "tg_no_dates", phone=PHONE_DISPLAY))
    rows, row = [], []
    for day in days:
        row.append(btn(fmt_day(lang, day), "d:" + day))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([btn(tr(lang, "tg_cancel_flow"), "x")])
    set_state(chat_id, "book_date", {})
    text = tr(lang, "tg_pick_date")
    edit(chat_id, message_id, text, kb(rows)) if message_id else send(chat_id, text, kb(rows))


def show_times(chat_id, lang, message_id, data):
    slots = free_slots(data["date"])
    if not slots:
        return show_dates(chat_id, lang, message_id)
    rows = [[btn(s, "t:" + s) for s in slots[i:i + 4]] for i in range(0, len(slots), 4)]
    rows.append([btn(tr(lang, "tg_back"), "back:date"), btn(tr(lang, "tg_cancel_flow"), "x")])
    set_state(chat_id, "book_time", data)
    edit(chat_id, message_id, tr(lang, "tg_pick_time", day=fmt_day(lang, data["date"])), kb(rows))


def show_formats(chat_id, lang, message_id, data):
    rows = [[btn(tr(lang, "appointment_session_type_" + s), "f:" + s)] for s in D["session_types"]]
    rows.append([btn(tr(lang, "tg_back"), "back:time"), btn(tr(lang, "tg_cancel_flow"), "x")])
    set_state(chat_id, "book_format", data)
    edit(chat_id, message_id, tr(lang, "tg_pick_format"), kb(rows))


def show_topics(chat_id, lang, message_id, data):
    rows = [[btn(tr(lang, "appointment_topic_" + s), "p:" + s)] for s in D["topics"]]
    rows.append([btn(tr(lang, "tg_skip"), "p:-")])
    rows.append([btn(tr(lang, "tg_back"), "back:format"), btn(tr(lang, "tg_cancel_flow"), "x")])
    set_state(chat_id, "book_topic", data)
    edit(chat_id, message_id, tr(lang, "tg_pick_topic"), kb(rows))


def ask_name(chat_id, lang, data, message_id=None):
    row = user_row(chat_id)
    suggestions = []
    for candidate in (row["name"], row["tg_name"]):
        if candidate and candidate not in suggestions:
            suggestions.append(candidate)
    rows = [[btn(tr(lang, "tg_use_name", name=n[:40]), "n:%d" % i)] for i, n in enumerate(suggestions)]
    rows.append([btn(tr(lang, "tg_cancel_flow"), "x")])
    data["name_options"] = suggestions
    set_state(chat_id, "book_name", data)
    text = tr(lang, "tg_ask_name")
    edit(chat_id, message_id, text, kb(rows)) if message_id else send(chat_id, text, kb(rows))


def ask_phone(chat_id, lang, data):
    row = user_row(chat_id)
    set_state(chat_id, "book_phone", data)
    keyboard = [[{"text": tr(lang, "tg_share_phone"), "request_contact": True}]]
    if row["phone"]:
        keyboard.insert(0, [{"text": row["phone"]}])
    keyboard.append([{"text": tr(lang, "tg_cancel_flow")}])
    send(chat_id, tr(lang, "tg_ask_phone"),
         {"keyboard": keyboard, "resize_keyboard": True, "one_time_keyboard": True})


def ask_message(chat_id, lang, data):
    set_state(chat_id, "book_msg", data)
    send(chat_id, tr(lang, "tg_got_phone"), main_keyboard(lang, is_admin(chat_id)))
    send(chat_id, tr(lang, "tg_ask_msg"), kb([[btn(tr(lang, "tg_skip"), "msg:-")], [btn(tr(lang, "tg_cancel_flow"), "x")]]))


def show_summary(chat_id, lang, data, message_id=None):
    set_state(chat_id, "book_confirm", data)
    msg = ("\n📝 " + esc(data["message"])) if data.get("message") else ""
    text = tr(
        lang, "tg_summary",
        day=fmt_day(lang, data["date"]), time=data["time"],
        format=label_for(lang, "format", data.get("format")),
        topic=label_for(lang, "topic", data.get("topic")),
        name=esc(data["name"]), phone=esc(data["phone"]), message=msg,
    )
    markup = kb([[btn(tr(lang, "tg_confirm"), "ok")], [btn(tr(lang, "tg_back"), "back:date"), btn(tr(lang, "tg_cancel_flow"), "x")]])
    edit(chat_id, message_id, text, markup) if message_id else send(chat_id, text, markup)


def finish_booking(chat_id, lang, message_id, data):
    if data["time"] not in free_slots(data["date"]):
        send(chat_id, tr(lang, "tg_slot_gone"))
        return show_dates(chat_id, lang)
    D["create_appointment"](
        name=data["name"], email="", phone=data["phone"], day=data["date"], slot=data["time"],
        session_type=data.get("format"), topic=data.get("topic"), message=data.get("message", ""),
        lang=lang, telegram_chat_id=chat_id, source="telegram",
    )
    db().execute("UPDATE tg_users SET name = ?, phone = ? WHERE chat_id = ?", (data["name"], data["phone"], chat_id))
    db().commit()
    set_state(chat_id, "")
    edit(chat_id, message_id, tr(lang, "tg_sent", day=fmt_day(lang, data["date"]), time=data["time"]))


def show_mine(chat_id, lang):
    today = D["today_local"]().isoformat()
    rows = db().execute(
        """SELECT * FROM appointments WHERE telegram_chat_id = ? AND appointment_date >= ?
           ORDER BY appointment_date, appointment_time""",
        (chat_id, (D["today_local"]() - timedelta(days=60)).isoformat()),
    ).fetchall()
    if not rows:
        return send(chat_id, tr(lang, "tg_mine_empty"), kb([[btn(tr(lang, "tg_btn_book"), "m:book")]]))
    lines, buttons = [tr(lang, "tg_mine_title"), ""], []
    for a in rows:
        status = a["status"] or "scheduled"
        label = tr(lang, "status_" + status)
        if status == "scheduled" and a["confirmed"]:
            label = tr(lang, "tg_confirmed_label")
        icon = {"scheduled": "🕓", "completed": "✔️", "cancelled": "✖️"}.get(status, "•")
        if status == "scheduled" and a["confirmed"]:
            icon = "✅"
        lines.append(f"{icon} {fmt_day(lang, a['appointment_date'])}, {a['appointment_time']} ({label})")
        if status == "scheduled" and a["appointment_date"] >= today:
            buttons.append([btn(tr(lang, "tg_cancel_appt", day=fmt_day(lang, a["appointment_date"]), time=a["appointment_time"]), "c:%d" % a["id"])])
    buttons.append([btn(tr(lang, "tg_btn_book"), "m:book")])
    send(chat_id, "\n".join(lines), kb(buttons))


def show_about(chat_id, lang):
    site = D.get("base_url") or ""
    text = (
        f"<b>{esc(tr(lang, 'site_name'))}</b>\n{esc(tr(lang, 'about_section_credentials'))}\n\n"
        f"{esc(tr(lang, 'hero_subtitle'))}\n\n{esc(tr(lang, 'about_body_paragraph1'))}"
    )
    markup = kb([[{"text": tr(lang, "tg_btn_site"), "url": site + "/about?lang=" + lang}]]) if site.startswith("https") else None
    send(chat_id, text, markup)


def show_contact(chat_id, lang):
    text = (
        f"📞 {PHONE_DISPLAY}\n📧 {EMAIL}\n📷 instagram.com/dr.guli_bekmurodova\n\n"
        f"🕘 {esc(tr(lang, 'appointment_info_availability_text'))}\n"
        f"📍 {esc(tr(lang, 'appointment_info_location_text'))}\n\n"
        f"<i>{esc(tr(lang, 'footer_emergency'))}</i>"
    )
    rows = [[{"text": "Instagram", "url": INSTAGRAM}]]
    site = D.get("base_url") or ""
    if site.startswith("https"):
        rows.append([{"text": tr(lang, "tg_btn_site"), "url": site + "/?lang=" + lang}])
    send(chat_id, text, kb(rows))


# ---------- Therapist side ----------


def admin_buttons(lang, appt_id, status, confirmed):
    if status == "scheduled":
        row = [btn(tr(lang, "tg_adm_done"), "a:done:%d" % appt_id), btn(tr(lang, "tg_adm_cancel"), "a:cancel:%d" % appt_id)]
        rows = [row]
        if not confirmed:
            rows.insert(0, [btn(tr(lang, "tg_adm_confirm"), "a:conf:%d" % appt_id)])
        return kb(rows)
    return kb([[btn(tr(lang, "doc_restore"), "a:restore:%d" % appt_id)]])


def appointment_text(lang, a, title_key=None):
    email = f"\n📧 {esc(a['patient_email'])}" if a["patient_email"] else ""
    msg = f"\n📝 {esc(a['message'])}" if a["message"] else ""
    status = a["status"] or "scheduled"
    status_label = tr(lang, "tg_confirmed_label") if status == "scheduled" and a["confirmed"] else tr(lang, "status_" + status)
    head = tr(lang, title_key, source=tr(lang, "tg_src_" + (a["source"] or "site"))) + "\n\n" if title_key else ""
    return head + tr(
        lang, "tg_appt_card",
        day=fmt_day(lang, a["appointment_date"]), time=a["appointment_time"],
        name=esc(a["patient_name"]), phone=esc(a["patient_phone"]), email=email,
        format=label_for(lang, "format", a["session_type"]),
        topic=label_for(lang, "topic", a["topic"]), message=msg, status=status_label,
    )


def notify_new_booking(appt_id):
    """Called after any booking is created (website or bot)."""
    if not enabled():
        return
    a = db().execute("SELECT * FROM appointments WHERE id = ?", (appt_id,)).fetchone()
    for chat in admin_chats():
        lang = admin_lang(chat)
        api_async("sendMessage", chat_id=chat, text=appointment_text(lang, a, "tg_new_booking"),
                  parse_mode="HTML", reply_markup=admin_buttons(lang, a["id"], a["status"], a["confirmed"]))


def notify_patient_status(appt_id, event):
    """event: confirmed | cancelled | completed. Tells a Telegram patient what changed."""
    if not enabled():
        return
    a = db().execute("SELECT * FROM appointments WHERE id = ?", (appt_id,)).fetchone()
    if not a or not a["telegram_chat_id"]:
        return
    row = user_row(a["telegram_chat_id"])
    lang = (row["lang"] if row and row["lang"] else a["language"]) or "uz"
    text = tr(lang, "tg_status_" + event, day=fmt_day(lang, a["appointment_date"]),
              time=a["appointment_time"], phone=PHONE_DISPLAY)
    markup = kb([[btn(tr(lang, "tg_btn_book"), "m:book")]]) if event == "cancelled" else None
    api_async("sendMessage", chat_id=a["telegram_chat_id"], text=text, reply_markup=markup)


def admin_list(chat_id, lang, which):
    today = D["today_local"]().isoformat()
    if which == "today":
        rows = db().execute(
            "SELECT * FROM appointments WHERE appointment_date = ? AND status != 'cancelled' ORDER BY appointment_time",
            (today,)).fetchall()
    else:
        rows = db().execute(
            """SELECT * FROM appointments WHERE appointment_date >= ? AND status = 'scheduled'
               ORDER BY appointment_date, appointment_time LIMIT 15""", (today,)).fetchall()
    if not rows:
        return send(chat_id, tr(lang, "tg_adm_none"))
    for a in rows:
        send(chat_id, appointment_text(lang, a), admin_buttons(lang, a["id"], a["status"], a["confirmed"]))


def admin_action(chat_id, lang, message_id, action, appt_id):
    a = db().execute("SELECT * FROM appointments WHERE id = ?", (appt_id,)).fetchone()
    if not a:
        return
    if action == "conf":
        db().execute("UPDATE appointments SET confirmed = 1 WHERE id = ?", (appt_id,))
        event = "confirmed"
    elif action == "cancel":
        db().execute("UPDATE appointments SET status = 'cancelled' WHERE id = ?", (appt_id,))
        event = "cancelled"
    elif action == "done":
        db().execute("UPDATE appointments SET status = 'completed' WHERE id = ?", (appt_id,))
        event = "completed"
    else:  # restore
        db().execute("UPDATE appointments SET status = 'scheduled' WHERE id = ?", (appt_id,))
        event = None
    db().commit()
    if event:
        notify_patient_status(appt_id, event)
    a = db().execute("SELECT * FROM appointments WHERE id = ?", (appt_id,)).fetchone()
    edit(chat_id, message_id, appointment_text(lang, a), admin_buttons(lang, a["id"], a["status"], a["confirmed"]))


# ---------- Update handling ----------


def handle_message(msg):
    chat = msg.get("chat", {})
    if chat.get("type") != "private":
        return
    chat_id = chat["id"]
    row = ensure_user(chat_id, msg.get("from"))
    lang = row["lang"]
    text = (msg.get("text") or "").strip()
    state = row["state"] or ""
    data = get_data(row)

    if text.startswith("/start"):
        set_state(chat_id, "")
        if not lang:
            return show_language_picker(chat_id)
        return show_welcome(chat_id, lang)
    if not lang:
        return show_language_picker(chat_id)
    if text == "/language" or text in menu_labels("tg_btn_lang"):
        return show_language_picker(chat_id)
    if text == "/admin":
        set_state(chat_id, "admin_pw")
        return send(chat_id, tr(lang, "tg_admin_ask"))

    if state == "admin_pw" and text:
        api("deleteMessage", chat_id=chat_id, message_id=msg["message_id"])
        set_state(chat_id, "")
        if D["doctor_password"] and hmac.compare_digest(text, D["doctor_password"]):
            db().execute("UPDATE tg_users SET is_admin = 1 WHERE chat_id = ?", (chat_id,))
            db().commit()
            return send(chat_id, tr(lang, "tg_admin_ok", chat_id=chat_id), main_keyboard(lang, True))
        return send(chat_id, tr(lang, "tg_admin_bad"))

    # Main menu buttons work from any state and reset an unfinished booking.
    if text == "/book" or text in menu_labels("tg_btn_book"):
        return show_dates(chat_id, lang)
    if text == "/mine" or text in menu_labels("tg_btn_mine"):
        set_state(chat_id, "")
        return show_mine(chat_id, lang)
    if text in menu_labels("tg_btn_about"):
        return show_about(chat_id, lang)
    if text in menu_labels("tg_btn_contact"):
        return show_contact(chat_id, lang)
    if is_admin(chat_id) and text in menu_labels("tg_btn_today"):
        return admin_list(chat_id, lang, "today")
    if is_admin(chat_id) and text in menu_labels("tg_btn_upcoming"):
        return admin_list(chat_id, lang, "upcoming")
    if text in menu_labels("tg_cancel_flow"):
        set_state(chat_id, "")
        return send(chat_id, tr(lang, "tg_flow_cancelled"), main_keyboard(lang, is_admin(chat_id)))

    if state == "book_name" and text:
        data["name"] = text[:120]
        return ask_phone(chat_id, lang, data)
    if state == "book_phone":
        phone = (msg.get("contact") or {}).get("phone_number") or text
        digits = "".join(ch for ch in phone if ch.isdigit())
        if len(digits) < 7:
            return send(chat_id, tr(lang, "tg_bad_phone"))
        data["phone"] = ("+" + digits) if phone.strip().startswith("+") or msg.get("contact") else phone.strip()
        return ask_message(chat_id, lang, data)
    if state == "book_msg" and text:
        data["message"] = text[:2000]
        return show_summary(chat_id, lang, data)

    send(chat_id, tr(lang, "tg_unknown"), main_keyboard(lang, is_admin(chat_id)))


def handle_callback(cq):
    msg = cq.get("message") or {}
    chat_id = msg.get("chat", {}).get("id")
    message_id = msg.get("message_id")
    payload = cq.get("data", "")
    api_async("answerCallbackQuery", callback_query_id=cq["id"])
    if not chat_id:
        return
    row = ensure_user(chat_id, cq.get("from"))
    lang = row["lang"] or "uz"
    data = get_data(row)
    state = row["state"] or ""

    if payload.startswith("lang:"):
        new = payload[5:]
        if new in D["languages"]:
            first_time = not row["lang"]
            db().execute("UPDATE tg_users SET lang = ? WHERE chat_id = ?", (new, chat_id))
            db().commit()
            edit(chat_id, message_id, tr(new, "tg_lang_set"))
            if first_time:
                return show_welcome(chat_id, new)
            return send(chat_id, tr(new, "tg_menu_updated"), main_keyboard(new, is_admin(chat_id)))
        return

    if payload == "m:book":
        return show_dates(chat_id, lang)
    if payload == "x":
        set_state(chat_id, "")
        return edit(chat_id, message_id, tr(lang, "tg_flow_cancelled"))

    if payload.startswith("a:") and is_admin(chat_id):
        _, action, appt_id = payload.split(":")
        return admin_action(chat_id, lang, message_id, action, int(appt_id))

    if payload.startswith("c:"):
        appt_id = int(payload[2:])
        a = db().execute("SELECT * FROM appointments WHERE id = ? AND telegram_chat_id = ?", (appt_id, chat_id)).fetchone()
        if a and a["status"] == "scheduled":
            day, time_ = fmt_day(lang, a["appointment_date"]), a["appointment_time"]
            return send(chat_id, tr(lang, "tg_cancel_sure", day=day, time=time_),
                        kb([[btn(tr(lang, "tg_yes_cancel"), "cy:%d" % appt_id), btn(tr(lang, "tg_keep"), "ck")]]))
        return
    if payload == "ck":
        return edit(chat_id, message_id, tr(lang, "tg_kept"))
    if payload.startswith("cy:"):
        appt_id = int(payload[3:])
        a = db().execute("SELECT * FROM appointments WHERE id = ? AND telegram_chat_id = ?", (appt_id, chat_id)).fetchone()
        if a and a["status"] == "scheduled":
            db().execute("UPDATE appointments SET status = 'cancelled' WHERE id = ?", (appt_id,))
            db().commit()
            edit(chat_id, message_id, tr(lang, "tg_cancelled_ok", day=fmt_day(lang, a["appointment_date"]), time=a["appointment_time"]))
            for admin in admin_chats():
                al = admin_lang(admin)
                a2 = db().execute("SELECT * FROM appointments WHERE id = ?", (appt_id,)).fetchone()
                api_async("sendMessage", chat_id=admin, parse_mode="HTML",
                          text=appointment_text(al, a2, "tg_patient_cancelled"))
        return

    # Booking steps
    if payload.startswith("d:") and state.startswith("book"):
        data = {"date": payload[2:]}
        return show_times(chat_id, lang, message_id, data)
    if payload.startswith("t:") and state == "book_time":
        if payload[2:] not in free_slots(data.get("date", "")):
            send(chat_id, tr(lang, "tg_slot_gone"))
            return show_times(chat_id, lang, message_id, data)
        data["time"] = payload[2:]
        return show_formats(chat_id, lang, message_id, data)
    if payload.startswith("f:") and state == "book_format":
        data["format"] = payload[2:] if payload[2:] in D["session_types"] else None
        return show_topics(chat_id, lang, message_id, data)
    if payload.startswith("p:") and state == "book_topic":
        data["topic"] = payload[2:] if payload[2:] in D["topics"] else None
        return ask_name(chat_id, lang, data, message_id)
    if payload.startswith("n:") and state == "book_name":
        options = data.get("name_options", [])
        idx = int(payload[2:])
        if idx < len(options):
            data["name"] = options[idx]
            edit(chat_id, message_id, "👤 " + esc(data["name"]))
            return ask_phone(chat_id, lang, data)
        return
    if payload == "msg:-" and state == "book_msg":
        data["message"] = ""
        return show_summary(chat_id, lang, data, message_id)
    if payload == "ok" and state == "book_confirm":
        return finish_booking(chat_id, lang, message_id, data)
    if payload.startswith("back:") and state.startswith("book"):
        step = payload[5:]
        if step == "date":
            return show_dates(chat_id, lang, message_id)
        if step == "time":
            return show_times(chat_id, lang, message_id, data)
        if step == "format":
            return show_formats(chat_id, lang, message_id, data)
    # Stale button (e.g. pressed after the server restarted): restart gently.
    if payload[:2] in ("d:", "t:", "f:", "p:", "n:") or payload in ("ok", "msg:-") or payload.startswith("back:"):
        send(chat_id, tr(lang, "tg_expired"), main_keyboard(lang, is_admin(chat_id)))


def handle_update(update):
    try:
        if "message" in update:
            handle_message(update["message"])
        elif "callback_query" in update:
            handle_callback(update["callback_query"])
    except Exception:
        log.exception("Failed to handle Telegram update")


@bp.route("/telegram/webhook", methods=["POST"])
def webhook():
    if not enabled():
        abort(404)
    header = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if not hmac.compare_digest(header, D["secret"]):
        abort(403)
    handle_update(request.get_json(silent=True) or {})
    return {"ok": True}
