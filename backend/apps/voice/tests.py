import base64
from datetime import datetime, timedelta, timezone as dt_tz
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from rest_framework.throttling import ScopedRateThrottle

from apps.accounts.models import Membership
from apps.accounts.tests import auth
from apps.agents.models import Agent
from apps.agents.tests import AgentAPITestCase
from apps.conversations import prompts
from apps.conversations.models import AgentLog, Conversation, Message
from apps.core.exceptions import Conflict
from apps.providers.base import LLMResult, ProviderError, TranscriptionResult

from . import engine, hours

PHONE = "+923001234567"
AUDIO = b"\x1aE\xdf\xa3" + b"\x00" * 200  # fake webm bytes, long enough to pass validation


def site(hours_map, tz="UTC"):
    return SimpleNamespace(business_hours=hours_map, timezone=tz)


def utc(y, m, d, hh, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=dt_tz.utc)


class BusinessHoursTests(SimpleTestCase):
    WEEK = {"mon": "09:00-17:00", "tue": "closed"}  # 2026-10-26 is a Monday

    def test_no_hours_means_always_open(self):
        self.assertTrue(hours.is_open(site({}), utc(2026, 10, 25, 3)))

    def test_open_inside_closed_outside(self):
        w = site(self.WEEK)
        self.assertTrue(hours.is_open(w, utc(2026, 10, 26, 9, 0)))
        self.assertTrue(hours.is_open(w, utc(2026, 10, 26, 16, 59)))
        self.assertFalse(hours.is_open(w, utc(2026, 10, 26, 17, 0)))  # closing time itself is closed
        self.assertFalse(hours.is_open(w, utc(2026, 10, 26, 8, 59)))

    def test_closed_and_missing_days_are_closed(self):
        w = site(self.WEEK)
        self.assertFalse(hours.is_open(w, utc(2026, 10, 27, 12)))  # Tuesday: closed
        self.assertFalse(hours.is_open(w, utc(2026, 10, 28, 12)))  # Wednesday: not listed

    def test_uses_the_websites_time_zone(self):
        w = site(self.WEEK, "Asia/Karachi")  # UTC+5
        self.assertTrue(hours.is_open(w, utc(2026, 10, 26, 4, 30)))  # 09:30 in Karachi
        self.assertFalse(hours.is_open(w, utc(2026, 10, 26, 12, 30)))  # 17:30 in Karachi

    def test_bad_data_does_not_crash(self):
        self.assertFalse(hours.is_open(site({"mon": "soon"}), utc(2026, 10, 26, 10)))
        self.assertTrue(hours.is_open(site({"mon": "00:00-23:59"}, "Nowhere/Land"), utc(2026, 10, 26, 10)))


class SpeakableTests(SimpleTestCase):
    def test_markdown_links_and_bullets_are_removed(self):
        text = "**Hello** there!\n- first item\n- see [our page](https://x.com/a) or https://y.com/b now"
        out = engine.speakable(text)
        self.assertNotIn("*", out)
        self.assertNotIn("http", out)
        self.assertIn("our page", out)
        self.assertIn("first item", out)

    def test_never_empty_and_never_too_long(self):
        self.assertEqual(engine.speakable("***"), "***")
        self.assertEqual(len(engine.speakable("a " * 5000)), 4000)


class CallTestCase(AgentAPITestCase):
    def setUp(self):
        super().setUp()
        self.aid = self.ready_agent(agent_type="voice")

    @property
    def agent(self):
        return Agent.objects.select_related("website", "organization").get(pk=self.aid)

    def set_voice(self, **cfg):
        r = self.client.patch(self.url("detail", self.aid), {"voice_config": cfg}, format="json")
        self.assertEqual(r.status_code, 200, r.data)

    def start(self, **kw):
        return engine.start_call(self.agent, **kw)

    def turn(self, call, **kw):
        return engine.handle_turn(self.agent, call.conversation, **kw)


