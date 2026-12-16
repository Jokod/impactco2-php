"""Offline unit tests for scripts/verify_api_parity.py (no network: HTTP is mocked).

Run: python3 -m unittest discover -s scripts/tests -v
"""

from __future__ import annotations

import io
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import verify_api_parity as v  # noqa: E402


_errors: list[urllib.error.HTTPError] = []


def http_error(code: int) -> urllib.error.HTTPError:
    exc = urllib.error.HTTPError("http://x", code, "err", {}, io.BytesIO(b""))  # type: ignore[arg-type]
    _errors.append(exc)  # closed by BaseCase cleanup (avoids ResourceWarning)
    return exc


def close_errors() -> None:
    while _errors:
        _errors.pop().close()


class FakeApi:
    """Callable replacing fetch_json: maps a URL to a payload or an exception (or a list of them)."""

    def __init__(self, routes: dict[str, object]):
        self.routes = {k: (list(val) if isinstance(val, list) else [val]) for k, val in routes.items()}
        self.calls: list[str] = []

    def __call__(self, url: str, timeout: int = 30):
        self.calls.append(url)
        queue = self.routes[url]
        current = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(current, BaseException):
            raise current
        return current


class BaseCase(unittest.TestCase):
    def setUp(self) -> None:
        v.set_budget(None)
        v.set_min_interval(0)
        patcher = mock.patch.object(v.time, "sleep", lambda _s: None)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(v.set_budget, None)
        self.addCleanup(close_errors)


class RetryTest(BaseCase):
    def test_client_error_is_final(self) -> None:
        api = FakeApi({"u": http_error(404)})
        with mock.patch.object(v, "fetch_json", api):
            with self.assertRaises(urllib.error.HTTPError):
                v.fetch_json_retry("u")
        self.assertEqual(1, len(api.calls))

    def test_too_many_requests_is_retried(self) -> None:
        api = FakeApi({"u": [http_error(429), {"data": [1]}]})
        with mock.patch.object(v, "fetch_json", api):
            self.assertEqual({"data": [1]}, v.fetch_json_retry("u"))
        self.assertEqual(2, len(api.calls))

    def test_server_error_is_retried_then_raised(self) -> None:
        api = FakeApi({"u": http_error(503)})
        with mock.patch.object(v, "fetch_json", api):
            with self.assertRaises(urllib.error.HTTPError):
                v.fetch_json_retry("u", attempts=3)
        self.assertEqual(3, len(api.calls))

    def test_budget_exhausted_is_not_retried(self) -> None:
        v.set_budget(-10)
        with self.assertRaises(v.BudgetExhausted):
            v.fetch_json("http://never-called")

    def test_bounded_clamps_to_remaining_budget(self) -> None:
        v.set_budget(30)
        self.assertLessEqual(v.bounded(45), 30)
        v.set_budget(None)
        self.assertEqual(45, v.bounded(45))


class PolitenessTest(BaseCase):
    def test_requests_are_spaced(self) -> None:
        v.set_min_interval(0.5)
        sleeps: list[float] = []
        with mock.patch.object(v.time, "sleep", sleeps.append):
            v.throttle()
            v.throttle()
        self.assertEqual(1, len(sleeps))
        self.assertGreater(sleeps[0], 0.4)
        self.assertLessEqual(sleeps[0], 0.5)

    def test_no_throttle_when_disabled(self) -> None:
        sleeps: list[float] = []
        with mock.patch.object(v.time, "sleep", sleeps.append):
            v.throttle()
            v.throttle()
        self.assertEqual([], sleeps)

    def test_retry_after_is_honoured_and_capped(self) -> None:
        def with_header(value: str) -> urllib.error.HTTPError:
            exc = http_error(429)
            exc.headers = {"Retry-After": value}  # type: ignore[assignment]
            return exc

        self.assertEqual(7.0, v.retry_after(with_header("7")))
        self.assertEqual(float(v.MAX_RETRY_AFTER), v.retry_after(with_header("9999")))
        self.assertIsNone(v.retry_after(with_header("Wed, 21 Oct 2026 07:28:00 GMT")))
        self.assertIsNone(v.retry_after(OSError("x")))

    def test_retry_sleeps_for_retry_after(self) -> None:
        exc = http_error(429)
        exc.headers = {"Retry-After": "7"}  # type: ignore[assignment]
        api = FakeApi({"u": [exc, {"data": [1]}]})
        sleeps: list[float] = []
        with mock.patch.object(v, "fetch_json", api), mock.patch.object(v.time, "sleep", sleeps.append):
            v.fetch_json_retry("u")
        self.assertEqual([7.0], sleeps)

    def test_api_key_is_sent_to_the_api_only(self) -> None:
        captured: list[object] = []

        def fake_urlopen(request, timeout):
            captured.append(request)
            return mock.MagicMock()

        with mock.patch.dict(v.os.environ, {"IMPACTCO2_API_KEY": "secret"}), mock.patch.object(
            v.urllib.request, "urlopen", fake_urlopen
        ):
            v._open(v.API_BASE + "/transport", "application/json", 5)
            v._open(v.GITHUB_CHAUFFAGE, None, 5)
        self.assertEqual("Bearer secret", captured[0].get_header("Authorization"))
        self.assertIsNone(captured[1].get_header("Authorization"))


