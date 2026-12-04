from decimal import Decimal
import unittest

from security import (
    CSRFTokenManager,
    SecurityParameters,
    SecurityValidationError,
    SlidingWindowRateLimiter,
    build_security_headers,
    evaluate_security_posture,
    redact_sensitive_text,
    safe_report_filename,
    validate_eth_amount,
    validate_host_header,
    validate_positive_int,
    validate_rpc_url,
    validate_same_origin,
)


class SecurityTests(unittest.TestCase):
    def test_security_parameters_rejects_private_key_exposure(self):
        with self.assertRaises(SecurityValidationError):
            SecurityParameters(expose_private_keys=True)
        with self.assertRaises(SecurityValidationError):
            SecurityParameters(port=70000)

    def test_validate_rpc_url_enforces_loopback_and_clean_urls(self):
        self.assertEqual(validate_rpc_url("http://127.0.0.1:7545"), "http://127.0.0.1:7545")
        self.assertEqual(validate_rpc_url("http://localhost:7545"), "http://localhost:7545")
        with self.assertRaises(SecurityValidationError):
            validate_rpc_url("http://192.168.1.50:7545", allow_remote=False)
        with self.assertRaises(SecurityValidationError):
            validate_rpc_url("http://user:pass@127.0.0.1:7545")
        with self.assertRaises(SecurityValidationError):
            validate_rpc_url("ftp://127.0.0.1:7545")
        self.assertEqual(
            validate_rpc_url("https://rpc.example.org", allow_remote=True),
            "https://rpc.example.org",
        )

    def test_validate_eth_amount_precision_and_caps(self):
        eth, wei = validate_eth_amount("1.5", max_eth=Decimal("10"))
        self.assertEqual(eth, Decimal("1.5"))
        self.assertEqual(wei, 15 * 10**17)

        with self.assertRaises(SecurityValidationError):
            validate_eth_amount("0")
        with self.assertRaises(SecurityValidationError):
            validate_eth_amount("-2")
        with self.assertRaises(SecurityValidationError):
            validate_eth_amount(True)
        with self.assertRaises(SecurityValidationError):
            validate_eth_amount("0." + "1" * 19)
        with self.assertRaises(SecurityValidationError):
            validate_eth_amount("11", max_eth=Decimal("10"))

    def test_validate_positive_int_and_filenames(self):
        self.assertEqual(validate_positive_int("4", "depth", 1, 10), 4)
        with self.assertRaises(SecurityValidationError):
            validate_positive_int(True, "depth", 1, 10)
        with self.assertRaises(SecurityValidationError):
            validate_positive_int(11, "depth", 1, 10)

        self.assertEqual(safe_report_filename("investigation_report.txt"), "investigation_report.txt")
        with self.assertRaises(SecurityValidationError):
            safe_report_filename("../secret.txt")
        with self.assertRaises(SecurityValidationError):
            safe_report_filename("sub/file.txt")

    def test_host_origin_csrf_and_rate_limiter(self):
        self.assertTrue(validate_host_header("127.0.0.1:8050", "127.0.0.1", 8050))
        self.assertTrue(validate_host_header("localhost:8050", "127.0.0.1", 8050))
        self.assertFalse(validate_host_header("evil.example.com:8050", "127.0.0.1", 8050))
        self.assertTrue(validate_same_origin("http://127.0.0.1:8050", None, "127.0.0.1", 8050))
        self.assertFalse(validate_same_origin("https://attacker.example", None, "127.0.0.1", 8050))

        csrf = CSRFTokenManager("secret-token")
        self.assertTrue(csrf.verify("secret-token"))
        self.assertFalse(csrf.verify("wrong-token"))

        limiter = SlidingWindowRateLimiter(max_requests=2, window_seconds=60)
        self.assertTrue(limiter.allow("client", now=10.0))
        self.assertTrue(limiter.allow("client", now=11.0))
        self.assertFalse(limiter.allow("client", now=12.0))
        self.assertTrue(limiter.allow("client", now=71.0))

    def test_security_headers_redaction_and_posture_audit(self):
        headers = build_security_headers(is_api=True)
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(headers["X-Frame-Options"], "DENY")
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertIn("default-src 'self'", headers["Content-Security-Policy"])

        redacted = redact_sensitive_text("Authorization: Bearer ghp_secret12345 failed")
        self.assertNotIn("ghp_secret12345", redacted)
        self.assertIn("[REDACTED]", redacted)

        checks = evaluate_security_posture(SecurityParameters(), "http://127.0.0.1:7545")
        self.assertEqual(len(checks), 8)
        self.assertTrue(all(item["status"] == "PASS" for item in checks))


if __name__ == "__main__":
    unittest.main()
