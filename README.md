# Watch Screenshot → Strava

A small local web app: upload a screenshot of a run from your watch app, review the
auto-extracted distance/time/pace/heart rate, and post it to Strava as a manual activity.

**What this does and doesn't do**

Strava's API for manually-created activities only accepts distance, time, and a text
description — it does **not** accept a real heart-rate data stream. So distance, pace,
and duration will show up as normal Strava fields, but heart rate goes into the
activity description as text (e.g. "Avg HR: 152 bpm | Max HR: 178 bpm"). It won't produce
the HR graph you'd get from a real device sync.

OCR (reading the screenshot) is done locally with Tesseract and is a best-effort first
pass — you'll always get a review screen to check and correct the numbers before
anything is posted.

## 1. Create a Strava API application

1. Go to https://www.strava.com/settings/api and create an app (any name/website is fine).
2. Set **Authorization Callback Domain** to `localhost`.
3. Copy your **Client ID** and **Client Secret**.

## 2. Install dependencies

You'll need Tesseract OCR installed on your machine (separate from the Python package):

- macOS: `brew install tesseract`
- Ubuntu/Debian: `sudo apt install tesseract-ocr`
- Windows: install from https://github.com/UB-Mannheim/tesseract/wiki

Then, in this folder:

```bash
python3 -m venv venv
source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

## 3. Configure credentials

```bash
cp .env.example .env
```

Edit `.env` and paste in your `STRAVA_CLIENT_ID` and `STRAVA_CLIENT_SECRET` from step 1.

## 4. Run it

```bash
python app.py
```

Open http://localhost:5000, click **Connect to Strava**, authorize the app, then upload
a screenshot.

## Notes

- Tokens are stored locally in `tokens.json` (created on first connect) — don't commit
  this file or share it, it grants write access to your Strava account.
- Uploaded screenshots are deleted immediately after OCR — nothing is kept on disk.
- The `sport_type` dropdown defaults to Run; add more Strava sport types in
  `templates/review.html` if you also want to log walks, rides, etc.
- If OCR reads a field wrong (common with unusual watch fonts or dark-mode screenshots),
  just correct it on the review screen — it's a normal text field.
