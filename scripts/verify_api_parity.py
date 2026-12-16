#!/usr/bin/env python3
"""Compare impactco2-php library surface against the live Impact CO₂ API.

Discovery is dynamic from:
- OpenAPI live (paths, query/path params, enums, id lists)
- src/Endpoints/*.php (ENDPOINT, query keys, Entity::fromArray, Enum uses)
- src/Enum/*.php (const values)
- src/Entity/*.php (keys read in fromArray)

The live API is the authority. The OpenAPI lags behind it for a few IDs, so for
/chauffage?chauffages and /thematiques/ecv/{id} the IDs accepted live (probed, with
retries) are merged into the OpenAPI values: the library must mirror the real API.
GitHub (`chauffage.ts` on develop) is only a secondary cross-check, reported as a note:
develop can be ahead of production, so it never drives an error.

A few validation boundaries (m2, month, occupencyRate, 0|1 flags...) are probed live and
compared with what the library enforces (VALIDATION_PROBES).

Politeness: requests are sequential and spaced by --delay (0.5 s by default, ~55 requests, ~35 s
per run); 429/503 answers honour Retry-After. IMPACTCO2_API_KEY, when set, is sent as a Bearer token
to the Impact CO₂ API only (never to GitHub).

Exit codes: 0 aligned, 1 drift detected, 2 technical failure (API unreachable, time
budget exhausted). A global time budget (--budget) keeps the run under the CI timeout.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

API_BASE = "https://impactco2.fr/api/v1"
OPENAPI_URL = f"{API_BASE}/doc"
GITHUB_CHAUFFAGE = (
    "https://raw.githubusercontent.com/incubateur-ademe/impactco2/develop/"
    "src/data/categories/chauffage.ts"
)
USER_AGENT = "impactco2-php-verify/1.0 (+https://github.com/Jokod/impactco2-php)"

# Probed IDs go up to max(known IDs) + PROBE_MARGIN so a new ID is still discovered.
PROBE_MARGIN = 3
# Be gentle with the public API (anonymous access can be cut): minimum pause between requests.
DEFAULT_MIN_INTERVAL = 0.5
# Longest Retry-After we are willing to wait for (seconds).
MAX_RETRY_AFTER = 60
# Default global time budget (seconds); the CI job timeout is 10 minutes.
DEFAULT_BUDGET_SECONDS = 480

# (label, path, query params, accepted by the live API?) — mirrors what the lib enforces.
# km is deliberately absent: the API accepts negative values but the lib rejects them.
VALIDATION_PROBES: list[tuple[str, str, dict[str, Any], bool]] = [
    ("chauffage m2=1", "/chauffage", {"m2": 1}, True),
    ("chauffage m2=0", "/chauffage", {"m2": 0}, False),
    ("chauffage m2=-5", "/chauffage", {"m2": -5}, False),
    ("fruitsetlegumes month=1", "/fruitsetlegumes", {"month": 1}, True),
    ("fruitsetlegumes month=12", "/fruitsetlegumes", {"month": 12}, True),
    ("fruitsetlegumes month=0", "/fruitsetlegumes", {"month": 0}, False),
    ("fruitsetlegumes month=13", "/fruitsetlegumes", {"month": 13}, False),
    ("transport occupencyRate=1", "/transport", {"km": 100, "occupencyRate": 1}, True),
    ("transport occupencyRate=1.5", "/transport", {"km": 100, "occupencyRate": 1.5}, True),
    ("transport occupencyRate=11", "/transport", {"km": 100, "occupencyRate": 11}, True),
    ("transport occupencyRate=0.5", "/transport", {"km": 100, "occupencyRate": 0.5}, False),
    ("transport occupencyRate=12", "/transport", {"km": 100, "occupencyRate": 12}, False),
    ("transport includeConstruction=1", "/transport", {"km": 100, "includeConstruction": 1}, True),
    ("transport includeConstruction=2", "/transport", {"km": 100, "includeConstruction": 2}, False),
    ("transport ignoreRadiativeForcing=2", "/transport", {"km": 100, "ignoreRadiativeForcing": 2}, False),
    ("thematiques/ecv detail=1", "/thematiques/ecv/1", {"detail": 1}, True),
    ("thematiques/ecv detail=2", "/thematiques/ecv/1", {"detail": 2}, False),
    ("alimentation category=group", "/alimentation", {"category": "group"}, True),
    ("alimentation category=0", "/alimentation", {"category": 0}, False),
]


# --------------------------------------------------------------------------- HTTP

class BudgetExhausted(Exception):
    """The global time budget is spent: stop calling the API, do not retry."""


_deadline: float | None = None
_min_interval: float = 0.0
_last_request: float | None = None


def set_min_interval(seconds: float) -> None:
    global _min_interval, _last_request
    _min_interval = max(0.0, seconds)
    _last_request = None


def throttle() -> None:
    """Space consecutive requests by at least _min_interval seconds."""
    global _last_request
    if _last_request is not None and _min_interval > 0:
        wait = _min_interval - (time.monotonic() - _last_request)
        if wait > 0:
            time.sleep(bounded(wait))
    _last_request = time.monotonic()


def set_budget(seconds: float | None) -> None:
    global _deadline
    _deadline = None if seconds is None else time.monotonic() + seconds


def bounded(seconds: float) -> float:
    """Clamp a timeout/sleep to the remaining budget; raise once it is spent."""
    if _deadline is None:
        return seconds
    remaining = _deadline - time.monotonic()
    if remaining <= 1:
        raise BudgetExhausted("budget de temps global épuisé")
    return min(seconds, remaining)


def is_final_http_error(exc: BaseException) -> bool:
    """4xx (except 429) is a definitive answer: retrying cannot change it."""
    return isinstance(exc, urllib.error.HTTPError) and 400 <= exc.code < 500 and exc.code != 429


def retry_after(exc: BaseException) -> float | None:
    """Seconds requested by a Retry-After header (numeric form only), capped."""
    headers = getattr(exc, "headers", None)
    value = headers.get("Retry-After") if headers is not None else None
    if value is None or not str(value).strip().isdigit():
        return None
    return min(float(value), MAX_RETRY_AFTER)


def with_retries(call: Callable[[], Any], attempts: int = 3, delay: float = 2.0) -> Any:
    """Run call(), retrying transient failures (network, timeout, 5xx, 429)."""
    for attempt in range(1, attempts + 1):
        try:
            return call()
        except BudgetExhausted:
            raise
        except Exception as exc:  # noqa: BLE001
            if is_final_http_error(exc) or attempt == attempts:
                raise
            pause = retry_after(exc)
        time.sleep(bounded(pause if pause is not None else delay * attempt))
    raise AssertionError("unreachable")


def _open(url: str, accept: str | None, timeout: float):
    headers = {"User-Agent": USER_AGENT}
    if accept:
        headers["Accept"] = accept
    api_key = os.environ.get("IMPACTCO2_API_KEY", "").strip()
    if api_key and url.startswith(API_BASE):
        headers["Authorization"] = f"Bearer {api_key}"
    throttle()
    return urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=bounded(timeout))


def fetch_json(url: str, timeout: int = 30) -> Any:
    with _open(url, "application/json", timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_json_retry(url: str, timeout: int = 45, attempts: int = 3, delay: float = 2.0) -> Any:
    return with_retries(lambda: fetch_json(url, timeout=timeout), attempts, delay)


def fetch_text(url: str, timeout: int = 30) -> str:
    with _open(url, None, timeout) as resp:
        return resp.read().decode("utf-8")


def fetch_status(url: str, timeout: int = 30) -> int:
    """HTTP status of a GET; 4xx are returned, other failures raise."""
    try:
        with _open(url, "application/json", timeout) as resp:
            return resp.status
    except urllib.error.HTTPError as exc:
        if is_final_http_error(exc):
            return exc.code
        raise


# ------------------------------------------------------------------ live ID probes

def payload_has_data(payload: Any) -> bool:
    return isinstance(payload, dict) and bool(payload.get("data"))


def probe_live_ids(
    url_for: Callable[[int], str],
    max_id: int,
    attempts: int = 3,
    timeout: int = 45,
) -> set[int]:
    """IDs 1..max_id the live API answers with data for.

    HTTP 4xx means "unknown ID" and is final. Any other failure (timeout, 5xx) is retried
    and, if it persists, raised so the caller does not mistake an outage for a missing ID.
    """
    found: set[int] = set()
    for probe_id in range(1, max_id + 1):
        try:
            payload = fetch_json_retry(url_for(probe_id), timeout=timeout, attempts=attempts)
        except urllib.error.HTTPError as exc:
            if is_final_http_error(exc):
                continue
            raise
        if payload_has_data(payload):
            found.add(probe_id)
    return found


def probe_thematic_ids(max_id: int) -> set[int]:
    """IDs accepted live by /thematiques/ecv/{id} (OpenAPI and /thematiques may omit some)."""
    return probe_live_ids(lambda i: f"{API_BASE}/thematiques/ecv/{i}", max_id)


def probe_heater_ids(max_id: int) -> set[int]:
    """IDs accepted live by /chauffage?chauffages={id} (unknown IDs answer an empty data)."""
    return probe_live_ids(lambda i: f"{API_BASE}/chauffage?chauffages={i}", max_id)


LIVE_PROBES: dict[str, Callable[[int], set[int]]] = {
    "heater": probe_heater_ids,
    "thematic": probe_thematic_ids,
}


def live_kind(openapi_path: str, param_name: str) -> str | None:
    """Which live-probed ID family an OpenAPI param belongs to, if any."""
    if "chauffage" in openapi_path or param_name == "chauffages":
        return "heater"
    if "thematique" in openapi_path and param_name == "id":
        return "thematic"
    return None


class LiveIds:
    """Lazy, cached live probes. A failed or empty probe yields None and one warning."""

    def __init__(self, issues: list[dict[str, str]]):
        self.issues = issues
        self.cache: dict[str, set[int] | None] = {}

    def get(self, kind: str, known_ids: set[int]) -> set[int] | None:
        if kind in self.cache:
            return self.cache[kind]
        max_id = max(known_ids, default=0) + PROBE_MARGIN
        result: set[int] | None
        try:
            result = LIVE_PROBES[kind](max_id)
        except Exception as exc:  # noqa: BLE001
            self.issues.append(issue("warn", f"{kind}_probe_failed", f"Sondage live {kind} impossible: {exc}"))
            result = None
        else:
            if not result:
                self.issues.append(
                    issue("warn", f"{kind}_probe_empty", f"Sondage live {kind}: aucun ID accepté (1..{max_id})")
                )
                result = None
        self.cache[kind] = result
        return result


# --------------------------------------------------------------------------- misc

def issue(level: str, code: str, message: str) -> dict[str, str]:
    return {"level": level, "code": code, "message": message}


def parse_php_consts(path: Path) -> dict[str, int | str]:
    text = path.read_text(encoding="utf-8")
    consts: dict[str, int | str] = {}
    for match in re.finditer(
        r"public\s+const\s+(\w+)\s*=\s*(\d+|'[^']*'|\"[^\"]*\")\s*;",
        text,
    ):
        name, raw = match.group(1), match.group(2)
        if raw.isdigit():
            consts[name] = int(raw)
        else:
            consts[name] = raw.strip("'\"")
    return consts


def parse_endpoint_const(path: Path) -> str | None:
    text = path.read_text(encoding="utf-8")
    match = re.search(r"public\s+const\s+ENDPOINT\s*=\s*'([^']+)'\s*;", text)
    return match.group(1) if match else None


def discover_lib_endpoints(endpoints_dir: Path) -> dict[str, str]:
    found: dict[str, str] = {}
    for path in sorted(endpoints_dir.glob("*.php")):
        if path.name == "Endpoint.php":
            continue
        const = parse_endpoint_const(path)
        if const:
            found[path.name] = const
    return found


def normalize_template_path(path: str) -> str:
    """ /thematiques/ecv/{id} -> /thematiques/ecv """
    return re.sub(r"/\{[^}]+\}", "", path).rstrip("/") or "/"


def match_openapi_path(endpoint: str, api_paths: set[str]) -> str | None:
    """Map lib ENDPOINT const to an OpenAPI path (supports {param} templates)."""
    candidate = "/" + endpoint.lstrip("/")
    if candidate in api_paths:
        return candidate
    for path in sorted(api_paths, key=lambda p: (-len(normalize_template_path(p)), p)):
        if normalize_template_path(path) == candidate:
            return path
    return None


def openapi_operation(spec: dict[str, Any], openapi_path: str) -> dict[str, Any]:
    return (spec.get("paths", {}).get(openapi_path) or {}).get("get") or {}


def openapi_params(spec: dict[str, Any], openapi_path: str, location: str | None = None) -> list[dict[str, Any]]:
    params = openapi_operation(spec, openapi_path).get("parameters") or []
    if location is None:
        return [p for p in params if isinstance(p, dict)]
    return [p for p in params if isinstance(p, dict) and p.get("in") == location]


def openapi_query_param_names(spec: dict[str, Any], openapi_path: str) -> set[str]:
    return {p["name"] for p in openapi_params(spec, openapi_path, "query") if p.get("name")}


def php_balanced(text: str, open_index: int, opener: str, closer: str) -> str | None:
    """Text between the bracket at open_index and its matching closer (None if unbalanced)."""
    depth = 0
    for index in range(open_index, len(text)):
        char = text[index]
        if char == opener:
            depth += 1
        elif char == closer:
            depth -= 1
            if depth == 0:
                return text[open_index + 1:index]
    return None


def php_method_body(text: str, name: str) -> str | None:
    """Body of `function name(...) ... { ... }`, brace-matched (None if not found)."""
    match = re.search(rf"function\s+{name}\s*\(", text)
    if not match:
        return None
    start = text.find("{", match.end())
    if start == -1:
        return None
    return php_balanced(text, start, "{", "}")


def php_endpoint_query_keys(endpoint_src: Path) -> set[str]:
    text = endpoint_src.read_text(encoding="utf-8")
    call = text.find("parent::__construct(")
    block = None
    if call != -1:
        block = php_balanced(text, call + len("parent::__construct"), "(", ")")
    return set(re.findall(r"'([a-zA-Z_][a-zA-Z0-9_]*)'\s*=>", block if block is not None else text))


def extract_id_list(description: str) -> dict[int, str]:
    """Parse '- N : label' or '- N : slug' lines from OpenAPI descriptions."""
    found: dict[int, str] = {}
    for match in re.finditer(r"^- (\d+) : (\S+)", description or "", flags=re.M):
        found[int(match.group(1))] = match.group(2)
    return found


def extract_param_values(param: dict[str, Any]) -> set[Any]:
    schema = param.get("schema") or {}
    enum = schema.get("enum")
    if enum:
        return set(enum)
    ids = extract_id_list(param.get("description") or "")
    if ids:
        return set(ids.keys())
    return set()


def parse_chauffage_ids_from_ts(source: str) -> dict[int, str]:
    ids: dict[int, str] = {}
    for block in re.finditer(
        r"\{\s*id:\s*(\d+),\s*slug:\s*'([^']+)'",
        source,
        flags=re.S,
    ):
        ids[int(block.group(1))] = block.group(2)
    return ids


def load_all_enums(enum_dir: Path) -> dict[str, dict[str, int | str]]:
    enums: dict[str, dict[str, int | str]] = {}
    for path in sorted(enum_dir.glob("*.php")):
        consts = parse_php_consts(path)
        if consts:
            enums[path.name] = consts
    return enums


def values_as_comparable(values: set[Any]) -> set[str]:
    return {str(v) for v in values}


def int_values(values: set[Any]) -> set[int]:
    return {int(v) for v in values if str(v).isdigit()}


def name_affinity(enum_file: str, openapi_path: str, param_name: str) -> float:
    """Heuristic link between Enum filename and OpenAPI path/param."""
    base = enum_file.replace("Enum.php", "")
    parts = [p.lower() for p in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])", base) if p]
    hay = f"{openapi_path} {param_name}".lower()
    score = 0.0
    aliases = {
        "food": ("fruit", "legume", "category"),
        "heater": ("chauffage", "chauffages"),
        "transport": ("transport", "transports"),
        "thematic": ("thematique", "thematiques"),
        "language": ("language",),
        "alimentation": ("alimentation",),
        "category": ("category",),
    }
    for part in parts:
        if part in hay:
            score += 0.35
        for needle in aliases.get(part, ()):
            if needle in hay:
                score += 0.35
    if param_name.lower() in base.lower() or base.lower() in param_name.lower():
        score += 0.4
    return min(score, 1.0)


def value_match_score(api_cmp: set[str], lib_cmp: set[str]) -> float:
    if not api_cmp or not lib_cmp:
        return 0.0
    inter = api_cmp & lib_cmp
    if not inter:
        return 0.0
    precision = len(inter) / len(lib_cmp)
    recall = len(inter) / len(api_cmp)
    f1 = 2 * precision * recall / (precision + recall)
    size_ratio = min(len(api_cmp), len(lib_cmp)) / max(len(api_cmp), len(lib_cmp))
    # Prefer similar-sized sets; pure tiny-subset-of-huge-list scores low
    return 0.7 * f1 + 0.3 * size_ratio


def match_enums_to_param_sets(
    enums: dict[str, dict[str, int | str]],
    param_sets: list[tuple[str, str, set[Any]]],
) -> list[tuple[str, str, str, set[Any], set[Any]]]:
    """
    Greedy match OpenAPI param value sets to PHP enum files.
    Returns list of (enum_file, openapi_path, param_name, api_values, lib_values).
    """
    candidates: list[tuple[float, str, str, str, set[Any], set[Any]]] = []
    for enum_file, consts in enums.items():
        lib_vals = set(consts.values())
        lib_cmp = values_as_comparable(lib_vals)
        if not lib_cmp:
            continue
        for openapi_path, param_name, api_vals in param_sets:
            api_cmp = values_as_comparable(api_vals)
            if not api_cmp:
                continue
            vscore = value_match_score(api_cmp, lib_cmp)
            nscore = name_affinity(enum_file, openapi_path, param_name)
            score = 0.55 * vscore + 0.45 * nscore
            # Strong name + decent containment still counts (TransportsEnum ⊂ API list)
            containment = len(api_cmp & lib_cmp) / len(lib_cmp)
            if nscore >= 0.5 and containment >= 0.8:
                score = max(score, 0.7)
            if score < 0.4:
                continue
            candidates.append((score, enum_file, openapi_path, param_name, api_vals, lib_vals))

    candidates.sort(key=lambda x: (-x[0], x[1], x[2], x[3]))
    used_enums: set[str] = set()
    used_params: set[tuple[str, str]] = set()
    matches: list[tuple[str, str, str, set[Any], set[Any]]] = []
    for score, enum_file, openapi_path, param_name, api_vals, lib_vals in candidates:
        key = (openapi_path, param_name)
        if enum_file in used_enums or key in used_params:
            continue
        api_cmp = values_as_comparable(api_vals)
        if api_cmp <= {"fr", "en", "es", "de", "it"} and "Language" not in enum_file:
            better = any(
                s > score and "Language" in ef and values_as_comparable(av) == api_cmp
                for s, ef, _, _, av, _ in candidates
            )
            if better:
                continue
        used_enums.add(enum_file)
        used_params.add(key)
        matches.append((enum_file, openapi_path, param_name, api_vals, lib_vals))
    return matches


def discover_entity_class(endpoint_src: Path) -> str | None:
    text = endpoint_src.read_text(encoding="utf-8")
    # Prefer Entity\X::fromArray or imported X::fromArray used in transformResponse
    match = re.search(r"(\w+)::fromArray\s*\(", text)
    if not match:
        return None
    short = match.group(1)
    use = re.search(rf"use\s+([\w\\]+\\{short})\s*;", text)
    if use:
        return use.group(1).split("\\")[-1]
    return short


def entity_fromarray_keys(entity_src: Path) -> set[str]:
    """Keys read from $data[...] in the fromArray method only (including alternatives)."""
    text = entity_src.read_text(encoding="utf-8")
    body = php_method_body(text, "fromArray")
    return set(re.findall(r"\$data\[\s*['\"]([^'\"]+)['\"]\s*\]", body if body is not None else text))


def nested_entity_refs(entity_src: Path) -> dict[str, str]:
    """Map field-ish names to nested entity classes referenced in fromArray."""
    text = entity_src.read_text(encoding="utf-8")
    refs: dict[str, str] = {}
    for match in re.finditer(r"(\w+)::fromArray\s*\(", text):
        name = match.group(1)
        if name != "self":
            refs[name.lower()] = name
    return refs


def default_query_value(param: dict[str, Any]) -> Any | None:
    name = param.get("name") or ""
    schema = param.get("schema") or {}
    enum = schema.get("enum")
    if name == "detail" and isinstance(enum, list) and 1 in enum:
        return 1
    if enum:
        return enum[0]
    ids = extract_id_list(param.get("description") or "")
    if ids:
        return sorted(ids.keys())[0]
    typ = schema.get("type")
    if name == "km":
        return 100
    if name == "month":
        return 6
    if name == "m2":
        return 63
    if typ in {"integer", "number"}:
        return 1
    if typ == "string":
        return "1"
    if param.get("required"):
        return 1
    return None


def build_smoke_url(
    api_base: str,
    openapi_path: str,
    spec: dict[str, Any],
    path_values: dict[str, Any] | None = None,
) -> str:
    path_values = dict(path_values or {})
    path = openapi_path
    for param in openapi_params(spec, openapi_path, "path"):
        name = param.get("name")
        if not name:
            continue
        if name not in path_values:
            ids = extract_id_list(param.get("description") or "")
            path_values[name] = sorted(ids.keys())[0] if ids else 1
        path = path.replace("{" + name + "}", str(path_values[name]))

    query: dict[str, Any] = {}
    for param in openapi_params(spec, openapi_path, "query"):
        name = param.get("name")
        if not name or name == "language":
            continue
        # Always send required params; also send params that have enums/ids so list endpoints filter sanely
        values = extract_param_values(param)
        required = bool(param.get("required"))
        if not required and not values and name not in {"km", "month", "m2", "detail", "category", "chauffages", "transports"}:
            continue
        value = default_query_value(param)
        if value is not None:
            query[name] = value

    url = api_base.rstrip("/") + path
    if query:
        url += "?" + urllib.parse.urlencode(query)
    return url


def first_data_item(payload: Any) -> dict[str, Any] | None:
    data = payload.get("data") if isinstance(payload, dict) else None
    if isinstance(data, list) and data and isinstance(data[0], dict):
        return data[0]
    if isinstance(data, dict):
        return data
    return None


def collect_openapi_param_sets(spec: dict[str, Any]) -> list[tuple[str, str, set[Any]]]:
    """Unique (path, param_name, values) with non-empty extractable values."""
    seen: dict[tuple[str, str], set[Any]] = {}
    for path in spec.get("paths", {}):
        for param in openapi_params(spec, path):
            name = param.get("name")
            if not name:
                continue
            values = extract_param_values(param)
            if not values:
                continue
            key = (path, name)
            # Prefer larger value sets (e.g. full id lists)
            if key not in seen or len(values) > len(seen[key]):
                seen[key] = values
    # Deduplicate identical language enums across paths → keep one representative
    by_values: dict[frozenset[Any], tuple[str, str, set[Any]]] = {}
    for (path, name), values in seen.items():
        fv = frozenset(values)
        # Keep path-specific id lists separate; merge only pure string language-like small enums
        if name == "language" or (all(isinstance(v, str) for v in values) and len(values) <= 10):
            by_values.setdefault(fv, (path, name, values))
        else:
            by_values[frozenset([path, name, *fv])] = (path, name, values)
    return list(by_values.values())


def parse_slug_map(enum_path: Path, consts: dict[str, int | str]) -> dict[str, int]:
    text = enum_path.read_text(encoding="utf-8")
    slugs = dict(re.findall(r"'([a-z0-9-]+)'\s*=>\s*self::(\w+)", text))
    out: dict[str, int] = {}
    for slug, const_name in slugs.items():
        if const_name in consts and isinstance(consts[const_name], int):
            out[slug] = int(consts[const_name])
    return out


# ------------------------------------------------------------------------- checks

def check_paths(
    openapi: dict[str, Any],
    endpoints_dir: Path,
    issues: list[dict[str, str]],
) -> tuple[dict[str, str], dict[str, str]]:
    """Path coverage. Returns (endpoint -> OpenAPI path, endpoint -> lib file)."""
    api_paths = set(openapi.get("paths", {}).keys())
    lib_endpoints = discover_lib_endpoints(endpoints_dir)
    if not lib_endpoints:
        issues.append(issue("error", "endpoints_none", "Aucun endpoint PHP avec const ENDPOINT trouvé"))

    for filename in sorted(p.name for p in endpoints_dir.glob("*.php") if p.name != "Endpoint.php"):
        if filename not in lib_endpoints:
            issues.append(issue("error", "endpoint_const_missing", f"Const ENDPOINT manquante: {filename}"))

    endpoint_to_path: dict[str, str] = {}
    for endpoint in lib_endpoints.values():
        matched = match_openapi_path(endpoint, api_paths)
        if matched:
            endpoint_to_path[endpoint] = matched
        else:
            issues.append(
                issue("error", "paths_extra_in_lib", f"Endpoint lib absent de l'OpenAPI: {endpoint}")
            )

    covered = set(endpoint_to_path.values())
    uncovered = [
        path
        for path in sorted(api_paths)
        if path not in covered
        and not any(normalize_template_path(path) == normalize_template_path(c) for c in covered)
    ]
    if uncovered:
        issues.append(
            issue("error", "paths_missing_in_lib", f"Paths OpenAPI non couverts par la lib: {uncovered}")
        )
    return endpoint_to_path, {endpoint: name for name, endpoint in lib_endpoints.items()}


def check_query_params(
    openapi: dict[str, Any],
    endpoints_dir: Path,
    endpoint_to_path: dict[str, str],
    file_by_endpoint: dict[str, str],
    issues: list[dict[str, str]],
) -> None:
    for endpoint, openapi_path in sorted(endpoint_to_path.items()):
        api_params = openapi_query_param_names(openapi, openapi_path)
        lib_params = php_endpoint_query_keys(endpoints_dir / file_by_endpoint[endpoint])
        missing_params = api_params - lib_params
        extra_params = lib_params - api_params
        if missing_params:
            issues.append(
                issue(
                    "error",
                    "query_params_missing",
                    f"{endpoint}: params OpenAPI manquants dans la lib: {sorted(missing_params)}",
                )
            )
        if extra_params:
            issues.append(
                issue(
                    "error",
                    "query_params_extra",
                    f"{endpoint}: params lib absents de l'OpenAPI: {sorted(extra_params)}",
                )
            )


def sort_values(values: set[str]) -> list[str]:
    return sorted(
        values,
        key=lambda x: (not str(x).isdigit(), int(x) if str(x).isdigit() else x),
    )


def report_openapi_lag(
    kind: str,
    openapi_path: str,
    param_name: str,
    openapi_ids: set[int],
    live: set[int],
    issues: list[dict[str, str]],
) -> None:
    """Informative: the OpenAPI documentation differs from what the live API accepts."""
    where = f"{openapi_path}?{param_name}"
    if live - openapi_ids:
        issues.append(
            issue(
                "warn",
                f"openapi_{kind}_lag",
                f"OpenAPI {where} en retard vs live: IDs {sorted(live - openapi_ids)} absents de l'OpenAPI "
                f"(la lib suit le live : ces IDs sont requis dans l'enum)",
            )
        )
    if openapi_ids - live:
        issues.append(
            issue(
                "warn",
                f"openapi_{kind}_stale",
                f"OpenAPI {where} liste des IDs refusés par le live: {sorted(openapi_ids - live)}",
            )
        )


def cross_check_github_heaters(live: set[int], issues: list[dict[str, str]], notes: list[str]) -> None:
    """Secondary signal only: GitHub develop can be ahead of production."""
    try:
        github = parse_chauffage_ids_from_ts(fetch_text(GITHUB_CHAUFFAGE))
    except Exception as exc:  # noqa: BLE001
        notes.append(f"GitHub develop indisponible, recoupement chauffage ignoré ({exc})")
        return
    if not github:
        issues.append(
            issue(
                "warn",
                "github_heater_unparsed",
                "Aucun ID chauffage extrait de chauffage.ts (format modifié ?) : recoupement ignoré",
            )
        )
        return
    notes.append(f"Chauffage IDs GitHub develop ({len(github)} types): {sorted(github)}")
    ahead = set(github) - live
    if ahead:
        notes.append(f"GitHub develop en avance sur le live (non exigés dans la lib): {sorted(ahead)}")
    behind = live - set(github)
    if behind:
        notes.append(f"Live en avance sur GitHub develop: {sorted(behind)}")


def check_slugs(
    enum_file: str,
    enum_path: Path,
    consts: dict[str, int | str],
    openapi: dict[str, Any],
    openapi_path: str,
    live: set[int] | None,
    issues: list[dict[str, str]],
) -> None:
    """Slug => const map of an enum against the API, both ways for thematics."""
    slug_map = parse_slug_map(enum_path, consts)
    if not slug_map:
        return

    is_thematic = "thematique" in openapi_path or "thematique" in enum_file.lower()
    api_slugs: dict[str, int] = {}
    if is_thematic:
        try:
            listing = fetch_json_retry(f"{API_BASE}/thematiques")
            for item in listing.get("data") or []:
                if isinstance(item, dict) and "slug" in item and "id" in item:
                    api_slugs[str(item["slug"])] = int(item["id"])
        except Exception as exc:  # noqa: BLE001
            issues.append(issue("warn", "thematiques_fetch_failed", str(exc)))
    from_listing = bool(api_slugs)
    if not api_slugs:
        # From OpenAPI id descriptions on params
        for param in openapi_params(openapi, openapi_path):
            if param.get("in") == "path" or param.get("name") == "id":
                api_slugs.update({slug: i for i, slug in extract_id_list(param.get("description") or "").items()})

    for slug, tid in api_slugs.items():
        if slug not in slug_map:
            issues.append(issue("error", "enum_slug_missing", f"{enum_file}: slug manquant '{slug}' (id={tid})"))
        elif slug_map[slug] != tid:
            issues.append(
                issue(
                    "error",
                    "enum_slug_id_mismatch",
                    f"{enum_file}: slug '{slug}' lib={slug_map[slug]} api={tid}",
                )
            )

    # Reverse: a lib slug must point to an ID the API lists or accepts live (e.g. hidden thematic 12).
    if is_thematic and from_listing and live is not None:
        known_ids = set(api_slugs.values()) | live
        for slug, tid in slug_map.items():
            if tid not in known_ids:
                issues.append(
                    issue(
                        "error",
                        "enum_slug_extra",
                        f"{enum_file}: slug '{slug}' (id={tid}) absent de l'API (liste et live)",
                    )
                )


def check_enums(
    enum_dir: Path,
    openapi: dict[str, Any],
    live_ids: LiveIds,
    issues: list[dict[str, str]],
    notes: list[str],
) -> None:
    """Enum values vs OpenAPI, merged with the IDs the live API accepts (heaters, thematics)."""
    enums = load_all_enums(enum_dir)
    matches = match_enums_to_param_sets(enums, collect_openapi_param_sets(openapi))
    matched_enum_files = {m[0] for m in matches}
    for enum_file in sorted(enums):
        if enum_file not in matched_enum_files:
            issues.append(
                issue("warn", "enum_unmatched", f"{enum_file}: aucun param OpenAPI automatiquement associé")
            )

    for enum_file, openapi_path, param_name, api_vals, lib_vals in matches:
        kind = live_kind(openapi_path, param_name)
        live: set[int] | None = None
        if kind:
            openapi_ids = int_values(api_vals)
            live = live_ids.get(kind, openapi_ids | int_values(lib_vals))
            if live is not None:
                report_openapi_lag(kind, openapi_path, param_name, openapi_ids, live, issues)
                api_vals = set(api_vals) | live
                if kind == "heater":
                    cross_check_github_heaters(live, issues, notes)

        api_cmp = values_as_comparable(api_vals)
        lib_cmp = values_as_comparable(lib_vals)
        missing = api_cmp - lib_cmp
        extra = lib_cmp - api_cmp

        if missing:
            issues.append(
                issue(
                    "error",
                    "enum_values_missing",
                    f"{enum_file} vs {openapi_path}?{param_name}: valeurs OpenAPI absentes de la lib: "
                    f"{sort_values(missing)}",
                )
            )
        if extra:
            # Error: the lib must not expose values the API does not accept. Exception: when
            # the live probe failed, extras cannot be checked, so it is only a warning (a
            # network hiccup must not open a false drift issue).
            unverified = kind is not None and live is None
            issues.append(
                issue(
                    "warn" if unverified else "error",
                    "enum_values_unverified" if unverified else "enum_values_extra",
                    f"{enum_file} vs {openapi_path}?{param_name}: valeurs lib absentes de l'OpenAPI"
                    f"{' (live non vérifié)' if unverified else ''}: {sort_values(extra)}",
                )
            )
        if not missing and not extra:
            notes.append(f"Enum {enum_file} aligné sur {openapi_path}?{param_name}")

        check_slugs(enum_file, enum_dir / enum_file, enums[enum_file], openapi, openapi_path, live, issues)


def check_validation_rules(issues: list[dict[str, str]], notes: list[str]) -> None:
    """Boundary values the lib enforces must be accepted/refused the same way by the live API."""
    checked = 0
    for label, path, params, accepted in VALIDATION_PROBES:
        url = API_BASE + path + "?" + urllib.parse.urlencode(params)
        try:
            status = with_retries(lambda: fetch_status(url))
        except Exception as exc:  # noqa: BLE001
            issues.append(issue("warn", "validation_probe_failed", f"Sondage validation '{label}' impossible: {exc}"))
            continue
        checked += 1
        live_accepts = 200 <= status < 300
        if live_accepts != accepted:
            issues.append(
                issue(
                    "error",
                    "validation_drift",
                    f"{label}: l'API répond HTTP {status} "
                    f"({'accepté' if live_accepts else 'refusé'}), la lib suppose "
                    f"{'accepté' if accepted else 'refusé'}",
                )
            )
    notes.append(f"Validation live: {checked}/{len(VALIDATION_PROBES)} bornes vérifiées")


def check_entity_item(
    endpoint: str,
    endpoint_file: Path,
    item: dict[str, Any],
    entity_dir: Path,
    issues: list[dict[str, str]],
) -> None:
    """Keys the entity reads in fromArray must exist in a live payload."""
    entity_name = discover_entity_class(endpoint_file)
    if not entity_name or not entity_dir.is_dir():
        return
    entity_path = entity_dir / f"{entity_name}.php"
    if not entity_path.exists():
        return

    required = entity_fromarray_keys(entity_path)
    # Alternatives: footprintDetail vs items — presence of either is OK
    alternatives: list[str] = []
    if "footprintDetail" in required and "items" in required:
        alternatives = ["footprintDetail", "items"]
        required = required - set(alternatives)
    if alternatives and not any(a in item for a in alternatives):
        issues.append(
            issue("warn", "entity_alt_keys_missing", f"{endpoint}: aucune des clés {alternatives} présente")
        )
    # fromArray often has defaults for missing keys — only error if clearly primary identity fields
    primary = (required - set(item.keys())) & {"id", "name", "slug", "value", "ecv"}
    if primary:
        issues.append(
            issue(
                "error",
                "entity_schema_keys",
                f"{endpoint} ({entity_name}): clés manquantes {sorted(primary)} (got {sorted(item.keys())})",
            )
        )

    # Nested entities referenced by fromArray
    for class_name in sorted(set(nested_entity_refs(entity_path).values())):
        nested_path = entity_dir / f"{class_name}.php"
        if not nested_path.exists():
            continue
        if class_name == "Usage" and isinstance(item.get("usage"), dict):
            # Usage special-case: API uses peryear/defaultyears
            usage_keys = {k.lower() for k in item["usage"]}
            needed = {k.lower() for k in entity_fromarray_keys(nested_path)}
            if not needed <= usage_keys:
                issues.append(
                    issue(
                        "error",
                        "nested_schema_keys",
                        f"{endpoint}: Usage keys manquantes (got {sorted(item['usage'].keys())})",
                    )
                )
        elif class_name == "Item":
            details = item.get("footprintDetail") or item.get("items")
            if (
                isinstance(details, list)
                and details
                and isinstance(details[0], dict)
                and not {"id", "value"} <= set(details[0].keys())
            ):
                issues.append(
                    issue("error", "nested_schema_keys", f"{endpoint}: Item invalide {details[0]!r}")
                )


def run_smoke(
    openapi: dict[str, Any],
    endpoints_dir: Path,
    entity_dir: Path,
    endpoint_to_path: dict[str, str],
    file_by_endpoint: dict[str, str],
    issues: list[dict[str, str]],
    notes: list[str],
) -> list[str]:
    """Live smoke for every OpenAPI path (URL built from OpenAPI). Returns failures."""
    failures: list[str] = []
    for openapi_path in sorted(openapi.get("paths", {})):
        url = build_smoke_url(API_BASE, openapi_path, openapi)
        try:
            payload = fetch_json_retry(url)
        except Exception as exc:  # noqa: BLE001
            failures.append(f"{openapi_path}: {exc}")
            continue

        issues_before = len(issues)
        if not isinstance(payload, dict) or "data" not in payload:
            issues.append(issue("error", "smoke_schema_wrapper", f"Smoke {openapi_path}: wrapper sans 'data'"))
            continue

        item = first_data_item(payload)
        if item is None:
            issues.append(issue("warn", "smoke_empty", f"Smoke {openapi_path}: data vide ({url})"))
            continue

        for endpoint, mapped in endpoint_to_path.items():
            if mapped == openapi_path:
                check_entity_item(endpoint, endpoints_dir / file_by_endpoint[endpoint], item, entity_dir, issues)

        if len(issues) == issues_before:
            notes.append(f"Smoke {openapi_path} OK")
    return failures


# --------------------------------------------------------------------------- main

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="Project root (default: cwd)")
    parser.add_argument("--json", action="store_true", help="Machine-readable JSON output")
    parser.add_argument(
        "--budget",
        type=float,
        default=DEFAULT_BUDGET_SECONDS,
        help=f"Global time budget in seconds (default: {DEFAULT_BUDGET_SECONDS})",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=DEFAULT_MIN_INTERVAL,
        help=f"Minimum pause between requests in seconds (default: {DEFAULT_MIN_INTERVAL})",
    )
    args = parser.parse_args()
    root: Path = args.root.resolve()
    enum_dir = root / "src" / "Enum"
    endpoints_dir = root / "src" / "Endpoints"
    entity_dir = root / "src" / "Entity"

    if not enum_dir.is_dir() or not endpoints_dir.is_dir():
        print(f"ERROR: expected src/Enum and src/Endpoints under {root}", file=sys.stderr)
        return 2

    set_budget(args.budget)
    set_min_interval(args.delay)
    issues: list[dict[str, str]] = []
    notes: list[str] = []

    try:
        openapi = fetch_json_retry(OPENAPI_URL)
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: cannot fetch OpenAPI ({OPENAPI_URL}): {exc}", file=sys.stderr)
        return 2
    api_paths = set(openapi.get("paths", {}).keys())

    endpoint_to_path, file_by_endpoint = check_paths(openapi, endpoints_dir, issues)
    check_query_params(openapi, endpoints_dir, endpoint_to_path, file_by_endpoint, issues)
    check_enums(enum_dir, openapi, LiveIds(issues), issues, notes)
    check_validation_rules(issues, notes)
    smoke_failures = run_smoke(
        openapi, endpoints_dir, entity_dir, endpoint_to_path, file_by_endpoint, issues, notes
    )

    errors = [i for i in issues if i["level"] == "error"]
    if smoke_failures and not errors:
        for failure in smoke_failures:
            print(f"ERROR: smoke échoué: {failure}", file=sys.stderr)
        return 2
    for failure in smoke_failures:
        issues.append(issue("warn", "smoke_failed", f"Smoke échoué: {failure}"))
    warns = [i for i in issues if i["level"] == "warn"]

    report = {
        "ok": len(errors) == 0,
        "openapi_version": (openapi.get("info") or {}).get("version"),
        "api_paths": sorted(api_paths),
        "summary": {"errors": len(errors), "warnings": len(warns)},
        "notes": notes,
        "issues": issues,
    }

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        status = "OK" if report["ok"] else "ÉCARTS DÉTECTÉS"
        print(f"# Vérification Impact CO₂ API — {status}")
        print(f"OpenAPI version: {report['openapi_version']}")
        print(f"Paths API: {', '.join(report['api_paths'])}")
        print(f"Erreurs: {len(errors)} | Avertissements: {len(warns)}")
        if notes:
            print("\n## Notes")
            for note in notes:
                print(f"- {note}")
        if errors:
            print("\n## Erreurs")
            for item in errors:
                print(f"- [{item['code']}] {item['message']}")
        if warns:
            print("\n## Avertissements")
            for item in warns:
                print(f"- [{item['code']}] {item['message']}")
        if report["ok"] and not warns:
            print("\nLa librairie est alignée sur l'API live / OpenAPI.")

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
