#!/usr/bin/env python3
"""blanc_whatsapp + blanc_bugbounty ke tests. Sab mocked, koi network nahi.

Chalao: python -m unittest test_whatsapp_bugbounty -v
"""
import hashlib
import hmac
import json
import os
import tempfile
import threading
import time
import unittest

import blanc_bugbounty as bb
import blanc_whatsapp as wa

ENV = {
    "WHATSAPP_TOKEN": "test-token-secret",
    "WHATSAPP_PHONE_NUMBER_ID": "1234567890",
    "WHATSAPP_VERIFY_TOKEN": "mera-verify-secret",
    "WHATSAPP_ALLOWED_NUMBERS": "919876543210, 14155550123",
    "WHATSAPP_APP_SECRET": "app-secret-test",
}
OWNER = "919876543210"
OUTSIDER = "919999999999"


def make_payload(sender, text, name="Lavish"):
    return {
        "object": "whatsapp_business_account",
        "entry": [{
            "id": "WABA_ID",
            "changes": [{
                "field": "messages",
                "value": {
                    "messaging_product": "whatsapp",
                    "contacts": [{"profile": {"name": name}, "wa_id": sender}],
                    "messages": [{
                        "from": sender,
                        "id": "wamid.TEST1",
                        "timestamp": "1700000000",
                        "type": "text",
                        "text": {"body": text},
                    }],
                },
            }],
        }],
    }


class FakeClient:
    def __init__(self):
        self.sent = []  # (to, text)

    def send_text(self, to, text):
        self.sent.append((to, text))
        return {"messages": [{"id": "wamid.OUT"}]}


class WhatsAppSetupTest(unittest.TestCase):
    def test_setup_message_missing_config(self):
        msg = wa.setup_message({})
        self.assertIsNotNone(msg)
        for key in ("WHATSAPP_TOKEN", "WHATSAPP_PHONE_NUMBER_ID",
                    "WHATSAPP_VERIFY_TOKEN", "WHATSAPP_ALLOWED_NUMBERS"):
            self.assertIn(key, msg)

    def test_setup_message_complete_is_none(self):
        self.assertIsNone(wa.setup_message(ENV))

    def test_verify_webhook_ok(self):
        params = {"hub.mode": "subscribe",
                  "hub.verify_token": "mera-verify-secret",
                  "hub.challenge": "challenge-123"}
        self.assertEqual(wa.verify_webhook(params, ENV), "challenge-123")

    def test_verify_webhook_bad_token(self):
        params = {"hub.mode": "subscribe",
                  "hub.verify_token": "galat-token",
                  "hub.challenge": "challenge-123"}
        self.assertIsNone(wa.verify_webhook(params, ENV))

    def test_verify_webhook_bad_mode(self):
        params = {"hub.mode": "unsubscribe",
                  "hub.verify_token": "mera-verify-secret",
                  "hub.challenge": "challenge-123"}
        self.assertIsNone(wa.verify_webhook(params, ENV))

    def test_signature_ok_and_bad(self):
        body = b'{"entry": []}'
        digest = hmac.new(b"app-secret-test", body, hashlib.sha256).hexdigest()
        self.assertTrue(wa.verify_signature(body, "sha256=" + digest,
                                            "app-secret-test"))
        self.assertFalse(wa.verify_signature(body, "sha256=" + "0" * 64,
                                             "app-secret-test"))
        self.assertFalse(wa.verify_signature(body, None, "app-secret-test"))
        self.assertFalse(wa.verify_signature(body, digest, "app-secret-test"))

    def test_signature_no_secret_configured_returns_true(self):
        self.assertTrue(wa.verify_signature(b"{}", None, ""))
        self.assertTrue(wa.verify_signature(b"{}", "sha256=galat", None))

    def test_parse_messages_fixture(self):
        payload = make_payload(OWNER, "hello bro")
        # ek non-text message bhi daalo, wo ignore hona chahiye
        payload["entry"][0]["changes"][0]["value"]["messages"].append(
            {"from": OWNER, "id": "wamid.IMG", "type": "image",
             "image": {"id": "media1"}})
        messages = wa.parse_messages(payload)
        self.assertEqual(messages, [{"from": OWNER, "text": "hello bro",
                                     "id": "wamid.TEST1", "name": "Lavish"}])

    def test_parse_messages_garbage(self):
        self.assertEqual(wa.parse_messages(None), [])
        self.assertEqual(wa.parse_messages({}), [])
        self.assertEqual(wa.parse_messages({"entry": "galat"}), [])

    def test_normalize_and_allowlist(self):
        self.assertEqual(wa.normalize_number("+91 98765-43210"), OWNER)
        self.assertTrue(wa.is_allowed("+91 98765 43210", ENV))
        self.assertTrue(wa.is_allowed("14155550123", ENV))
        self.assertFalse(wa.is_allowed(OUTSIDER, ENV))
        self.assertFalse(wa.is_allowed("", ENV))


