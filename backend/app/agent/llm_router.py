from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Any, AsyncIterator, Callable, Literal, Optional, Sequence

import httpx

logger = logging.getLogger(__name__)

LLMMode = Literal["auto", "cloud", "offline"]
ModelTier = Literal["fast", "smart"]
ProviderPreference = Literal["auto", "groq", "gemini", "ollama"]

_PLACEHOLDER_KEYS = {
    "",
    "your_groq_api_key_here",
    "your_gemini_api_key_here",
}

_MODE_PROVIDER_ORDER: dict[str, tuple[str, ...]] = {
    "auto": ("groq", "gemini", "ollama"),
    "cloud": ("groq", "gemini"),
    "offline": ("ollama",),
}

GROQ_ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"
GEMINI_ENDPOINT = (
    "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
)

DEFAULT_TIER_MODEL_MAP: dict[str, dict[str, tuple[str, ...]]] = {
    "fast": {
        "groq": ("openai/gpt-oss-20b",),
        "gemini": ("gemini-3.5-flash-lite", "gemini-3.8-flash"),
        "ollama": ("qwen3:8b",),
    },
    "smart": {
        "groq": ("openai/gpt-oss-120b",),
        "gemini": ("gemini-3.8-flash", "gemini-3.5-flash-lite"),
        "ollama": ("qwen3:8b",),
    },
}


def _strip_provider_prefix(provider: str, model: str) -> str:
    cleaned = model.strip()
    prefix = f"{provider}/"
    if cleaned.startswith(prefix):
        return cleaned[len(prefix) :]
    return cleaned


@dataclass(frozen=True)
class ModelTarget:
    provider: str
    model: str
    endpoint: str
    api_key: Optional[str] = None

    @property
    def display_name(self) -> str:
        return f"{self.provider}/{self.model}"


@dataclass
class LLMCompletionResult:
    content: str
    model: str
    provider: str


@dataclass
class LLMStreamChunk:
    token: str
    model: str
    provider: str


class LLMRouterError(RuntimeError):
    """Raised when every model in the fallback chain fails."""


