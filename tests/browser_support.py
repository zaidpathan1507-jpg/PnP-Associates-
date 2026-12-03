"""Browser and application fixtures for the real end-to-end tests."""
from base64 import b64encode
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
from secrets import token_urlsafe
import shutil
import socket
import ssl
import subprocess
import sys
from time import monotonic, sleep
from urllib.request import urlopen
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from websockets.sync.client import connect

ROOT = Path(__file__).resolve().parents[1]


def wait_for(check, description, timeout=15):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        result = check()
        if result:
            return result
        sleep(.12)
    raise AssertionError(f"Timed out waiting for {description}")


def read_json(url, context=None):
    try:
        with urlopen(url, timeout=2, context=context) as response:
            return json.load(response)
    except (OSError, ValueError):
        return None


def executable(variable, names, paths=()):
    candidates = (os.getenv(variable), *(shutil.which(name) for name in names), *paths)
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return str(Path(candidate).resolve())
    pytest.fail(f"Set {variable} to an installed executable.")


def test_certificate(directory):
    openssl = executable("OPENSSL_BIN", ("openssl",), (r"C:\Program Files\Git\usr\bin\openssl.exe",))
    cert, key = directory / "endpoint.pem", directory / "endpoint.key"

    def run(*arguments, input_bytes=None):
        return subprocess.run([openssl, *arguments], input=input_bytes, capture_output=True, check=True).stdout

    run("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=127.0.0.1",
        "-addext", "subjectAltName=IP:127.0.0.1", "-keyout", str(key), "-out", str(cert))
    public_key = run("x509", "-in", str(cert), "-pubkey", "-noout")
    der = run("pkey", "-pubin", "-outform", "DER", input_bytes=public_key)
    return cert, key, b64encode(sha256(der).digest()).decode()


class Stack:
    def __init__(self, directory, database):
        self.directory = directory
        self.cert, self.key, self.fingerprint = test_certificate(directory)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            self.port = listener.getsockname()[1]
        self.origin = f"https://127.0.0.1:{self.port}"
        self.environment = {
            **os.environ, "ENVIRONMENT": "production", "DATABASE_URL": database.render_as_string(hide_password=False),
            "JWT_SECRET": token_urlsafe(48), "APP_ORIGINS": json.dumps([self.origin]), "RESET_PUBLIC_URL": self.origin,
            "SMTP_HOST": "", "INVOICE_TEMPLATE_PATH": "", "API_REQUESTS_PER_WINDOW": "3000",
            "API_EXPENSIVE_PER_WINDOW": "120", "SESSION_MINUTES": "60",
        }
        self.process = None
        self.log = directory / "api.log"
        self.admin_id = "RELEASE-ADMIN"
        self.password = token_urlsafe(24)

    def migrate_and_provision(self):
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], env=self.environment,
                       cwd=ROOT / "backend", check=True)
        bootstrap = """
import sys
from sqlalchemy.orm import Session
from app.core.security import PASSWORD_HASHER
from app.db.models import Account
from app.db.session import get_engine
with Session(get_engine()) as db, db.begin():
    db.add(Account(login_id=sys.argv[1], full_name="Release test administrator",
                   email="release-admin@example.com", role="administrator", active=True,
                   password_hash=PASSWORD_HASHER.hash(sys.stdin.read())))
"""
        subprocess.run([sys.executable, "-c", bootstrap, self.admin_id], input=self.password, text=True,
                       env=self.environment, cwd=ROOT / "backend", check=True)

    def start(self):
        with self.log.open("ab") as output:
            self.process = subprocess.Popen(
                [sys.executable, str(ROOT / "tests" / "browser_server.py"), str(self.port), str(self.cert), str(self.key)],
                cwd=ROOT / "backend", env=self.environment, stdout=output, stderr=subprocess.STDOUT,
            )
        tls = ssl.create_default_context(cafile=str(self.cert))
        try:
            wait_for(lambda: read_json(self.origin + "/api/v1/health/ready", tls) == {
                "status": "ready", "database": "connected",
            }, "the HTTPS API to start")
        except AssertionError as error:
            # Only report whether startup failed. Application logs may contain deployment details.
            raise AssertionError(f"{error}; API exit status {self.process.poll()}") from None

    def stop(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)

    def restart(self):
        previous_pid = self.process.pid
        self.stop()
        self.start()
        assert self.process.pid != previous_pid


@pytest.fixture
def stack(tmp_path):
    raw = os.getenv("TEST_DATABASE_URL")
    if not raw:
        pytest.fail("Set TEST_DATABASE_URL to a disposable PostgreSQL database with CREATE SCHEMA access.")
    assert (ROOT / "dist" / "index.html").is_file(), "Run npm run build before the browser tests."
    base = create_engine(raw)
    schema = "pp_browser_" + uuid4().hex
    with base.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    try:
        database = make_url(raw).update_query_dict({"options": f"-csearch_path={schema}"})
        running = Stack(tmp_path, database)
        try:
            running.migrate_and_provision()
            running.start()
            yield running
        finally:
            running.stop()
    finally:
        with base.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        base.dispose()


