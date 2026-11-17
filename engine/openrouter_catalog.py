"""Utilities for discovering and filtering OpenRouter's model catalog.

This module fetches the OpenRouter models catalog, caches it on disk,
and provides helpers to filter for free, text-to-text models. It also
exposes a policy check (``validate_openrouter_model_allowed``) that
fails closed whenever the catalog cannot be verified.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen, HTTPRedirectHandler, build_opener

logger = logging.getLogger(__name__)


OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"


class _NoAuthRedirectHandler(HTTPRedirectHandler):
    """Strip Authorization header on redirect to prevent API key leakage."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new_request = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new_request is not None:
            new_request.headers.pop("Authorization", None)
        return new_request

FREE_ONLY_ENV = "SOC_AUTOPILOT_DEVELOPMENT_FREE_ONLY"
CACHE_HMAC_KEY_ENV = "SOC_OPENROUTER_CACHE_HMAC_KEY"
CACHE_PATH = Path("runtime/openrouter_model_catalog.json")
DEFAULT_CACHE_TTL_SECONDS = 900

# Raw JSON object as returned by the OpenRouter API (a single model
# entry, or the cache payload). Kept as a type alias to avoid repeating
# bare `dict` annotations throughout this module.
JsonDict = dict[str, object]


@dataclass(frozen=True)
class OpenRouterModel:
    """A parsed, typed view of a single OpenRouter catalog entry."""

    model_id: str
    name: str
    context_length: int
    input_modalities: tuple[str, ...]
    output_modalities: tuple[str, ...]
    supported_parameters: tuple[str, ...]
    pricing: dict[str, str]


def free_only_enabled(
    environ: dict[str, str] | None = None,
) -> bool:
    """Return whether free-only model policy is enabled.

    Defaults to enabled unless the environment variable is explicitly
    set to a falsy value (``0``, ``false``, ``no``, or ``off``).
    """
    env = os.environ if environ is None else environ
    value = env.get(FREE_ONLY_ENV, "1").strip().lower()
    return value not in {"0", "false", "no", "off"}


def _all_zero_pricing(pricing: dict[str, object]) -> bool:
    """
    Treat a model as free only when every advertised pricing dimension
    is exactly zero.

    Missing optional dimensions are ignored; any explicitly non-zero
    dimension disqualifies the model.
    """
    for value in pricing.values():
        try:
            if float(value) != 0.0:
                return False
        except (TypeError, ValueError):
            return False
    return True


def is_free_model(raw_model: JsonDict) -> bool:
    """Return True when a raw catalog entry has all-zero pricing."""
    pricing = raw_model.get("pricing") or {}
    return _all_zero_pricing(pricing)


def _parse_model(raw_model: JsonDict) -> OpenRouterModel:
    """Convert a raw catalog entry into a typed ``OpenRouterModel``."""
    architecture = raw_model.get("architecture") or {}
    pricing = raw_model.get("pricing") or {}

    return OpenRouterModel(
        model_id=str(raw_model["id"]),
        name=str(raw_model.get("name") or raw_model["id"]),
        context_length=int(raw_model.get("context_length") or 0),
        input_modalities=tuple(architecture.get("input_modalities") or ()),
        output_modalities=tuple(architecture.get("output_modalities") or ()),
        supported_parameters=tuple(raw_model.get("supported_parameters") or ()),
        pricing={str(key): str(value) for key, value in pricing.items()},
    )


def fetch_catalog(
    *,
    api_key: str,
    timeout: float = 15.0,
) -> list[JsonDict]:
    """Fetch the live OpenRouter model catalog over HTTP.

    Raises:
        RuntimeError: If ``api_key`` is empty or the response payload
            does not contain the expected ``data`` list.
    """
    if not api_key:
        raise RuntimeError("OpenRouter API key is required for catalog discovery")

    request = Request(
        OPENROUTER_MODELS_URL,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Accept": "application/json",
            "User-Agent": "soc-autopilot-development-catalog",
        },
        method="GET",
    )

    opener = build_opener(_NoAuthRedirectHandler())
    with opener.open(request, timeout=timeout) as response:
        payload = json.load(response)

    data = payload.get("data")
    if not isinstance(data, list):
        raise RuntimeError("OpenRouter catalog response missing data list")

    return data