class StartCallTests(CallTestCase):
    def test_call_starts_with_a_spoken_greeting(self):
        call = self.start(caller_id="u1")
        self.assertFalse(call.ended)
        self.assertIn("ABC Technologies", call.text)
        self.assertTrue(call.audio.audio.startswith(b"RIFF"))  # demo voice: WAV
        conv = call.conversation
        self.assertEqual((conv.channel, conv.status, conv.visitor_id), ("voice", "active", "u1"))
        self.assertEqual([(m.role, m.model) for m in conv.messages.all()], [("assistant", "rule:greeting")])
        self.assertTrue(AgentLog.objects.filter(conversation=conv, event="call_started").exists())
        self.assertIn("tts_ms", call.timings)

    def test_a_chatbot_cannot_take_calls(self):
        chat_id = self.make(name="Chat only").data["id"]
        with self.assertRaises(Conflict):
            engine.start_call(Agent.objects.get(pk=chat_id))
        self.assertFalse(Conversation.objects.filter(agent_id=chat_id).exists())

    def test_an_archived_agent_cannot_take_calls(self):
        Agent.objects.filter(pk=self.aid).update(status="archived")
        with self.assertRaises(Conflict):
            self.start()

    def test_outside_business_hours_the_agent_says_so_and_hangs_up(self):
        self.client.patch(reverse_site(self.site), {"business_hours": {"mon": "09:00-17:00"}}, format="json")
        self.set_voice(business_hours={"mode": "website_hours", "outside_hours_message": "We open at nine."})
        call = self.start(now=utc(2026, 10, 25, 12))  # a Sunday
        self.assertTrue(call.ended)
        self.assertEqual((call.outcome, call.text), ("outside_hours", "We open at nine."))
        self.assertTrue(call.audio)
        conv = call.conversation
        conv.refresh_from_db()
        self.assertEqual((conv.status, conv.outcome), ("ended", "outside_hours"))
        self.assertIsNotNone(conv.ended_at)

    def test_inside_business_hours_the_call_goes_ahead(self):
        self.client.patch(reverse_site(self.site), {"business_hours": {"mon": "09:00-17:00"}}, format="json")
        self.set_voice(business_hours={"mode": "website_hours"})
        call = self.start(now=utc(2026, 10, 26, 10))
        self.assertFalse(call.ended)

    def test_the_test_page_can_ignore_business_hours(self):
        self.client.patch(reverse_site(self.site), {"business_hours": {"mon": "09:00-17:00"}}, format="json")
        self.set_voice(business_hours={"mode": "website_hours"})
        call = self.start(now=utc(2026, 10, 25, 12), respect_hours=False)
        self.assertFalse(call.ended)
        self.assertIn("ABC Technologies", call.text)

    def test_hours_mode_always_ignores_the_website_hours(self):
        self.client.patch(reverse_site(self.site), {"business_hours": {"mon": "09:00-17:00"}}, format="json")
        self.assertFalse(self.start(now=utc(2026, 10, 25, 12)).ended)

    def test_if_the_voice_cannot_be_made_the_call_does_not_start(self):
        with mock.patch("apps.voice.engine.get_tts_provider") as get:
            get.return_value.synthesize.side_effect = ProviderError("The voice service is down.")
            with self.assertRaises(engine.CallUnavailable) as ctx:
                self.start()
        self.assertEqual(ctx.exception.message, "The voice service is down.")
        conv = Conversation.objects.get(agent_id=self.aid)
        self.assertEqual((conv.status, conv.outcome), ("ended", "failed"))  # not left hanging open


