# Dr. Guli Bekmurodovna — psychotherapy practice website

A trilingual (Uzbek, Russian, English) website for a psychotherapy practice in Tashkent.

**For visitors:** home, about, media library, and online booking with live time-slot availability.
**For patients:** an optional account to see upcoming and past sessions and read notes the therapist shares.
**For the therapist:** a dashboard of appointments (mark completed, cancel, restore, write session notes),
a list of registered patients, and a media manager for podcasts, articles, radio and video.
New booking requests can be sent to the therapist's Telegram.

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
```

## Configuration (environment variables)

| Variable | Required in production | Purpose |
|---|---|---|
| `APP_ENV` | yes, set to `production` | Enables secure cookies and HSTS; requires the two secrets below |
| `SECRET_KEY` | yes | Signs sessions |
| `DOCTOR_PASSWORD` | yes | Therapist sign-in password |
| `DATABASE_PATH` | recommended | Where the SQLite file lives; must be on persistent storage |
| `SITE_URL` | recommended | Public URL, used for canonical links and the sitemap |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | optional | Sends each new booking to Telegram |

### Telegram alerts
1. In Telegram, message **@BotFather**, send `/newbot`, and copy the token.
2. Send any message to your new bot, then open `https://api.telegram.org/bot<TOKEN>/getUpdates` and copy `chat.id`.
3. Set both values as environment variables.

## Deploy

`render.yaml` deploys to Render with a 1 GB persistent disk for the database.
Any host that runs `gunicorn app:app` works, provided `DATABASE_PATH` points to storage that survives restarts.

## Content

All text lives in `translations.json` (keys per language). Edit a value there and redeploy.
Media items are managed from the therapist dashboard.
