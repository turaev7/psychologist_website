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
        for path in ("/", "/about", "/appointment", "/media", "/advice", "/exercises", "/patient/login", "/doctor/login"):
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



def test_seed_content_loaded():
    import json
    media = json.load(open(os.path.join(appmod.CONTENT_DIR, "media.json"), encoding="utf-8"))
    advice = json.load(open(os.path.join(appmod.CONTENT_DIR, "advice.json"), encoding="utf-8"))
    for item in media + advice:
        assert item["title"]["uz"] and item["title"]["ru"] and item["title"]["en"], item
        assert item["type"] in appmod.CONTENT_TYPES
        if item["link"]:
            assert appmod.youtube_id(item["link"]), item["link"]
    c = app.test_client()
    page = c.get("/media?lang=uz").get_data(as_text=True)
    assert media[0]["title"]["uz"] in page          # first file item shows first
    assert page.index(media[0]["title"]["uz"]) < page.index(media[1]["title"]["uz"])
    assert advice[0]["title"]["uz"] not in page     # advice stays off the media page
    assert "i.ytimg.com/vi/LBZRTn_sY98" in page and 'data-yt="LBZRTn_sY98"' in page
    assert "type=magazine" in page                  # articles filter shows now that it has items
    arts = c.get("/media?type=magazine&lang=uz").get_data(as_text=True)
    articles = json.load(open(os.path.join(appmod.CONTENT_DIR, "articles.json"), encoding="utf-8"))
    assert all(a["title"]["uz"].replace("’", "&#39;")[:15] in arts.replace("’", "&#39;") for a in articles)
    assert "article-cover" in arts and "Kun.uz" in arts and "data-yt" not in arts
    assert "type=radio" in page and c.get("/media?type=nonsense").status_code == 200
    for code in ("uz", "ru", "en"):
        adv = c.get(f"/advice?lang={code}")
        assert adv.status_code == 200
        html = adv.get_data(as_text=True)
        assert all(a["title"][code].replace("’", "&#39;")[:12] in html.replace("’", "&#39;") for a in advice)
        assert "<ol><li>" in html and "<ul><li>" in html
    home = c.get("/?lang=en").get_data(as_text=True)
    assert advice[0]["title"]["en"] in home and media[0]["title"]["en"] in home
    assert 'data-yt="2Xy_stnzpTw"' in c.get("/about").get_data(as_text=True)
    assert "/advice" in c.get("/sitemap.xml").get_data(as_text=True)


def test_rich_text_and_youtube_id():
    html = str(appmod.rich_text("Hi <b>\n\n- one\n- two\n\n1. a\n2. b"))
    assert html == "<p>Hi &lt;b&gt;</p><ul><li>one</li><li>two</li></ul><ol><li>a</li><li>b</li></ol>"
    for link in ("https://www.youtube.com/watch?v=t1p75ddfkCo", "https://youtu.be/t1p75ddfkCo?t=3",
                 "https://youtube.com/shorts/t1p75ddfkCo", "https://www.youtube.com/watch?feature=x&v=t1p75ddfkCo"):
        assert appmod.youtube_id(link) == "t1p75ddfkCo", link
    assert appmod.youtube_id("https://example.com/x") is None


def test_admin_autotitle_advice_and_export():
    import json
    appmod.fetch_youtube_title = lambda link: "Fetched title"
    d = app.test_client()
    tok = csrf(d, "/doctor/login")
    d.post("/doctor/login", data={"_csrf": tok, "password": "test-doctor-pw"})
    d.post("/doctor/media", data={"_csrf": tok, "type": "podcast", "link": "https://youtu.be/aaaaaaaaaaa", "duration": "9:99"})
    assert "Fetched title" in d.get("/media?type=podcast").get_data(as_text=True)
    arts = json.loads(d.get("/doctor/media/export.json?part=articles").get_data(as_text=True))
    assert arts and all(x["type"] == "magazine" and x.get("published") for x in arts)
    d.post("/doctor/media", data={"_csrf": tok, "type": "advice", "title_uz": "Yangi maslahat",
                                  "description_uz": "Birinchi qator\n\n- band"})
    adv = d.get("/advice?lang=uz").get_data(as_text=True)
    assert "Yangi maslahat" in adv and "<li>band</li>" in adv
    assert "Yangi maslahat" not in d.get("/media?lang=uz").get_data(as_text=True)
    out = d.get("/doctor/media/export.json?part=advice")
    data = json.loads(out.get_data(as_text=True))
    assert out.headers["Content-Disposition"] == "attachment; filename=advice.json"
    assert data[0]["title"]["uz"] == "Yangi maslahat" and {"type", "link", "title", "description"} <= set(data[0])
    assert all(x["type"] == "advice" for x in data)
    media = json.loads(d.get("/doctor/media/export.json").get_data(as_text=True))
    assert media[0].get("duration") == "9:99" and all(x["type"] != "advice" for x in media)
    assert app.test_client().get("/doctor/media/export.json").status_code == 302  # doctors only


def test_placeholder_rows_are_replaced():
    import sqlite3
    db = sqlite3.connect(appmod.DATABASE)
    db.execute("DELETE FROM magazines")
    db.execute("INSERT INTO magazines (title_en, title_uz, title_ru, type) VALUES ('Healthy relationships','a','b','podcast')")
    db.commit(); db.close()
    appmod.init_db()
    db = sqlite3.connect(appmod.DATABASE)
    assert db.execute("SELECT COUNT(*) FROM magazines").fetchone()[0] == len(appmod.load_seed_content())
    # A database from the previous version (media + advice, no seed log) gets only the new file.
    db.execute("DELETE FROM magazines"); db.execute("DROP TABLE content_seeded")
    db.execute("INSERT INTO magazines (title_en, title_uz, title_ru, type, link) VALUES ('x','x','x','video','https://youtu.be/aaaaaaaaaaa')")
    db.commit(); db.close()
    appmod.init_db(); appmod.init_db()
    db = sqlite3.connect(appmod.DATABASE)
    assert db.execute("SELECT COUNT(*) FROM magazines").fetchone()[0] == 1 + len(appmod.load_seed_content(["articles.json"]))
    db.close()



def test_exercises_page_and_daily_rotation():
    c = app.test_client()
    for lang, title in (("uz", "Progressiv mushak relaksatsiyasi"), ("ru", "Прогрессивная мышечная релаксация"),
                        ("en", "Progressive Muscle Relaxation")):
        body = c.get(f"/exercises?lang={lang}").get_data(as_text=True)
        assert title in body and 'id="pmr-root"' in body and 'id="breathBtn"' in body, lang
        # Every text the script needs is present in this language.
        data = re.search(r'<script type="application/json" id="pmr-i18n">(.*?)</script>', body, re.S).group(1)
        import json
        texts = json.loads(data)
        assert all(v and not v.startswith("pmr_") for v in texts.values()), lang
    # A different exercise each day, cycling through all of them.
    days = [date(2026, 1, 1) + timedelta(days=i) for i in range(len(appmod.EXERCISES))]
    assert sorted(appmod.exercise_of_day(d) for d in days) == sorted(appmod.EXERCISES)
    assert appmod.exercise_of_day(days[0]) != appmod.exercise_of_day(days[1])
    home = c.get("/?lang=uz").get_data(as_text=True)
    assert "/exercises" in home and ('id="pmr-root"' in home or 'id="breathBtn"' in home)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn(); print("ok", name)