class TurnTests(CallTestCase):
    def test_typed_turn_gets_a_grounded_spoken_answer(self):
        call = self.start()
        r = self.turn(call, text="Do you ship worldwide?")
        self.assertIn("five days", r.text)
        self.assertEqual(r.user_text, "Do you ship worldwide?")
        self.assertTrue(r.audio.audio.startswith(b"RIFF"))
        self.assertTrue(r.sources)
        self.assertFalse(r.ended)
        self.assertTrue({"ai_ms", "tts_ms", "total_ms"} <= set(r.timings))
        msgs = list(r.conversation.messages.values_list("role", flat=True))
        self.assertEqual(msgs, ["assistant", "user", "assistant"])
        log = AgentLog.objects.get(conversation=r.conversation, event="call_turn")
        self.assertEqual(log.detail["source"], "typed")
        self.assertGreater(log.detail["tokens"], 0)

    def test_spoken_turn_uses_the_agents_speech_provider_and_language(self):
        self.set_voice(stt_provider="demo", stt_model="")
        call = self.start()
        with mock.patch("apps.voice.engine.get_stt_provider") as get:
            get.return_value.transcribe.return_value = TranscriptionResult(text=" Do you ship worldwide? ", latency_ms=5)
            r = self.turn(call, audio=AUDIO, content_type="audio/webm;codecs=opus")
        get.assert_called_once_with("demo")
        kwargs = get.return_value.transcribe.call_args.kwargs
        self.assertEqual((kwargs["content_type"], kwargs["language"]), ("audio/webm;codecs=opus", "en"))
        self.assertEqual(r.user_text, "Do you ship worldwide?")
        self.assertIn("five days", r.text)
        self.assertIn("stt_ms", r.timings)
        self.assertEqual(AgentLog.objects.get(conversation=r.conversation, event="call_turn").detail["source"], "speech")

    def test_typed_text_wins_over_audio_and_skips_speech_recognition(self):
        call = self.start()
        with mock.patch("apps.voice.engine.get_stt_provider") as get:
            r = self.turn(call, text="hello", audio=AUDIO, content_type="audio/webm")
        get.assert_not_called()
        self.assertEqual(r.user_text, "hello")

    def test_voice_replies_are_written_for_speaking(self):
        call = self.start()
        with mock.patch("apps.conversations.engine.get_llm_provider") as get:
            get.return_value.complete.return_value = LLMResult(text="**Yes!** See https://x.com now.", model="m", prompt_tokens=3, completion_tokens=3, latency_ms=4)
            with mock.patch("apps.voice.engine.get_tts_provider") as tts:
                tts.return_value.synthesize.return_value = mock.Mock(audio=b"x", content_type="audio/mpeg", latency_ms=1)
                r = self.turn(call, text="Is it free?")
        spoken = tts.return_value.synthesize.call_args.args[0]
        self.assertEqual(spoken, "Yes! See now.")
        self.assertEqual(r.text, "**Yes!** See https://x.com now.")  # the transcript keeps what the model wrote
        system = get.return_value.complete.call_args.args[0][0].content
        self.assertIn("live phone call", system)

    def test_the_call_flow_reaches_the_prompt_only_for_calls(self):
        self.set_voice(conversation_flow="Ask for the order number first.")
        agent = self.agent
        self.assertIn("Ask for the order number first.", prompts.build_system_prompt(agent, voice=True))
        self.assertNotIn("Ask for the order number first.", prompts.build_system_prompt(agent))
        self.assertNotIn("live phone call", prompts.build_system_prompt(agent))

    def test_restricted_topics_still_apply_on_calls(self):
        Agent.objects.filter(pk=self.aid).update(restricted_topics=["politics"])
        call = self.start()
        r = self.turn(call, text="what about politics?")
        self.assertIn("can't help with that topic", r.text)
        self.assertFalse(r.ended)

    def test_a_turn_on_an_ended_call_or_another_agents_call_is_refused(self):
        call = self.start()
        other = Agent.objects.get(pk=self.make(name="Other voice", agent_type="voice").data["id"])
        with self.assertRaises(Conflict):
            engine.handle_turn(other, call.conversation, text="hi")
        engine.end_call(call.conversation)
        with self.assertRaises(Conflict):
            self.turn(call, text="hi")

    def test_a_chat_conversation_cannot_be_used_as_a_call(self):
        conv = Conversation.objects.create(organization=self.org_a, agent=self.agent, channel="playground")
        with self.assertRaises(Conflict):
            engine.handle_turn(self.agent, conv, text="hi")

    def test_if_the_voice_fails_the_text_still_comes_back_and_the_call_goes_on(self):
        call = self.start()
        with mock.patch("apps.voice.engine.get_tts_provider") as tts:
            tts.return_value.synthesize.side_effect = ProviderError("The voice service is down.")
            r = self.turn(call, text="Do you ship worldwide?")
        self.assertIn("five days", r.text)
        self.assertIsNone(r.audio)
        self.assertEqual(r.error, "The voice service is down.")
        self.assertFalse(r.ended)
        self.assertTrue(AgentLog.objects.filter(conversation=r.conversation, event="tts_failed", level="error").exists())


