from unittest import mock

import requests
from django.conf import settings
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from apps.accounts.tests import BaseAPITestCase, auth, register
from apps.core.models import ProviderConfig

from . import catalog, registry
from .base import (
    ChatMessage,
    ProviderError,
    ProviderNotConfigured,
    extract_passages,
    format_context,
    validate_messages,
)
from .llm import AnthropicChat, DemoLLM, GoogleChat, LocalChat, OpenAIChat, is_reasoning_model
from .stt import DemoSTT
from .tts import DemoTTS
from .transport import post_json, redact

POST = "apps.providers.transport.requests.post"
SYSTEM = ChatMessage("system", "You are a support bot.")
HELLO = ChatMessage("user", "Hello")


def reply(status=200, body=None, bad_json=False):
    r = mock.Mock(status_code=status)
    if bad_json:
        r.json.side_effect = ValueError("not json")
    else:
        r.json.return_value = body if body is not None else {}
    return r


def error_body(message):
    return {"error": {"message": message}}


OPENAI_OK = {
    "model": "gpt-4.1-mini-2025",
    "choices": [{"message": {"content": " Hi there! "}, "finish_reason": "stop"}],
    "usage": {"prompt_tokens": 12, "completion_tokens": 4},
}


# --------------------------------------------------------------------------- base helpers
class BaseHelperTests(SimpleTestCase):
    def test_context_round_trip(self):
        block = format_context(["First passage.", "  ", "Second passage."])
        msgs = [ChatMessage("system", f"Rules.\n{block}"), HELLO]
        self.assertEqual(extract_passages(msgs), ["First passage.", "Second passage."])

    def test_latest_context_block_wins_and_missing_is_empty(self):
        msgs = [ChatMessage("system", format_context(["old"])), ChatMessage("user", "q"), ChatMessage("system", format_context(["new"]))]
        self.assertEqual(extract_passages(msgs), ["new"])
        self.assertEqual(extract_passages([HELLO]), [])
        self.assertEqual(extract_passages([ChatMessage("system", "<context> never closed")]), [])

    def test_validate_messages(self):
        for bad in ([], [SYSTEM], [ChatMessage("user", "   ")], [ChatMessage("robot", "hi")], [ChatMessage("user", 5)]):
            with self.assertRaises(ProviderError):
                validate_messages(bad)
        validate_messages([SYSTEM, HELLO])


# --------------------------------------------------------------------------- transport
class TransportTests(SimpleTestCase):
    def call(self, **kw):
        return post_json("https://x.test/api", headers={"a": "b"}, payload={"q": 1}, provider="Acme", secrets=["sk-secret-123456"], **kw)

    def test_success_and_request_shape(self):
        with mock.patch(POST, return_value=reply(body={"ok": True})) as post:
            self.assertEqual(self.call(), {"ok": True})
        self.assertEqual(post.call_args.kwargs["json"], {"q": 1})
        self.assertEqual(post.call_count, 1)

    def test_rate_limit_is_retried_then_succeeds(self):
        with mock.patch(POST, side_effect=[reply(429, error_body("slow down")), reply(body={"ok": 1})]) as post:
            self.assertEqual(self.call(), {"ok": 1})
        self.assertEqual(post.call_count, 2)

    def test_outage_gives_up_after_retries(self):
        with mock.patch(POST, return_value=reply(503, {})) as post:
            with self.assertRaises(ProviderError) as ctx:
                self.call()
        self.assertEqual(post.call_count, 3)
        self.assertTrue(ctx.exception.retryable)
        self.assertEqual(ctx.exception.status_code, 503)

    def test_client_errors_are_not_retried_and_never_leak_keys(self):
        body = error_body("Incorrect API key provided: sk-secret-123456 (sk-abc***xyz).")
        with mock.patch(POST, return_value=reply(401, body)) as post:
            with self.assertRaises(ProviderError) as ctx:
                self.call()
        self.assertEqual(post.call_count, 1)
        self.assertIn("rejected the API key", ctx.exception.message)
        for text in (ctx.exception.message, ctx.exception.detail):
            self.assertNotIn("sk-secret", text)
            self.assertNotIn("sk-abc", text)

    def test_friendly_messages(self):
        cases = {404: "find that model", 429: "rate limit", 400: "rejected the request: bad field"}
        for status, expected in cases.items():
            with self.subTest(status=status), mock.patch(POST, return_value=reply(status, error_body("bad field"))):
                with self.assertRaises(ProviderError) as ctx:
                    self.call(retries=0)
                self.assertIn(expected, ctx.exception.message)

    def test_connection_errors_retry_but_timeouts_do_not(self):
        with mock.patch(POST, side_effect=requests.ConnectionError("boom")) as post:
            with self.assertRaisesMessage(ProviderError, "Could not reach Acme"):
                self.call()
        self.assertEqual(post.call_count, 3)
        with mock.patch(POST, side_effect=requests.Timeout()) as post:
            with self.assertRaisesMessage(ProviderError, "took too long"):
                self.call()
        self.assertEqual(post.call_count, 1)

    def test_unreadable_answers(self):
        for r in (reply(bad_json=True), reply(body=[1, 2])):
            r.json.return_value = r.json.return_value if not r.json.side_effect else None
            with mock.patch(POST, return_value=r), self.assertRaisesMessage(ProviderError, "unreadable"):
                self.call()

    def test_redact(self):
        text = redact("key sk-live-abcdef and AIzaSyA1234567890 and Bearer tok123 and mine-12345678", ["mine-12345678"])
        self.assertNotIn("abcdef", text)
        self.assertNotIn("AIzaSy", text)
        self.assertNotIn("tok123", text)
        self.assertNotIn("mine-1234", text)