class ProbeTest(BaseCase):
    def test_collects_ids_with_data_and_skips_unknown(self) -> None:
        api = FakeApi(
            {
                "u1": {"data": [{"a": 1}]},
                "u2": http_error(404),
                "u3": {"data": []},
                "u4": {"data": [{"a": 1}]},
            }
        )
        with mock.patch.object(v, "fetch_json", api):
            self.assertEqual({1, 4}, v.probe_live_ids(lambda i: f"u{i}", 4))

    def test_persistent_outage_raises_instead_of_missing_id(self) -> None:
        api = FakeApi({"u1": http_error(503)})
        with mock.patch.object(v, "fetch_json", api):
            with self.assertRaises(urllib.error.HTTPError):
                v.probe_live_ids(lambda i: f"u{i}", 3)

    def test_probe_range_follows_known_ids(self) -> None:
        issues: list[dict[str, str]] = []
        seen: list[int] = []
        with mock.patch.dict(v.LIVE_PROBES, {"heater": lambda max_id: seen.append(max_id) or {1}}):
            self.assertEqual({1}, v.LiveIds(issues).get("heater", {1, 9}))
        self.assertEqual([9 + v.PROBE_MARGIN], seen)

    def test_failure_and_empty_probe_return_none_with_one_warning(self) -> None:
        def boom(_max_id: int) -> set[int]:
            raise OSError("down")

        for probe, code in ((boom, "heater_probe_failed"), (lambda _m: set(), "heater_probe_empty")):
            issues: list[dict[str, str]] = []
            live = v.LiveIds(issues)
            with mock.patch.dict(v.LIVE_PROBES, {"heater": probe}):
                self.assertIsNone(live.get("heater", {1}))
                self.assertIsNone(live.get("heater", {1}))
            self.assertEqual([code], [i["code"] for i in issues])
            self.assertEqual({"warn"}, {i["level"] for i in issues})

    def test_live_kind(self) -> None:
        self.assertEqual("heater", v.live_kind("/chauffage", "chauffages"))
        self.assertEqual("thematic", v.live_kind("/thematiques/ecv/{id}", "id"))
        self.assertIsNone(v.live_kind("/transport", "transports"))


class ParsingTest(unittest.TestCase):
    def test_chauffage_ids(self) -> None:
        source = "[{ id: 1, slug: 'gaz', x: 1 }, {\n id: 8,\n slug: 'granules' }]"
        self.assertEqual({1: "gaz", 8: "granules"}, v.parse_chauffage_ids_from_ts(source))
        self.assertEqual({}, v.parse_chauffage_ids_from_ts("export const nothing = []"))

    def test_fromarray_keys_ignore_other_methods(self) -> None:
        php = """<?php
class E {
    public static function fromArray(array $data): self
    {
        if (isset($data['id'])) { $x = 1; }
        return new self($data['name'], $data['value']);
    }

    public function other(array $data): void
    {
        $data['not_in_from_array'];
    }
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "E.php"
            path.write_text(php, encoding="utf-8")
            self.assertEqual({"id", "name", "value"}, v.entity_fromarray_keys(path))

    def test_endpoint_query_keys_handle_nested_parentheses(self) -> None:
        php = """<?php