class FallbackTests(CallTestCase):
    def test_silence_gets_the_fallback_and_is_not_saved_as_a_message(self):
        self.set_voice(fallback_message="Sorry, are you there?")
        call = self.start()
        r = self.turn(call)
        self.assertTrue(r.fallback)
        self.assertEqual(r.text, "Sorry, are you there?")
        self.assertTrue(r.audio)
        self.assertFalse(r.ended)
        self.assertEqual(r.conversation.messages.count(), 1)  # only the greeting
        self.assertTrue(AgentLog.objects.filter(conversation=r.conversation, event="no_input").exists())

    def test_blank_text_counts_as_silence(self):
        call = self.start()
        self.assertTrue(self.turn(call, text="   ").fallback)

    def test_three_silences_in_a_row_end_the_call(self):
        call = self.start()
        self.assertFalse(self.turn(call).ended)
        self.assertFalse(self.turn(call).ended)
        last = self.turn(call)
        self.assertTrue(last.ended)
        self.assertEqual(last.outcome, "no_response")
        self.assertIn("end the call", last.text)
        self.assertEqual(Conversation.objects.get(pk=call.conversation.pk).outcome, "no_response")

    def test_speaking_resets_the_silence_count(self):
        call = self.start()
        self.turn(call)
        self.turn(call)
        self.turn(call, text="Do you ship worldwide?")
        self.assertFalse(self.turn(call).ended)
        self.assertFalse(self.turn(call).ended)
        self.assertTrue(self.turn(call).ended)

    def test_speech_recognition_failure_gets_the_fallback_with_the_reason(self):
        call = self.start()
        # the demo recogniser cannot understand real audio
        r = self.turn(call, audio=AUDIO, content_type="audio/webm")
        self.assertTrue(r.fallback)
        self.assertIn("cannot understand speech", r.error)
        self.assertTrue(AgentLog.objects.filter(conversation=r.conversation, event="stt_failed", level="error").exists())

    def test_an_empty_transcript_is_silence(self):
        call = self.start()
        with mock.patch("apps.voice.engine.get_stt_provider") as get:
            get.return_value.transcribe.return_value = TranscriptionResult(text="  ")
            r = self.turn(call, audio=AUDIO, content_type="audio/webm")
        self.assertTrue(r.fallback)
        self.assertEqual(r.error, "")

    def test_repeated_provider_failures_end_the_call(self):
        call = self.start()
        for _ in range(2):
            self.assertFalse(self.turn(call, audio=AUDIO, content_type="audio/webm").ended)
        last = self.turn(call, audio=AUDIO, content_type="audio/webm")
        self.assertTrue(last.ended)
        self.assertEqual(last.outcome, "error")

    def test_ai_failure_gets_the_fallback(self):
        call = self.start()
        with mock.patch("apps.conversations.engine.get_llm_provider") as get:
            get.return_value.complete.side_effect = ProviderError("The AI model is overloaded.")
            r = self.turn(call, text="Do you ship worldwide?")
        self.assertTrue(r.fallback)
        self.assertEqual(r.error, "The AI model is overloaded.")
        self.assertFalse(r.ended)

    def test_a_good_turn_resets_the_failure_count(self):
        call = self.start()
        self.turn(call, audio=AUDIO, content_type="audio/webm")
        self.turn(call, audio=AUDIO, content_type="audio/webm")
        self.assertFalse(self.turn(call, text="Do you ship worldwide?").ended)
        self.assertFalse(self.turn(call, audio=AUDIO, content_type="audio/webm").ended)
        self.assertFalse(self.turn(call, audio=AUDIO, content_type="audio/webm").ended)
        self.assertTrue(self.turn(call, audio=AUDIO, content_type="audio/webm").ended)


