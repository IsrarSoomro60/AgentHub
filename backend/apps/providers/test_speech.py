import base64
import io
import wave
from unittest import mock

import requests
from django.test import SimpleTestCase, override_settings

from .base import ProviderError
from .speech import validate_audio, validate_text, voice_locale
from .stt import AssemblyAISTT, DeepgramSTT, DemoSTT, OpenAISTT
from .tts import AzureTTS, DemoTTS, ElevenLabsTTS, GoogleTTS, OpenAITTS

POST = "apps.providers.transport.requests.post"
GET = "apps.providers.transport.requests.get"
AUDIO = b"RIFF" + b"\x01" * 400


def resp(status=200, body=None, content=b"", headers=None):
    r = mock.Mock(status_code=status, content=content, headers=headers or {})
    r.json.return_value = body if body is not None else {}
    return r


def err(status, body):
    return resp(status, body)


class AudioValidationTests(SimpleTestCase):
    def test_accepts_browser_recordings_and_ignores_codec_parameters(self):
        self.assertEqual(validate_audio(AUDIO, "audio/webm;codecs=opus"), ("audio/webm", "webm"))
        self.assertEqual(validate_audio(AUDIO, "Audio/WAV"), ("audio/wav", "wav"))

    def test_rejects_bad_audio_with_a_clear_message(self):
        for audio, ctype, text in ((AUDIO, "image/png", "not supported"), (b"x", "audio/wav", "No speech"), (b"", "audio/wav", "No speech")):
            with self.subTest(ctype=ctype, size=len(audio)), self.assertRaisesMessage(ProviderError, text):
                validate_audio(audio, ctype)
        with override_settings(SPEECH_MAX_AUDIO_BYTES=300), self.assertRaisesMessage(ProviderError, "too large"):
            validate_audio(AUDIO, "audio/wav")

    def test_text_limits(self):
        self.assertEqual(validate_text("  hi "), "hi")
        for bad in ("", "   ", "x" * 4001):
            with self.assertRaises(ProviderError):
                validate_text(bad)

    def test_voice_locale(self):
        self.assertEqual(voice_locale("en-US-JennyNeural", "Azure"), "en-US")
        self.assertEqual(voice_locale("ur-PK-UzmaNeural", "Azure"), "ur-PK")
        self.assertEqual(voice_locale("en-US-Neural2-F", "Google"), "en-US")
        for bad in ("alloy", "", "en-us-x", "<script>"):
            with self.assertRaises(ProviderError):
                voice_locale(bad, "Azure")


class OpenAISTTTests(SimpleTestCase):
    def test_uploads_the_recording_and_returns_the_text(self):
        with mock.patch(POST, return_value=resp(body={"text": " Do you ship worldwide? "})) as post:
            out = OpenAISTT(api_key="sk-test-000000").transcribe(AUDIO, content_type="audio/webm;codecs=opus", language="en-US")
        self.assertEqual(out.text, "Do you ship worldwide?")
        self.assertEqual(out.language, "en")
        args, kwargs = post.call_args
        self.assertEqual(args[0], "https://api.openai.com/v1/audio/transcriptions")
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer sk-test-000000")
        self.assertEqual(kwargs["files"]["file"], ("audio.webm", AUDIO, "audio/webm"))
        self.assertEqual(kwargs["data"], {"model": "whisper-1", "response_format": "json", "language": "en"})

    def test_model_choice_and_invalid_language(self):
        with mock.patch(POST, return_value=resp(body={"text": "hi"})) as post:
            OpenAISTT(api_key="k" * 8).transcribe(AUDIO, content_type="audio/wav", language="not a language!", model="gpt-4o-transcribe")
        self.assertEqual(post.call_args.kwargs["data"], {"model": "gpt-4o-transcribe", "response_format": "json"})

    def test_silence_gives_empty_text_not_an_error(self):
        with mock.patch(POST, return_value=resp(body={"text": "  "})):
            self.assertEqual(OpenAISTT(api_key="k" * 8).transcribe(AUDIO, content_type="audio/wav").text, "")

    def test_bad_audio_never_reaches_the_provider(self):
        with mock.patch(POST) as post, self.assertRaises(ProviderError):
            OpenAISTT(api_key="k" * 8).transcribe(b"x", content_type="audio/wav")
        post.assert_not_called()

    def test_errors_are_safe(self):
        with mock.patch(POST, return_value=err(401, {"error": {"message": "Incorrect API key provided: sk-live-abcdef123456"}})):
            with self.assertRaises(ProviderError) as ctx:
                OpenAISTT(api_key="sk-live-abcdef123456").transcribe(AUDIO, content_type="audio/wav")
        self.assertNotIn("sk-live", ctx.exception.message + ctx.exception.detail)
        self.assertIn("rejected the API key", ctx.exception.message)