class Browser:
    def __init__(self, client, origin):
        self.client = client
        self.origin = origin
        self.serial = 0

    def send(self, method, **params):
        self.serial += 1
        self.client.send(json.dumps({"id": self.serial, "method": method, "params": params}))
        while True:
            message = json.loads(self.client.recv(timeout=25))
            if message.get("id") == self.serial:
                assert "error" not in message, message.get("error")
                return message.get("result", {})

    def js(self, expression):
        result = self.send("Runtime.evaluate", expression=expression, awaitPromise=True, returnByValue=True)
        assert "exceptionDetails" not in result, result.get("exceptionDetails")
        return result["result"].get("value")

    def expect(self, expression, description, timeout=15):
        return wait_for(lambda: self.js(expression), description, timeout)

    def go(self, path):
        self.send("Page.navigate", url=self.origin + path)
        self.expect(f"location.pathname === {json.dumps(path.split('?')[0])} && document.readyState !== 'loading'", path)

    def click(self, selector):
        selector = json.dumps(selector)
        self.expect(f"!!document.querySelector({selector}) && !document.querySelector({selector}).disabled", selector)
        self.js(f"document.querySelector({selector}).click()")

    def button(self, label, scope="body"):
        selection = f"[...document.querySelectorAll({json.dumps(scope + ' button')})].find(b => b.textContent.trim() === {json.dumps(label)})"
        self.expect(f"!!({selection}) && !({selection}).disabled", label)
        self.js(f"({selection}).click()")

    def fill(self, selector, value):
        target = json.dumps(selector)
        self.expect(f"!!document.querySelector({target})", selector)
        self.js(f"""(() => {{
            const el = document.querySelector({target});
            const prototype = Object.getPrototypeOf(el);
            Object.getOwnPropertyDescriptor(prototype, 'value').set.call(el, {json.dumps(value)});
            el.dispatchEvent(new Event('input', {{bubbles: true}}));
            el.dispatchEvent(new Event('change', {{bubbles: true}}));
        }})()""")

    def visible(self, content, scope="body"):
        self.expect(f"document.querySelector({json.dumps(scope)})?.innerText.includes({json.dumps(content)})", content)

    def upload(self, path):
        self.expect("!!document.querySelector('input[type=file]')", "screenshot file picker")
        root = self.send("DOM.getDocument")["root"]["nodeId"]
        node = self.send("DOM.querySelector", nodeId=root, selector="input[type=file]")["nodeId"]
        self.send("DOM.setFileInputFiles", nodeId=node, files=[str(path.resolve())])

    def login(self, email, password, destination):
        self.go("/login")
        self.fill("[name=email]", email)
        self.fill("[name=password]", password)
        self.button("Sign in")
        self.expect(f"location.pathname === {json.dumps(destination)}", destination)

    def viewport(self, width, height, mobile=False):
        self.send("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1, mobile=mobile)
        self.expect(f"innerWidth === {width}", f"viewport width {width}")
        assert self.js("document.documentElement.scrollWidth <= innerWidth + 1"), f"Horizontal page overflow at {width}px"


@contextmanager
def chromium(stack, directory):
    path = executable("BROWSER_BIN", ("google-chrome", "chromium", "chromium-browser", "msedge"), (
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    ))
    profile = directory / "chromium"
    profile.mkdir()
    arguments = [
        path, "--headless", "--disable-gpu", "--disable-background-networking", "--no-first-run",
        "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
        f"--ignore-certificate-errors-spki-list={stack.fingerprint}",
        "--remote-debugging-port=0", f"--user-data-dir={profile}", "about:blank",
    ]
    if os.getenv("PP_BROWSER_NO_SANDBOX") == "1":
        arguments.insert(1, "--no-sandbox")
    with (directory / "chromium.log").open("wb") as output:
        process = subprocess.Popen(arguments, stdout=output, stderr=subprocess.STDOUT)
    try:
        marker = profile / "DevToolsActivePort"
        wait_for(marker.is_file, "Chromium debugging port")
        port = marker.read_text().splitlines()[0]
        targets = wait_for(lambda: read_json(f"http://127.0.0.1:{port}/json"), "Chromium page")
        page = next(item for item in targets if item["type"] == "page")
        with connect(page["webSocketDebuggerUrl"], open_timeout=5) as client:
            browser = Browser(client, stack.origin)
            browser.send("Browser.setDownloadBehavior", behavior="allow", downloadPath=str(directory))
            yield browser
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