class LimitAndTransferTests(CallTestCase):
    def test_the_call_ends_when_it_reaches_the_maximum_length(self):
        self.set_voice(call_behavior={"max_duration_seconds": 60})
        call = self.start()
        Conversation.objects.filter(pk=call.conversation.pk).update(started_at=timezone.now() - timedelta(seconds=61))
        call.conversation.refresh_from_db()
        r = self.turn(call, text="Do you ship worldwide?")
        self.assertTrue(r.ended)
        self.assertEqual(r.outcome, "time_limit")
        self.assertIn("maximum length", r.text)
        conv = Conversation.objects.get(pk=call.conversation.pk)
        self.assertGreaterEqual(conv.duration_seconds, 61)
        self.assertEqual(conv.messages.filter(role="user").count(), 0)  # the question was not answered

    def test_a_call_inside_the_limit_continues(self):
        self.set_voice(call_behavior={"max_duration_seconds": 60})
        call = self.start()
        Conversation.objects.filter(pk=call.conversation.pk).update(started_at=timezone.now() - timedelta(seconds=50))
        call.conversation.refresh_from_db()
        self.assertFalse(self.turn(call, text="Do you ship worldwide?").ended)

    def test_asking_for_a_person_transfers_the_call(self):
        self.set_voice(transfer={"enabled": True, "phone": PHONE})
        call = self.start()
        r = self.turn(call, text="Can I talk to a human please")
        self.assertTrue(r.ended)
        self.assertEqual((r.outcome, r.transfer_phone, r.handoff), ("transferred", PHONE, True))
        self.assertIn("transfer", r.text)
        conv = Conversation.objects.get(pk=call.conversation.pk)
        self.assertEqual((conv.status, conv.handoff_requested, conv.outcome), ("handed_off", True, "transferred"))
        self.assertIsNotNone(conv.ended_at)
        self.assertTrue(AgentLog.objects.filter(conversation=conv, event="call_transferred").exists())

    def test_without_transfer_or_handoff_a_request_for_a_person_is_just_a_question(self):
        call = self.start()
        r = self.turn(call, text="Can I talk to a human please")
        self.assertFalse(r.ended)
        self.assertEqual(r.transfer_phone, "")

    def test_chat_handoff_rules_end_the_call_too(self):
        Agent.objects.filter(pk=self.aid).update(
            handoff_config={"enabled": True, "method": "contact_form", "triggers": ["customer_requests_human"], "message": "A colleague will call you."}
        )
        call = self.start()
        r = self.turn(call, text="I want a real person")
        self.assertTrue(r.ended)
        self.assertEqual((r.outcome, r.handoff, r.text), ("handoff", True, "A colleague will call you."))
        self.assertEqual(r.transfer_phone, "")  # no phone transfer is set up


class AbandonedCallTests(CallTestCase):
    def age(self, call, seconds):
        Conversation.objects.filter(pk=call.conversation.pk).update(updated_at=timezone.now() - timedelta(seconds=seconds))

    def test_a_call_nobody_is_on_is_closed_as_abandoned_at_its_last_activity(self):
        call = self.start()
        self.age(call, 600)
        Conversation.objects.filter(pk=call.conversation.pk).update(started_at=timezone.now() - timedelta(seconds=700))
        self.assertEqual(engine.close_stale_calls(), 1)
        conv = Conversation.objects.get(pk=call.conversation.pk)
        self.assertEqual((conv.status, conv.outcome), ("ended", "abandoned"))
        self.assertTrue(95 <= conv.duration_seconds <= 105, conv.duration_seconds)  # 700 - 600: counted until the last activity
        with self.assertRaises(Conflict):
            self.turn(call, text="hello?")

    def test_a_live_call_is_left_alone(self):
        call = self.start()
        self.age(call, 100)
        self.assertEqual(engine.close_stale_calls(), 0)
        self.assertIsNone(Conversation.objects.get(pk=call.conversation.pk).ended_at)

    def test_every_turn_keeps_the_call_alive(self):
        call = self.start()
        self.age(call, 280)
        self.turn(call, text="Do you ship worldwide?")  # a turn refreshes the record
        self.turn(call)
        self.assertEqual(engine.close_stale_calls(now=timezone.now() + timedelta(seconds=100)), 0)

    def test_chats_ended_calls_and_other_organizations_are_not_touched(self):
        chat = Conversation.objects.create(organization=self.org_a, agent=self.agent, channel="playground")
        done = self.start()
        engine.end_call(done.conversation, "completed")
        live = self.start()
        for pk in (chat.pk, done.conversation.pk, live.conversation.pk):
            Conversation.objects.filter(pk=pk).update(updated_at=timezone.now() - timedelta(hours=1))
        other_org = next(o for o in __import__("apps.accounts.models", fromlist=["Organization"]).Organization.objects.all() if o != self.org_a)
        self.assertEqual(engine.close_stale_calls(organization_id=other_org.pk), 0)
        self.assertEqual(engine.close_stale_calls(organization_id=self.org_a.pk), 1)
        self.assertIsNone(Conversation.objects.get(pk=chat.pk).ended_at)
        self.assertEqual(Conversation.objects.get(pk=done.conversation.pk).outcome, "completed")
        self.assertEqual(Conversation.objects.get(pk=live.conversation.pk).outcome, "abandoned")

    def test_a_handed_off_call_keeps_its_status(self):
        call = self.start()
        Conversation.objects.filter(pk=call.conversation.pk).update(status="handed_off", updated_at=timezone.now() - timedelta(hours=1))
        engine.close_stale_calls()
        conv = Conversation.objects.get(pk=call.conversation.pk)
        self.assertEqual((conv.status, conv.outcome), ("handed_off", "abandoned"))

    def test_starting_a_call_tidies_up_the_organizations_old_calls(self):
        old = self.start()
        self.age(old, 3600)
        self.start()
        self.assertEqual(Conversation.objects.get(pk=old.conversation.pk).outcome, "abandoned")

    def test_the_command_and_the_task_close_abandoned_calls(self):
        from io import StringIO

        from django.core.management import call_command

        from .tasks import close_stale_calls_task

        a, b = self.start(), self.start()
        self.age(a, 3600)
        self.age(b, 3600)
        out = StringIO()
        call_command("close_stale_calls", stdout=out)
        self.assertIn("Closed 2 abandoned call(s).", out.getvalue())
        self.assertEqual(close_stale_calls_task(), 0)