# --------------------------------------------------------------------------- OpenAI + local
class OpenAITests(SimpleTestCase):
    def complete(self, provider=None, model="gpt-4.1-mini", **kw):
        return (provider or OpenAIChat("sk-test-123456")).complete([SYSTEM, HELLO], model=model, **kw)

    def test_request_and_result(self):
        with mock.patch(POST, return_value=reply(body=OPENAI_OK)) as post:
            result = self.complete(temperature=0.2, max_tokens=300)
        self.assertEqual(post.call_args.args[0], "https://api.openai.com/v1/chat/completions")
        self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "Bearer sk-test-123456")
        body = post.call_args.kwargs["json"]
        self.assertEqual((body["model"], body["temperature"], body["max_tokens"]), ("gpt-4.1-mini", 0.2, 300))
        self.assertEqual(body["messages"], [{"role": "system", "content": SYSTEM.content}, {"role": "user", "content": "Hello"}])
        self.assertEqual((result.text, result.prompt_tokens, result.completion_tokens), ("Hi there!", 12, 4))
        self.assertEqual(result.model, "gpt-4.1-mini-2025")
        self.assertGreaterEqual(result.latency_ms, 0)

    def test_reasoning_models_use_the_newer_parameters(self):
        self.assertTrue(all(is_reasoning_model(m) for m in ("gpt-5.5", "GPT-6-sol", "o3-mini", "o4-mini")))
        self.assertFalse(any(is_reasoning_model(m) for m in ("gpt-4.1-mini", "gpt-4o", "gemini-2.5-flash")))
        with mock.patch(POST, return_value=reply(body=OPENAI_OK)) as post:
            self.complete(model="gpt-5.5", max_tokens=900)
        body = post.call_args.kwargs["json"]
        self.assertEqual(body["max_completion_tokens"], 900)
        self.assertNotIn("max_tokens", body)
        self.assertNotIn("temperature", body)

    def test_adapts_when_a_model_refuses_max_tokens(self):
        refusal = reply(400, error_body("Unsupported parameter: 'max_tokens' is not supported with this model. Use 'max_completion_tokens' instead."))
        with mock.patch(POST, side_effect=[refusal, reply(body=OPENAI_OK)]) as post:
            self.assertEqual(self.complete(model="mystery-model").text, "Hi there!")
        first, second = (c.kwargs["json"] for c in post.call_args_list)
        self.assertIn("max_tokens", first)
        self.assertIn("max_completion_tokens", second)
        self.assertNotIn("max_tokens", second)

    def test_adapts_when_a_model_refuses_temperature(self):
        refusal = reply(400, error_body("Unsupported value: 'temperature' does not support 0.3 with this model."))
        with mock.patch(POST, side_effect=[refusal, reply(body=OPENAI_OK)]) as post:
            self.complete()
        self.assertNotIn("temperature", post.call_args_list[1].kwargs["json"])

    def test_adaptation_is_bounded(self):
        refusal = reply(400, error_body("max_tokens temperature nonsense"))
        with mock.patch(POST, return_value=refusal) as post:
            with self.assertRaises(ProviderError):
                self.complete()
        self.assertEqual(post.call_count, 3)  # first try + two adjustments, then it gives up
        with mock.patch(POST, return_value=reply(400, error_body("something else entirely"))) as post:
            with self.assertRaises(ProviderError):
                self.complete()
        self.assertEqual(post.call_count, 1)

    def test_empty_and_missing_answers(self):
        with mock.patch(POST, return_value=reply(body={"choices": [{"message": {"content": ""}, "finish_reason": "length"}]})):
            with self.assertRaisesMessage(ProviderError, "answer limit"):
                self.complete()
        with mock.patch(POST, return_value=reply(body={"choices": []})):
            with self.assertRaisesMessage(ProviderError, "no answer"):
                self.complete()
        parts = {"choices": [{"message": {"content": [{"text": "A"}, {"text": "B"}]}}]}
        with mock.patch(POST, return_value=reply(body=parts)):
            self.assertEqual(self.complete().text, "AB")

    def test_bad_model_name_never_reaches_the_network(self):
        with mock.patch(POST) as post:
            for bad in ("", "../etc", "a b", "x" * 200, None):
                with self.assertRaises(ProviderError):
                    self.complete(model=bad)
        post.assert_not_called()

    @override_settings(LOCAL_LLM_BASE_URL="http://llm.internal:11434/v1/")
    def test_local_server_uses_plain_request_and_no_adaptation(self):
        with mock.patch(POST, return_value=reply(body=OPENAI_OK)) as post:
            LocalChat().complete([SYSTEM, HELLO], model="llama3.1")
        self.assertEqual(post.call_args.args[0], "http://llm.internal:11434/v1/chat/completions")
        self.assertNotIn("Authorization", post.call_args.kwargs["headers"])
        self.assertIn("max_tokens", post.call_args.kwargs["json"])
        with mock.patch(POST, return_value=reply(400, error_body("max_tokens is wrong"))) as post:
            with self.assertRaises(ProviderError):
                LocalChat().complete([SYSTEM, HELLO], model="llama3.1")
        self.assertEqual(post.call_count, 1)