class DeepgramSTTTests(SimpleTestCase):
    OK = {"metadata": {"duration": 2.5}, "results": {"channels": [{"alternatives": [{"transcript": "what are your hours"}]}]}}

    def test_sends_raw_audio_with_token_auth(self):
        with mock.patch(POST, return_value=resp(body=self.OK)) as post:
            out = DeepgramSTT(api_key="dg-key-000000").transcribe(AUDIO, content_type="audio/webm;codecs=opus", language="ur")
        self.assertEqual((out.text, out.duration_seconds, out.language), ("what are your hours", 2.5, "ur"))
        args, kwargs = post.call_args
        self.assertEqual(args[0], "https://api.deepgram.com/v1/listen")
        self.assertEqual(kwargs["headers"], {"Authorization": "Token dg-key-000000", "Content-Type": "audio/webm"})
        self.assertEqual(kwargs["data"], AUDIO)
        self.assertEqual(kwargs["params"], {"model": "nova-3", "smart_format": "true", "language": "ur"})

    def test_unexpected_shape_is_an_error(self):
        for body in ({}, {"results": {"channels": []}}, {"results": None}):
            with self.subTest(body=body), mock.patch(POST, return_value=resp(body=body)), self.assertRaisesMessage(ProviderError, "unreadable"):
                DeepgramSTT(api_key="k" * 8).transcribe(AUDIO, content_type="audio/wav")


class AssemblyAISTTTests(SimpleTestCase):
    def run_flow(self, statuses, **kwargs):
        posts = [resp(body={"upload_url": "https://cdn.assemblyai.com/upload/abc"}), resp(body={"id": "tr_1"})]
        gets = [resp(body=s) for s in statuses]
        with mock.patch(POST, side_effect=posts) as post, mock.patch(GET, side_effect=gets) as get:
            out = AssemblyAISTT(api_key="aai-key-000000").transcribe(AUDIO, content_type="audio/wav", **kwargs)
        return out, post, get

    def test_upload_transcribe_then_wait_until_ready(self):
        out, post, get = self.run_flow([{"status": "queued"}, {"status": "processing"}, {"status": "completed", "text": "hello there", "language_code": "en", "audio_duration": 1.2}])
        self.assertEqual((out.text, out.language, out.duration_seconds), ("hello there", "en", 1.2))
        self.assertEqual(get.call_count, 3)
        upload, create = post.call_args_list
        self.assertEqual(upload.args[0], "https://api.assemblyai.com/v2/upload")
        self.assertEqual(upload.kwargs["headers"]["authorization"], "aai-key-000000")
        self.assertEqual(upload.kwargs["data"], AUDIO)
        self.assertEqual(create.kwargs["json"], {"audio_url": "https://cdn.assemblyai.com/upload/abc", "language_detection": True})
        self.assertEqual(get.call_args.args[0], "https://api.assemblyai.com/v2/transcript/tr_1")

    def test_failed_transcript_is_an_error(self):
        with self.assertRaisesMessage(ProviderError, "could not transcribe"):
            self.run_flow([{"status": "processing"}, {"status": "error", "error": "internal detail"}])

    def test_gives_up_waiting(self):
        with override_settings(SPEECH_POLL_TIMEOUT=-1), self.assertRaisesMessage(ProviderError, "took too long"):
            self.run_flow([{"status": "processing"}])

    def test_upload_without_url_is_an_error(self):
        with mock.patch(POST, return_value=resp(body={})), self.assertRaisesMessage(ProviderError, "unreadable"):
            AssemblyAISTT(api_key="k" * 8).transcribe(AUDIO, content_type="audio/wav")