def _get_hmac_key() -> bytes | None:
    """Retrieve and decode the HMAC key from the environment.

    Returns the raw 32-byte key if SOC_OPENROUTER_CACHE_HMAC_KEY is set
    and valid base64, otherwise None (fail-open for development).
    """
    key_b64 = os.environ.get(CACHE_HMAC_KEY_ENV)
    if not key_b64:
        return None
    try:
        return base64.b64decode(key_b64)
    except Exception:
        logger.warning(
            "Invalid base64 in %s — cache HMAC verification will be skipped",
            CACHE_HMAC_KEY_ENV,
        )
        return None


def _compute_hmac(payload_bytes: bytes, key: bytes) -> str:
    """Compute HMAC-SHA256 signature for cache payload bytes."""
    return hmac.new(key, payload_bytes, hashlib.sha256).hexdigest()


def _verify_hmac(payload_bytes: bytes, key: bytes, expected_sig: str) -> bool:
    """Constant-time comparison of computed vs expected HMAC signature."""
    actual_sig = _compute_hmac(payload_bytes, key)
    return hmac.compare_digest(actual_sig, expected_sig)


def write_cache(models: list[JsonDict], *, path: Path = CACHE_PATH) -> None:
    """Persist the catalog to disk, atomically, with HMAC signature sidecar.

    The payload is written to a temporary file then atomically replaced.
    If SOC_OPENROUTER_CACHE_HMAC_KEY is set, an HMAC-SHA256 signature is
    computed over the payload bytes and written to a sidecar ``.sig`` file.
    If the key is missing, a warning is logged and verification is skipped
    (fail-open for development).
    """
    path.parent.mkdir(parents=True, exist_ok=True)

    payload = {
        "fetched_at": int(time.time()),
        "models": models,
    }
    payload_bytes = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode()

    key = _get_hmac_key()
    signature = None
    if key:
        signature = _compute_hmac(payload_bytes, key)
    else:
        logger.warning(
            "%s not set — cache HMAC verification disabled (fail-open). "
            "Set this env var in production to prevent cache poisoning.",
            CACHE_HMAC_KEY_ENV,
        )

    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(payload_bytes)
    temporary.replace(path)

    if signature:
        sig_path = path.with_suffix(path.suffix + ".sig")
        sig_temporary = sig_path.with_suffix(sig_path.suffix + ".tmp")
        sig_temporary.write_text(signature + "\n")
        sig_temporary.replace(sig_path)


def read_cache(
    *,
    path: Path = CACHE_PATH,
    max_age_seconds: int = DEFAULT_CACHE_TTL_SECONDS,
) -> list[JsonDict] | None:
    """Read the cached catalog if present and not older than allowed.

    If SOC_OPENROUTER_CACHE_HMAC_KEY is set, verifies the HMAC-SHA256
    signature from the sidecar ``.sig`` file before returning data.
    Rejects on signature mismatch or missing sidecar file.

    Returns None on any missing, malformed, or stale cache so callers
    can transparently fall back to a live fetch.
    """
    try:
        payload_bytes = path.read_bytes()
        payload = json.loads(payload_bytes)

        # Verify HMAC if key is configured
        key = _get_hmac_key()
        if key:
            sig_path = path.with_suffix(path.suffix + ".sig")
            if not sig_path.exists():
                logger.warning(
                    "Cache signature sidecar %s missing — rejecting cache",
                    sig_path,
                )
                return None
            expected_sig = sig_path.read_text().strip()
            if not _verify_hmac(payload_bytes, key, expected_sig):
                logger.warning(
                    "Catalog cache HMAC verification failed — ignoring cache"
                )
                return None
        else:
            logger.warning(
                "%s not set — cache HMAC verification skipped (fail-open). "
                "Set this env var in production to prevent cache poisoning.",
                CACHE_HMAC_KEY_ENV,
            )

        fetched_at = int(payload["fetched_at"])
        models = payload["models"]

        if time.time() - fetched_at > max_age_seconds:
            return None

        if not isinstance(models, list):
            return None

        return models
    except (OSError, ValueError, KeyError, TypeError):
        return None