# --------------------------------------------------------------------------- Anthropic
class AnthropicTests(SimpleTestCase):
    OK = {
        "model": "claude-haiku-5-5",
        "content": [{"type": "text", "text": "Hello "}, {"type": "tool_use"}, {"type": "text", "text": "friend"}],
        "stop_reason": "end_turn",
        "usage": {"input_tokens": 20, "output_tokens": 5},
    }

    def test_request_shape_and_result(self):
        convo = [SYSTEM, ChatMessage("system", "Be brief."), ChatMessage("assistant", "Welcome!"), ChatMessage("user", "Hi"), ChatMessage("user", "Prices?")]
        with mock.patch(POST, return_value=reply(body=self.OK)) as post:
            result = AnthropicChat("sk-ant-test-123456").complete(convo, model="claude-haiku-5-5", temperature=1.7, max_tokens=250)
        body = post.call_args.kwargs["json"]
        headers = post.call_args.kwargs["headers"]
        self.assertEqual(post.call_args.args[0], "https://api.anthropic.com/v1/messages")
        self.assertEqual((headers["x-api-key"], headers["anthropic-version"]), ("sk-ant-test-123456", "2023-06-01"))
        self.assertEqual(body["system"], "You are a support bot.\n\nBe brief.")
        self.assertEqual(body["max_tokens"], 250)
        self.assertEqual(body["temperature"], 1.0)  # clamped to the range Anthropic accepts
        # the API wants a user turn first and no two turns in a row from the same side
        self.assertEqual(
            body["messages"],
            [
                {"role": "user", "content": "(conversation start)"},
                {"role": "assistant", "content": "Welcome!"},
                {"role": "user", "content": "Hi\n\nPrices?"},
            ],
        )
        self.assertEqual((result.text, result.prompt_tokens, result.completion_tokens), ("Hello friend", 20, 5))
        self.assertEqual(result.finish_reason, "end_turn")

    def test_retries_without_temperature_when_refused(self):
        refusal = reply(400, error_body("temperature is deprecated for this model"))
        with mock.patch(POST, side_effect=[refusal, reply(body=self.OK)]) as post:
            AnthropicChat("k" * 10).complete([HELLO], model="claude-haiku-5-5")
        self.assertIn("temperature", post.call_args_list[0].kwargs["json"])
        self.assertNotIn("temperature", post.call_args_list[1].kwargs["json"])

    def test_empty_answer_and_errors(self):
        with mock.patch(POST, return_value=reply(body={"content": [], "stop_reason": "max_tokens"})):
            with self.assertRaisesMessage(ProviderError, "answer limit"):
                AnthropicChat("k" * 10).complete([HELLO], model="claude-haiku-5-5")
        with mock.patch(POST, return_value=reply(401, error_body("invalid x-api-key"))):
            with self.assertRaisesMessage(ProviderError, "rejected the API key"):
                AnthropicChat("k" * 10).complete([HELLO], model="claude-haiku-5-5")


