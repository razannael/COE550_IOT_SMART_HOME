"""Saves the readings of the whole house in SQLite and reads them back. Times are in UTC."""
import json
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "data" / "home.sqlite3"

ROOMS = {"bedroom": "Bedroom", "livingroom": "Living room", "kitchen": "Kitchen", "security": "Surroundings"}

# Every topic the dashboard shows, in card order. A "number" must be between low and high;
# a "word" must be one of words, and words also gives the text on the card. Kitchen states
# are published only when they change, so an old time there is normal.
SENSORS = {
    "bedroom/temperature": {"room": "bedroom", "name": "Temperature", "unit": "°C", "low": -100, "high": 100},
    "bedroom/humidity": {"room": "bedroom", "name": "Humidity", "unit": "%", "low": 0, "high": 100},
    "bedroom/light": {"room": "bedroom", "name": "Room light", "words": {"Bright": "Bright", "Dark": "Dark"}},

    "livingroom/temperature": {"room": "livingroom", "name": "Temperature", "unit": "°C", "low": -100, "high": 100},
    "livingroom/motion": {"room": "livingroom", "name": "Motion",
                          "words": {"Motion Detected": "Motion", "No Motion Detected": "No motion"}},
    "livingroom/co": {"room": "livingroom", "name": "CO level", "unit": "", "low": 0, "high": 100},

    "home/kitchen/sensors/temperature": {"room": "kitchen", "name": "Temperature", "unit": "°C",
                                         "low": -100, "high": 100},
    "home/kitchen/sensors/smoke": {"room": "kitchen", "name": "Smoke", "unit": "%", "low": 0, "high": 100},
    "home/kitchen/sensors/water_level": {"room": "kitchen", "name": "Water level", "unit": "cm", "low": 0, "high": 20},
    "home/kitchen/actuators/valve": {"room": "kitchen", "name": "Water valve", "on_change": True,
                                     "words": {"OPEN": "Open", "CLOSED": "Closed"}},
    "home/kitchen/actuators/alarm": {"room": "kitchen", "name": "Fire alarm", "on_change": True,
                                     "words": {"ON": "On", "OFF": "Off"}},
    "home/kitchen/control/water_status": {"room": "kitchen", "name": "Water status", "on_change": True,
                                          "words": {"NORMAL": "Normal", "WARNING": "Warning",
                                                    "CRITICAL": "Critical", "DATA_UNAVAILABLE": "No data"}},

    "home/security/mode": {
        "room": "security",
        "name": "Security mode",
        "words": {"home": "Home", "away": "Away"}
    },
    "home/security/motion/right": {"room": "security", "name": "Motion right",
                                   "words": {"1": "Motion", "0": "No motion"}},
    "home/security/motion/left": {"room": "security", "name": "Motion left",
                                  "words": {"1": "Motion", "0": "No motion"}},
    "home/security/gate/open": {"room": "security", "name": "Gate", "words": {"1": "Open", "0": "Closed"}},
    # What Security_Subscriber switched its outputs to. Smoke, CO and intruders all sound the
    # one siren, so the page shows it at the top instead of among the surroundings cards.
    "home/security/actuators/siren": {"room": "security", "name": "Siren", "words": {"ON": "On", "OFF": "Off"}},
    "home/security/actuators/camera/right": {"room": "security", "name": "Right camera",
                                             "words": {"ON": "On", "OFF": "Off"}},
    "home/security/actuators/camera/left": {"room": "security", "name": "Left camera",
                                            "words": {"ON": "On", "OFF": "Off"}},
}

SIREN_TOPIC = "home/security/actuators/siren"


def chart_name(topic):
    sensor = SENSORS[topic]
    unit = f" ({sensor['unit']})" if sensor["unit"] else ""
    return f"{ROOMS[sensor['room']]} {sensor['name'].lower()}{unit}"


def utc_time(epoch, fmt="%H:%M:%S"):
    return datetime.fromtimestamp(epoch, timezone.utc).strftime(fmt)


def connect():
    DB_PATH.parent.mkdir(exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    # value_json holds a number, or the word exactly as the board sent it
    conn.execute("CREATE TABLE IF NOT EXISTS readings (id INTEGER PRIMARY KEY, "
                 "topic TEXT NOT NULL, value_json TEXT NOT NULL, received REAL NOT NULL)")
    return conn


class HomeStore:
    """Has the two methods that the lab's TelemetryDataResource calls"""

    def add_device_telemetry_data(self, device_id, telemetry_data):
        # the bridge sends every new reading of the house in one request
        now = time.time()
        conn = connect()
        for reading in telemetry_data["readings"]:
            topic = reading["topic"]
            level = reading["value"] if "words" in SENSORS[topic] else float(reading["value"])
            conn.execute("INSERT INTO readings(topic, value_json, received) VALUES(?, ?, ?)",
                         (topic, json.dumps(level), now))
        conn.commit()
        conn.close()

    def get_telemetry_data_by_device_id(self, device_id):
        # each room is one "device" for the reading log
        if device_id not in ROOMS:
            return None
        topics = [topic for topic in SENSORS if SENSORS[topic]["room"] == device_id]
        marks = ", ".join("?" * len(topics))
        conn = connect()
        rows = conn.execute(f"SELECT topic, value_json, received FROM readings WHERE topic IN ({marks}) "
                            "ORDER BY id DESC LIMIT 500", topics).fetchall()
        conn.close()
        history = []
        for topic, value_json, received in rows:
            history.append({"timestamp": utc_time(received, "%Y-%m-%d %H:%M:%S UTC"),
                            "data_type": SENSORS[topic]["name"],
                            "value": json.loads(value_json)})
        return history


def latest_readings():
    """Newest (value, time) of each topic that has sent anything"""
    conn = connect()
    latest = {}
    for topic in SENSORS:
        row = conn.execute("SELECT value_json, received FROM readings WHERE topic = ? "
                           "ORDER BY id DESC LIMIT 1", (topic,)).fetchone()
        if row:
            latest[topic] = (json.loads(row[0]), row[1])
    conn.close()
    return latest


def past_hour(topic):
    """(time, value) pairs of one number topic from the last hour, oldest first"""
    conn = connect()
    rows = conn.execute("SELECT value_json, received FROM readings WHERE topic = ? AND received >= ? "
                        "ORDER BY id", (topic, time.time() - 3600)).fetchall()
    conn.close()
    return [(utc_time(received, "%Y-%m-%d %H:%M:%S"), float(json.loads(value_json)))
            for value_json, received in rows]
