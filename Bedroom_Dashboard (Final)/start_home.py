"""Run this file to start the smart home dashboard over HTTPS."""
import json
import secrets
import ssl
import subprocess
import threading
import webbrowser
from pathlib import Path


class SlowClientContext(ssl.SSLContext):
    # Flask's server does the TLS handshake before it starts a thread for the request, so one
    # client that stalls (Packet Tracer waiting for "allow this certificate?") froze every page.
    # Deferring the handshake moves it into that client's own thread.
    def wrap_socket(self, sock, *args, **kwargs):
        kwargs["do_handshake_on_connect"] = False
        return super().wrap_socket(sock, *args, **kwargs)

data_dir = Path(__file__).resolve().parent / "data"
data_dir.mkdir(exist_ok=True)

settings_path = data_dir / "local_settings.json"
if not settings_path.exists():
    new_settings = {"COE_BRIDGE_KEY": secrets.token_urlsafe(22),
                    "COE_DASH_PASSWORD": secrets.token_urlsafe(12)}
    settings_path.write_text(json.dumps(new_settings, indent=2), encoding="utf-8")
    # only this user can read the bridge key and password
    settings_path.chmod(0o600)

# HTTPS setup from Miguel Grinberg, "Running Your Flask Application Over HTTPS":
# https://blog.miguelgrinberg.com/post/running-your-flask-application-over-https
# His openssl command, plus -config and -extensions from the openssl-req manual
# (https://docs.openssl.org/3.2/man1/openssl-req/): strict clients only accept the names listed
# in subjectAltName, and macOS only trusts a server certificate that also has serverAuth, SHA-256
# and at most 825 days. A config file is used because the LibreSSL openssl on macOS has no -addext.
# The certificate is self-signed: trust it once in Keychain so browsers and Packet Tracer stop asking.
CERT_CONFIG = """[req]
prompt = no
distinguished_name = names

[names]
CN = localhost

[localhost_names]
subjectAltName = DNS:localhost,IP:127.0.0.1
basicConstraints = critical,CA:FALSE
keyUsage = critical,digitalSignature,keyEncipherment
extendedKeyUsage = serverAuth
"""
cert_path = data_dir / "cert.pem"
key_path = data_dir / "key.pem"
if not cert_path.exists() or not key_path.exists():
    (data_dir / "cert.cnf").write_text(CERT_CONFIG, encoding="utf-8")
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:4096", "-nodes", "-sha256",
                    "-out", "cert.pem", "-keyout", "key.pem", "-days", "365",
                    "-config", "cert.cnf", "-extensions", "localhost_names"], cwd=data_dir, check=True)
    key_path.chmod(0o600)

settings = json.loads(settings_path.read_text(encoding="utf-8"))
url = "https://localhost:5050"
print("Smart home dashboard: " + url)
print("Browser username: Home")
print("Browser password: " + settings["COE_DASH_PASSWORD"])
print("Bridge key for the SBC: " + settings["COE_BRIDGE_KEY"])

# home_dashboard reads the settings file when it loads, so import it only after the file exists
from home_dashboard import app  # noqa: E402

# Open the dashboard in the browser once the server has had a moment to start
threading.Timer(2, webbrowser.open, [url]).start()

tls = SlowClientContext(ssl.PROTOCOL_TLS_SERVER)
tls.load_cert_chain(str(cert_path), str(key_path))
# The article's app.run(ssl_context=('cert.pem', 'key.pem')), with the full paths to data/
app.run(host="127.0.0.1", port=5050, ssl_context=tls)