class EndCallTests(CallTestCase):
    def test_end_call_records_length_and_is_idempotent(self):
        call = self.start()
        later = call.conversation.started_at + timedelta(seconds=95)
        done = engine.end_call(call.conversation, "completed", now=later)
        self.assertEqual((done.status, done.outcome, done.duration_seconds), ("ended", "completed", 95))
        again = engine.end_call(call.conversation, "error", now=later + timedelta(seconds=30))
        self.assertEqual((again.outcome, again.duration_seconds), ("completed", 95))
        self.assertEqual(AgentLog.objects.filter(conversation=done, event="call_ended").count(), 1)


def reverse_site(site_id):
    return reverse("website-detail", args=[site_id])


# =========================================================================== the HTTP API
class CallAPITestCase(CallTestCase):
    def start_call(self, agent=None, expect=201, **body):
        r = self.client.post(reverse("call-start", args=[agent or self.aid]), body, format="json")
        self.assertEqual(r.status_code, expect, r.data)
        return r

    def turn_call(self, call_id, expect=200, **body):
        kind = "multipart" if any(hasattr(v, "read") for v in body.values()) else "json"
        r = self.client.post(reverse("call-turn", args=[call_id]), body, format=kind)
        self.assertEqual(r.status_code, expect, r.data)
        return r

    def recording(self, content_type="audio/webm"):
        return SimpleUploadedFile("turn.webm", AUDIO, content_type=content_type)


class StartCallAPITests(CallAPITestCase):
    def test_start_returns_the_greeting_audio_call_id_and_limits(self):
        d = self.start_call().data
        self.assertIn("ABC Technologies", d["text"])
        self.assertTrue(base64.b64decode(d["audio"]["base64"]).startswith(b"RIFF"))
        self.assertEqual(d["audio"]["content_type"], "audio/wav")
        self.assertEqual((d["ended"], d["call"]["status"], str(d["call"]["agent"])), (False, "active", str(self.aid)))
        self.assertEqual(d["limits"]["silence_timeout_seconds"], 10)
        self.assertTrue(0 < d["limits"]["seconds_left"] <= 600)
        self.assertTrue(d["limits"]["allow_interruptions"])

    def test_login_is_required(self):
        self.client.credentials()
        self.assertEqual(self.client.post(reverse("call-start", args=[self.aid]), {}, format="json").status_code, 401)

    def test_viewers_cannot_start_calls(self):
        self.login("viewer@a.com", Membership.Role.VIEWER)
        self.start_call(expect=403)

    def test_members_can_start_calls(self):
        self.login("member@a.com", Membership.Role.MEMBER)
        self.start_call()

    def test_chatbots_cannot_take_calls(self):
        chat_id = self.make(name="Chat only").data["id"]
        r = self.start_call(agent=chat_id, expect=409)
        self.assertIn("chatbot", r.data["detail"])

    def test_another_organizations_agent_is_not_found(self):
        self.client.credentials()
        auth(self.client, self.b["tokens"])
        self.start_call(expect=404)

    def test_business_hours_apply_unless_the_test_page_overrides_them(self):
        self.client.patch(reverse_site(self.site), {"business_hours": {"mon": "00:00-00:01"}}, format="json")
        self.set_voice(business_hours={"mode": "website_hours", "outside_hours_message": "Closed now."})
        with mock.patch("apps.voice.engine.timezone.now", return_value=utc(2026, 10, 25, 12)):
            closed = self.start_call().data
            open_test = self.start_call(ignore_business_hours=True).data
        self.assertEqual((closed["ended"], closed["outcome"], closed["text"]), (True, "outside_hours", "Closed now."))
        self.assertFalse(open_test["ended"])

    def test_a_voice_failure_at_the_start_is_a_503_with_a_readable_reason(self):
        with mock.patch("apps.voice.engine.get_tts_provider") as get:
            get.return_value.synthesize.side_effect = ProviderError("The voice service is down.")
            r = self.start_call(expect=503)
        self.assertEqual(r.data["detail"], "The voice service is down.")

    def test_calls_are_throttled(self):
        with mock.patch.dict(ScopedRateThrottle.THROTTLE_RATES, {"voice": "2/min"}):
            self.start_call()
            self.start_call()
            self.start_call(expect=429)


