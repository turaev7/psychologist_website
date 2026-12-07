"""Simulated Telegram conversations (no network): python tests/test_bot.py"""
import os, sys, tempfile

os.environ["DATABASE_PATH"] = os.path.join(tempfile.mkdtemp(), "bot.db")
os.environ["DOCTOR_PASSWORD"] = "test-doctor-pw"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as appmod  # noqa: E402
import bot  # noqa: E402

SENT = []


def fake_api(method, **params):
    SENT.append((method, params))
    if method in ("sendMessage", "editMessageText"):
        return {"message_id": len(SENT)}
    return True


bot._bootstrap = lambda: None
bot.api = fake_api
bot.api_async = fake_api
bot.D.update(token="TEST", secret="s3cret", admin_chat_ids=set(), doctor_password="test-doctor-pw")
client = appmod.app.test_client()
PATIENT, DOCTOR = 111, 999
_uid = [0]


def post(update):
    _uid[0] += 1
    update["update_id"] = _uid[0]
    r = client.post("/telegram/webhook", json=update, headers={"X-Telegram-Bot-Api-Secret-Token": "s3cret"})
    assert r.status_code == 200, r.status_code


def text(chat, t, contact=None):
    m = {"message_id": 1, "chat": {"id": chat, "type": "private"},
         "from": {"id": chat, "first_name": "Aziza", "language_code": "ru"}, "text": t}
    if contact:
        m.pop("text"); m["contact"] = {"phone_number": contact}
    post({"message": m})


def press(chat, data):
    post({"callback_query": {"id": "cb", "data": data, "from": {"id": chat},
                             "message": {"message_id": 5, "chat": {"id": chat, "type": "private"}}}})


def last_text(chat=None):
    for method, p in reversed(SENT):
        if method in ("sendMessage", "editMessageText") and (chat is None or p["chat_id"] == chat):
            return p["text"]


def buttons(chat):
    for method, p in reversed(SENT):
        if method in ("sendMessage", "editMessageText") and p["chat_id"] == chat and p.get("reply_markup", {}) and "inline_keyboard" in p["reply_markup"]:
            return [b["callback_data"] for row in p["reply_markup"]["inline_keyboard"] for b in row if "callback_data" in b]
    return []


def test_rejects_bad_secret():
    r = client.post("/telegram/webhook", json={}, headers={"X-Telegram-Bot-Api-Secret-Token": "nope"})
    assert r.status_code == 403


def test_full_flow():
    # Doctor registers as admin; the password message is deleted.
    text(DOCTOR, "/start")
    text(DOCTOR, "/admin")
    text(DOCTOR, "test-doctor-pw")
    assert any(m == "deleteMessage" for m, _ in SENT)
    assert "Chat ID" in last_text(DOCTOR)

    # Patient: starts in Uzbek even with a Russian Telegram app, then switches to Russian.
    text(PATIENT, "/start")
    assert "Assalomu alaykum" in "".join(p["text"] for m, p in SENT if m == "sendMessage" and p["chat_id"] == PATIENT)
    text(PATIENT, "🌐 Til")
    press(PATIENT, "lang:ru")
    assert "русском" in last_text(PATIENT)
    text(PATIENT, "📅 Записаться")
    day = [b for b in buttons(PATIENT) if b.startswith("d:")][0]
    press(PATIENT, day)
    slot = [b for b in buttons(PATIENT) if b.startswith("t:")][0]
    press(PATIENT, slot)
    press(PATIENT, "f:online")
    press(PATIENT, "p:anxiety")
    press(PATIENT, "n:0")                      # use Telegram name
    text(PATIENT, None, contact="998901234567")  # share contact
    press(PATIENT, "msg:-")
    assert "Проверьте запрос" in last_text(PATIENT)
    press(PATIENT, "ok")
    assert "отправлен" in last_text(PATIENT)

    db = appmod.sqlite3.connect(os.environ["DATABASE_PATH"]); db.row_factory = appmod.sqlite3.Row
    a = db.execute("SELECT * FROM appointments").fetchone()
    assert a["patient_name"] == "Aziza" and a["patient_phone"] == "+998901234567"
    assert a["source"] == "telegram" and a["telegram_chat_id"] == PATIENT and a["topic"] == "anxiety"

    # Doctor got the alert in Uzbek with buttons, and confirms.
    alert = [p for m, p in SENT if m == "sendMessage" and p["chat_id"] == str(DOCTOR) and "Yangi" in p["text"]]
    assert alert, "doctor alert missing"
    press(DOCTOR, "a:conf:%d" % a["id"])
    assert "tasdiqladi" not in last_text(DOCTOR)
    assert "подтвердила" in last_text(PATIENT)

    # Patient sees it in "My bookings" and cancels.
    text(PATIENT, "🗂 Мои записи")
    assert "подтверждена" in last_text(PATIENT)
    press(PATIENT, "c:%d" % a["id"])
    press(PATIENT, "cy:%d" % a["id"])
    assert "отменена" in last_text(PATIENT)
    assert db.execute("SELECT status FROM appointments").fetchone()[0] == "cancelled"
    assert any("Bemor bekor qildi" in p["text"] for m, p in SENT if m == "sendMessage" and p["chat_id"] == str(DOCTOR))

    # Language switch and doctor list buttons
    text(PATIENT, "🌐 Язык"); press(PATIENT, "lang:en")
    text(PATIENT, "🗂 My bookings")
    assert "Your bookings" in last_text(PATIENT)
    text(DOCTOR, "🗓 Kelgusi")
    assert last_text(DOCTOR)


def test_website_booking_notifies_doctor():
    import re
    from datetime import timedelta
    d = appmod.today_local() + timedelta(days=1)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    html = client.get("/appointment").get_data(as_text=True)
    tok = re.search(r'name="_csrf" value="([^"]+)"', html).group(1)
    n = len(SENT)
    r = client.post("/appointment", data={"_csrf": tok, "name": "Site Person", "email": "s@x.uz",
                                          "phone": "+998900000000", "date": d.isoformat(), "time": "16:00"})
    assert r.status_code == 302
    assert any("Site Person" in p["text"] for m, p in SENT[n:] if m == "sendMessage")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn(); print("ok", name)
