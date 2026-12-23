# Smart Home IoT System

A simulated smart home with four connected subsystems and a shared web dashboard. We built it as a four-person team for **COE 550 · Internet of Things: Applications and Implementation** at King Fahd University of Petroleum and Minerals (KFUPM).

The dashboard lets users check sensor readings, review the past hour, switch between Home and Away, and temporarily override room controls. Cisco Packet Tracer simulates the devices and runs the automation rules.

**Repository scope** — This repository includes the [Python dashboard](FINAL_DASHBOARD/Bedroom_Dashboard%20%28Final%29/) and describes the full system. The original Packet Tracer simulation and its embedded scripts are excluded because they contain credentials. You can run the dashboard locally, but live readings and device control require the simulation and its bridge.

## My contribution

I designed, implemented, and tested the perimeter security subsystem. I also documented the requirements and design for the shared dashboard and worked with the team on integration.

One design challenge was sharing a siren across three alarm sources. Switching to Home should silence an intrusion alarm while leaving the siren on if smoke or carbon monoxide is still detected. I separated the camera logic from the siren logic so each output responds to the right events.

## How the system works

```mermaid
flowchart LR
    S[Sensor boards] -->|MQTT readings| M[MQTT broker]
    M -->|Events and commands| A[Local controllers]
    A --> D[Devices]
    A -->|State updates| M
    M <-->|MQTT| B[Packet Tracer bridge]
    B <-->|HTTPS| F[Flask dashboard]
    F <--> DB[(SQLite)]
    U[Remote browser] <-->|HTTPS| T[Cloudflare Tunnel]
    T <--> F
```

| Subsystem | What it does |
| --- | --- |
| Bedroom | Uses temperature, humidity, and light readings to control cooling, humidification, and lighting. |
| Living room | Controls lighting and cooling and monitors carbon monoxide. |
| Kitchen | Monitors smoke, temperature, and water level. A leak closes the water valve until a manual reset. |
| Perimeter security | Uses two motion detectors and a gate sensor to control two cameras and a shared siren. |

The bridge uploads readings to Flask and polls for commands. The dashboard distinguishes a requested mode (`home/cmd/mode`) from the mode confirmed by the security controller (`home/security/mode`). Local controllers continue applying their rules while the local MQTT network is available, even if the remote dashboard is offline.

## Security behavior and testing

The security controller publishes sensor changes over MQTT. A subscriber uses the latest mode, motion, and gate states to control the cameras and siren.

```text
intrusion = away AND (left_motion OR right_motion OR gate_open)
cameras   = intrusion
siren     = intrusion OR smoke_alarm OR co_alarm
```

The following scenarios summarize the perimeter tests in Packet Tracer with no active smoke or CO alarm.

| Test | Observed response |
| --- | --- |
| Trigger motion or open the gate in Home mode | The cameras and siren stayed off. |
| Trigger either motion detector in Away mode | Both cameras and the siren turned on. |
| Switch to Away with the gate already open | The system activated the intrusion alarm. |
| Clear all intrusion triggers, then trigger motion again | The outputs turned off and activated again on new motion. |
| Switch to Home while the gate is open | The cameras and siren turned off. |

## Run the dashboard locally

Install Python 3 and OpenSSL. From the repository root on macOS or Linux, run

```bash
cd "FINAL_DASHBOARD/Bedroom_Dashboard (Final)"
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python start_home.py
```

Open [https://localhost:5050](https://localhost:5050). Sign in as `Home` using the password printed in the terminal. The local server uses a self-signed certificate, so your browser may show a warning. Without a bridge, expect an empty dashboard.

The launcher also prints a separate bridge key. Keep the terminal output and generated `data/` directory private. A Cloudflare tunnel is optional for local use.

## Credits

Team C developed the system for COE 550 at KFUPM. The dashboard includes material from [IoT Microservice Architecture Laboratory](https://github.com/Distributed-IoT-Software-Arch-Course/iot-microservice-arch-laboratory) and [Weatherman](https://github.com/prdktntwcklr/weatherman). The dashboard directory includes the original license notices.
