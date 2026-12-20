"""Native disposable nginx routing, not public trust or live/AP acceptance.

Only high loopback ports and fixture TLS paths (including its include glob) are
substituted in the source configs. No installed config/key/service is consulted.
"""
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import signal
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import unittest

import test_tls_lifecycle as lifecycle_fixtures
from opikvm.tls_lifecycle import DOMAIN


class NginxProxyTests(unittest.TestCase):
    def test_native_sni_headers_upgrade_and_ap_acl(self):
        repo = Path(__file__).resolve().parents[1]
        observed = []
        observed_lock = threading.Lock()

        class Backend(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def setup(self):
                super().setup()
                self.connection.settimeout(3)

            def log_message(self, *args):
                pass

            def do_GET(self):
                record = {key.lower(): value for key, value in self.headers.items()}
                with observed_lock:
                    observed.append(record)
                if self.headers.get("Upgrade", "").lower() == "websocket":
                    # No HID or application websocket is opened by this fixture.
                    self.send_response(101)
                    self.send_header("Upgrade", "websocket")
                    self.send_header("Connection", "Upgrade")
                    self.end_headers()
                    self.close_connection = True
                else:
                    body = json.dumps(record).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

        with tempfile.TemporaryDirectory(prefix="opikvm-nginx-proxy-") as temporary:
            root = Path(temporary)
            # Module import and local instance: no imported TestCase discovery.
            factory = lifecycle_fixtures.LifecycleTests("runTest")
            factory.root = root
            engine = factory.engine()
            own_pair = factory.pair(engine, "good")
            default_pair = factory.pair(engine, "wrong")
            own_fp = engine.validate_pair(own_pair)["fingerprint"]
            default_der = ssl.PEM_cert_to_DER_cert(
                (default_pair / "certificate.pem").read_text())
            default_fp = hashlib.sha256(default_der).hexdigest()
            self.assertNotEqual(own_fp, default_fp)
            verified = ssl.create_default_context(cafile=str(engine.ca_file))
            # CERT_NONE is ONLY disposable default-fingerprint/routing evidence.
            routing_only = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            routing_only.check_hostname = False
            routing_only.verify_mode = ssl.CERT_NONE

            backend = ThreadingHTTPServer(("127.0.0.1", 0), Backend)
            backend.daemon_threads = True
            thread = threading.Thread(target=backend.serve_forever,
                                      kwargs={"poll_interval": .05}, daemon=True)
            process = None
            thread_started = False
            try:
                thread.start()
                thread_started = True
                # Reserve both ports simultaneously so HTTP and HTTPS differ.
                with socket.socket() as a, socket.socket() as b:
                    a.bind(("127.0.0.1", 0))
                    b.bind(("127.0.0.1", 0))
                    http_port, tls_port = a.getsockname()[1], b.getsockname()[1]
                self.assertGreater(http_port, 1024)
                self.assertGreater(tls_port, 1024)
                self.assertGreater(backend.server_port, 1024)
                enabled = root / "enabled"
                enabled.mkdir()
                source = (repo / "systemd/opikvm-nginx.conf").read_text()
                substitutions = {
                    "listen 80 default_server;": "listen 127.0.0.1:%s default_server;" % http_port,
                    "listen [::]:80 default_server;": "listen [::1]:%s default_server;" % http_port,
                    "listen 443 ssl;": "listen 127.0.0.1:%s ssl;" % tls_port,
                    "listen [::]:443 ssl;": "listen [::1]:%s ssl;" % tls_port,
                    "http://127.0.0.1:8000": "http://127.0.0.1:%s" % backend.server_port,
                    "/etc/opikvm/tls.crt": str(default_pair / "certificate.pem"),
                    "/etc/opikvm/tls.key": str(default_pair / "key.pem"),
                    "/etc/opikvm/tailnet-tls/enabled/*.conf": str(enabled / "*.conf"),
                }
                for old, new in substitutions.items():
                    self.assertIn(old, source)
                    source = source.replace(old, new)
                own_source = engine.server_config(own_pair).decode()
                for old, new in substitutions.items():
                    own_source = own_source.replace(old, new)
                (enabled / "own.conf").write_text(own_source)
                (root / "default.conf").write_text(source)
                config = root / "nginx.conf"
                config.write_text(
                    "daemon off;\nmaster_process on;\nworker_processes 1;\n"
                    "pid " + str(root / "nginx.pid") + ";\n"
                    "error_log " + str(root / "error.log") + ";\n"
                    "events {}\nhttp { access_log off; include "
                    + str(root / "default.conf") + "; }\n")
                argv = ["/usr/sbin/nginx", "-c", str(config), "-p", str(root)]
                checked = subprocess.run(argv + ["-t"], capture_output=True,
                                         text=True, timeout=3)
                self.assertEqual(checked.returncode, 0, checked.stderr)
                with (root / "process.log").open("wb") as log:
                    process = subprocess.Popen(argv, stdin=subprocess.DEVNULL,
                                               stdout=log, stderr=log,
                                               start_new_session=True)
                deadline = time.monotonic() + 3
                while True:
                    self.assertIsNone(process.poll(), (root / "process.log").read_text())
                    try:
                        with socket.create_connection(("127.0.0.1", tls_port), timeout=.1):
                            break
                    except OSError:
                        if time.monotonic() >= deadline:
                            self.fail("disposable nginx did not start within 3 seconds")
                        time.sleep(.025)

                def request(sni, host, upgrade=False, plain=False):
                    headers = {
                        "Host": host,
                        "X-Real-IP": "192.168.4.10",
                        "X-Forwarded-For": "192.168.4.10",
                        "X-Forwarded-Proto": "http",
                        "Forwarded": "for=192.168.4.10;proto=https",
                        "Connection": "Upgrade" if upgrade else "close",
                    }
                    if upgrade:
                        headers["Upgrade"] = "websocket"
                    payload = ("GET /fixture HTTP/1.1\r\n" + "".join(
                        "%s: %s\r\n" % item for item in headers.items()) + "\r\n").encode()
                    port = http_port if plain else tls_port
                    with socket.create_connection(("127.0.0.1", port), timeout=3) as raw:
                        raw.settimeout(3)
                        context = verified if sni == DOMAIN else routing_only
                        peer = raw if plain else context.wrap_socket(raw, server_hostname=sni)
                        try:
                            fingerprint = None if plain else hashlib.sha256(
                                peer.getpeercert(binary_form=True)).hexdigest()
                            peer.sendall(payload)
                            response = http.client.HTTPResponse(peer)
                            try:
                                response.begin()
                                status = response.status
                                result_headers = dict((k.lower(), v) for k, v in response.getheaders())
                                body = b"" if status == 101 else response.read(65536)
                            finally:
                                response.close()
                            return fingerprint, status, result_headers, body
                        finally:
                            if peer is not raw:
                                peer.close()

                # TLS selection is independent of the later HTTP Host routing.
                for sni in (None, "unknown.invalid", DOMAIN):
                    with self.subTest(sni=sni):
                        host = DOMAIN if sni == DOMAIN else "local.invalid"
                        fp, status, _, body = request(sni, host)
                        self.assertEqual(fp, own_fp if sni == DOMAIN else default_fp)
                        self.assertEqual(status, 200)
                        echoed = json.loads(body)
                        self.assertEqual(echoed["host"], host)
                        self.assertEqual(echoed["x-real-ip"], "127.0.0.1")
                        self.assertEqual(echoed["x-forwarded-proto"], "https")
                        if sni == DOMAIN:
                            self.assertEqual(echoed["x-forwarded-for"], "127.0.0.1")
                        before = len(observed)
                        fp, status, headers, _ = request(sni, host, upgrade=True)
                        self.assertEqual(fp, own_fp if sni == DOMAIN else default_fp)
                        self.assertEqual(status, 101)
                        self.assertEqual(headers["upgrade"].lower(), "websocket")
                        self.assertEqual(headers["connection"].lower(), "upgrade")
                        self.assertEqual(len(observed), before + 1)
                        upgraded = observed[-1]
                        for key in ("host", "x-real-ip", "x-forwarded-proto"):
                            self.assertEqual(upgraded[key], echoed[key])
                        self.assertEqual(upgraded["upgrade"].lower(), "websocket")
                        self.assertEqual(upgraded["connection"].lower(), "upgrade")

                # Host must never promote a no/foreign-SNI connection to own identity.
                for sni, host in ((None, DOMAIN), ("unknown.invalid", DOMAIN),
                                  (DOMAIN, "foreign.invalid")):
                    for upgrade in (False, True):
                        with self.subTest(rejected_sni=sni, host=host, upgrade=upgrade):
                            before = len(observed)
                            fp, status, _, _ = request(sni, host, upgrade=upgrade)
                            self.assertEqual(fp, own_fp if sni == DOMAIN else default_fp)
                            self.assertEqual(status, 421)
                            self.assertEqual(len(observed), before)

                for upgrade in (False, True):
                    with self.subTest(ap_http_spoof=upgrade):
                        before = len(observed)
                        _, status, _, _ = request(None, DOMAIN, upgrade=upgrade, plain=True)
                        self.assertEqual(status, 403)
                        self.assertEqual(len(observed), before)
            finally:
                if process is not None:
                    try:
                        os.killpg(process.pid, signal.SIGTERM)
                    except ProcessLookupError:
                        pass
                    try:
                        process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        pass
                    finally:
                        try:
                            os.killpg(process.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                        process.wait(timeout=3)
                if thread_started:
                    backend.shutdown()
                backend.server_close()
                if thread_started:
                    thread.join(3)
                    self.assertFalse(thread.is_alive(), "backend thread leaked")


if __name__ == "__main__":
    unittest.main()
