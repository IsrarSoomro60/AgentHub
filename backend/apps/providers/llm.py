"""LLM providers: OpenAI, Anthropic, Google (Gemini), any OpenAI-compatible local server, and a built-in demo model."""
import time

from django.conf import settings

from .base import (
    MODEL_ID_RE,
    ChatMessage,
    LLMProvider,
    LLMResult,
    ProviderError,
    extract_passages,
    validate_messages,
)
from .transport import post_json

# Reasoning models (GPT-5/6, o-series) use another token parameter and ignore sampling settings.
REASONING_PREFIXES = ("gpt-5", "gpt-6", "o1", "o3", "o4")


def is_reasoning_model(model: str) -> bool:
    return model.lower().startswith(REASONING_PREFIXES)


def _check_model(model: str):
    if not isinstance(model, str) or not MODEL_ID_RE.match(model):
        raise ProviderError("This model name is not valid.")


def _system_text(messages) -> str:
    return "\n\n".join(m.content for m in messages if m.role == "system" and m.content.strip())


def _turns(messages, assistant_role: str):
    """Conversation turns without system messages: blanks dropped, same-role neighbours merged, user turn first."""
    turns = []
    for m in messages:
        if m.role == "system" or not m.content.strip():
            continue
        role = "user" if m.role == "user" else assistant_role
        if turns and turns[-1][0] == role:
            turns[-1][1] += "\n\n" + m.content
        else:
            turns.append([role, m.content])
    if turns[0][0] != "user":
        turns.insert(0, ["user", "(conversation start)"])
    return turns


def _empty_answer(provider: str, finish_reason: str) -> ProviderError:
    if finish_reason.lower() in ("length", "max_tokens"):
        return ProviderError(
            f"{provider} used the whole answer limit before writing a reply. Raise the agent's max tokens "
            "(models that think first need a larger limit)."
        )
    if finish_reason.lower() in ("content_filter", "safety"):
        return ProviderError(f"{provider}'s safety filter blocked the answer.")
    return ProviderError(f"{provider} returned an empty answer.")


def _ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


# --------------------------------------------------------------------------- OpenAI (and compatible servers)
class OpenAIChat(LLMProvider):
    name = "openai"
    display = "OpenAI"
    base_url = "https://api.openai.com/v1"
    # Models differ in what they accept. When one refuses a parameter we adapt once or twice and retry, so new
    # models keep working without a code change. Compatible servers get the plain, widely supported request.
    adapt_to_model = True

    def __init__(self, api_key="", base_url=None):
        self.api_key = api_key
        if base_url:
            self.base_url = base_url.rstrip("/")

    def _headers(self):
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def complete(self, messages, *, model, temperature=0.3, max_tokens=600, timeout=None):
        validate_messages(messages)
        _check_model(model)
        started = time.monotonic()
        chat = [{"role": m.role, "content": m.content} for m in messages if m.content.strip()]
        reasoning = self.adapt_to_model and is_reasoning_model(model)
        completion_param, send_temperature, adjustments = reasoning, not reasoning, 0

        while True:
            body = {"model": model, "messages": chat}
            body["max_completion_tokens" if completion_param else "max_tokens"] = max_tokens
            if send_temperature:
                body["temperature"] = temperature
            try:
                data = post_json(
                    f"{self.base_url}/chat/completions",
                    headers=self._headers(),
                    payload=body,
                    provider=self.display,
                    secrets=[self.api_key],
                    timeout=timeout,
                )
                break
            except ProviderError as exc:
                if not (self.adapt_to_model and exc.status_code == 400 and adjustments < 2):
                    raise
                text = exc.detail.lower()
                if "max_tokens" in text and not completion_param:
                    completion_param = True
                elif "temperature" in text and send_temperature:
                    send_temperature = False
                else:
                    raise
                adjustments += 1

        choices = data.get("choices") or []
        if not choices:
            raise ProviderError(f"{self.display} returned no answer.")
        choice = choices[0] or {}
        content = (choice.get("message") or {}).get("content") or ""
        if isinstance(content, list):  # some servers answer with content parts
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        finish = choice.get("finish_reason") or ""
        if not content.strip():
            raise _empty_answer(self.display, finish)
        usage = data.get("usage") or {}
        return LLMResult(
            text=content.strip(),
            model=data.get("model") or model,
            prompt_tokens=int(usage.get("prompt_tokens") or 0),
            completion_tokens=int(usage.get("completion_tokens") or 0),
            latency_ms=_ms(started),
            finish_reason=finish,
        )


class LocalChat(OpenAIChat):
    """Any self-hosted server that speaks the OpenAI chat API (Ollama, vLLM, LM Studio ...). Address set by the admin."""

    name = "local"
    display = "Local model"
    adapt_to_model = False

    def __init__(self, api_key="", base_url=None):
        super().__init__(api_key=api_key, base_url=base_url or settings.LOCAL_LLM_BASE_URL)