class WhatsAppClientTest(unittest.TestCase):
    def test_send_text_payload_shape_and_auth_header(self):
        calls = []

        def fake_transport(url, headers, data):
            calls.append((url, headers, data))
            return {"messages": [{"id": "wamid.OUT1"}]}

        client = wa.WhatsAppClient(ENV, transport=fake_transport)
        result = client.send_text("+91 98765-43210", "hello bro")
        self.assertEqual(result, {"messages": [{"id": "wamid.OUT1"}]})
        url, headers, data = calls[0]
        self.assertEqual(
            url, "https://graph.facebook.com/v21.0/1234567890/messages")
        self.assertEqual(headers["Authorization"], "Bearer test-token-secret")
        self.assertEqual(headers["Content-Type"], "application/json")
        payload = json.loads(data.decode("utf-8"))
        self.assertEqual(payload["messaging_product"], "whatsapp")
        self.assertEqual(payload["to"], OWNER)
        self.assertEqual(payload["type"], "text")
        self.assertEqual(payload["text"]["body"], "hello bro")

    def test_send_text_custom_version_and_no_token_leak(self):
        env = dict(ENV, WHATSAPP_API_VERSION="v22.0")
        urls = []
        client = wa.WhatsAppClient(
            env, transport=lambda url, h, d: urls.append(url) or {})
        client.send_text(OWNER, "hi")
        self.assertIn("/v22.0/", urls[0])
        self.assertNotIn("test-token-secret", repr(client))

    def test_send_text_missing_config_raises(self):
        client = wa.WhatsAppClient({}, transport=lambda u, h, d: {})
        with self.assertRaises(RuntimeError):
            client.send_text(OWNER, "hi")


class WhatsAppApproverTest(unittest.TestCase):
    def _run_request(self, approver, description="mail bheju?"):
        outcome = {}
        thread = threading.Thread(
            target=lambda: outcome.__setitem__(
                "result", approver.request(description)))
        thread.start()
        deadline = time.time() + 5
        while not approver.pending and time.time() < deadline:
            time.sleep(0.01)
        return thread, outcome

    def test_approval_haan_resolves_true(self):
        client = FakeClient()
        approver = wa.WhatsAppApprover(client, OWNER, timeout=5)
        thread, outcome = self._run_request(approver)
        self.assertTrue(approver.pending)
        self.assertEqual(client.sent[0][0], OWNER)
        self.assertIn("Allow karu? haan/na me jawab do", client.sent[0][1])
        self.assertIs(approver.resolve("haan"), True)
        thread.join(5)
        self.assertIs(outcome["result"], True)
        self.assertFalse(approver.pending)

    def test_approval_na_resolves_false(self):
        client = FakeClient()
        approver = wa.WhatsAppApprover(client, OWNER, timeout=5)
        thread, outcome = self._run_request(approver)
        self.assertIs(approver.resolve("na"), False)
        thread.join(5)
        self.assertIs(outcome["result"], False)

    def test_approval_yes_allow_and_mana_words(self):
        self.assertIs(wa.parse_yes_no("yes"), True)
        self.assertIs(wa.parse_yes_no("allow"), True)
        self.assertIs(wa.parse_yes_no("Haan kar do"), True)
        self.assertIs(wa.parse_yes_no("mana"), False)
        self.assertIs(wa.parse_yes_no("no"), False)
        self.assertIsNone(wa.parse_yes_no("kuch aur kaam karo"))

    def test_approval_timeout_is_false(self):
        client = FakeClient()
        approver = wa.WhatsAppApprover(client, OWNER, timeout=0.2)
        start = time.time()
        self.assertFalse(approver.request("delete karu?"))
        self.assertLess(time.time() - start, 3)
        self.assertFalse(approver.pending)

    def test_approval_unrecognized_reply_keeps_waiting(self):
        client = FakeClient()
        approver = wa.WhatsAppApprover(client, OWNER, timeout=5)
        thread, outcome = self._run_request(approver)
        self.assertIsNone(approver.resolve("ruk ja sochta hu"))
        self.assertTrue(approver.pending)
        approver.resolve("haan")
        thread.join(5)
        self.assertIs(outcome["result"], True)