class Ep {
    public function __construct() {
        parent::__construct(self::ENDPOINT, [], [
            'km' => (int) $distance,
            'displayAll' => (int) ($a && $b),
            'language' => null,
        ]);
    }
    private function later() { return ['ignored' => 1]; }
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "Ep.php"
            path.write_text(php, encoding="utf-8")
            self.assertEqual({"km", "displayAll", "language"}, v.php_endpoint_query_keys(path))


class EnumCheckTest(BaseCase):
    OPENAPI = {
        "paths": {
            "/chauffage": {
                "get": {
                    "parameters": [
                        {
                            "in": "query",
                            "name": "chauffages",
                            "description": "- 1 : gaz\n- 2 : fioul",
                        }
                    ]
                }
            }
        }
    }

    def run_check(self, probe, lib_ids: tuple[int, ...]):
        issues: list[dict[str, str]] = []
        notes: list[str] = []
        with tempfile.TemporaryDirectory() as tmp:
            enum_dir = Path(tmp)
            consts = "\n".join(f"    public const H{i} = {i};" for i in lib_ids)
            (enum_dir / "HeaterEnum.php").write_text(f"<?php\nclass HeaterEnum {{\n{consts}\n}}\n", encoding="utf-8")
            with mock.patch.dict(v.LIVE_PROBES, {"heater": probe}), mock.patch.object(
                v, "fetch_text", side_effect=OSError("offline")
            ):
                v.check_enums(enum_dir, self.OPENAPI, v.LiveIds(issues), issues, notes)
        return issues, notes

    @staticmethod
    def codes(issues, level: str) -> list[str]:
        return [i["code"] for i in issues if i["level"] == level]

    def test_live_ids_are_required_in_lib(self) -> None:
        issues, _ = self.run_check(lambda _m: {1, 2, 3}, (1, 2))
        self.assertIn("enum_values_missing", self.codes(issues, "error"))
        self.assertIn("openapi_heater_lag", self.codes(issues, "warn"))

    def test_lib_extra_id_refused_by_live_is_an_error(self) -> None:
        issues, _ = self.run_check(lambda _m: {1, 2}, (1, 2, 3))
        self.assertEqual(["enum_values_extra"], self.codes(issues, "error"))

    def test_lib_matching_live_is_aligned(self) -> None:
        issues, notes = self.run_check(lambda _m: {1, 2, 3}, (1, 2, 3))
        self.assertEqual([], self.codes(issues, "error"))
        self.assertTrue(any("HeaterEnum.php aligné" in n for n in notes))

    def test_failed_probe_downgrades_extras_to_warning(self) -> None:
        def boom(_m: int) -> set[int]:
            raise OSError("down")

        issues, _ = self.run_check(boom, (1, 2, 3))
        self.assertEqual([], self.codes(issues, "error"))
        self.assertIn("enum_values_unverified", self.codes(issues, "warn"))
        self.assertIn("heater_probe_failed", self.codes(issues, "warn"))

    def test_empty_probe_downgrades_extras_to_warning(self) -> None:
        issues, _ = self.run_check(lambda _m: set(), (1, 2, 3))
        self.assertEqual([], self.codes(issues, "error"))
        self.assertIn("heater_probe_empty", self.codes(issues, "warn"))

    def test_stale_openapi_id_is_reported(self) -> None:
        issues, _ = self.run_check(lambda _m: {1}, (1, 2))
        self.assertIn("openapi_heater_stale", self.codes(issues, "warn"))


class GithubCrossCheckTest(BaseCase):
    def test_unparsed_file_warns_and_never_errors(self) -> None:
        issues: list[dict[str, str]] = []
        notes: list[str] = []
        with mock.patch.object(v, "fetch_text", return_value="export default []"):
            v.cross_check_github_heaters({1, 2}, issues, notes)
        self.assertEqual(["github_heater_unparsed"], [i["code"] for i in issues])
        self.assertEqual("warn", issues[0]["level"])

    def test_develop_ahead_is_a_note_only(self) -> None:
        issues: list[dict[str, str]] = []
        notes: list[str] = []
        source = "{ id: 1, slug: 'a' }, { id: 2, slug: 'b' }, { id: 3, slug: 'c' }"
        with mock.patch.object(v, "fetch_text", return_value=source):
            v.cross_check_github_heaters({1, 2}, issues, notes)
        self.assertEqual([], issues)
        self.assertTrue(any("en avance sur le live" in n and "[3]" in n for n in notes))

