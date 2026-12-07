# Dr. Guli Bekmurodovna — psychotherapy practice website

A trilingual (Uzbek, Russian, English) website for a psychotherapy practice in Tashkent.

**For visitors:** home, about, media library, and online booking with live time-slot availability.
**For patients:** an optional account to see upcoming and past sessions and read notes the therapist shares.
**For the therapist:** a dashboard of appointments (mark completed, cancel, restore, write session notes),
a list of registered patients, and a media manager for podcasts, articles, radio and video.
Patients can also book through a button-driven Telegram bot, and the therapist manages bookings from Telegram.

Built with Flask, SQLite and plain CSS/JS. No front-end build step.

## Run locally

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app.py            # http://localhost:5050
```

The local therapist password is `DrGuli2024` (development only; production requires `DOCTOR_PASSWORD`).

## Tests

```bash
python tests/test_app.py
python tests/test_bot.py   # simulated Telegram conversations, no network
```

## Configuration (environment variables)

| Variable | Required in production | Purpose |
|---|---|---|
| `APP_ENV` | yes, set to `production` | Enables secure cookies and HSTS; requires the two secrets below |
| `SECRET_KEY` | yes | Signs sessions |
| `DOCTOR_PASSWORD` | yes | Therapist sign-in password |
| `DATABASE_PATH` | recommended | Where the SQLite file lives; must be on persistent storage |
| `SITE_URL` | recommended | Public URL, used for canonical links and the sitemap |
| `TELEGRAM_BOT_TOKEN` | optional | Enables the Telegram bot |
| `TELEGRAM_CHAT_ID` | optional | Therapist chat ID(s) that always receive bookings |

### Telegram bot

Set `TELEGRAM_BOT_TOKEN` (from @BotFather). On startup the app registers its webhook at
`<SITE_URL>/telegram/webhook` (on Render, `RENDER_EXTERNAL_URL` is used automatically).

**Patients** use buttons only: choose a language, book (day → time → format → topic → name →
phone via "Share my phone number" → optional message → confirm), see their bookings, cancel one,
read about the practice and get contact details.

**The therapist** opens the bot, sends `/admin`, then the therapist password (the message is deleted).
From then on every new booking, from the site or the bot, arrives with buttons:
Confirm, Completed, Cancel. The patient is told in Telegram when a booking is confirmed, cancelled
or completed. Extra menu buttons list today's and upcoming sessions.
To keep the therapist registered across restarts on the free plan, put the chat ID the bot shows
into `TELEGRAM_CHAT_ID` (comma-separate several IDs).

## Deploy

`render.yaml` deploys to Render with a 1 GB persistent disk for the database.
Any host that runs `gunicorn app:app` works, provided `DATABASE_PATH` points to storage that survives restarts.

## Content

All text lives in `translations.json` (keys per language). Edit a value there and redeploy.

### Videos, podcasts and advice

The content lives in these files. Each file is loaded into the database once, so adding a new
file reaches the live site on the next deploy:

- `content/media.json`: podcasts, radio shows and videos (shown on /media, newest first = top of the file)
- `content/articles.json`: articles she wrote or was interviewed for (type `magazine`, the "Articles" filter on /media)
- `content/advice.json`: advice pieces (shown on /advice)

Each item looks like this (`type` is `podcast`, `radio`, `video`, `magazine` or `advice`):

```json
{
  "type": "video",
  "link": "https://www.youtube.com/watch?v=t1p75ddfkCo",
  "duration": "10:40",
  "published": "2024-01-22",
  "title": {"uz": "…", "ru": "…", "en": "…"},
  "description": {"uz": "…", "ru": "…", "en": "…"}
}
```

For YouTube links the thumbnail and in-page player appear on their own. In advice text, a blank line
starts a new paragraph, and lines starting with `- ` or `1. ` become lists.

The doctor can also add, edit and delete items at **/doctor/media**: pasting a YouTube link with an
empty title fills in the title from YouTube. The **media.json**, **articles.json** and **advice.json** buttons on that page download
the current content in the same format. On the free Render plan the database resets on every deploy, so
to keep changes made there, save those downloads over the files in `content/` and commit them.

## Exercises

The `/exercises` page shows every self-help exercise; the home page shows one of them, a different one each day (Tashkent time).

- Each exercise is one file in `templates/exercises/<id>.html` (markup, styles and script together).
- Its texts live in `translations.json` in all three languages, so it follows the site's language switch.
- To add one: create the file, add its texts, add its id to `EXERCISES` in `app.py`, and add a section for it in `templates/exercises.html`.
- Muscle relaxation (`pmr.html`): the muscle groups and phase lengths are the `GROUPS` and `PHASES` lists at the top of its script.
