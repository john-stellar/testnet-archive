"""Offline unit tests for shared public backend response helpers."""

import unittest

from tools.public import api_errors, query, record_cache


class RecordCacheTests(unittest.TestCase):
    def test_only_successful_immutable_reads_are_cacheable(self):
        for status in (200, 204, 206, 304, 400, 404, 503):
            for method in ("GET", "HEAD", "POST"):
                for immutable in (False, True):
                    with self.subTest(status=status, method=method, immutable=immutable):
                        expected = (
                            "public, max-age=300, must-revalidate"
                            if status == 200 and method in ("GET", "HEAD") and immutable
                            else "no-store"
                        )
                        self.assertEqual(
                            record_cache.record_cache_control(status, method, immutable),
                            expected,
                        )


class ErrorContractTests(unittest.TestCase):
    def test_registered_error_has_stable_envelope(self):
        self.assertEqual(api_errors.api_error("unknown_reset"), (404, {
            "error": {
                "code": "not_found",
                "message": "Unknown reset",
                "detail_code": "unknown_reset",
                "status": 404,
            },
        }))

    def test_known_message_preserves_specific_reason(self):
        status, payload = api_errors.error_response(409, "Archive collection changed; restart pagination")
        self.assertEqual(status, 409)
        self.assertEqual(payload["error"]["detail_code"], "collection_changed")
        self.assertEqual(payload["error"]["code"], "conflict")

    def test_mismatched_reason_uses_status_default(self):
        self.assertEqual(api_errors.error_payload(503, "unknown_reset", "private diagnostic"), {
            "error": {
                "code": "unavailable",
                "message": "Public catalog unavailable",
                "detail_code": "catalog_unavailable",
                "status": 503,
            },
        })

    def test_unregistered_status_uses_standard_phrase(self):
        self.assertEqual(api_errors.error_payload(418, message="private diagnostic"), {
            "error": {
                "code": "http_error",
                "message": "I'm a Teapot",
                "detail_code": "http_error",
                "status": 418,
            },
        })


class QueryHelperTests(unittest.TestCase):
    def test_parameters_decode_and_preserve_blank_values(self):
        self.assertEqual(
            query.parameters("name=two+words&cursor=", {"name", "cursor"}),
            {"name": "two words", "cursor": ""},
        )
        self.assertEqual(query.parameters("", {"limit"}), {})

    def test_page_limit_boundaries_and_default(self):
        self.assertEqual(query.page_limit({}), 100)
        for value, expected in (("1", 1), ("1000", 1000)):
            with self.subTest(value=value):
                self.assertEqual(query.page_limit({"limit": value}), expected)
        for value in ("0", "1001", "-1", "1.5", ""):
            with self.subTest(value=value), self.assertRaises(ValueError):
                query.page_limit({"limit": value})

    def test_sort_order(self):
        for value in ("asc", "desc"):
            self.assertEqual(query.sort_order(value), value)
        with self.assertRaises(ValueError):
            query.sort_order("random")

    def test_cursor_round_trip_preserves_exact_values(self):
        payload = ["2026-08-14", 4294967295, "é", None]
        token = query.encode_token(payload)
        self.assertRegex(token, r"^[A-Za-z0-9_-]+$")
        self.assertEqual(query.decode_token(token), payload)

    def test_query_rejects_repeated_or_unknown_parameters(self):
        for raw in ("limit=1&limit=2", "other=1"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                query.parameters(raw, {"limit"})


if __name__ == "__main__":
    unittest.main()