class WhatsAppBotTest(unittest.TestCase):
    def make_bot(self, runner, env=None, holder=None):
        client = FakeClient()
        bot = wa.WhatsAppBot(runner, env or dict(ENV), client=client,
                             approver_holder=holder)
        return bot, client

    def signed(self, payload):
        raw = json.dumps(payload).encode("utf-8")
        digest = hmac.new(b"app-secret-test", raw, hashlib.sha256).hexdigest()
        return raw, "sha256=" + digest

    def test_allowlist_block_runner_not_called(self):
        calls = []
        bot, client = self.make_bot(lambda text, mode: calls.append(text))
        payload = make_payload(OUTSIDER, "hello")
        raw, sig = self.signed(payload)
        result = bot.handle_payload(payload, raw_body=raw, signature=sig)
        self.assertTrue(result["ok"])
        self.assertEqual(result["handled"], 0)
        self.assertEqual(result["blocked"], 1)
        self.assertEqual(result["replies"], [])
        self.assertEqual(calls, [])
        self.assertEqual(client.sent, [])

    def test_bad_signature_no_processing(self):
        calls = []
        bot, client = self.make_bot(lambda text, mode: calls.append(text))
        payload = make_payload(OWNER, "hello")
        raw, _sig = self.signed(payload)
        result = bot.handle_payload(payload, raw_body=raw,
                                    signature="sha256=" + "0" * 64)
        self.assertFalse(result["ok"])
        self.assertEqual(result["handled"], 0)
        self.assertEqual(calls, [])
        self.assertEqual(client.sent, [])

    def test_normal_message_two_arg_runner(self):
        seen = []

        def runner(text, mode):
            seen.append((text, mode))
            return "jawab: " + text

        bot, client = self.make_bot(runner)
        payload = make_payload(OWNER, "note banao")
        raw, sig = self.signed(payload)
        result = bot.handle_payload(payload, raw_body=raw, signature=sig)
        self.assertEqual(seen, [("note banao", "normal")])
        self.assertEqual(result["handled"], 1)
        self.assertEqual(result["replies"], ["jawab: note banao"])
        self.assertEqual(client.sent, [(OWNER, "jawab: note banao")])

    def test_one_arg_runner_supported(self):
        bot, client = self.make_bot(lambda text: "ek arg: " + text)
        payload = make_payload(OWNER, "hi")
        raw, sig = self.signed(payload)
        result = bot.handle_payload(payload, raw_body=raw, signature=sig)
        self.assertEqual(result["replies"], ["ek arg: hi"])

    def test_mode_switch_cyber(self):
        seen = []
        bot, client = self.make_bot(
            lambda text, mode: seen.append(mode) or "ok")
        for text in ("/mode cyber", "site check karo"):
            payload = make_payload(OWNER, text)
            raw, sig = self.signed(payload)
            bot.handle_payload(payload, raw_body=raw, signature=sig)
        self.assertEqual(bot.mode, "cyber")
        self.assertEqual(seen, ["cyber"])
        self.assertIn("cyber", client.sent[0][1])

    def test_mode_invalid_and_help(self):
        bot, client = self.make_bot(lambda text, mode: "ok")
        for text in ("/mode galat", "/help", "/mode"):
            payload = make_payload(OWNER, text)
            raw, sig = self.signed(payload)
            result = bot.handle_payload(payload, raw_body=raw, signature=sig)
            self.assertEqual(result["handled"], 1)
        self.assertEqual(bot.mode, "normal")
        self.assertIn("/mode", client.sent[1][1])

    def test_runner_error_gives_hinglish_reply_no_crash(self):
        def runner(text, mode):
            raise RuntimeError("andar gadbad")

        bot, client = self.make_bot(runner)
        payload = make_payload(OWNER, "kaam karo")
        raw, sig = self.signed(payload)
        result = bot.handle_payload(payload, raw_body=raw, signature=sig)
        self.assertTrue(result["ok"])
        self.assertEqual(result["handled"], 1)
        self.assertIn("gadbad", result["replies"][0])
        self.assertEqual(len(client.sent), 1)

    def test_long_reply_split_over_4000(self):
        bot, client = self.make_bot(lambda text, mode: "x" * 4500)
        payload = make_payload(OWNER, "lamba jawab do")
        raw, sig = self.signed(payload)
        result = bot.handle_payload(payload, raw_body=raw, signature=sig)
        self.assertEqual([len(r) for r in result["replies"]], [4000, 500])
        self.assertEqual(len(client.sent), 2)

    def test_gated_flow_incoming_haan_resolves(self):
        holder = {}
        client = FakeClient()
        approver = wa.WhatsAppApprover(client, OWNER, timeout=10)
        holder["approver"] = approver

        def runner(text, mode):
            allowed = approver.request("report mail bheju?")
            return "mail gaya" if allowed else "mail ruka"

        bot = wa.WhatsAppBot(runner, dict(ENV), client=client,
                             approver_holder=holder)
        first = make_payload(OWNER, "report bhej do")
        raw, sig = self.signed(first)
        outcome = {}
        thread = threading.Thread(
            target=lambda: outcome.__setitem__(
                "result", bot.handle_payload(first, raw_body=raw,
                                             signature=sig)))
        thread.start()
        deadline = time.time() + 5
        while not approver.pending and time.time() < deadline:
            time.sleep(0.01)
        self.assertTrue(approver.pending)
        self.assertIn("Allow karu? haan/na me jawab do", client.sent[0][1])

        haan = make_payload(OWNER, "haan")
        raw2, sig2 = self.signed(haan)
        confirm = bot.handle_payload(haan, raw_body=raw2, signature=sig2)
        self.assertEqual(confirm["handled"], 1)
        self.assertIn("allow kar diya", confirm["replies"][0])

        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(outcome["result"]["replies"], ["mail gaya"])