class ProviderHTTPError(RuntimeError):
    """HTTP error returned by an upstream OpenAI-compatible provider."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code


def _is_configured_key(value: Optional[str]) -> bool:
    return bool(value and value.strip() and value.strip() not in _PLACEHOLDER_KEYS)


_SECRET_QUERY_RE = re.compile(r"([?&](?:key|api_key|token|access_token)=)[^&\s'\"]+", re.IGNORECASE)
_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE)
_AI_KEY_RE = re.compile(r"\b(AIza[0-9A-Za-z\-_]{20,}|gsk_[0-9A-Za-z]{20,})\b")


def sanitize_error_message(
    raw: Any,
    secrets: Sequence[Optional[str]] = (),
) -> str:
    """Redact API keys, query parameters (?key=...), and Bearer tokens from error strings."""
    text = str(raw or "")
    text = _SECRET_QUERY_RE.sub(r"\1[REDACTED]", text)
    text = _BEARER_RE.sub(r"\1[REDACTED]", text)
    text = _AI_KEY_RE.sub("[REDACTED]", text)
    for secret in secrets:
        if secret and len(secret.strip()) >= 6:
            text = text.replace(secret.strip(), "[REDACTED]")
    return text


def _is_fallback_error(exc: Exception) -> bool:
    """Return True if an exception should trigger fallback to the next model/provider."""
    if isinstance(
        exc,
        (
            ProviderHTTPError,
            httpx.HTTPStatusError,
            httpx.ConnectError,
            httpx.TimeoutException,
            httpx.TransportError,
            ConnectionError,
            TimeoutError,
            OSError,
        ),
    ):
        return True

    status = getattr(exc, "status_code", None)
    if status in {400, 401, 403, 404, 408, 422, 429, 500, 502, 503, 504}:
        return True

    msg = str(exc).lower()
    return any(
        token in msg
        for token in (
            "429",
            "rate limit",
            "ratelimit",
            "too many requests",
            "not found",
            "does not exist",
            "bad request",
            "authentication",
            "invalid api key",
            "connection",
            "timed out",
            "timeout",
            "unavailable",
            "empty stream",
        )
    )


def _extract_chunk_text(chunk: Any) -> str:
    if isinstance(chunk, str):
        return chunk
    if isinstance(chunk, dict):
        choices = chunk.get("choices") or []
        if choices:
            delta = choices[0].get("delta") or {}
            content = delta.get("content")
            if content:
                return str(content)
            message = choices[0].get("message") or {}
            if message.get("content"):
                return str(message["content"])
        return ""
    choices = getattr(chunk, "choices", None) or []
    if choices:
        delta = getattr(choices[0], "delta", None)
        if delta is not None:
            return str(getattr(delta, "content", None) or "")
    return ""


def _extract_completion_text(response: Any) -> str:
    if isinstance(response, str):
        return response
    if isinstance(response, dict):
        choices = response.get("choices") or []
        if choices:
            message = choices[0].get("message") or {}
            return str(message.get("content") or "")
        return ""
    choices = getattr(response, "choices", None) or []
    if choices:
        message = getattr(choices[0], "message", None)
        if message is not None:
            return str(getattr(message, "content", None) or "")
    return ""


class LLMRouter:
    """
    Direct async httpx OpenAI-compatible LLM router with automatic fallback.

    Modes:
      - auto:    Groq -> Gemini -> Ollama
      - cloud:   Groq -> Gemini
      - offline: Ollama only
    """

    def __init__(
        self,
        default_mode: LLMMode = "auto",
        groq_api_key: Optional[str] = None,
        gemini_api_key: Optional[str] = None,
        ollama_host: str = "http://localhost:11434",
        timeout: float = 45.0,
        acompletion_fn: Optional[Callable[..., Any]] = None,
        tier_models: Optional[dict[str, dict[str, tuple[str, ...]]]] = None,
        http_transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        if default_mode not in _MODE_PROVIDER_ORDER:
            raise ValueError(f"Unsupported LLM mode: {default_mode}")
        self.default_mode: LLMMode = default_mode
        self.groq_api_key = groq_api_key
        self.gemini_api_key = gemini_api_key
        self.ollama_host = ollama_host.rstrip("/")
        self.timeout = timeout
        self._acompletion_fn = acompletion_fn
        self.tier_models = tier_models or DEFAULT_TIER_MODEL_MAP
        self._http_transport = http_transport

    def _build_client(self) -> httpx.AsyncClient:
        timeout = httpx.Timeout(
            connect=10.0,
            read=self.timeout,
            write=15.0,
            pool=10.0,
        )
        kwargs: dict[str, Any] = {"timeout": timeout}
        if self._http_transport is not None:
            kwargs["transport"] = self._http_transport
        return httpx.AsyncClient(**kwargs)

    def resolve_chain(
        self,
        tier: ModelTier,
        mode: Optional[LLMMode] = None,
        include_unconfigured: bool = False,
        preferred_provider: Optional[ProviderPreference] = None,
    ) -> list[ModelTarget]:
        active_mode = mode or self.default_mode
        if active_mode not in _MODE_PROVIDER_ORDER:
            raise ValueError(f"Unsupported LLM mode: {active_mode}")

        providers = list(_MODE_PROVIDER_ORDER[active_mode])
        if (
            preferred_provider
            and preferred_provider != "auto"
            and preferred_provider in providers
        ):
            providers = [preferred_provider] + [
                p for p in providers if p != preferred_provider
            ]
        tier_map = self.tier_models[tier]
        targets: list[ModelTarget] = []

        for provider in providers:
            models = tier_map.get(provider, ())
            if provider == "groq":
                if not include_unconfigured and not _is_configured_key(
                    self.groq_api_key
                ):
                    continue
                for raw_model in models:
                    targets.append(
                        ModelTarget(
                            provider="groq",
                            model=_strip_provider_prefix("groq", raw_model),
                            endpoint=GROQ_ENDPOINT,
                            api_key=self.groq_api_key,
                        )
                    )
            elif provider == "gemini":
                if not include_unconfigured and not _is_configured_key(
                    self.gemini_api_key
                ):
                    continue
                for raw_model in models:
                    targets.append(
                        ModelTarget(
                            provider="gemini",
                            model=_strip_provider_prefix("gemini", raw_model),
                            endpoint=GEMINI_ENDPOINT,
                            api_key=self.gemini_api_key,
                        )
                    )
            elif provider == "ollama":
                endpoint = f"{self.ollama_host}/v1/chat/completions"
                for raw_model in models:
                    targets.append(
                        ModelTarget(
                            provider="ollama",
                            model=_strip_provider_prefix("ollama", raw_model),
                            endpoint=endpoint,
                        )
                    )

        return targets

    @staticmethod
    def _build_headers(target: ModelTarget) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if target.api_key:
            headers["Authorization"] = f"Bearer {target.api_key}"
        return headers

    async def acomplete(
        self,
        messages: Sequence[dict[str, str]],
        tier: ModelTier = "fast",
        mode: Optional[LLMMode] = None,
        temperature: float = 0.0,
        max_tokens: int = 1024,
        preferred_provider: Optional[ProviderPreference] = None,
    ) -> LLMCompletionResult:
        targets = self.resolve_chain(
            tier=tier,
            mode=mode,
            preferred_provider=preferred_provider,
        )
        if not targets:
            raise LLMRouterError(
                f"No configured LLM providers available for mode='{mode or self.default_mode}'."
            )

        errors: list[str] = []
        for target in targets:
            payload = {
                "model": target.model,
                "messages": list(messages),
                "temperature": temperature,
                "max_tokens": max_tokens,
                "stream": False,
            }

            try:
                if self._acompletion_fn is not None:
                    response = await self._acompletion_fn(
                        model=target.display_name,
                        messages=list(messages),
                        temperature=temperature,
                        max_tokens=max_tokens,
                        timeout=self.timeout,
                        stream=False,
                        api_key=target.api_key,
                        api_base=target.endpoint,
                    )
                    content = _extract_completion_text(response)
                    return LLMCompletionResult(
                        content=content,
                        model=target.display_name,
                        provider=target.provider,
                    )

                async with self._build_client() as client:
                    resp = await client.post(
                        target.endpoint,
                        headers=self._build_headers(target),
                        json=payload,
                    )
                    if resp.status_code >= 400:
                        raise ProviderHTTPError(
                            resp.status_code,
                            f"HTTP {resp.status_code}: {resp.text[:300]}",
                        )
                    content = _extract_completion_text(resp.json())
                    return LLMCompletionResult(
                        content=content,
                        model=target.display_name,
                        provider=target.provider,
                    )
            except Exception as exc:
                safe_err = sanitize_error_message(
                    exc, secrets=(self.groq_api_key, self.gemini_api_key)
                )
                errors.append(f"{target.display_name}: {safe_err}")
                if _is_fallback_error(exc):
                    logger.warning(
                        "LLM fallback triggered on %s: %s", target.display_name, safe_err
                    )
                    continue
                raise RuntimeError(safe_err) from exc

        raise LLMRouterError(
            f"All providers failed for tier='{tier}', mode='{mode or self.default_mode}': "
            + " | ".join(errors)
        )

    async def astream(
        self,
        messages: Sequence[dict[str, str]],
        tier: ModelTier = "smart",
        mode: Optional[LLMMode] = None,
        temperature: float = 0.1,
        max_tokens: int = 4096,
        preferred_provider: Optional[ProviderPreference] = None,
    ) -> AsyncIterator[LLMStreamChunk]:
        targets = self.resolve_chain(
            tier=tier,
            mode=mode,
            preferred_provider=preferred_provider,
        )
        if not targets:
            raise LLMRouterError(
                f"No configured LLM providers available for mode='{mode or self.default_mode}'."
            )

        errors: list[str] = []
        for target in targets:
            emitted_any = False
            payload = {
                "model": target.model,
                "messages": list(messages),
                "temperature": temperature,
                "max_tokens": max_tokens,
                "stream": True,
            }

            try:
                if self._acompletion_fn is not None:
                    stream_resp = await self._acompletion_fn(
                        model=target.display_name,
                        messages=list(messages),
                        temperature=temperature,
                        max_tokens=max_tokens,
                        timeout=self.timeout,
                        stream=True,
                        api_key=target.api_key,
                        api_base=target.endpoint,
                    )
                    if hasattr(stream_resp, "__aiter__"):
                        async for chunk in stream_resp:
                            token = _extract_chunk_text(chunk)
                            if token:
                                emitted_any = True
                                yield LLMStreamChunk(
                                    token=token,
                                    model=target.display_name,
                                    provider=target.provider,
                                )
                        if not emitted_any:
                            raise RuntimeError(
                                f"Empty stream returned by {target.display_name}"
                            )
                        return

                    content = _extract_completion_text(stream_resp)
                    if content:
                        emitted_any = True
                        yield LLMStreamChunk(
                            token=content,
                            model=target.display_name,
                            provider=target.provider,
                        )
                    return

                async with self._build_client() as client:
                    async with client.stream(
                        "POST",
                        target.endpoint,
                        headers=self._build_headers(target),
                        json=payload,
                    ) as resp:
                        if resp.status_code >= 400:
                            raw_err = (await resp.aread()).decode(
                                "utf-8", errors="replace"
                            )
                            raise ProviderHTTPError(
                                resp.status_code,
                                f"HTTP {resp.status_code}: {raw_err[:300]}",
                            )

                        async for raw_line in resp.aiter_lines():
                            line = raw_line.strip()
                            if not line or line.startswith(":"):
                                continue
                            if not line.startswith("data:"):
                                continue
                            data_str = line[5:].strip()
                            if data_str == "[DONE]":
                                break
                            try:
                                parsed = json.loads(data_str)
                            except json.JSONDecodeError:
                                continue
                            token = _extract_chunk_text(parsed)
                            if token:
                                emitted_any = True
                                yield LLMStreamChunk(
                                    token=token,
                                    model=target.display_name,
                                    provider=target.provider,
                                )

                if not emitted_any:
                    raise RuntimeError(f"Empty stream returned by {target.display_name}")
                return
            except Exception as exc:
                safe_err = sanitize_error_message(
                    exc, secrets=(self.groq_api_key, self.gemini_api_key)
                )
                errors.append(f"{target.display_name}: {safe_err}")
                if not emitted_any and _is_fallback_error(exc):
                    logger.warning(
                        "LLM stream fallback triggered on %s: %s",
                        target.display_name,
                        safe_err,
                    )
                    continue
                raise RuntimeError(safe_err) from exc

        raise LLMRouterError(
            f"All streaming providers failed for tier='{tier}', mode='{mode or self.default_mode}': "
            + " | ".join(errors)
        )