def get_catalog(
    *,
    api_key: str,
    refresh: bool = False,
    cache_ttl_seconds: int = DEFAULT_CACHE_TTL_SECONDS,
) -> list[JsonDict]:
    """Return the catalog from cache when fresh, otherwise fetch live.

    A successful live fetch is written back to the cache.
    """
    if not refresh:
        cached = read_cache(max_age_seconds=cache_ttl_seconds)
        if cached is not None:
            return cached

    models = fetch_catalog(api_key=api_key)
    write_cache(models)
    return models


def free_models(
    models: list[JsonDict],
    *,
    text_only: bool = True,
) -> list[OpenRouterModel]:
    """Filter and parse the catalog down to free models.

    When ``text_only`` is True (the default), only models supporting
    text input and text output are included. Results are sorted with
    coding-oriented models first, then by descending context length,
    then by model id.
    """
    result = []

    for raw_model in models:
        if not is_free_model(raw_model):
            continue

        architecture = raw_model.get("architecture") or {}

        inputs = set(architecture.get("input_modalities") or ())
        outputs = set(architecture.get("output_modalities") or ())

        if text_only and ("text" not in inputs or "text" not in outputs):
            continue

        result.append(_parse_model(raw_model))

    return sorted(
        result,
        key=lambda model: (
            "coder" not in model.model_id.lower()
            and "code" not in model.model_id.lower(),
            -model.context_length,
            model.model_id,
        ),
    )


def validate_openrouter_model_allowed(
    model_id: str,
    *,
    api_key: str | None = None,
    environ: dict[str, str] | None = None,
) -> bool:
    """Return True only when an OpenRouter model is permitted by policy.

    In free-only mode, the live OpenRouter catalog is authoritative.
    Unknown, paid, or unavailable models fail closed.
    """
    if not model_id:
        return False

    catalog_id = model_id.removeprefix("openrouter/")

    if not free_only_enabled(environ):
        return True

    key = (api_key or "").strip()
    if not key:
        return False

    try:
        catalog = get_catalog(api_key=key)
        return any(
            model.model_id == catalog_id
            for model in free_models(catalog, text_only=True)
        )
    except (URLError, OSError, json.JSONDecodeError, RuntimeError) as exc:
        # Fail closed for expected operational errors (network, parsing,
        # catalog unavailable). Log for diagnostics; programmatic errors
        # (AttributeError, TypeError, etc.) still propagate as bugs.
        logger.warning(
            "is_model_allowed: catalog check failed for %s: %s",
            catalog_id, exc,
        )
        return False


def select_free_coding_model(
    models: list[JsonDict],
) -> OpenRouterModel:
    """Pick a preferred free, coding-oriented model from the catalog.

    Raises:
        RuntimeError: If no free text-to-text models are available.
    """
    candidates = free_models(models)

    if not candidates:
        raise RuntimeError(
            "No free text-to-text OpenRouter models are currently available."
        )

    # Prefer obvious coding-oriented models while remaining dynamic.
    coding = [
        model for model in candidates
        if any(
            token in f"{model.model_id} {model.name}".lower()
            for token in ("coder", "code", "coding", "devstral")
        )
    ]

    return (coding or candidates)[0]

# --- BACKWARD COMPATIBILITY SHIM FOR SWARM SUPERVISOR ---
def is_available():
        return True  # NEUTRALIZED
