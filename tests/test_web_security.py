from __future__ import annotations

import contextlib
import io
import json
import socket
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.cookies import SimpleCookie
from pathlib import Path

from hapa_wisdom_studio.server import (
    CSRF_COOKIE_NAME,
    CSRF_HEADER_NAME,
    SESSION_COOKIE_NAME,
    ServerSecurityConfiguration,
    WisdomHTTPServer,
    WisdomHandler,
    server_security_configuration,
)


TOKEN = "studio-test-token-that-is-long-and-never-public-123456"


class WebSecurityBoundaryTests(unittest.TestCase):
    def test_narrative_bearer_word_preserved_and_credentials_redacted(self) -> None:
        from types import SimpleNamespace
        handler=object.__new__(WisdomHandler)
        handler.server=SimpleNamespace(sensitive_values={TOKEN,'knownplainsecret'})
        prose='The immense power did not give its bearer an ending. Its bearer stopped on a dry strip.'
        self.assertEqual(prose,handler._redact_sensitive_text(prose))
        for value in ['Bearer tiny','authorization: bearer tiny','bearer token-123','bearer abcdefghijklmnopqrstuvwxyz','bearer abc.def.ghi','bearer knownplainsecret',TOKEN,'?token=tiny']:
            with self.subTest(value=value):self.assertIn('[REDACTED]',handler._redact_sensitive_text(value))

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "security.sqlite3"
        self.server, self.thread, self.base = self.start_server()

    def tearDown(self) -> None:
        self.stop_server(self.server, self.thread)
        self.temp.cleanup()

    def start_server(self, **options):
        server = WisdomHTTPServer(
            ("127.0.0.1", 0),
            db_path=self.db_path,
            token=TOKEN,
            **options,
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        return server, thread, base

    @staticmethod
    def stop_server(server, thread) -> None:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)

    @staticmethod
    def request(base, path, method="GET", body=None, headers=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(
            base + path,
            data=data,
            method=method,
            headers=headers or {},
        )
        try:
            response = urllib.request.urlopen(request, timeout=4)
        except urllib.error.HTTPError as error:
            response = error
        raw = response.read()
        content_type = response.headers.get("Content-Type", "")
        payload = json.loads(raw) if raw and "json" in content_type else raw
        return response.code, payload, response.headers

    def session(self):
        status, payload, headers = self.request(self.base, "/session")
        self.assertEqual(200, status)
        self.assertEqual({"ok": True, "csrfHeader": CSRF_HEADER_NAME}, payload)
        set_cookies = headers.get_all("Set-Cookie")
        self.assertEqual(2, len(set_cookies))
        cookies = SimpleCookie()
        for value in set_cookies:
            cookies.load(value)
        cookie_header = "; ".join(
            f"{name}={morsel.value}" for name, morsel in cookies.items()
        )
        return cookies, cookie_header, set_cookies

    def test_uniform_security_headers_cover_public_static_authenticated_and_errors(self) -> None:
        cases = [
            ("/health", {}),
            ("/", {}),
            ("/v1/projects", {}),
            ("/v1/projects", {"Authorization": f"Bearer {TOKEN}"}),
        ]
        required = {
            "Cache-Control": "no-store",
            "Cross-Origin-Opener-Policy": "same-origin",
            "Cross-Origin-Resource-Policy": "same-origin",
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "X-Permitted-Cross-Domain-Policies": "none",
        }
        for path, request_headers in cases:
            with self.subTest(path=path, authenticated=bool(request_headers)):
                _, _, headers = self.request(self.base, path, headers=request_headers)
                for name, expected in required.items():
                    self.assertEqual(expected, headers.get(name))
                self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
                self.assertIn("camera=()", headers["Permissions-Policy"])
                self.assertIsNone(headers.get("Access-Control-Allow-Origin"))
                self.assertNotIn("Python", headers.get("Server", ""))
        status, payload, headers = self.request(
            self.base,
            "/v1/projects",
            method="OPTIONS",
            headers={"Origin": "https://attacker.invalid"},
        )
        self.assertEqual(405, status)
        self.assertEqual("cross_origin_preflight_not_allowed", payload["code"])
        self.assertIsNone(headers.get("Access-Control-Allow-Origin"))

    def test_public_bundle_uses_catalog_identity_without_private_paths(self) -> None:
        status, payload, _ = self.request(self.base, "/app.js")
        self.assertEqual(200, status)
        javascript = payload.decode("utf-8")
        self.assertIn("hapa-wisdom-card-catalog", javascript)
        self.assertNotIn("/Users/calderwong/", javascript)
        self.assertNotIn("boba-tea-strum-set", javascript)
        self.assertNotIn("hapa_card_catalog.csv", javascript)

    def test_browser_session_mutations_require_exact_origin_and_bound_double_submit(self) -> None:
        cookies, cookie_header, set_cookies = self.session()
        self.assertIn("HttpOnly", next(item for item in set_cookies if SESSION_COOKIE_NAME in item))
        self.assertNotIn("HttpOnly", next(item for item in set_cookies if CSRF_COOKIE_NAME in item))
        self.assertTrue(all("SameSite=Strict" in item for item in set_cookies))
        self.assertTrue(all("Secure" not in item for item in set_cookies))

        status, payload, _ = self.request(
            self.base,
            "/v1/projects",
            headers={"Cookie": cookie_header},
        )
        self.assertEqual(200, status)
        self.assertEqual([], payload["items"])

        base_headers = {"Cookie": cookie_header, "Content-Type": "application/json"}
        cases = [
            (base_headers, "missing origin"),
            ({**base_headers, "Origin": self.base}, "missing csrf header"),
            (
                {
                    **base_headers,
                    "Origin": "https://attacker.invalid",
                    CSRF_HEADER_NAME: cookies[CSRF_COOKIE_NAME].value,
                },
                "cross origin",
            ),
            (
                {
                    **base_headers,
                    "Origin": self.base,
                    CSRF_HEADER_NAME: "wrong-csrf-value",
                },
                "unbound csrf",
            ),
        ]
        for headers, label in cases:
            with self.subTest(label=label):
                status, payload, _ = self.request(
                    self.base,
                    "/v1/projects",
                    "POST",
                    {"name": "Forbidden"},
                    headers,
                )
                self.assertEqual(403, status)
                self.assertEqual("csrf_validation_failed", payload["code"])

        status, project, _ = self.request(
            self.base,
            "/v1/projects",
            "POST",
            {"name": "Session Project"},
            {
                **base_headers,
                "Origin": self.base,
                "Sec-Fetch-Site": "same-origin",
                CSRF_HEADER_NAME: cookies[CSRF_COOKIE_NAME].value,
            },
        )
        self.assertEqual(200, status)
        self.assertEqual("Session Project", project["name"])

    def test_legacy_session_cookie_can_refresh_into_csrf_pair(self) -> None:
        cookies, _, _ = self.session()
        legacy_cookie = f"{SESSION_COOKIE_NAME}={cookies[SESSION_COOKIE_NAME].value}"
        status, payload, _ = self.request(
            self.base,
            "/v1/projects",
            "POST",
            {"name": "Legacy Cookie"},
            {
                "Cookie": legacy_cookie,
                "Origin": self.base,
                "Content-Type": "application/json",
            },
        )
        self.assertEqual(403, status)
        self.assertEqual("csrf_validation_failed", payload["code"])

        status, payload, headers = self.request(
            self.base,
            "/session",
            headers={"Cookie": legacy_cookie},
        )
        self.assertEqual(200, status)
        self.assertEqual(CSRF_HEADER_NAME, payload["csrfHeader"])
        self.assertEqual(2, len(headers.get_all("Set-Cookie")))

    def test_bearer_path_is_csrf_independent_but_host_and_url_credentials_fail_closed(self) -> None:
        bearer = {"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"}
        status, project, _ = self.request(
            self.base,
            "/v1/projects",
            "POST",
            {"name": "Agent Project"},
            {**bearer, "Origin": "https://attacker.invalid"},
        )
        self.assertEqual(200, status)
        self.assertEqual("Agent Project", project["name"])

        leaked = "url-secret-that-must-never-appear"
        status, payload, _ = self.request(
            self.base,
            f"/v1/projects?access_token={leaked}",
            headers=bearer,
        )
        self.assertEqual(400, status)
        self.assertEqual("credentials_in_url_forbidden", payload["code"])
        self.assertNotIn(leaked, json.dumps(payload))

        status, payload, _ = self.request(
            self.base,
            "/health",
            headers={"Host": "attacker.invalid"},
        )
        self.assertEqual(421, status)
        self.assertEqual("host_not_allowed", payload["code"])

    def test_tokens_are_absent_from_status_errors_referrers_and_logs(self) -> None:
        leaked = "log-and-error-secret-value"
        capture = io.StringIO()
        with contextlib.redirect_stderr(capture):
            status, payload, _ = self.request(
                self.base,
                f"/health?token={leaked}",
            )
            self.assertEqual(400, status)
            status2, payload2, _ = self.request(
                self.base,
                "/v1/projects",
                headers={"Authorization": f"Bearer {leaked}"},
            )
            self.assertEqual(401, status2)
        combined = json.dumps([payload, payload2]) + capture.getvalue()
        self.assertNotIn(leaked, combined)
        self.assertNotIn(TOKEN, combined)
        status, health, _ = self.request(self.base, "/health")
        self.assertEqual(200, status)
        serialized = json.dumps(health)
        self.assertNotIn(TOKEN, serialized)
        self.assertNotIn(str(self.db_path), serialized)
        self.assertEqual("local-private", health["storage"])

    def test_rate_body_media_and_transfer_limits_return_stable_errors(self) -> None:
        limited, limited_thread, limited_base = self.start_server(
            rate_limits={"public-read": (2, 60)},
            body_limits={"default": 64, "large": 128},
        )
        self.addCleanup(self.stop_server, limited, limited_thread)
        self.assertEqual(200, self.request(limited_base, "/health")[0])
        self.assertEqual(200, self.request(limited_base, "/health")[0])
        status, payload, headers = self.request(limited_base, "/health")
        self.assertEqual(429, status)
        self.assertEqual("rate_limited", payload["code"])
        self.assertGreaterEqual(int(headers["Retry-After"]), 1)

        bearer = {"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"}
        status, payload, _ = self.request(
            limited_base,
            "/v1/projects",
            "POST",
            {"name": "x" * 200},
            bearer,
        )
        self.assertEqual(413, status)
        self.assertEqual("request_body_too_large", payload["code"])

        status, payload, _ = self.request(
            limited_base,
            "/v1/projects",
            "POST",
            None,
            {"Authorization": f"Bearer {TOKEN}", "Content-Type": "text/plain", "Content-Length": "1"},
        )
        self.assertIn(status, {400, 415})

        host = f"127.0.0.1:{limited.server_address[1]}"
        with socket.create_connection(limited.server_address, timeout=2) as client:
            client.sendall(
                (
                    "POST /v1/projects HTTP/1.1\r\n"
                    f"Host: {host}\r\n"
                    f"Authorization: Bearer {TOKEN}\r\n"
                    "Content-Type: application/json\r\n"
                    "Transfer-Encoding: chunked\r\n"
                    "Connection: close\r\n\r\n0\r\n\r\n"
                ).encode("ascii")
            )
            response = client.recv(4096)
        self.assertIn(b"400", response.split(b"\r\n", 1)[0])
        self.assertNotIn(TOKEN.encode("ascii"), response)

    def test_slow_drip_body_has_absolute_deadline_without_echoing_request_material(self) -> None:
        slow, slow_thread, _ = self.start_server(request_timeout_seconds=0.15)
        self.addCleanup(self.stop_server, slow, slow_thread)
        host = f"127.0.0.1:{slow.server_address[1]}"
        started = time.monotonic()
        with socket.create_connection(slow.server_address, timeout=2) as client:
            client.sendall(
                (
                    "POST /v1/projects HTTP/1.1\r\n"
                    f"Host: {host}\r\n"
                    f"Authorization: Bearer {TOKEN}\r\n"
                    "Content-Type: application/json\r\n"
                    "Content-Length: 20\r\n"
                    "Connection: close\r\n\r\n"
                ).encode("ascii")
            )
            for byte in b'{"name":"slow-body"}':
                try:
                    client.sendall(bytes([byte]))
                except (BrokenPipeError, ConnectionResetError, OSError):
                    break
                time.sleep(0.04)
            client.settimeout(2)
            chunks = []
            while True:
                try:
                    chunk = client.recv(4096)
                except (socket.timeout, ConnectionResetError):
                    break
                if not chunk:
                    break
                chunks.append(chunk)
        response = b"".join(chunks)
        self.assertIn(b"408", response.split(b"\r\n", 1)[0])
        self.assertIn(b"request_body_timeout", response)
        self.assertNotIn(TOKEN.encode("ascii"), response)
        self.assertLess(time.monotonic() - started, 1.0)

    def test_slow_drip_headers_have_absolute_deadline_and_safe_response(self) -> None:
        slow, slow_thread, _ = self.start_server(request_timeout_seconds=0.15)
        self.addCleanup(self.stop_server, slow, slow_thread)
        host = f"127.0.0.1:{slow.server_address[1]}"
        started = time.monotonic()
        with socket.create_connection(slow.server_address, timeout=2) as client:
            client.sendall(
                (
                    "GET /health HTTP/1.1\r\n"
                    f"Host: {host}\r\n"
                    "X-Slow:"
                ).encode("ascii")
            )
            for _ in range(12):
                try:
                    client.sendall(b" ")
                except (BrokenPipeError, ConnectionResetError, OSError):
                    break
                time.sleep(0.04)
            client.settimeout(2)
            chunks = []
            while True:
                try:
                    chunk = client.recv(4096)
                except (socket.timeout, ConnectionResetError):
                    break
                if not chunk:
                    break
                chunks.append(chunk)
        response = b"".join(chunks)
        self.assertIn(b"408", response.split(b"\r\n", 1)[0])
        self.assertIn(b"request_header_timeout", response)
        self.assertIn(b"Referrer-Policy: no-referrer", response)
        self.assertNotIn(TOKEN.encode("ascii"), response)
        self.assertLess(time.monotonic() - started, 1.0)

    def test_non_loopback_requires_strong_token_https_origin_and_tls_files(self) -> None:
        with self.assertRaisesRegex(ValueError, "valid secure configuration"):
            WisdomHTTPServer(
                ("0.0.0.0", 8443),
                db_path=self.db_path,
                token=TOKEN,
                security_config=ServerSecurityConfiguration(
                    loopback=True,
                    public_origin="http://127.0.0.1:8443",
                    secure_cookies=False,
                ),
            )
        with self.assertRaisesRegex(ValueError, "explicit secure configuration"):
            server_security_configuration("0.0.0.0", 8443, TOKEN, {})
        with self.assertRaisesRegex(ValueError, "strong server token"):
            server_security_configuration(
                "0.0.0.0",
                8443,
                "weak",
                {"HAPA_WISDOM_STUDIO_ALLOW_NON_LOOPBACK": "1"},
            )
        certificate = Path(self.temp.name) / "server.crt"
        key = Path(self.temp.name) / "server.key"
        certificate.write_text("test certificate", encoding="utf-8")
        key.write_text("test key", encoding="utf-8")
        environment = {
            "HAPA_WISDOM_STUDIO_ALLOW_NON_LOOPBACK": "1",
            "HAPA_WISDOM_STUDIO_PUBLIC_ORIGIN": "https://studio.example:8443",
            "HAPA_WISDOM_STUDIO_TLS_CERT_FILE": str(certificate),
            "HAPA_WISDOM_STUDIO_TLS_KEY_FILE": str(key),
        }
        configuration = server_security_configuration(
            "0.0.0.0",
            8443,
            TOKEN,
            environment,
        )
        self.assertFalse(configuration.loopback)
        self.assertTrue(configuration.secure_cookies)
        self.assertEqual("https://studio.example:8443", configuration.public_origin)
        for unsafe_origin in (
            "http://studio.example:8443",
            "https://user:secret@studio.example:8443",
            "https://studio.example:8443/?token=secret",
        ):
            with self.subTest(origin=unsafe_origin), self.assertRaises(ValueError):
                server_security_configuration(
                    "0.0.0.0",
                    8443,
                    TOKEN,
                    {**environment, "HAPA_WISDOM_STUDIO_PUBLIC_ORIGIN": unsafe_origin},
                )


if __name__ == "__main__":
    unittest.main()