# ---------------------------------------------------------------- bug bounty

REPORT_FIELDS = {
    "vulnerability": "Unauthenticated API exposes all user records",
    "severity": "High",
    "endpoint": "/api/users",
    "what_happens": "Bina login ke saare user records mil jate hain",
    "poc": "GET /api/users bina token ke bhejo, 200 ke saath data aata hai",
    "impact": "Sab users ka naam aur email leak ho sakta hai",
    "fix": ["Endpoint par authentication lagao", "Sirf apna data dikhao"],
}


class NormalizeBlockedTest(unittest.TestCase):
    def test_normalize_domain(self):
        cases = {
            "https://www.Example.COM:8443/path?x=1": "example.com",
            "http://example.com/a/b": "example.com",
            "www.example.com": "example.com",
            "EXAMPLE.com.": "example.com",
            "example.com:8080": "example.com",
            "": "",
        }
        for given, expected in cases.items():
            with self.subTest(given=given):
                self.assertEqual(bb.normalize_domain(given), expected)

    def test_blocked_gov_iit_shopify(self):
        for target in ("https://example.gov/login", "site.gov.in",
                       "dept.nic.in", "iitb.ac.in", "www.iitd.ac.in",
                       "college.ac.in", "myshopify.com",
                       "meri-dukaan.myshopify.com", "shopify.com"):
            with self.subTest(target=target):
                self.assertIsNotNone(bb.blocked_reason(target))

    def test_not_blocked_normal(self):
        for target in ("example.com", "api.example.co.uk",
                       "government-jobs.example.com"):
            with self.subTest(target=target):
                self.assertIsNone(bb.blocked_reason(target))


class BugBountyStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = bb.BugBountyStore(
            os.path.join(self.tmp.name, "sub", "bugbounty.db"))

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_duplicate_tracker_add_check_list(self):
        self.assertIsNone(self.store.check_duplicate("example.com"))
        row_id = self.store.add_reported(
            "https://www.Example.com/path", contact="security@example.com",
            bug_type="IDOR", severity="High", note="pehla report")
        self.assertIsInstance(row_id, int)
        duplicate = self.store.check_duplicate("example.com")
        self.assertIsNotNone(duplicate)
        self.assertEqual(duplicate["domain"], "example.com")
        self.assertEqual(duplicate["contact"], "security@example.com")
        self.assertEqual(duplicate["status"], "reported")
        self.assertEqual(duplicate["bug_type"], "IDOR")
        self.assertIsNone(self.store.check_duplicate("doosri-site.com"))
        listed = self.store.list_reported()
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["id"], row_id)

    def test_hunt_log(self):
        hunt_id = self.store.log_hunt(
            "example.com", ["headers", "robots", "env-status"],
            "koi bug nahi mila", note="pehli baar")
        self.assertIsInstance(hunt_id, int)
        hunts = self.store.list_hunts()
        self.assertEqual(len(hunts), 1)
        self.assertEqual(hunts[0]["target"], "example.com")
        self.assertIn("headers", hunts[0]["checks"])
        self.assertEqual(hunts[0]["result"], "koi bug nahi mila")


class ReportTest(unittest.TestCase):
    def test_report_exact_format(self):
        report = bb.generate_report(REPORT_FIELDS)
        lines = report.splitlines()
        self.assertEqual(
            lines[0],
            "Hello team, I am an independent security researcher and "
            "I found a security vulnerability on your website")
        self.assertEqual(lines[1], "")
        self.assertIn("Vulnerability: Unauthenticated API", report)
        self.assertIn("Severity: High", report)
        self.assertIn("Endpoint: /api/users", report)
        self.assertIn("What happens: ", report)
        self.assertIn("PoC: ", report)
        self.assertIn("Impact: ", report)
        self.assertIn("Suggested fix: Endpoint par authentication lagao; "
                      "Sirf apna data dikhao", report)
        self.assertIn("bounty", report.lower())
        self.assertIn("PayPal or crypto", report)
        self.assertTrue(report.endswith(
            "Lavish Gangwar\nGitHub: https://github.com/MrVempiree"))
        self.assertEqual(report.count("http"), 1)
        self.assertNotIn("eligible", report.lower())
        self.assertNotIn("credit", report.lower())
        self.assertEqual(bb.validate_report(report), [])

    def test_report_endpoint_url_becomes_path_one_link(self):
        fields = dict(REPORT_FIELDS,
                      endpoint="https://example.com/api/users?id=1")
        report = bb.generate_report(fields)
        self.assertIn("Endpoint: /api/users?id=1", report)
        self.assertEqual(report.count("http"), 1)

    def test_low_severity_rejected(self):
        for severity in ("Low", "low", "Info", ""):
            with self.subTest(severity=severity):
                with self.assertRaises(ValueError):
                    bb.generate_report(dict(REPORT_FIELDS,
                                            severity=severity))

    def test_medium_and_critical_ok(self):
        for severity in ("Medium", "Critical", "critical"):
            report = bb.generate_report(dict(REPORT_FIELDS,
                                             severity=severity))
            self.assertIn("Severity: " + severity.capitalize(), report)

    def test_missing_field_rejected(self):
        with self.assertRaises(ValueError):
            bb.generate_report(dict(REPORT_FIELDS, poc=""))

    def test_validate_catches_issues(self):
        bad = ("Hi team, bug mila hai.\n"
               "Severity: Low\n"
               "Please give me credit, I am eligible. "
               "Dekho https://example.com aur https://doosra.example.com\n")
        issues = bb.validate_report(bad)
        joined = " | ".join(issues)
        self.assertGreaterEqual(len(issues), 6)
        self.assertIn("pehli line", joined)
        self.assertIn("severity", joined.lower())
        self.assertIn("bounty", joined.lower())
        self.assertIn("PayPal or crypto", joined)
        self.assertIn("GitHub", joined)
        self.assertIn("credit", joined.lower())
        self.assertIn("eligible", joined.lower())

    def test_validate_credit_card_not_flagged(self):
        fields = dict(REPORT_FIELDS,
                      impact="Users ke credit card details leak ho sakte hain")
        report = bb.generate_report(fields)
        self.assertEqual(bb.validate_report(report), [])

    def test_anti_spam_check(self):
        issues = bb.anti_spam_check(
            "URGENT WINNER FREE MONEY",
            "Urgent!!! attachment dekho https://a.example.com "
            "https://b.example.com")
        joined = " | ".join(issues)
        self.assertIn("ALL CAPS", joined)
        self.assertIn("free money", joined)
        self.assertIn("winner", joined)
        self.assertIn("link", joined)
        self.assertIn("attachment", joined.lower())

    def test_anti_spam_clean_report_ok(self):
        report = bb.generate_report(REPORT_FIELDS)
        self.assertEqual(
            bb.anti_spam_check("Security vulnerability on your website",
                               report), [])