class DemoSTTTests(SimpleTestCase):
    def test_typed_text_passes_through(self):
        out = DemoSTT().transcribe("What services do you offer?".encode(), content_type="text/plain; charset=utf-8")
        self.assertEqual(out.text, "What services do you offer?")

    def test_real_audio_gets_a_helpful_message(self):
        with self.assertRaisesMessage(ProviderError, "cannot understand speech"):
            DemoSTT().transcribe(AUDIO, content_type="audio/webm")
        with self.assertRaisesMessage(ProviderError, "could not be read"):
            DemoSTT().transcribe(b"\xff\xfe\xfd", content_type="text/plain")


class OpenAITTSTests(SimpleTestCase):
    def speak(self, **kwargs):
        with mock.patch(POST, return_value=resp(content=b"MP3DATA", headers={"Content-Type": "audio/mpeg"})) as post:
            out = OpenAITTS(api_key="sk-test-000000").synthesize("Hello there", **kwargs)
        return out, post

    def test_request_and_result(self):
        out, post = self.speak(voice="nova", model="tts-1", speed=1.25)
        self.assertEqual((out.audio, out.content_type), (b"MP3DATA", "audio/mpeg"))
        args, kwargs = post.call_args
        self.assertEqual(args[0], "https://api.openai.com/v1/audio/speech")
        self.assertEqual(kwargs["json"], {"model": "tts-1", "input": "Hello there", "voice": "nova", "response_format": "mp3", "speed": 1.25})
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer sk-test-000000")

    def test_speed_is_left_out_when_normal_or_unsupported(self):
        self.assertNotIn("speed", self.speak(voice="alloy", speed=1.0)[1].call_args.kwargs["json"])
        self.assertNotIn("speed", self.speak(voice="alloy", model="gpt-4o-mini-tts", speed=1.5)[1].call_args.kwargs["json"])

    def test_retries_without_speed_when_refused(self):
        replies = [err(400, {"error": {"message": "Unknown parameter: 'speed'."}}), resp(content=b"OK", headers={"Content-Type": "audio/mpeg"})]
        with mock.patch(POST, side_effect=replies) as post:
            out = OpenAITTS(api_key="sk-test-000000").synthesize("Hi", voice="alloy", speed=1.5)
        self.assertEqual(out.audio, b"OK")
        self.assertIn("speed", post.call_args_list[0].kwargs["json"])
        self.assertNotIn("speed", post.call_args_list[1].kwargs["json"])

    def test_empty_audio_is_an_error(self):
        with mock.patch(POST, return_value=resp(content=b"")), self.assertRaisesMessage(ProviderError, "no audio"):
            OpenAITTS(api_key="k" * 8).synthesize("Hi", voice="alloy")