    def test_unreachable_github_is_a_note_only(self) -> None:
        issues: list[dict[str, str]] = []
        notes: list[str] = []
        with mock.patch.object(v, "fetch_text", side_effect=OSError("offline")):
            v.cross_check_github_heaters({1}, issues, notes)
        self.assertEqual([], issues)
        self.assertEqual(1, len(notes))


class ValidationProbeTest(BaseCase):
    def test_matching_behavior_has_no_issue(self) -> None:
        issues: list[dict[str, str]] = []
        notes: list[str] = []
        expected = {
            v.API_BASE + path + "?" + v.urllib.parse.urlencode(params): accepted
            for _l, path, params, accepted in v.VALIDATION_PROBES
        }
        with mock.patch.object(v, "fetch_status", side_effect=lambda url: 200 if expected[url] else 400):
            v.check_validation_rules(issues, notes)
        self.assertEqual([], issues)
        self.assertIn(f"{len(v.VALIDATION_PROBES)}/{len(v.VALIDATION_PROBES)}", notes[0])

    def test_changed_live_rule_is_an_error(self) -> None:
        issues: list[dict[str, str]] = []
        with mock.patch.object(v, "fetch_status", return_value=200):
            v.check_validation_rules(issues, [])
        self.assertTrue(issues)
        self.assertEqual({"validation_drift"}, {i["code"] for i in issues})
        self.assertEqual({"error"}, {i["level"] for i in issues})

    def test_outage_is_a_warning_not_drift(self) -> None:
        issues: list[dict[str, str]] = []
        with mock.patch.object(v, "fetch_status", side_effect=http_error(503)):
            v.check_validation_rules(issues, [])
        self.assertEqual({"validation_probe_failed"}, {i["code"] for i in issues})
        self.assertEqual({"warn"}, {i["level"] for i in issues})


class SlugCheckTest(BaseCase):
    ENUM = """<?php
class ThematicEnum {
    public const A = 1;
    public const B = 12;
    public const C = 99;
    public static array $slugs = ['alpha' => self::A, 'livraison' => self::B, 'ghost' => self::C];
}
"""

    def run_check(self, live):
        issues: list[dict[str, str]] = []
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ThematicEnum.php"
            path.write_text(self.ENUM, encoding="utf-8")
            consts = v.parse_php_consts(path)
            listing = {"data": [{"id": 1, "slug": "alpha"}]}
            with mock.patch.object(v, "fetch_json", return_value=listing):
                v.check_slugs("ThematicEnum.php", path, consts, {"paths": {}}, "/thematiques/ecv/{id}", live, issues)
        return issues

    def test_lib_slug_unknown_to_api_is_an_error(self) -> None:
        issues = self.run_check({1, 12})
        self.assertEqual(["enum_slug_extra"], [i["code"] for i in issues])
        self.assertIn("ghost", issues[0]["message"])

    def test_hidden_live_thematic_is_accepted(self) -> None:
        issues = self.run_check({1, 12, 99})
        self.assertEqual([], issues)

    def test_unverified_live_skips_reverse_check(self) -> None:
        self.assertEqual([], self.run_check(None))


class EntityCheckTest(unittest.TestCase):
    def test_missing_primary_key_is_an_error_and_ok_payload_is_clean(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Entity").mkdir()
            (root / "Entity" / "Thing.php").write_text(
                "<?php\nclass Thing {\n public static function fromArray(array $data): self\n {\n"
                "  return new self($data['id'], $data['name']);\n }\n}\n",
                encoding="utf-8",
            )
            endpoint = root / "ThingEndpoint.php"
            endpoint.write_text("<?php\nuse X\\Entity\\Thing;\nThing::fromArray($x);\n", encoding="utf-8")

            issues: list[dict[str, str]] = []
            v.check_entity_item("thing", endpoint, {"id": 1, "name": "n"}, root / "Entity", issues)
            self.assertEqual([], issues)

            v.check_entity_item("thing", endpoint, {"id": 1}, root / "Entity", issues)
            self.assertEqual(["entity_schema_keys"], [i["code"] for i in issues])


if __name__ == "__main__":
    unittest.main()