class ReconTest(unittest.TestCase):
    def test_recon_unconfirmed_fetcher_not_called(self):
        calls = []

        def fetcher(url, method):
            calls.append((url, method))
            return 200, {}

        result = bb.recon("example.com", fetcher=fetcher)
        self.assertIn("blocked", result.lower())
        self.assertEqual(calls, [])

    def test_recon_blocked_target_fetcher_not_called(self):
        calls = []

        def fetcher(url, method):
            calls.append((url, method))
            return 200, {}

        for target in ("iitb.ac.in", "example.gov.in", "x.myshopify.com"):
            with self.subTest(target=target):
                result = bb.recon(target, confirmed_authorized=True,
                                  fetcher=fetcher)
                self.assertIn("blocked", result.lower())
        self.assertEqual(calls, [])

    def test_recon_fixture_headers_and_exposed_env_status_only(self):
        calls = []
        responses = {
            "https://example.com/": (
                200, {"Strict-Transport-Security": "max-age=31536000",
                      "X-Content-Type-Options": "nosniff"}),
            "https://example.com/robots.txt": (200, {}),
            "https://example.com/.well-known/security.txt": (404, {}),
            "https://example.com/.git/HEAD": (403, {}),
            "https://example.com/.env": (200, {}),
        }

        def fetcher(url, method):
            calls.append((url, method))
            return responses[url]

        result = bb.recon("https://www.example.com/path",
                          confirmed_authorized=True, fetcher=fetcher)
        # sirf HEAD, kabhi GET/body nahi
        self.assertTrue(all(method == "HEAD" for _url, method in calls))
        self.assertEqual(len(calls), 5)
        self.assertIn("Missing security headers: Content-Security-Policy, "
                      "X-Frame-Options", result)
        self.assertIn("robots.txt: status 200", result)
        self.assertIn("security.txt: status 404", result)
        self.assertIn("WARNING: /.env", result)
        self.assertIn("content download nahi kiya", result)
        self.assertIn("content nahi dekha", result)

    def test_recon_fetcher_exception_per_check_no_crash(self):
        def fetcher(url, method):
            if url.endswith("/.env"):
                raise OSError("connection band")
            return 404, {}

        result = bb.recon("example.com", confirmed_authorized=True,
                          fetcher=fetcher)
        self.assertIn("/.env: check nahi hua", result)
        self.assertIn("Homepage (HEAD /): status 404", result)


if __name__ == "__main__":
    unittest.main()
