"""Smoke tests: run with  python -m pytest tests  (or python tests/test_app.py)."""
import os, re, sys, tempfile
from datetime import date, timedelta

os.environ["DATABASE_PATH"] = os.path.join(tempfile.mkdtemp(), "test.db")
os.environ["DOCTOR_PASSWORD"] = "test-doctor-pw"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as appmod  # noqa: E402

appmod.DOCTOR_PASSWORD = "test-doctor-pw"
app = appmod.app


def csrf(client, path):
    html = client.get(path).get_data(as_text=True)
    return re.search(r'name="_csrf" value="([^"]+)"', html).group(1)


def next_weekday():
    d = date.today() + timedelta(days=1)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d.isoformat()


def test_public_pages_all_languages():
    c = app.test_client()
    for lang in ("uz", "ru", "en"):
        for path in ("/", "/about", "/appointment", "/media", "/patient/login", "/doctor/login"):
            r = c.get(f"{path}?lang={lang}")
            assert r.status_code == 200, (path, lang)
            body = r.get_data(as_text=True)
            # No untranslated keys should leak into pages.
            leaked = re.findall(r">\s*([a-z]+_[a-z0-9_]+)\s*<", body)
            assert not leaked, (path, lang, leaked)
    assert c.get("/nope").status_code == 404
    assert c.get("/robots.txt").status_code == 200
    assert b"<urlset" in c.get("/sitemap.xml").data


def test_booking_flow_and_validation():
    c = app.test_client()
    tok = csrf(c, "/appointment")
    day = next_weekday()
    # missing CSRF -> rejected
    r = c.post("/appointment", data={"name": "A"})
    assert r.status_code == 302
    # past date
    r = c.post("/appointment", data={"_csrf": tok, "name": "Ann", "email": "ann@x.uz", "phone": "+998901112233",
                                     "date": "2020-01-06", "time": "10:00"})
    assert r.status_code == 400
    # valid
    r = c.post("/appointment", data={"_csrf": tok, "name": "Ann", "email": "ann@x.uz", "phone": "+998901112233",
                                     "date": day, "time": "10:00", "session_type": "online", "topic": "anxiety",
                                     "message": "Hello"})
    assert r.status_code == 302 and "/appointment/thanks" in r.headers["Location"]
    # same slot is now taken
    assert "10:00" in c.get(f"/appointment/taken?date={day}").json["taken"]
    r = c.post("/appointment", data={"_csrf": tok, "name": "Bob", "email": "bob@x.uz", "phone": "1",
                                     "date": day, "time": "10:00"})
    assert r.status_code == 400


def test_register_links_earlier_booking_and_doctor_notes():
    c = app.test_client()
    tok = csrf(c, "/patient/login")
    r = c.post("/patient/login", data={"_csrf": tok, "action": "register", "name": "Ann",
                                       "email": "ann@x.uz", "password": "longenough"})
    assert r.status_code == 302
    dash = c.get("/patient/dashboard").get_data(as_text=True)
    assert "Ann" in dash and "10:00" in dash

    d = app.test_client()
    tok = csrf(d, "/doctor/login")
    assert d.post("/doctor/login", data={"_csrf": tok, "password": "wrong"}).status_code == 200
    r = d.post("/doctor/login", data={"_csrf": tok, "password": "test-doctor-pw"})
    assert r.status_code == 302
    html = d.get("/doctor/dashboard").get_data(as_text=True)
    assert "Hello" in html
    appt_id = re.search(r"/doctor/add-note/(\d+)", html).group(1)
    d.post(f"/doctor/add-note/{appt_id}", data={"_csrf": tok, "notes": "Practice breathing", "next": "/doctor/dashboard"})
    d.post(f"/doctor/appointment/{appt_id}/status", data={"_csrf": tok, "status": "completed", "next": "//evil.com"})
    assert "Practice breathing" in c.get("/patient/dashboard").get_data(as_text=True)
    # patients can't reach doctor pages
    assert c.get("/doctor/dashboard").status_code == 302


def test_media_admin():
    d = app.test_client()
    tok = csrf(d, "/doctor/login")
    d.post("/doctor/login", data={"_csrf": tok, "password": "test-doctor-pw"})
    d.post("/doctor/media", data={"_csrf": tok, "type": "video", "title_ru": "Видео", "link": "youtube.com/x"})
    page = d.get("/media?type=video&lang=uz").get_data(as_text=True)
    assert "Видео" in page and "https://youtube.com/x" in page


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn(); print("ok", name)
