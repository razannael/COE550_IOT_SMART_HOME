"""Smart home dashboard in Flask. Start it with start_home.py, which also sets up HTTPS."""
import hmac
import json
import math
import secrets
import time
from pathlib import Path

from flask import Flask, Response, abort, jsonify, redirect, render_template, request

from home_data import ROOMS, SENSORS, SIREN_TOPIC, HomeStore, chart_name, latest_readings, past_hour, utc_time
from upstream.telemetry_data_resource import TelemetryDataResource

settings_path = Path(__file__).resolve().parent / "data" / "local_settings.json"
settings = json.loads(settings_path.read_text(encoding="utf-8"))
BRIDGE_KEY = settings["COE_BRIDGE_KEY"]
DASH_PASSWORD = settings["COE_DASH_PASSWORD"]

app = Flask(__name__)
store = HomeStore()
telemetry_resource = TelemetryDataResource(data_manager=store)

# The devices the dashboard may switch, by their command topic
DEVICES = {
    "bedroom/cmd/cooler": "Bedroom cooler",
    "bedroom/cmd/humidifier": "Bedroom humidifier",
    "bedroom/cmd/lamp": "Bedroom lamp",
    "livingroom/cmd/cooler": "Living room cooler",
    "livingroom/cmd/light": "Living room light",
}

# Saved in a file so the mode survives a Flask restart
mode_path = Path(__file__).resolve().parent / "data" / "mode.txt"
mode = mode_path.read_text(encoding="utf-8").strip() if mode_path.exists() else "HOME"
mode_sent_at = 0

# Commands wait here until the bridge collects them, one per poll
waiting_commands = []
last_requests = {topic: None for topic in DEVICES}
# When a manual On ends (epoch seconds); then the device goes back to the rules
manual_until = {topic: None for topic in DEVICES}
form_token = secrets.token_urlsafe(24)


def same_secret(given, expected):
    # compare_digest takes the same time wherever the first wrong character is
    return hmac.compare_digest((given or "").encode("utf-8"), expected.encode("utf-8"))


def check_form_token():
    # The token is only in our own page, so another site cannot post these forms
    if not same_secret(request.form.get("token"), form_token):
        abort(403)


def queue_command(topic, value):
    waiting_commands.append({"topic": topic, "value": value})


def end_finished_timers():
    """Runs on every bridge poll and page load, so no background thread is needed"""
    for topic, until in manual_until.items():
        if until is not None and time.time() >= until:
            manual_until[topic] = None
            queue_command(topic, "AUTO")
            last_requests[topic] = "AUTO"


def bad_reading(reading):
    """Why a reading from the bridge cannot be saved, or None when it is fine"""
    if not isinstance(reading, dict) or reading.get("topic") not in SENSORS:
        return f"unknown topic in {reading!r}"
    sensor = SENSORS[reading["topic"]]
    level = reading.get("value")
    if "words" in sensor:
        return None if level in sensor["words"] else f"{reading['topic']}: unexpected {level!r}"
    try:
        number = float(level)
    except (TypeError, ValueError):
        return f"{reading['topic']}: not a number {level!r}"
    # float() also accepts "nan" and "inf", which would break the chart
    if not math.isfinite(number) or not sensor["low"] <= number <= sensor["high"]:
        return f"{reading['topic']}: out of range {level!r}"
    return None


@app.before_request
def check_access():
    # The bridge sends its key in a header; browser pages ask for a username and password
    if request.path.startswith("/api/"):
        if not same_secret(request.headers.get("X-Bridge-Key"), BRIDGE_KEY):
            abort(401)
        return None
    auth = request.authorization
    if not auth or auth.username != "Home" or not same_secret(auth.password, DASH_PASSWORD):
        return Response("Sign in as Home.", 401, {"WWW-Authenticate": 'Basic realm="Smart home dashboard"'})
    return None


@app.after_request
def disable_caching(response):
    # Every page shows live readings, so the browser must not reuse an old copy
    response.headers["Cache-Control"] = "no-store"
    return response


@app.post("/api/readings")
def receive_readings():
    """The Packet Tracer bridge posts {"readings": [{"topic": ..., "value": ...}, ...]} here"""
    body = request.get_json(silent=True)
    readings = body.get("readings") if isinstance(body, dict) else None
    if not isinstance(readings, list) or not readings:
        return jsonify(ok=False, error="Expected a list of readings"), 400
    bad_topics, problems = [], []
    for reading in readings:
        problem = bad_reading(reading)
        if problem:
            bad_topics.append(reading.get("topic") if isinstance(reading, dict) else None)
            problems.append(problem)
    if problems:
        # nothing is saved; the bridge drops these readings and sends the rest again
        return jsonify(ok=False, bad=bad_topics, error="; ".join(problems)), 400

    # The lab's TelemetryDataResource reads the same request body and saves it through the store
    saved = telemetry_resource.post("home")
    if not isinstance(saved, Response):
        answer, status = saved
        return jsonify(ok=False, error=answer["error"]), status
    return jsonify(ok=True), 201