# --------------------------------------------------------------------------- Google
class GoogleTests(SimpleTestCase):
    OK = {
        "candidates": [
            {"content": {"parts": [{"text": "pondering", "thought": True}, {"text": "Sure, "}, {"text": "we can."}]}, "finishReason": "STOP"}
        ],
        "usageMetadata": {"promptTokenCount": 30, "candidatesTokenCount": 6, "thoughtsTokenCount": 10},
        "modelVersion": "gemini-2.5-flash-001",
    }

    def test_request_shape_and_result(self):
        convo = [SYSTEM, ChatMessage("user", "Hi"), ChatMessage("assistant", "Hello"), ChatMessage("user", "Open today?")]
        with mock.patch(POST, return_value=reply(body=self.OK)) as post:
            result = GoogleChat("AIza-test-key-123").complete(convo, model="gemini-2.5-flash", temperature=0.4, max_tokens=200)
        body = post.call_args.kwargs["json"]
        self.assertEqual(post.call_args.args[0], "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent")
        self.assertEqual(post.call_args.kwargs["headers"]["x-goog-api-key"], "AIza-test-key-123")
        self.assertEqual([c["role"] for c in body["contents"]], ["user", "model", "user"])
        self.assertEqual(body["systemInstruction"], {"parts": [{"text": SYSTEM.content}]})
        self.assertEqual(body["generationConfig"], {"temperature": 0.4, "maxOutputTokens": 200, "thinkingConfig": {"thinkingBudget": 0}})
        self.assertEqual(result.text, "Sure, we can.")  # the model's private "thought" part is not shown
        self.assertEqual((result.prompt_tokens, result.completion_tokens), (30, 16))

    def test_model_name_cannot_inject_into_the_url(self):
        with mock.patch(POST) as post:
            for bad in ("gemini/../../other", "a?b=c", "x y"):
                with self.assertRaises(ProviderError):
                    GoogleChat("k" * 10).complete([HELLO], model=bad)
        post.assert_not_called()

    def test_blocked_and_empty_answers(self):
        with mock.patch(POST, return_value=reply(body={"candidates": [], "promptFeedback": {"blockReason": "SAFETY"}})):
            with self.assertRaisesMessage(ProviderError, "blocked this request (SAFETY)"):
                GoogleChat("k" * 10).complete([HELLO], model="gemini-2.5-flash")
        thinking_only = {"candidates": [{"content": {"parts": []}, "finishReason": "MAX_TOKENS"}]}
        with mock.patch(POST, return_value=reply(body=thinking_only)):
            with self.assertRaisesMessage(ProviderError, "answer limit"):
                GoogleChat("k" * 10).complete([HELLO], model="gemini-2.5-flash")