class TurnAPITests(CallAPITestCase):
    def setUp(self):
        super().setUp()
        self.call_id = self.start_call().data["call"]["id"]

    def test_typed_turn_returns_text_audio_and_timings(self):
        d = self.turn_call(self.call_id, text="Do you ship worldwide?").data
        self.assertIn("five days", d["text"])
        self.assertEqual(d["user_text"], "Do you ship worldwide?")
        self.assertTrue(base64.b64decode(d["audio"]["base64"]))
        self.assertTrue({"ai_ms", "tts_ms", "total_ms"} <= set(d["timings"]))
        self.assertTrue(d["sources"])
        self.assertEqual(d["call"]["status"], "active")

    def test_recording_upload_is_transcribed_with_its_content_type(self):
        with mock.patch("apps.voice.engine.get_stt_provider") as get:
            get.return_value.transcribe.return_value = TranscriptionResult(text="Do you ship worldwide?")
            d = self.turn_call(self.call_id, audio=self.recording("audio/webm;codecs=opus")).data
        audio_arg = get.return_value.transcribe.call_args
        self.assertEqual(audio_arg.args[0], AUDIO)
        self.assertEqual(audio_arg.kwargs["content_type"], "audio/webm")  # the upload parser drops ";codecs=..."
        self.assertIn("five days", d["text"])

    def test_the_demo_recogniser_explains_why_it_cannot_hear(self):
        d = self.turn_call(self.call_id, audio=self.recording()).data
        self.assertTrue(d["fallback"])
        self.assertIn("cannot understand speech", d["error"])

    def test_an_empty_turn_means_silence(self):
        d = self.turn_call(self.call_id).data
        self.assertTrue(d["fallback"])
        self.assertEqual(d["limits"]["silence_timeout_seconds"], 10)

    def test_oversized_recordings_and_texts_are_rejected(self):
        with self.settings(SPEECH_MAX_AUDIO_BYTES=150):
            r = self.turn_call(self.call_id, expect=400, audio=self.recording())
        self.assertIn("audio", r.data)
        r = self.turn_call(self.call_id, expect=400, text="x" * 5000)
        self.assertIn("text", r.data)

    def test_transfer_comes_back_with_the_number(self):
        self.set_voice(transfer={"enabled": True, "phone": PHONE})
        d = self.turn_call(self.call_id, text="I want to talk to a person").data
        self.assertEqual((d["ended"], d["outcome"], d["transfer_phone"], d["limits"]["seconds_left"]), (True, "transferred", PHONE, 0))
        self.turn_call(self.call_id, expect=409, text="hello?")

    def test_turns_are_throttled_separately_from_starting(self):
        with mock.patch.dict(ScopedRateThrottle.THROTTLE_RATES, {"voice_turn": "2/min"}):
            self.turn_call(self.call_id, text="hi")
            self.turn_call(self.call_id, text="hi")
            self.turn_call(self.call_id, expect=429, text="hi")

    def test_only_the_person_who_started_the_call_can_control_it(self):
        self.login("member@a.com", Membership.Role.MEMBER)
        self.turn_call(self.call_id, expect=404, text="hi")
        r = self.client.post(reverse("call-end", args=[self.call_id]))
        self.assertEqual(r.status_code, 404)

    def test_another_organization_cannot_touch_the_call(self):
        self.client.credentials()
        auth(self.client, self.b["tokens"])
        self.turn_call(self.call_id, expect=404, text="hi")
        self.assertEqual(self.client.get(reverse("call-detail", args=[self.call_id])).status_code, 404)
        self.assertEqual(self.client.post(reverse("call-end", args=[self.call_id])).status_code, 404)

    def test_a_person_in_two_organizations_cannot_use_a_call_through_the_other_one(self):
        from apps.accounts.models import Organization, User

        org_b = Organization.objects.get(name="Beta")
        Membership.objects.create(user=User.objects.get(email="a@a.com"), organization=org_b, role=Membership.Role.OWNER)
        self.client.credentials(HTTP_AUTHORIZATION=self.client._credentials["HTTP_AUTHORIZATION"], HTTP_X_ORGANIZATION=str(org_b.pk))
        self.turn_call(self.call_id, expect=404, text="hi")
        self.assertEqual(self.client.post(reverse("call-end", args=[self.call_id])).status_code, 404)

    def test_a_chat_conversation_is_not_a_call(self):
        chat = self.client.post(reverse("agent-chat", args=[self.aid]), {"message": "hi"}, format="json").data["conversation_id"]
        self.turn_call(chat, expect=404, text="hi")
        self.assertEqual(self.client.get(reverse("call-detail", args=[chat])).status_code, 404)


