import { ArrowLeft, ChevronDown, ChevronUp, Mic, MicOff, PhoneOff, Send, Settings2, VolumeX } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "../api/client";
import type { Agent, CallTurn } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { Alert, Button, Checkbox, ErrorNote, Skeleton, StatusBadge } from "../components/ui";
import { cn } from "../lib/cn";
import { can } from "../lib/roles";
import { useResource } from "../lib/useResource";

interface Line {
  who: "agent" | "caller";
  text: string;
}

interface SpeechRecEvent {
  results: ArrayLike<{ isFinal: boolean; 0: { transcript: string } }>;
}
interface SpeechRec {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onresult: ((e: SpeechRecEvent) => void) | null;
  onerror: (() => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
}
type SpeechRecCtor = new () => SpeechRec;

function getSpeechRecognition(): SpeechRecCtor | null {
  if (typeof window === "undefined") return null;
  const w = window as unknown as { SpeechRecognition?: SpeechRecCtor; webkitSpeechRecognition?: SpeechRecCtor };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

const mmss = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;

export default function AgentCall() {
  const { id } = useParams();
  const { active } = useAuth();
  const agent = useResource<Agent>(`agents/${id}/`);
  const [ignoreHours, setIgnoreHours] = useState(true);
  const [callId, setCallId] = useState<string | null>(null);
  const [lines, setLines] = useState<Line[]>([]);
  const [left, setLeft] = useState(0);
  const [elapsed, setElapsed] = useState(0);
  const [ended, setEnded] = useState<string | null>(null);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [recording, setRecording] = useState(false);
  const [muted, setMuted] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(true);
  const [typed, setTyped] = useState("");
  const [liveTranscript, setLiveTranscript] = useState("");
  const recorder = useRef<MediaRecorder | null>(null);
  const recognition = useRef<SpeechRec | null>(null);
  const spokenRef = useRef("");
  const chunks = useRef<Blob[]>([]);
  const audio = useRef<HTMLAudioElement | null>(null);
  const speechCtor = getSpeechRecognition();
  const canRecord =
    Boolean(speechCtor) ||
    (typeof navigator !== "undefined" && !!navigator.mediaDevices?.getUserMedia && typeof MediaRecorder !== "undefined");

  useEffect(() => {
    if (!callId || ended) return;
    const t = setInterval(() => {
      setLeft((s) => Math.max(0, s - 1));
      setElapsed((s) => s + 1);
    }, 1000);
    return () => clearInterval(t);
  }, [callId, ended]);

  useEffect(
    () => () => {
      audio.current?.pause();
      recognition.current?.stop();
      recorder.current?.stream.getTracks().forEach((t) => t.stop());
    },
    [],
  );

  function apply(r: CallTurn) {
    setLines((l) => [
      ...l,
      ...(r.user_text ? [{ who: "caller" as const, text: r.user_text }] : []),
      ...(r.text ? [{ who: "agent" as const, text: r.text }] : []),
    ]);
    setLeft(r.limits.seconds_left);
    if (r.audio) {
      audio.current?.pause();
      audio.current = new Audio(`data:${r.audio.content_type};base64,${r.audio.base64}`);
      Promise.resolve(audio.current.play()).catch(() =>
        setNotice("Your browser did not play the sound automatically. Press the speaker button on the last line."),
      );
    }
    if (r.transfer_phone) setNotice(`The agent would now transfer the call to ${r.transfer_phone}.`);
    else if (r.handoff) setNotice("The agent handed the call over to a person.");
    else if (r.fallback) setNotice("The agent could not understand and used its fallback message.");
    if (r.error) setNotice(r.error);
    if (r.ended) setEnded(r.outcome || "completed");
  }

  async function start() {
    setBusy("start");
    setError(null);
    setNotice("");
    try {
      const r = await api<CallTurn>(`agents/${id}/calls/`, {
        method: "POST",
        body: { ignore_business_hours: ignoreHours },
      });
      setCallId(r.call.id);
      setLines([]);
      setElapsed(0);
      setEnded(null);
      apply(r);
    } catch (e) {
      setError(e);
    } finally {
      setBusy("");
    }
  }

  async function turn(form?: FormData, text?: string) {
    if (!callId) return;
    setBusy("turn");
    setError(null);
    try {
      const r = await api<CallTurn>(
        `calls/${callId}/turn/`,
        form ? { method: "POST", form } : { method: "POST", body: { text: text ?? "" } },
      );
      apply(r);
    } catch (e) {
      setError(e);
    } finally {
      setBusy("");
    }
  }

  async function hangUp() {
    if (!callId) return;
    setBusy("end");
    setError(null);
    try {
      await api(`calls/${callId}/end/`, { method: "POST" });
      setEnded("completed");
      audio.current?.pause();
    } catch (e) {
      setError(e);
    } finally {
      setBusy("");
    }
  }

  async function toggleRecording() {
    if (muted) return;
    if (recording) {
      if (recognition.current) {
        recognition.current.stop();
        return;
      }
      recorder.current?.stop();
      return;
    }

    // Prefer instant browser Web Speech API when available: skips the slow server STT round-trip and avoids
    // back-to-back Gemini rate-limit stalls, sending the recognized text directly to the voice turn endpoint.
    if (speechCtor) {
      try {
        audio.current?.pause();
        const rec = new speechCtor();
        rec.lang = agent.data?.language || "en-US";
        rec.continuous = true;
        rec.interimResults = true;
        spokenRef.current = "";
        setLiveTranscript("");

        rec.onresult = (e) => {
          let combined = "";
          for (let i = 0; i < e.results.length; i++) {
            combined += e.results[i][0].transcript;
          }
          spokenRef.current = combined.trim();
          setLiveTranscript(spokenRef.current);
        };
        rec.onerror = () => {
          recognition.current = null;
          setRecording(false);
          setLiveTranscript("");
          setNotice("Could not hear speech clearly. Try again or type your reply.");
        };
        rec.onend = () => {
          recognition.current = null;
          setRecording(false);
          const finalText = spokenRef.current.trim();
          setLiveTranscript("");
          if (finalText) void turn(undefined, finalText);
        };

        recognition.current = rec;
        rec.start();
        setRecording(true);
        return;
      } catch {
        recognition.current = null;
        // Fall through to MediaRecorder upload below.
      }
    }

    try {
      audio.current?.pause();
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const rec = new MediaRecorder(stream);
      chunks.current = [];
      rec.ondataavailable = (e) => {
        if (e.data.size) chunks.current.push(e.data);
      };
      rec.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
        setRecording(false);
        const blob = new Blob(chunks.current, { type: rec.mimeType || "audio/webm" });
        const form = new FormData();
        form.append("audio", blob, "turn.webm");
        void turn(form);
      };
      recorder.current = rec;
      rec.start();
      setRecording(true);
    } catch {
      setNotice("The browser could not use your microphone. Allow access, or type your reply instead.");
    }
  }

  const a = agent.data;
  if (agent.loading && !a) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-4 w-32" />
        <Skeleton className="h-96 w-full" />
      </div>
    );
  }
  if (agent.error != null) return <ErrorNote error={agent.error} />;
  if (!a) return null;

  const allowed = can(active?.role, "member");
  const voiceAgent = a.agent_type !== "chatbot";
  const live = Boolean(callId && !ended);
  const vc = (a.voice_config ?? {}) as Record<string, unknown>;
  const ttsProvider = String(vc.tts_provider ?? "Standard");
  const ttsVoice = String(vc.tts_voice ?? "Default");
  const speed = typeof vc.speed === "number" ? `${vc.speed}x` : "Normal";

  return (
    <div className="space-y-5">
      <Link to={`/agents/${a.id}`} className="inline-flex items-center gap-1.5 text-sm font-medium text-ink-secondary hover:text-ink">
        <ArrowLeft className="size-4" aria-hidden />
        Back to {a.name}
      </Link>

      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-2xl font-semibold tracking-tight text-ink">Voice Agent Test Call</h1>
        <StatusBadge status={a.status} />
      </div>

      {!voiceAgent && (
        <Alert kind="info">
          This is a chat agent. Change its type to voice or conversational when you create an agent to make calls.
        </Alert>
      )}
      {!allowed && <Alert kind="info">Viewers cannot make test calls.</Alert>}
      {!canRecord && voiceAgent && (
        <Alert kind="info">This browser cannot record audio, so use the text box to reply.</Alert>
      )}

      <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_280px]">
        {/* Center Voice Call Card matching the Voice Test Call design */}
        <div className="mx-auto w-full max-w-xl rounded-card border border-border bg-surface p-6 shadow-card sm:p-8">
          {/* Timer header */}
          <div className="text-center">
            <p className="text-lg font-semibold text-ink">
              {callId ? (ended ? `Call ended (${ended})` : `Call Timer: ${mmss(elapsed)}`) : `Ready to call ${a.name}`}
            </p>
            {live && (
              <p
                aria-label="Time left"
                className={cn("mt-1 text-xs font-medium", left <= 30 ? "text-danger-text" : "text-ink-secondary")}
              >
                {mmss(left)} left
              </p>
            )}
          </div>

          {/* Pulsing mic & sound wave emblem */}
          <div className="my-8 flex items-center justify-center">
            <div className="relative flex items-center justify-center">
              <span
                aria-hidden
                className={cn(
                  "absolute size-40 rounded-full border-2 border-primary/15 transition-opacity",
                  recording || live ? "animate-ping opacity-75" : "opacity-30",
                )}
              />
              <span
                aria-hidden
                className={cn(
                  "absolute size-32 rounded-full border-2 border-primary/25 transition-opacity",
                  recording || live ? "opacity-100" : "opacity-40",
                )}
              />
              <button
                type="button"
                disabled={!voiceAgent || !allowed || busy === "start" || busy === "turn" || (live && (!canRecord || muted))}
                onClick={() => {
                  if (!callId) void start();
                  else if (live && canRecord) void toggleRecording();
                }}
                aria-label={!callId ? "Start voice call" : recording ? "Stop and send recording" : "Speak"}
                className={cn(
                  "relative z-10 flex size-24 items-center justify-center rounded-full text-primary-foreground shadow-lg transition-transform hover:scale-105 disabled:cursor-not-allowed disabled:opacity-60",
                  recording ? "bg-danger shadow-danger/30" : "bg-primary shadow-primary/30",
                )}
              >
                {muted ? <MicOff className="size-10" aria-hidden /> : <Mic className="size-10" aria-hidden />}
              </button>
            </div>
          </div>

          {/* Idle start state */}
          {!callId && voiceAgent && allowed && (
            <div className="space-y-4 border-t border-border pt-5">
              <Checkbox
                label="Test even when the business is closed"
                hint="Real callers always follow the business hours."
                checked={ignoreHours}
                onChange={(e) => setIgnoreHours(e.target.checked)}
              />
              <Button className="w-full" onClick={start} loading={busy === "start"}>
                <Mic aria-hidden />
                Start call
              </Button>
            </div>
          )}

          {/* Active or ended transcript */}
          {callId && (
            <div className="space-y-4">
              <ol
                className="max-h-60 space-y-2.5 overflow-y-auto rounded-control border border-border bg-background/70 p-4"
                aria-label="Transcript"
              >
                {lines.map((l, i) => (
                  <li
                    key={i}
                    className={cn(
                      "rounded-control px-3 py-2 text-sm leading-relaxed",
                      l.who === "agent"
                        ? "bg-surface text-ink shadow-sm"
                        : "ml-6 bg-primary-soft text-ink",
                    )}
                  >
                    <span className="font-semibold text-ink">{l.who === "agent" ? `${a.name}: ` : "You: "}</span>
                    {l.text}
                  </li>
                ))}
                {busy === "turn" && (
                  <li className="text-xs text-ink-muted" role="status">
                    Listening…
                  </li>
                )}
              </ol>

              {live && (
                <div className="space-y-3">
                  <div className="grid grid-cols-2 gap-3">
                    {canRecord ? (
                      <Button
                        variant={recording ? "primary" : "secondary"}
                        onClick={toggleRecording}
                        disabled={busy === "turn" || muted}
                      >
                        <Mic aria-hidden />
                        {recording ? "Stop and send" : "Speak"}
                      </Button>
                    ) : (
                      <Button
                        variant="secondary"
                        onClick={() => setMuted((m) => !m)}
                        aria-pressed={muted}
                      >
                        {muted ? <MicOff aria-hidden /> : <Mic aria-hidden />}
                        {muted ? "Unmute" : "Mute"}
                      </Button>
                    )}
                    <Button variant="danger" onClick={hangUp} loading={busy === "end"}>
                      <PhoneOff aria-hidden />
                      Hang up
                    </Button>
                  </div>

                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-ink-secondary">
                    <button
                      type="button"
                      className="inline-flex items-center gap-1 font-medium hover:text-ink disabled:opacity-50"
                      onClick={() => void turn(undefined, "")}
                      disabled={busy === "turn" || recording}
                    >
                      <VolumeX className="size-3.5" aria-hidden />
                      Stay silent
                    </button>
                    {recording && (
                      <span className="inline-flex items-center gap-1.5 font-medium text-danger-text" role="status">
                        <span className="size-2 animate-pulse rounded-full bg-danger" aria-hidden />
                        {liveTranscript ? `Heard: "${liveTranscript}"` : "Listening… click Stop and send when done"}
                      </span>
                    )}
                  </div>

                  <form
                    className="flex gap-2 border-t border-border pt-3"
                    onSubmit={(e) => {
                      e.preventDefault();
                      const t = typed.trim();
                      if (t) {
                        setTyped("");
                        void turn(undefined, t);
                      }
                    }}
                  >
                    <input
                      aria-label="Type your reply"
                      className="input flex-1"
                      value={typed}
                      onChange={(e) => setTyped(e.target.value)}
                      placeholder="Or type what you would say..."
                    />
                    <Button type="submit" variant="secondary" disabled={!typed.trim() || busy === "turn"}>
                      <Send aria-hidden />
                      Send
                    </Button>
                  </form>
                </div>
              )}

              {ended && (
                <Button
                  className="w-full"
                  onClick={() => {
                    setCallId(null);
                    setLines([]);
                    setNotice("");
                    setEnded(null);
                    setElapsed(0);
                  }}
                >
                  Start another call
                </Button>
              )}
            </div>
          )}

          {notice && <Alert kind="info" className="mt-4">{notice}</Alert>}
          {error != null && <ErrorNote error={error} className="mt-4" />}
        </div>

        {/* Right column: Call Settings card matching the design */}
        <aside className="rounded-card border border-border bg-surface p-5 shadow-card">
          <button
            type="button"
            onClick={() => setSettingsOpen((o) => !o)}
            className="flex w-full items-center justify-between text-left"
          >
            <span className="flex items-center gap-2 text-sm font-semibold text-ink">
              <Settings2 className="size-4 text-ink-muted" aria-hidden />
              Call Settings
            </span>
            {settingsOpen ? <ChevronUp className="size-4 text-ink-muted" aria-hidden /> : <ChevronDown className="size-4 text-ink-muted" aria-hidden />}
          </button>

          {settingsOpen && (
            <div className="mt-4 space-y-4 border-t border-border pt-4 text-sm">
              <div>
                <p className="text-xs font-medium text-ink-secondary">Voice Model</p>
                <div className="mt-1 rounded-control border border-border bg-background/70 px-3 py-2 text-sm text-ink">
                  {ttsProvider} · {ttsVoice}
                </div>
              </div>
              <div>
                <p className="text-xs font-medium text-ink-secondary">Language</p>
                <div className="mt-1 rounded-control border border-border bg-background/70 px-3 py-2 text-sm uppercase text-ink">
                  {a.language || "en"}
                </div>
              </div>
              <div>
                <p className="text-xs font-medium text-ink-secondary">Speaking Speed</p>
                <div className="mt-1 rounded-control border border-border bg-background/70 px-3 py-2 text-sm text-ink">
                  {speed}
                </div>
              </div>
              <Button asChild variant="secondary" size="sm" className="w-full">
                <Link to={`/agents/${a.id}`}>Edit voice settings</Link>
              </Button>
            </div>
          )}
        </aside>
      </div>
    </div>
  );
}
