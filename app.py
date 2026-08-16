import os
import re
import json
import time
from datetime import datetime

import requests
from dotenv import load_dotenv
from flask import Flask, request, render_template, redirect, url_for, session, flash
from PIL import Image
import pytesseract

load_dotenv()

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "dev-secret-change-me")

STRAVA_CLIENT_ID = os.environ.get("STRAVA_CLIENT_ID")
STRAVA_CLIENT_SECRET = os.environ.get("STRAVA_CLIENT_SECRET")
REDIRECT_URI = os.environ.get("REDIRECT_URI", "http://localhost:5000/callback")

TOKEN_FILE = os.path.join(os.path.dirname(__file__), "tokens.json")
UPLOAD_DIR = os.path.join(os.path.dirname(__file__), "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)


# ---------- Token storage ----------

def save_tokens(data):
    with open(TOKEN_FILE, "w") as f:
        json.dump(data, f)


def load_tokens():
    if not os.path.exists(TOKEN_FILE):
        return None
    with open(TOKEN_FILE) as f:
        return json.load(f)


def get_valid_access_token():
    tokens = load_tokens()
    if not tokens:
        return None

    # Refresh if expired (or about to expire in the next 60s)
    if tokens["expires_at"] <= time.time() + 60:
        resp = requests.post(
            "https://www.strava.com/oauth/token",
            data={
                "client_id": STRAVA_CLIENT_ID,
                "client_secret": STRAVA_CLIENT_SECRET,
                "grant_type": "refresh_token",
                "refresh_token": tokens["refresh_token"],
            },
        )
        resp.raise_for_status()
        new_tokens = resp.json()
        save_tokens(new_tokens)
        tokens = new_tokens

    return tokens["access_token"]


# ---------- OCR / parsing ----------

def extract_text(image_path):
    img = Image.open(image_path)
    return pytesseract.image_to_string(img)


def parse_workout_text(text):
    """
    Best-effort extraction of distance, duration, pace, and heart rate
    from OCR'd watch-screenshot text. Values are meant as a starting
    point for the user to confirm/edit, not a guaranteed-correct read.
    """
    data = {"distance_km": "", "duration": "", "pace": "", "avg_hr": "", "max_hr": ""}

    # Distance: "5.21 km" / "5.21km" / "3.2 mi"
    m = re.search(r"(\d+(?:\.\d+)?)\s*km\b", text, re.IGNORECASE)
    if m:
        data["distance_km"] = m.group(1)
    else:
        m = re.search(r"(\d+(?:\.\d+)?)\s*mi\b", text, re.IGNORECASE)
        if m:
            data["distance_km"] = str(round(float(m.group(1)) * 1.60934, 2))

    # Duration: "00:32:15" or "32:15" (h:mm:ss or mm:ss), pick the longest-looking time
    times = re.findall(r"\b(\d{1,2}:\d{2}:\d{2}|\d{1,2}:\d{2})\b", text)
    if times:
        # Assume the first fully-qualified h:mm:ss (or longest mm:ss) is total duration
        times.sort(key=lambda t: (t.count(":"), len(t)), reverse=True)
        data["duration"] = times[0]

    # Pace: "5:45/km" or "5:45 /km" or "9:15/mi"
    m = re.search(r"(\d{1,2}:\d{2})\s*/\s*(km|mi)", text, re.IGNORECASE)
    if m:
        data["pace"] = f"{m.group(1)}/{m.group(2).lower()}"

    # Heart rate: look for "bpm" occurrences, first = avg, second = max (best guess)
    hr_matches = re.findall(r"(\d{2,3})\s*bpm", text, re.IGNORECASE)
    if hr_matches:
        data["avg_hr"] = hr_matches[0]
        if len(hr_matches) > 1:
            data["max_hr"] = hr_matches[1]

    return data


def duration_to_seconds(duration_str):
    parts = duration_str.strip().split(":")
    parts = [int(p) for p in parts]
    if len(parts) == 3:
        h, m, s = parts
    elif len(parts) == 2:
        h, m, s = 0, parts[0], parts[1]
    else:
        return 0
    return h * 3600 + m * 60 + s


# ---------- Routes ----------

@app.route("/")
def index():
    connected = get_valid_access_token() is not None
    return render_template("index.html", connected=connected)


@app.route("/connect")
def connect():
    auth_url = (
        "https://www.strava.com/oauth/authorize"
        f"?client_id={STRAVA_CLIENT_ID}"
        f"&redirect_uri={REDIRECT_URI}"
        "&response_type=code"
        "&approval_prompt=auto"
        "&scope=activity:write,activity:read_all"
    )
    return redirect(auth_url)


@app.route("/callback")
def callback():
    code = request.args.get("code")
    if not code:
        flash("Strava authorization was cancelled or failed.")
        return redirect(url_for("index"))

    resp = requests.post(
        "https://www.strava.com/oauth/token",
        data={
            "client_id": STRAVA_CLIENT_ID,
            "client_secret": STRAVA_CLIENT_SECRET,
            "code": code,
            "grant_type": "authorization_code",
        },
    )
    resp.raise_for_status()
    save_tokens(resp.json())
    flash("Connected to Strava.")
    return redirect(url_for("index"))


@app.route("/upload", methods=["POST"])
def upload():
    if get_valid_access_token() is None:
        flash("Connect to Strava first.")
        return redirect(url_for("index"))

    file = request.files.get("screenshot")
    if not file or file.filename == "":
        flash("Please choose a screenshot to upload.")
        return redirect(url_for("index"))

    path = os.path.join(UPLOAD_DIR, "latest_upload.png")
    file.save(path)

    text = extract_text(path)
    parsed = parse_workout_text(text)

    # Clean up the image right after OCR — we don't need to keep it
    try:
        os.remove(path)
    except OSError:
        pass

    return render_template(
        "review.html",
        distance_km=parsed["distance_km"],
        duration=parsed["duration"],
        pace=parsed["pace"],
        avg_hr=parsed["avg_hr"],
        max_hr=parsed["max_hr"],
        raw_text=text,
        today=datetime.now().strftime("%Y-%m-%dT%H:%M"),
    )


@app.route("/submit", methods=["POST"])
def submit():
    access_token = get_valid_access_token()
    if access_token is None:
        flash("Connect to Strava first.")
        return redirect(url_for("index"))

    name = request.form.get("name") or "Run"
    sport_type = request.form.get("sport_type") or "Run"
    distance_km = request.form.get("distance_km", "").strip()
    duration = request.form.get("duration", "").strip()
    avg_hr = request.form.get("avg_hr", "").strip()
    max_hr = request.form.get("max_hr", "").strip()
    pace = request.form.get("pace", "").strip()
    start_date_local = request.form.get("start_date_local")
    notes = request.form.get("notes", "").strip()

    try:
        distance_m = float(distance_km) * 1000 if distance_km else 0
    except ValueError:
        distance_m = 0

    elapsed_time_s = duration_to_seconds(duration) if duration else 0

    description_parts = []
    if avg_hr:
        description_parts.append(f"Avg HR: {avg_hr} bpm")
    if max_hr:
        description_parts.append(f"Max HR: {max_hr} bpm")
    if pace:
        description_parts.append(f"Pace: {pace}")
    if notes:
        description_parts.append(notes)
    description_parts.append("Uploaded from watch screenshot.")
    description = " | ".join(description_parts)

    payload = {
        "name": name,
        "sport_type": sport_type,
        "start_date_local": start_date_local,
        "elapsed_time": elapsed_time_s,
        "distance": distance_m,
        "description": description,
    }

    resp = requests.post(
        "https://www.strava.com/api/v3/activities",
        headers={"Authorization": f"Bearer {access_token}"},
        data=payload,
    )

    if resp.status_code >= 400:
        flash(f"Strava rejected the activity: {resp.status_code} {resp.text}")
        return redirect(url_for("index"))

    activity = resp.json()
    activity_url = f"https://www.strava.com/activities/{activity.get('id')}"
    return render_template("success.html", activity_url=activity_url)


if __name__ == "__main__":
    app.run(debug=True, port=5000)
