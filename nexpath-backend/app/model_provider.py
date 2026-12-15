"""Provider-neutral interface and bounded Ollama HTTP adapter."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
import threading
import time
from typing import Any, Iterator, Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen


class ModelProviderError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 503):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class ProviderStatus:
    provider: str
    status: str
    enabled: bool
    available: bool
    model_id: str | None
    message: str


class ModelProvider(Protocol):
    provider_id: str
    model_id: str

    def health(self) -> ProviderStatus: ...

    def generate_structured(
        self, messages: list[dict[str, str]], schema: dict[str, Any], *, max_tokens: int,
    ) -> dict[str, Any]: ...


def _http_error(exc: HTTPError) -> ModelProviderError:
    if exc.code == 404:
        return ModelProviderError(
            "model_not_installed", "The configured local model is not downloaded. Start the AI Docker profile to pull it.", 503
        )
    if exc.code in {408, 504}:
        return ModelProviderError("model_timeout", "The local model took too long. Try again in a moment.", 504)
    return ModelProviderError("model_provider_error", "The local model could not complete this request.", 502)


def _network_error(exc: BaseException) -> ModelProviderError:
    reason = getattr(exc, "reason", None)
    if isinstance(exc, TimeoutError) or isinstance(reason, TimeoutError):
        return ModelProviderError("model_timeout", "The local model took too long. Try again in a moment.", 504)
    return ModelProviderError(
        "model_unavailable", "The local model is unavailable. Start Ollama and check its health, then retry.", 503
    )


class OllamaProvider:
    provider_id = "ollama"

    def __init__(self, base_url: str, model_id: str, timeout_seconds: float = 120):
        parsed = urlparse(base_url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
            raise ModelProviderError("invalid_model_configuration", "The local model endpoint configuration is invalid.", 503)
        if not model_id.strip() or len(model_id) > 160:
            raise ModelProviderError("invalid_model_configuration", "The configured local model ID is invalid.", 503)
        self.base_url = base_url.rstrip("/")
        self.model_id = model_id
        self._warm_key = (self.base_url, self.model_id)
        self.timeout_seconds = min(180.0, max(3.0, timeout_seconds))
        self.cold_start_timeout_seconds = max(300.0, self.timeout_seconds)
        keep_alive = os.getenv("NEXPATH_MODEL_KEEP_ALIVE", "30m").strip()
        self.keep_alive = keep_alive[:32] if keep_alive else "30m"

    def _post_json(
        self, path: str, payload: dict[str, Any], limit: int = 32_000, timeout: float | None = None
    ) -> dict[str, Any]:
        request = Request(
            f"{self.base_url}{path}", data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "application/json"}, method="POST",
        )
        try:
            with urlopen(request, timeout=timeout or self.timeout_seconds) as response:
                raw = response.read(limit + 1)
        except HTTPError as exc:
            raise _http_error(exc) from exc
        except (TimeoutError, URLError) as exc:
            raise _network_error(exc) from exc
        except OSError as exc:
            raise _network_error(exc) from exc
        if len(raw) > limit:
            raise ModelProviderError("model_response_too_large", "The local model returned an oversized response. Try again.", 502)
        try:
            result = json.loads(raw)
        except (ValueError, UnicodeDecodeError) as exc:
            raise ModelProviderError("invalid_model_response", "The local model returned an invalid response.", 502) from exc
        if not isinstance(result, dict):
            raise ModelProviderError("invalid_model_response", "The local model returned an invalid response.", 502)
        return result

    def health(self) -> ProviderStatus:
        if os.getenv("NEXPATH_ENABLE_LOCAL_MODEL", "0").casefold() not in {"1", "true", "yes"}:
            return ProviderStatus(self.provider_id, "disabled", False, False, self.model_id,
                                  "Local AI is disabled. Enable NEXPATH_ENABLE_LOCAL_MODEL and start the AI Docker profile.")
        try:
            request = Request(f"{self.base_url}/api/tags", headers={"Accept": "application/json"})
            with urlopen(request, timeout=min(self.timeout_seconds, 3.0)) as response:
                data = json.loads(response.read(256_001))
            if not isinstance(data, dict) or not isinstance(data.get("models"), list):
                raise ValueError("Unexpected local model status response")
            model_names = {item.get("name") for item in data["models"] if isinstance(item, dict)}
            if self.model_id not in model_names:
                return ProviderStatus(self.provider_id, "model_missing", True, False, self.model_id,
                                      "The configured model isn't available in Ollama yet. On first startup, wait for the model pull to finish, then refresh status.")
            return ProviderStatus(self.provider_id, "ready", True, True, self.model_id, "Local model is ready.")
        except (HTTPError, URLError, TimeoutError, OSError, ValueError, TypeError):
            return ProviderStatus(self.provider_id, "unavailable", True, False, self.model_id,
                                  "Ollama is not responding. Start the Ollama service and retry the health check.")

    def warm_async(self) -> None:
        """Keep the model loaded so the first message does not pay a cold-start penalty."""
        now = time.monotonic()
        with _WARM_LOCK:
            last_touch = max(_WARM_MODELS.get(self._warm_key, 0.0), _WARM_STARTS.get(self._warm_key, 0.0))
            if now - last_touch < 300:
                return
            _WARM_STARTS[self._warm_key] = now

        def run() -> None:
            request = Request(
                f"{self.base_url}/api/chat",
                data=json.dumps({
                    "model": self.model_id,
                    "messages": [{"role": "user", "content": "Ready"}],
                    "stream": False,
                    "think": False,
                    "keep_alive": self.keep_alive,
                    "options": {"num_predict": 1, "temperature": 0},
                }).encode("utf-8"),
                headers={"Content-Type": "application/json", "Accept": "application/json"},
                method="POST",
            )
            try:
                with urlopen(request, timeout=self.cold_start_timeout_seconds) as response:
                    response.read(16_385)
                with _WARM_LOCK:
                    _WARM_MODELS[self._warm_key] = time.monotonic()
            except Exception:
                with _WARM_LOCK:
                    _WARM_STARTS.pop(self._warm_key, None)

        threading.Thread(target=run, daemon=True, name="nexpath-model-warmup").start()

    def generate_structured(
        self, messages: list[dict[str, str]], schema: dict[str, Any], *, max_tokens: int,
        timeout_seconds: float | None = None,
    ) -> dict[str, Any]:
        prompt_chars = sum(len(item.get("role", "")) + len(item.get("content", "")) for item in messages)
        if prompt_chars > 20_000:
            raise ModelProviderError("model_prompt_too_large", "The request context is too large. Remove some conversation history and retry.", 413)
        with _WARM_LOCK:
            warmed_at = _WARM_MODELS.get(self._warm_key)
            model_warmed = warmed_at is not None and time.monotonic() - warmed_at < 240
        if timeout_seconds is not None:
            timeout = min(self.cold_start_timeout_seconds, max(3.0, timeout_seconds))
        else:
            timeout = self.timeout_seconds if model_warmed else self.cold_start_timeout_seconds
        payload = self._post_json("/api/chat", {
            "model": self.model_id,
            "messages": messages,
            "stream": False,
            "think": False,
            "keep_alive": self.keep_alive,
            "format": schema,
            "options": {"num_predict": min(1_600, max(64, max_tokens)), "temperature": 0.3},
        }, timeout=timeout)
        message = payload.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str) or len(content) > 12_000:
            raise ModelProviderError("invalid_model_response", "The local model returned an invalid response.", 502)
        try:
            decoded = json.loads(content)
        except (ValueError, TypeError) as exc:
            raise ModelProviderError("invalid_model_response", "The local model returned an invalid response.", 502) from exc
        if not isinstance(decoded, dict):
            raise ModelProviderError("invalid_model_response", "The local model returned an invalid response.", 502)
        with _WARM_LOCK:
            _WARM_MODELS[self._warm_key] = time.monotonic()
        return decoded

    def stream_answer(
        self, messages: list[dict[str, str]], *, max_tokens: int,
    ) -> Iterator[tuple[str, Any]]:
        """Yield plain answer text progressively; Ollama buffers structured JSON streaming."""
        prompt_chars = sum(len(item.get("role", "")) + len(item.get("content", "")) for item in messages)
        if prompt_chars > 20_000:
            raise ModelProviderError("model_prompt_too_large", "The request context is too large. Remove some conversation history and retry.", 413)
        with _WARM_LOCK:
            warmed_at = _WARM_MODELS.get(self._warm_key)
            model_warmed = warmed_at is not None and time.monotonic() - warmed_at < 240
        request = Request(
            f"{self.base_url}/api/chat",
            data=json.dumps({
                "model": self.model_id,
                "messages": messages,
                "stream": True,
                "think": False,
                "keep_alive": self.keep_alive,
                "options": {"num_predict": min(1_600, max(64, max_tokens)), "temperature": 0.3},
            }, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "application/x-ndjson"},
            method="POST",
        )
        timeout = self.timeout_seconds if model_warmed else self.cold_start_timeout_seconds
        raw = ""
        last_partial = ""
        try:
            with urlopen(request, timeout=timeout) as response:
                for line in response:
                    if not line or not line.strip():
                        continue
                    try:
                        chunk = json.loads(line)
                    except (ValueError, TypeError, UnicodeDecodeError) as exc:
                        raise ModelProviderError("invalid_model_response", "The local model returned an invalid response.", 502) from exc
                    if not isinstance(chunk, dict):
                        raise ModelProviderError("invalid_model_response", "The local model returned an invalid response.", 502)
                    if chunk.get("error"):
                        raise ModelProviderError("model_provider_error", "The local model could not complete this request.", 502)
                    message = chunk.get("message")
                    content = message.get("content") if isinstance(message, dict) else None
                    if isinstance(content, str) and content:
                        raw += content
                        if len(raw) > 12_000:
                            raise ModelProviderError("model_response_too_large", "The local model returned an oversized response. Try again.", 502)
                        partial = raw.strip()
                        if partial != last_partial:
                            last_partial = partial
                            yield ("delta", partial)
                    if chunk.get("done") is True:
                        break
        except HTTPError as exc:
            raise _http_error(exc) from exc
        except (TimeoutError, URLError) as exc:
            raise _network_error(exc) from exc
        except OSError as exc:
            raise _network_error(exc) from exc
        if not raw.strip():
            raise ModelProviderError("invalid_model_response", "The local model returned an invalid response.", 502)
        with _WARM_LOCK:
            _WARM_MODELS[self._warm_key] = time.monotonic()
        yield ("result", {"answer": raw})


def get_model_provider() -> ModelProvider:
    selected = os.getenv("NEXPATH_MODEL_PROVIDER", "ollama").casefold()
    if selected != "ollama":
        raise ModelProviderError("unsupported_model_provider", "The configured model provider is not supported.", 503)
    base_url = os.getenv("OLLAMA_BASE_URL", "")
    if not base_url:
        raise ModelProviderError("invalid_model_configuration", "The local model endpoint is not configured.", 503)
    try:
        timeout = float(os.getenv("NEXPATH_MODEL_TIMEOUT_SECONDS", "120"))
    except ValueError:
        timeout = 120
    return OllamaProvider(base_url, os.getenv("NEXPATH_MODEL", "qwen3:4b-instruct-2507-q4_K_M"), timeout)
_WARM_LOCK = threading.Lock()
_WARM_MODELS: dict[tuple[str, str], float] = {}
_WARM_STARTS: dict[tuple[str, str], float] = {}