class ElevenLabsTTSTests(SimpleTestCase):
    VOICE = "21m00Tcm4TlvDq8ikWAM"

    def speak(self, replies=None, **kwargs):
        replies = replies or [resp(content=b"MP3", headers={"Content-Type": "audio/mpeg"})]
        with mock.patch(POST, side_effect=replies) as post:
            out = ElevenLabsTTS(api_key="el-key-000000").synthesize("Hello", voice=kwargs.pop("voice", self.VOICE), **kwargs)
        return out, post

    def test_request(self):
        out, post = self.speak(model="eleven_flash_v2_5")
        self.assertEqual(out.audio, b"MP3")
        args, kwargs = post.call_args
        self.assertEqual(args[0], f"https://api.elevenlabs.io/v1/text-to-speech/{self.VOICE}?output_format=mp3_44100_128")
        self.assertEqual(kwargs["headers"]["xi-api-key"], "el-key-000000")
        self.assertEqual(kwargs["json"], {"text": "Hello", "model_id": "eleven_flash_v2_5"})

    def test_speed_is_limited_to_what_elevenlabs_allows(self):
        self.assertEqual(self.speak(speed=2.0)[1].call_args.kwargs["json"]["voice_settings"], {"speed": 1.2})
        self.assertEqual(self.speak(speed=0.5)[1].call_args.kwargs["json"]["voice_settings"], {"speed": 0.7})

    def test_voice_must_look_like_a_voice_id_and_cannot_change_the_url(self):
        for bad in ("", "Rachel", "../../v1/user", "abc/def", "x" * 50):
            with self.subTest(voice=bad), mock.patch(POST) as post, self.assertRaisesMessage(ProviderError, "voice id"):
                ElevenLabsTTS(api_key="k" * 8).synthesize("Hi", voice=bad)
            post.assert_not_called()

    def test_unknown_voice_gets_a_voice_message(self):
        with mock.patch(POST, return_value=err(404, {"detail": {"message": "voice_not_found"}})), self.assertRaisesMessage(ProviderError, "voice or model"):
            ElevenLabsTTS(api_key="k" * 8).synthesize("Hi", voice=self.VOICE)

    def test_retries_without_voice_settings_when_refused(self):
        out, post = self.speak(replies=[err(422, {"detail": {"message": "voice_settings.speed not allowed"}}), resp(content=b"OK", headers={"Content-Type": "audio/mpeg"})], speed=1.1)
        self.assertEqual(out.audio, b"OK")
        self.assertNotIn("voice_settings", post.call_args_list[1].kwargs["json"])


class AzureTTSTests(SimpleTestCase):
    def speak(self, text="Hello", region="westeurope", **kwargs):
        with mock.patch(POST, return_value=resp(content=b"MP3", headers={"Content-Type": "audio/mpeg"})) as post:
            out = AzureTTS(api_key="az-key-000000", region=region).synthesize(text, **kwargs)
        return out, post

    def test_builds_ssml_for_the_voice_and_region(self):
        out, post = self.speak(voice="en-US-JennyNeural", speed=1.2)
        args, kwargs = post.call_args
        self.assertEqual(args[0], "https://westeurope.tts.speech.microsoft.com/cognitiveservices/v1")
        self.assertEqual(kwargs["headers"]["Ocp-Apim-Subscription-Key"], "az-key-000000")
        self.assertEqual(kwargs["headers"]["Content-Type"], "application/ssml+xml")
        ssml = kwargs["data"].decode()
        self.assertIn('xml:lang="en-US"', ssml)
        self.assertIn('<voice name="en-US-JennyNeural">', ssml)
        self.assertIn('rate="+20%"', ssml)
        self.assertEqual(out.audio, b"MP3")

    def test_slower_speed_and_text_is_escaped(self):
        _, post = self.speak(text='Tom & Jerry <script>alert("x")</script>', voice="ur-PK-UzmaNeural", speed=0.8)
        ssml = post.call_args.kwargs["data"].decode()
        self.assertIn('rate="-20%"', ssml)
        self.assertIn("Tom &amp; Jerry &lt;script&gt;", ssml)
        self.assertNotIn("<script>", ssml)

    def test_bad_region_cannot_redirect_the_request(self):
        for region in ("", "evil.com/x", "a b", "x" * 40):
            with self.subTest(region=region), mock.patch(POST) as post, self.assertRaisesMessage(ProviderError, "region"):
                AzureTTS(api_key="k" * 8, region=region).synthesize("Hi", voice="en-US-JennyNeural")
            post.assert_not_called()

    def test_voice_name_cannot_break_the_ssml(self):
        with self.assertRaises(ProviderError):
            self.speak(voice='en-US-x"><evil/>')


