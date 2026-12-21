"""Connectors web integration ke tests.

Catalog + custom connector + web API + tool registration + doctor.
Sab temp dir me hota hai — asli .env / custom store kabhi touch nahi.
Custom connector call ke liye local chhota HTTP server khada hota hai,
bahar internet par kuch nahi jata.
Chalao: python -m unittest test_connectors_web -v
"""

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import blanc
import blanc_catalog
import blanc_doctor
import blanc_webapp


class FakeCustomAPI(BaseHTTPRequestHandler):
    """Custom connector ke peeche wali nakli API (sirf localhost)."""

    calls = []

    def log_message(self, *args):
        pass

    def _reply(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        FakeCustomAPI.calls.append({
            "method": self.command,
            "path": self.path,
            "api_key": self.headers.get("X-API-Key"),
            "body": body.decode("utf-8", "ignore"),
        })
        payload = json.dumps({"ok": True, "method": self.command,
                              "path": self.path}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    do_GET = _reply
    do_POST = _reply


class ConnectorsWebBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.env_path = base / ".env"
        self.env_path.write_text("", encoding="utf-8")
        self.store_path = base / "custom_connectors.json"
        self.audit_path = base / "workspace" / "audit_log.jsonl"
        self.server = None
        self.thread = None
        self.api_server = ThreadingHTTPServer(("127.0.0.1", 0), FakeCustomAPI)
        self.api_thread = threading.Thread(
            target=self.api_server.serve_forever, daemon=True)
        self.api_thread.start()
        self.api_base = f"http://127.0.0.1:{self.api_server.server_address[1]}/v1"
        FakeCustomAPI.calls = []

    def tearDown(self):
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
        self.api_server.shutdown()
        self.api_server.server_close()
        self.tmp.cleanup()

    def start(self, env=None, tools=None):
        self.server = blanc_webapp.make_server(
            host="127.0.0.1", port=0, env=env or {},
            env_path=str(self.env_path),
            custom_store_path=str(self.store_path),
            audit_path=str(self.audit_path), tools=tools)
        self.thread = threading.Thread(
            target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}"
        return self.server

    def request(self, method, path, body=None, headers=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(
            self.base_url + path, data=data, method=method,
            headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                text = resp.read().decode("utf-8")
                return resp.status, json.loads(text or "{}"), text
        except urllib.error.HTTPError as exc:
            text = exc.read().decode("utf-8")
            try:
                return exc.code, json.loads(text or "{}"), text
            except ValueError:
                return exc.code, {}, text

    def get(self, path, headers=None):
        return self.request("GET", path, headers=headers)

    def post(self, path, body, headers=None):
        return self.request("POST", path, body=body, headers=headers)


class CatalogWebTests(ConnectorsWebBase):
    def test_catalog_masked_and_categories(self):
        self.start(env={"GITHUB_TOKEN": "ghp_supersecretvalue99"})
        status, data, text = self.get("/api/connectors")
        self.assertEqual(status, 200)
        self.assertNotIn("ghp_supersecretvalue99", text)
        self.assertIn("Dev", data["categories"])
        by_id = {c["id"]: c for c in data["connectors"]}
        self.assertGreaterEqual(len(by_id), 30)
        github = by_id["github"]
        self.assertTrue(github["configured"])
        self.assertIn(github["status"], ("configured", "ready"))
        self.assertTrue(github["enabled"])
        token_field = [f for f in github["fields"] if f["secret"]][0]
        self.assertEqual(token_field["type"], "password")
        self.assertTrue(token_field["masked"].startswith("****"))
        self.assertEqual(token_field["value"], "")
        self.assertFalse(by_id["gmail"]["configured"])
        # test config (auth header template) browser ko nahi jati
        self.assertNotIn("auth_header", text)

    def test_connect_save_test_disconnect_enable(self):
        self.start()
        status, data, text = self.post("/api/connectors/connect", {
            "id": "github", "fields": {"token": "ghp_nayasecret12345"}})
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertNotIn("ghp_nayasecret12345", text)
        self.assertIn("GITHUB_TOKEN=ghp_nayasecret12345",
                      self.env_path.read_text(encoding="utf-8"))
        _, data, _ = self.get("/api/connectors")
        github = {c["id"]: c for c in data["connectors"]}["github"]
        self.assertTrue(github["configured"])

        # Test button: catalog test mocked hai, asal network nahi jayega
        with mock.patch.object(
                blanc_catalog, "test_connector",
                return_value={"ok": True, "message": "Connection chal gaya bro."}) as fake:
            status, data, _ = self.post("/api/connectors/test", {"id": "github"})
            self.assertEqual(status, 200)
            self.assertTrue(data["ok"])
            self.assertIn("chal gaya", data["message"])
            fake.assert_called_once()
            self.assertEqual(fake.call_args[0][0], "github")

        # band / chalu toggle
        status, data, _ = self.post("/api/connectors/enable",
                                    {"id": "github", "enabled": False})
        self.assertTrue(data["ok"])
        self.assertFalse(data["connector"]["enabled"])
        status, data, _ = self.post("/api/connectors/enable",
                                    {"id": "github", "enabled": True})
        self.assertTrue(data["connector"]["enabled"])

        # disconnect: secret .env se hat jaye, status wapas setup baki
        status, data, text = self.post("/api/connectors/disconnect",
                                       {"id": "github"})
        self.assertTrue(data["ok"])
        self.assertNotIn("ghp_nayasecret12345",
                         self.env_path.read_text(encoding="utf-8"))
        _, data, _ = self.get("/api/connectors")
        github = {c["id"]: c for c in data["connectors"]}["github"]
        self.assertFalse(github["configured"])

    def test_connect_validation(self):
        self.start()
        status, data, _ = self.post("/api/connectors/connect",
                                    {"id": "github", "fields": {}})
        self.assertEqual(status, 400)
        status, data, _ = self.post("/api/connectors/connect",
                                    {"fields": {"token": "x"}})
        self.assertEqual(status, 400)


class CustomConnectorWebTests(ConnectorsWebBase):
    def _add_custom(self):
        status, data, text = self.post("/api/connectors/custom", {
            "name": "Meri Shop API",
            "base_url": self.api_base,
            "auth_type": "api_key",
            "header_name": "X-API-Key",
            "username": "",
            "secret": "shop-secret-98765",
            "endpoints": [
                {"name": "orders_list", "method": "GET", "path": "/orders",
                 "description": "Orders dekho"},
                {"name": "order_banao", "method": "POST", "path": "/orders",
                 "description": "Naya order"},
            ],
        })
        self.assertEqual(status, 200, text)
        self.assertTrue(data["ok"])
        self.assertNotIn("shop-secret-98765", text)
        return data["custom"]["id"]

    def test_custom_add_list_call_read_and_write_gate(self):
        self.start()
        cid = self._add_custom()

        status, data, text = self.get("/api/connectors/custom")
        self.assertEqual(status, 200)
        self.assertEqual(len(data["custom"]), 1)
        self.assertNotIn("shop-secret-98765", text)
        self.assertTrue(data["custom"][0]["secret_masked"].startswith("****"))
        self.assertEqual(len(data["custom"][0]["endpoints"]), 2)

        # read call bina approval chalega, secret header me jayega
        status, data, text = self.post("/api/connectors/custom/call", {
            "id": cid, "endpoint": "orders_list",
            "params": {"limit": 5}, "body": None, "approved": False})
        self.assertEqual(status, 200, text)
        self.assertTrue(data["ok"])
        self.assertEqual(FakeCustomAPI.calls[-1]["method"], "GET")
        self.assertEqual(FakeCustomAPI.calls[-1]["api_key"], "shop-secret-98765")
        self.assertNotIn("shop-secret-98765", text)

        # write bina approval: web layer hi rok dega, API tak nahi jayega
        before = len(FakeCustomAPI.calls)
        status, data, _ = self.post("/api/connectors/custom/call", {
            "id": cid, "endpoint": "order_banao",
            "params": None, "body": {"item": "kurta"}, "approved": False})
        self.assertEqual(status, 403)
        self.assertTrue(data["needs_approval"])
        self.assertEqual(len(FakeCustomAPI.calls), before)

        # write approval ke saath chalega
        status, data, text = self.post("/api/connectors/custom/call", {
            "id": cid, "endpoint": "order_banao",
            "params": None, "body": {"item": "kurta"}, "approved": True})
        self.assertEqual(status, 200, text)
        self.assertTrue(data["ok"])
        self.assertEqual(FakeCustomAPI.calls[-1]["method"], "POST")
        self.assertIn("kurta", FakeCustomAPI.calls[-1]["body"])

        # hatao
        status, data, _ = self.post("/api/connectors/custom/remove",
                                    {"id": cid})
        self.assertTrue(data["ok"])
        _, data, _ = self.get("/api/connectors/custom")
        self.assertEqual(data["custom"], [])

    def test_custom_validation(self):
        self.start()
        status, _, _ = self.post("/api/connectors/custom", {
            "name": "", "base_url": "", "endpoints": []})
        self.assertEqual(status, 400)
        status, _, _ = self.post("/api/connectors/custom", {
            "name": "X", "base_url": "https://api.example.com",
            "auth_type": "galat",
            "endpoints": [{"name": "a", "method": "GET", "path": "/a"}]})
        self.assertEqual(status, 400)


class PinAndPageTests(ConnectorsWebBase):
    def test_pin_protects_connector_apis(self):
        self.start(env={"BLANC_WEB_PIN": "4321"})
        for method, path, body in (
                ("GET", "/api/connectors", None),
                ("GET", "/api/connectors/custom", None),
                ("GET", "/api/full-permission", None),
                ("GET", "/api/audit", None),
                ("POST", "/api/connectors/connect",
                 {"id": "github", "fields": {"token": "x"}}),
                ("POST", "/api/connectors/custom/call",
                 {"id": "x", "endpoint": "y"}),
                ("POST", "/api/full-permission", {"enabled": True})):
            status, _, _ = self.request(method, path, body=body)
            self.assertEqual(status, 401, path)
        status, data, _ = self.get("/api/connectors",
                                   headers={"X-Blanc-Pin": "4321"})
        self.assertEqual(status, 200)
        self.assertIn("connectors", data)

    def test_page_has_connectors_ui_and_sidebar(self):
        page = blanc_webapp.render_page()
        for marker in ('class="sidebar"', 'id="conn-search"',
                       'id="conn-category"', 'id="conn-grid"',
                       'id="custom-name"', 'id="custom-add-endpoint"',
                       'id="custom-save"', 'id="custom-list"',
                       'id="full-permission-toggle"', 'id="audit-out"',
                       "Custom Connector banao", "Full Permission Mode"):
            self.assertIn(marker, page)


class ToolRegistrationTests(unittest.TestCase):
    def test_connector_tools_registered(self):
        names = [t["function"]["name"] for t in blanc.TOOL_SCHEMAS]
        for name in ("connector_list", "connector_status", "connector_call"):
            self.assertIn(name, names)
        # extra module ke specs bhi register hone chahiye (duplicate chhod kar)
        try:
            import blanc_connectors_extra as extra
        except Exception:
            extra = None
        if extra is not None:
            for spec in extra.TOOL_SPECS:
                self.assertIn(spec["name"], names, spec["name"])
            self.assertGreaterEqual(len(names), 100)
        self.assertEqual(len(names), len(set(names)), "duplicate tool naam")

    def test_every_schema_has_method_and_connector_tools_work(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            memory = blanc.MemoryStore(base / "test.db")
            tools = blanc.Tools(
                base / "ws", memory,
                blanc.ApprovalGate(approver=lambda d: False),
                env={}, custom_store_path=base / "custom.json")
            try:
                for schema in blanc.TOOL_SCHEMAS:
                    name = schema["function"]["name"]
                    self.assertTrue(
                        callable(getattr(tools, name, None)), name)
                status = tools.connector_status()
                self.assertIn("Connector status", status)
                self.assertIn("github", tools.connector_list("Dev"))
                one = tools.connector_status("github")
                self.assertIn("Connectors page", one)
            finally:
                memory.close()

    def test_doctor_includes_connectors_without_secret(self):
        with tempfile.TemporaryDirectory() as tmp:
            checks = blanc_doctor.doctor(
                {"GITHUB_TOKEN": "ghp_doctorsecret777"}, Path(tmp))
            report = blanc_doctor.format_report(checks)
            self.assertIn("Connectors catalog", report)
            self.assertIn("Custom connectors", report)
            self.assertIn("GitHub", report)
            self.assertNotIn("ghp_doctorsecret777", report)


if __name__ == "__main__":
    unittest.main()