# --------------------------------------------------------------------------- demo model
class DemoTests(SimpleTestCase):
    def test_quotes_best_passages_only(self):
        msgs = [ChatMessage("system", "Rules\n" + format_context(["Alpha fact.", "Beta fact.", "Gamma fact."])), ChatMessage("user", "tell me")]
        result = DemoLLM().complete(msgs, model="demo")
        self.assertIn("Alpha fact.", result.text)
        self.assertIn("Beta fact.", result.text)
        self.assertNotIn("Gamma", result.text)
        self.assertIn("Demo mode", result.text)
        self.assertEqual((result.model, result.finish_reason), ("demo", "stop"))
        self.assertGreater(result.prompt_tokens, 0)

    def test_without_knowledge_it_offers_a_human(self):
        result = DemoLLM().complete([SYSTEM, HELLO], model="demo")
        self.assertIn("human representative", result.text)

    def test_long_passages_are_trimmed(self):
        msgs = [ChatMessage("system", format_context(["x" * 3000])), HELLO]
        self.assertLess(len(DemoLLM().complete(msgs, model="demo").text), 800)


# --------------------------------------------------------------------------- catalog + registry
class CatalogTests(TestCase):
    def info(self, kind, name, data=None):
        return catalog.get_provider_info(kind, name, data)

    def test_without_keys_only_the_demo_model_is_usable(self):
        data = catalog.get_catalog()
        self.assertEqual({k: len(v) for k, v in data.items()}, {"llm": 5, "stt": 5, "tts": 5})
        self.assertTrue(self.info("llm", "demo", data)["configured"])
        self.assertFalse(self.info("llm", "openai", data)["configured"])
        self.assertEqual(catalog.default_provider("llm", data), "demo")
        self.assertEqual(self.info("llm", "demo", data)["default_model"], "demo")

    def test_a_key_makes_the_provider_the_default_and_is_never_exposed(self):
        keys = {"openai": {"api_key": "sk-very-secret-key-0000"}, "anthropic": {"api_key": ""}}
        with override_settings(AI_PROVIDERS=keys):
            data = catalog.get_catalog()
            self.assertTrue(self.info("llm", "openai", data)["configured"])
            self.assertEqual(catalog.default_provider("llm", data), "openai")
        self.assertNotIn("very-secret", repr(data))

    def test_admin_default_setting_is_used_only_when_usable(self):
        keys = {"openai": {"api_key": "sk-openai-0000000"}, "anthropic": {"api_key": "sk-ant-00000000"}}
        with override_settings(AI_PROVIDERS=keys, DEFAULT_LLM_PROVIDER="anthropic"):
            self.assertEqual(catalog.default_provider("llm"), "anthropic")
        with override_settings(AI_PROVIDERS=keys, DEFAULT_LLM_PROVIDER="google"):  # no key for google
            self.assertEqual(catalog.default_provider("llm"), "openai")

    def test_default_models_come_from_settings(self):
        with override_settings(AI_DEFAULT_MODELS={"openai": "gpt-future-9", "anthropic": "claude-haiku-5-5", "google": "g", "local": "l"}):
            info = self.info("llm", "openai")
        self.assertEqual(info["default_model"], "gpt-future-9")
        self.assertEqual(info["models"][0], {"id": "gpt-future-9", "label": "gpt-future-9"})  # always offered

    def test_platform_admin_overrides(self):
        ProviderConfig.objects.create(kind="llm", name="openai", is_enabled=False)
        ProviderConfig.objects.create(
            kind="llm", name="anthropic", display_name="Claude (company plan)", is_default=True,
            config={"models": ["claude-special-1", {"id": "claude-x", "label": "Claude X"}, "", {"nope": 1}, "claude-haiku-5-5"]},
        )  # fmt: skip
        data = catalog.get_catalog()
        self.assertFalse(self.info("llm", "openai", data)["enabled"])
        claude = self.info("llm", "anthropic", data)
        self.assertEqual((claude["display_name"], claude["is_default"]), ("Claude (company plan)", True))
        ids = [m["id"] for m in claude["models"]]
        self.assertIn("claude-special-1", ids)
        self.assertIn("claude-x", ids)
        self.assertEqual(ids.count("claude-haiku-5-5"), 1)  # no duplicates
        with override_settings(AI_PROVIDERS={"openai": {"api_key": "sk-openai-0000000"}, "anthropic": {"api_key": "sk-ant-00000000"}}):
            self.assertEqual(catalog.default_provider("llm"), "anthropic")  # admin default beats key order
            ProviderConfig.objects.filter(name="anthropic").update(is_enabled=False)
            self.assertEqual(catalog.default_provider("llm"), "demo")  # openai is disabled too

    def test_speech_providers_are_implemented_and_fall_back_to_the_demo(self):
        data = catalog.get_catalog()
        self.assertTrue(all(p["implemented"] for p in data["stt"] + data["tts"]))
        self.assertEqual((catalog.default_provider("stt", data), catalog.default_provider("tts", data)), ("demo", "demo"))
        self.assertIn("alloy", self.info("tts", "openai", data)["voices"])
        keys = {"deepgram": {"api_key": "dg-key-000000"}, "elevenlabs": {"api_key": "el-key-000000"}}
        with override_settings(AI_PROVIDERS={**settings.AI_PROVIDERS, **keys}):
            data = catalog.get_catalog()
            self.assertEqual((catalog.default_provider("stt", data), catalog.default_provider("tts", data)), ("deepgram", "elevenlabs"))

    def test_azure_needs_a_key_and_a_region(self):
        with override_settings(AI_PROVIDERS={**settings.AI_PROVIDERS, "azure": {"api_key": "az-key-000000", "region": ""}}):
            self.assertFalse(self.info("tts", "azure")["configured"])
        with override_settings(AI_PROVIDERS={**settings.AI_PROVIDERS, "azure": {"api_key": "az-key-000000", "region": "westeurope"}}):
            self.assertTrue(self.info("tts", "azure")["configured"])