@app.get("/api/commands/latest")
def latest_command():
    """The bridge polls this and publishes the command to MQTT"""
    global mode_sent_at
    end_finished_timers()
    # A board that restarted starts in Home; sending the mode again every minute puts it back in step
    if not waiting_commands and time.time() - mode_sent_at >= 60:
        queue_command("home/cmd/mode", mode)
    if not waiting_commands:
        return jsonify(ok=True, command=None)
    command = waiting_commands.pop(0)
    if command["topic"] == "home/cmd/mode":
        mode_sent_at = time.time()
    return jsonify(ok=True, command=command)


@app.post("/mode")
def change_mode():
    global mode
    check_form_token()
    new_mode = request.form.get("value")
    if new_mode not in ("HOME", "AWAY"):
        abort(400)
    mode = new_mode
    mode_path.write_text(mode, encoding="utf-8")
    # A new mode decides every device again, so running manual timers stop
    for topic in DEVICES:
        manual_until[topic] = None
        last_requests[topic] = None
    queue_command("home/cmd/mode", mode)
    # 303 so refreshing the page does not post the form again
    return redirect("/", code=303)


@app.post("/control")
def manual_control():
    check_form_token()
    topic = request.form.get("device")
    switch_to = request.form.get("value")
    if topic not in DEVICES or switch_to not in ("ON", "OFF", "AUTO"):
        abort(400)
    manual_until[topic] = None
    if switch_to == "ON":
        try:
            minutes = int(request.form.get("minutes", ""))
        except ValueError:
            abort(400)
        if not 1 <= minutes <= 120:
            abort(400)
        manual_until[topic] = time.time() + minutes * 60
    queue_command(topic, switch_to)
    last_requests[topic] = switch_to
    return redirect("/", code=303)


@app.get("/history")
def history():
    room = request.args.get("room", "bedroom")
    if room not in ROOMS:
        abort(404)
    telemetry_data, _ = telemetry_resource.get(room)
    return render_template("telemetry.html", device_id=ROOMS[room], telemetry_data=telemetry_data)


@app.get("/")
def dashboard():
    end_finished_timers()
    latest = latest_readings()
    now = time.time()

    rooms = []
    for room, room_name in ROOMS.items():
        cards = []
        for topic, sensor in SENSORS.items():
            if sensor["room"] != room or topic == SIREN_TOPIC:
                continue
            card = {"name": sensor["name"], "reading": "--", "unit": "", "time": None, "fresh": False,
                    "on_change": sensor.get("on_change", False)}
            if topic in latest:
                level, received = latest[topic]
                if "words" in sensor:
                    card["reading"] = sensor["words"].get(level, level)
                else:
                    card["reading"], card["unit"] = f"{level:.1f}", sensor["unit"]
                # a sensor counts as live if it sent something in the last 30 seconds
                card["time"], card["fresh"] = utc_time(received), now - received <= 30
            cards.append(card)
        regular = [card for card in cards if not card["on_change"]]
        rooms.append({"id": room, "name": room_name, "cards": cards, "heard": any(card["time"] for card in cards),
                      "live": sum(card["fresh"] for card in regular), "expected": len(regular)})

    siren = {"state": None, "time": None, "fresh": False}
    if SIREN_TOPIC in latest:
        state, received = latest[SIREN_TOPIC]
        siren = {"state": state, "time": utc_time(received), "fresh": now - received <= 30}

    # the buttons show the mode asked for; the controller's own report shows whether it switched
    controller = {"mode": None, "time": None, "fresh": False}
    if "home/security/mode" in latest:
        reported, received = latest["home/security/mode"]
        controller = {"mode": reported.upper(), "time": utc_time(received), "fresh": now - received <= 30}

    numbers = [topic for topic in SENSORS if "words" not in SENSORS[topic]]
    chart_topic = request.args.get("sensor")
    if chart_topic not in numbers:
        chart_topic = "bedroom/temperature"
    rows = past_hour(chart_topic)
    summary = None
    if rows:
        levels = [level for _, level in rows]
        summary = {"low": min(levels), "high": max(levels), "mean": sum(levels) / len(levels),
                   "count": len(levels), "unit": SENSORS[chart_topic]["unit"]}

    on_until = {topic: utc_time(until) for topic, until in manual_until.items() if until}
    return render_template("dashboard.html", rooms=rooms, mode=mode, token=form_token,
                           siren=siren, controller=controller,
                           devices=DEVICES, last_requests=last_requests, on_until=on_until,
                           data=rows, chart_topic=chart_topic, chart_title=chart_name(chart_topic),
                           chart_choices=[(topic, chart_name(topic)) for topic in numbers], summary=summary)