class GoogleTTSTests(SimpleTestCase):
    def test_request_and_base64_decoding(self):
        body = {"audioContent": base64.b64encode(b"MP3BYTES").decode()}
        with mock.patch(POST, return_value=resp(body=body)) as post:
            out = GoogleTTS(api_key="AIza-test-000000").synthesize("Hello", voice="en-US-Neural2-F", speed=1.5)
        self.assertEqual((out.audio, out.content_type), (b"MP3BYTES", "audio/mpeg"))
        args, kwargs = post.call_args
        self.assertEqual(args[0], "https://texttospeech.googleapis.com/v1/text:synthesize")
        self.assertEqual(kwargs["headers"]["X-Goog-Api-Key"], "AIza-test-000000")
        self.assertEqual(kwargs["json"]["voice"], {"languageCode": "en-US", "name": "en-US-Neural2-F"})
        self.assertEqual(kwargs["json"]["audioConfig"], {"audioEncoding": "MP3", "speakingRate": 1.5})

    def test_bad_answers_are_errors(self):
        for body in ({}, {"audioContent": "###not base64###"}, {"audioContent": ""}):
            with self.subTest(body=body), mock.patch(POST, return_value=resp(body=body)), self.assertRaises(ProviderError):
                GoogleTTS(api_key="k" * 8).synthesize("Hi", voice="en-US-Neural2-F")

    def test_openai_style_voice_name_is_explained(self):
        with self.assertRaisesMessage(ProviderError, "Choose a Google voice"):
            GoogleTTS(api_key="k" * 8).synthesize("Hi", voice="alloy")


class DemoTTSTests(SimpleTestCase):
    def wav(self, text, **kwargs):
        out = DemoTTS().synthesize(text, **kwargs)
        self.assertEqual(out.content_type, "audio/wav")
        with wave.open(io.BytesIO(out.audio)) as w:
            return w.getnframes() / w.getframerate(), w.getnchannels()

    def test_makes_a_valid_wav_that_grows_with_the_text(self):
        short, channels = self.wav("Hi")
        long, _ = self.wav("Hello and welcome to our company how can I help you today")
        self.assertEqual(channels, 1)
        self.assertGreater(short, 0)
        self.assertGreater(long, short * 3)

    def test_speed_shortens_it_and_text_is_required(self):
        self.assertLess(self.wav("Hello there friend", speed=2.0)[0], self.wav("Hello there friend", speed=1.0)[0])
        with self.assertRaises(ProviderError):
            DemoTTS().synthesize("  ")

    def test_very_long_text_stays_bounded(self):
        self.assertLess(self.wav("word " * 500)[0], 15)


class TransportExtrasTests(SimpleTestCase):
    def test_get_and_data_requests_are_retried_on_outages(self):
        from .transport import get_json, post_data

        with mock.patch(GET, side_effect=[resp(503), resp(body={"ok": 1})]) as get:
            self.assertEqual(get_json("https://x.test/a", headers={}, provider="X"), {"ok": 1})
        self.assertEqual(get.call_count, 2)
        with mock.patch(POST, side_effect=[requests.ConnectionError("boom"), resp(body={"ok": 2})]) as post:
            self.assertEqual(post_data("https://x.test/b", headers={}, provider="X", data=b"abc"), {"ok": 2})
        self.assertEqual(post.call_count, 2)

    def test_error_text_in_other_styles_is_read_and_redacted(self):
        from .transport import post_data

        with mock.patch(POST, return_value=err(400, {"detail": {"message": "bad token sk-abcdef123456 rejected"}})):
            with self.assertRaises(ProviderError) as ctx:
                post_data("https://x.test/c", headers={}, provider="X", data=b"abc")
        self.assertIn("bad token", ctx.exception.detail)
        self.assertNotIn("sk-abcdef", ctx.exception.detail)