class RegistryTests(TestCase):
    def test_resolves_providers(self):
        self.assertIsInstance(registry.get_llm_provider("demo"), DemoLLM)
        with override_settings(AI_PROVIDERS={"openai": {"api_key": "sk-openai-0000000"}}):
            provider = registry.get_llm_provider("openai")
        self.assertIsInstance(provider, OpenAIChat)
        self.assertEqual(provider.api_key, "sk-openai-0000000")
        with override_settings(LOCAL_LLM_BASE_URL="http://llm:11434/v1"):
            self.assertIsInstance(registry.get_llm_provider("local"), LocalChat)

    def test_errors_are_clear(self):
        with self.assertRaises(ProviderNotConfigured) as ctx:
            registry.get_llm_provider("openai")
        self.assertIn("No API key is configured", ctx.exception.message)
        with self.assertRaisesMessage(ProviderError, "not available"):
            registry.get_llm_provider("skynet")
        ProviderConfig.objects.create(kind="llm", name="demo", is_enabled=False)
        with self.assertRaisesMessage(ProviderError, "not available"):
            registry.get_llm_provider("demo")
        with self.assertRaises(ProviderNotConfigured):
            registry.get_stt_provider("openai")
        with self.assertRaises(ProviderNotConfigured):
            registry.get_tts_provider("elevenlabs")
        self.assertIsInstance(registry.get_stt_provider("demo"), DemoSTT)
        self.assertIsInstance(registry.get_tts_provider("demo"), DemoTTS)


class CatalogApiTests(BaseAPITestCase):
    def test_requires_login_and_returns_catalog(self):
        self.assertEqual(self.client.get(reverse("ai-providers")).status_code, 401)
        auth(self.client, register(self.client).data["tokens"])
        with override_settings(AI_PROVIDERS={"openai": {"api_key": "sk-never-show-me-000"}}):
            r = self.client.get(reverse("ai-providers"))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(set(r.data["providers"]), {"llm", "stt", "tts"})
        self.assertEqual(r.data["defaults"]["llm"], "openai")
        self.assertNotIn("never-show-me", r.content.decode())
        names = [p["name"] for p in r.data["providers"]["llm"]]
        self.assertEqual(names, ["openai", "anthropic", "google", "local", "demo"])