# --------------------------------------------------------------------------- Anthropic
class AnthropicChat(LLMProvider):
    name = "anthropic"
    display = "Anthropic"
    url = "https://api.anthropic.com/v1/messages"
    version = "2023-06-01"

    def __init__(self, api_key=""):
        self.api_key = api_key

    def complete(self, messages, *, model, temperature=0.3, max_tokens=600, timeout=None):
        validate_messages(messages)
        _check_model(model)
        started = time.monotonic()
        payload = {
            "model": model,
            "max_tokens": max_tokens,
            "messages": [{"role": role, "content": text} for role, text in _turns(messages, "assistant")],
            "temperature": min(max(temperature, 0.0), 1.0),
        }
        system = _system_text(messages)
        if system:
            payload["system"] = system
        headers = {"x-api-key": self.api_key, "anthropic-version": self.version, "content-type": "application/json"}

        try:
            data = post_json(self.url, headers=headers, payload=payload, provider=self.display, secrets=[self.api_key], timeout=timeout)
        except ProviderError as exc:
            if exc.status_code == 400 and "temperature" in exc.detail.lower():  # some models fix the temperature
                retry_payload = {k: v for k, v in payload.items() if k != "temperature"}
                data = post_json(self.url, headers=headers, payload=retry_payload, provider=self.display, secrets=[self.api_key], timeout=timeout)
            else:
                raise

        text = "".join(b.get("text", "") for b in (data.get("content") or []) if isinstance(b, dict) and b.get("type") == "text")
        finish = data.get("stop_reason") or ""
        if not text.strip():
            raise _empty_answer(self.display, finish)
        usage = data.get("usage") or {}
        return LLMResult(
            text=text.strip(),
            model=data.get("model") or model,
            prompt_tokens=int(usage.get("input_tokens") or 0),
            completion_tokens=int(usage.get("output_tokens") or 0),
            latency_ms=_ms(started),
            finish_reason=finish,
        )


# --------------------------------------------------------------------------- Google Gemini
class GoogleChat(LLMProvider):
    name = "google"
    display = "Google"
    base_url = "https://generativelanguage.googleapis.com/v1beta/models"

    def __init__(self, api_key=""):
        self.api_key = api_key

    def complete(self, messages, *, model, temperature=0.3, max_tokens=600, timeout=None):
        validate_messages(messages)
        _check_model(model)
        started = time.monotonic()
        gen_cfg = {"temperature": temperature, "maxOutputTokens": max_tokens}
        # Turn off Gemini's hidden thinking tokens for chat/voice so replies arrive in ~2-4s instead of 20s+.
        if "lite" not in model.lower():
            gen_cfg["thinkingConfig"] = {"thinkingBudget": 0}
        payload = {
            "contents": [{"role": role, "parts": [{"text": text}]} for role, text in _turns(messages, "model")],
            "generationConfig": gen_cfg,
        }
        system = _system_text(messages)
        if system:
            payload["systemInstruction"] = {"parts": [{"text": system}]}

        data = post_json(
            f"{self.base_url}/{model}:generateContent",
            headers={"x-goog-api-key": self.api_key, "Content-Type": "application/json"},
            payload=payload,
            provider=self.display,
            secrets=[self.api_key],
            timeout=timeout,
        )
        candidates = data.get("candidates") or []
        if not candidates:
            reason = (data.get("promptFeedback") or {}).get("blockReason")
            raise ProviderError(f"{self.display} blocked this request ({reason})." if reason else f"{self.display} returned no answer.")
        candidate = candidates[0] or {}
        parts = (candidate.get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if isinstance(p, dict) and not p.get("thought"))
        finish = candidate.get("finishReason") or ""
        if not text.strip():
            raise _empty_answer(self.display, finish)
        usage = data.get("usageMetadata") or {}
        return LLMResult(
            text=text.strip(),
            model=data.get("modelVersion") or model,
            prompt_tokens=int(usage.get("promptTokenCount") or 0),
            completion_tokens=int(usage.get("candidatesTokenCount") or 0) + int(usage.get("thoughtsTokenCount") or 0),
            latency_ms=_ms(started),
            finish_reason=finish,
        )


# --------------------------------------------------------------------------- built-in demo model
class DemoLLM(LLMProvider):
    """
    Needs no API key. It does not generate text: it quotes the best matching knowledge passages back. That is enough to
    try the whole platform (crawl -> knowledge -> agent -> test -> embed) before an API key is available.
    """

    name = "demo"
    NOTE = "(Demo mode: this reply quotes your knowledge base. Connect an AI model for natural answers.)"
    UNKNOWN = "I don't have that information yet. Would you like me to connect you with a human representative?"

    def complete(self, messages: list[ChatMessage], *, model="demo", temperature=0.3, max_tokens=600, timeout=None):
        validate_messages(messages)
        started = time.monotonic()
        passages = extract_passages(messages)
        if passages:
            quoted = "\n\n".join(p[:500] for p in passages[:2])
            text = f"Here is what I found:\n\n{quoted}\n\n{self.NOTE}"
        else:
            text = self.UNKNOWN
        prompt = sum(len(m.content) for m in messages) // 4
        return LLMResult(
            text=text,
            model="demo",
            prompt_tokens=prompt,
            completion_tokens=len(text) // 4,
            latency_ms=_ms(started),
            finish_reason="stop",
        )