class EndAndDetailAPITests(CallAPITestCase):
    def test_end_hangs_up_and_is_idempotent(self):
        call_id = self.start_call().data["call"]["id"]
        first = self.client.post(reverse("call-end", args=[call_id]))
        self.assertEqual(first.status_code, 200)
        self.assertEqual((first.data["status"], first.data["outcome"], first.data["ended"]), ("ended", "completed", True))
        again = self.client.post(reverse("call-end", args=[call_id]))
        self.assertEqual(again.data["ended_at"], first.data["ended_at"])
        self.turn_call(call_id, expect=409, text="hi")

    def test_detail_has_the_transcript_and_is_visible_to_viewers_of_the_organization(self):
        call_id = self.start_call().data["call"]["id"]
        self.turn_call(call_id, text="Do you ship worldwide?")
        self.login("viewer@a.com", Membership.Role.VIEWER)
        d = self.client.get(reverse("call-detail", args=[call_id])).data
        self.assertEqual([m["role"] for m in d["messages"]], ["assistant", "user", "assistant"])
        self.assertIn("five days", d["messages"][2]["content"])
        self.assertGreater(d["messages"][2]["prompt_tokens"], 0)

    def test_finished_calls_show_up_in_the_conversation_list_with_their_length(self):
        call_id = self.start_call().data["call"]["id"]
        self.client.post(reverse("call-end", args=[call_id]))
        rows = self.client.get(reverse("conversation-list"), {"channel": "voice"}).data["results"]
        self.assertEqual([(r["id"], r["channel"], r["outcome"]) for r in rows], [(call_id, "voice", "completed")])

    def test_agent_logs_show_the_call_steps(self):
        call_id = self.start_call().data["call"]["id"]
        self.turn_call(call_id, text="Do you ship worldwide?")
        self.client.post(reverse("call-end", args=[call_id]))
        events = {row["event"] for row in self.client.get(self.url("logs", self.aid)).data["results"]}
        self.assertTrue({"call_started", "call_turn", "call_ended"} <= events)

    def test_the_api_schema_lists_the_call_endpoints(self):
        paths = self.client.get("/api/schema/?format=json").json()["paths"]
        for path in ("/api/v1/agents/{agent_id}/calls/", "/api/v1/calls/{call_id}/turn/", "/api/v1/calls/{call_id}/end/", "/api/v1/calls/{call_id}/"):
            self.assertIn(path, paths)


class TestPageTests(CallAPITestCase):
    def test_the_page_is_served_without_a_login_and_may_use_the_microphone(self):
        self.client.credentials()
        r = self.client.get("/voice-test/")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r["Content-Type"].startswith("text/html"))
        self.assertEqual(r["Permissions-Policy"], "microphone=(self)")
        self.assertEqual(r["X-Content-Type-Options"], "nosniff")
        html = r.content.decode()
        self.assertIn("Start Call", html)
        self.assertIn("Hang up", html)

    def test_the_page_talks_only_to_this_server(self):
        html = self.client.get("/voice-test/").content.decode()
        self.assertNotIn("https://", html)  # no outside scripts, fonts or trackers
        self.assertNotIn("http://", html)

    def test_the_page_uses_the_real_endpoints(self):
        html = self.client.get("/voice-test/").content.decode()
        for fragment in ("auth/login/", "agents/", "/calls/", "/turn/", "/end/", "ignore_business_hours"):
            self.assertIn(fragment, html)
        # and those endpoints exist
        self.assertEqual(reverse("call-start", args=[self.aid]), f"/api/v1/agents/{self.aid}/calls/")
