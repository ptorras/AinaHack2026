// Speech in the chat (#32): record a question (→ /speech/transcribe) and read replies aloud
// (/speech/synthesize). Recordings are converted to 16 kHz mono WAV in the browser, so the
// transcription endpoint gets one format whatever MediaRecorder produces (webm in Chrome and
// Electron, mp4 in Safari); 16 kHz is what Whisper works at anyway.
import { useEffect, useRef, useState } from "react";
import { api } from "../../api/client";

const RATE = 16000;
const MAX_SECONDS = 60; // one question; stops on its own past this
// Whisper invents fluent sentences from silence or noise, so a recording that never gets louder
// than this (a muted or wrong mic, or a click on the button and nothing said) is not sent.
const MIN_PEAK = 0.02; // of full scale, about -34 dBFS: speech peaks well above it
const MIN_SECONDS = 0.4;

class NothingHeard extends Error {
  constructor() {
    super("No s'ha sentit res. Comprova el micròfon i torna-ho a provar.");
  }
}

export type RecorderState = "idle" | "recording" | "transcribing";

/** Mic recorder: `toggle()` starts, and stops and transcribes; `onText` gets the transcript. */
export function useRecorder(onText: (text: string) => void, onError: (message: string) => void) {
  const [state, setState] = useState<RecorderState>("idle");
  const rec = useRef<MediaRecorder | null>(null);
  const timer = useRef<number | undefined>(undefined);

  useEffect(() => () => stopTracks(), []);

  function stopTracks() {
    window.clearTimeout(timer.current);
    rec.current?.stream.getTracks().forEach((t) => t.stop());
  }

  async function start() {
    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } });
    } catch {
      onError("No es pot accedir al micròfon. Revisa els permisos del navegador.");
      return;
    }
    stopPlayback(); // don't record the assistant's own voice
    const chunks: Blob[] = [];
    const r = new MediaRecorder(stream);
    r.ondataavailable = (e) => e.data.size && chunks.push(e.data);
    r.onstop = async () => {
      stopTracks();
      setState("transcribing");
      try {
        const wav = await toWav(new Blob(chunks, { type: r.mimeType }));
        const { text } = await api.speech.transcribe(wav);
        if (text) onText(text);
        else onError("No s'ha entès res. Torna-ho a provar.");
      } catch (e) {
        onError(e instanceof Error ? e.message : String(e));
      } finally {
        setState("idle");
      }
    };
    rec.current = r;
    r.start();
    setState("recording");
    timer.current = window.setTimeout(() => r.state === "recording" && r.stop(), MAX_SECONDS * 1000);
  }

  function toggle() {
    if (state === "recording") rec.current?.stop();
    else if (state === "idle") void start();
  }

  return { state, toggle, supported: typeof MediaRecorder !== "undefined" && !!navigator.mediaDevices?.getUserMedia };
}

/** Any recorded blob → 16 kHz mono 16-bit PCM WAV. Throws NothingHeard on a silent or too
 * short recording. */
export async function toWav(blob: Blob): Promise<Blob> {
  const ctx = new AudioContext();
  const decoded = await ctx.decodeAudioData(await blob.arrayBuffer()).finally(() => ctx.close());
  if (decoded.duration < MIN_SECONDS) throw new NothingHeard();
  const length = Math.max(1, Math.ceil(decoded.duration * RATE));
  const offline = new OfflineAudioContext(1, length, RATE);
  const src = offline.createBufferSource();
  src.buffer = decoded; // downmixed to the context's one channel
  src.connect(offline.destination);
  src.start();
  const pcm = (await offline.startRendering()).getChannelData(0);
  if (pcm.reduce((peak, v) => Math.max(peak, Math.abs(v)), 0) < MIN_PEAK) throw new NothingHeard();
  const buf = new DataView(new ArrayBuffer(44 + pcm.length * 2));
  const str = (o: number, s: string) => [...s].forEach((c, i) => buf.setUint8(o + i, c.charCodeAt(0)));
  str(0, "RIFF"); buf.setUint32(4, 36 + pcm.length * 2, true); str(8, "WAVE");
  str(12, "fmt "); buf.setUint32(16, 16, true); buf.setUint16(20, 1, true); buf.setUint16(22, 1, true);
  buf.setUint32(24, RATE, true); buf.setUint32(28, RATE * 2, true); buf.setUint16(32, 2, true); buf.setUint16(34, 16, true);
  str(36, "data"); buf.setUint32(40, pcm.length * 2, true);
  pcm.forEach((v, i) => buf.setInt16(44 + i * 2, Math.max(-1, Math.min(1, v)) * 0x7fff, true));
  return new Blob([buf], { type: "audio/wav" });
}

// One reply plays at a time, app-wide. Listeners re-render the 🔊 buttons.
let current: { key: string; audio: HTMLAudioElement; url: string } | null = null;
let loading: string | null = null;
const listeners = new Set<() => void>();
const notify = () => listeners.forEach((fn) => fn());

export function stopPlayback() {
  if (current) {
    current.audio.pause();
    URL.revokeObjectURL(current.url);
    current = null;
  }
  loading = null;
  notify();
}

/** Read `text` aloud; `key` identifies the message, so its button can show playing / stop. */
export async function speak(key: string, text: string): Promise<void> {
  stopPlayback();
  loading = key;
  notify();
  try {
    const blob = await api.speech.synthesize(text);
    if (loading !== key) return; // stopped, or another message asked meanwhile
    const url = URL.createObjectURL(blob);
    const audio = new Audio(url);
    current = { key, audio, url };
    loading = null;
    audio.onended = () => current?.key === key && stopPlayback();
    notify();
    await audio.play();
  } catch {
    if (loading === key || current?.key === key) stopPlayback();
  }
}

/** "loading" while the audio is generated, "playing" while it sounds, else "idle". */
export function usePlayback(key: string): "idle" | "loading" | "playing" {
  const [, force] = useState(0);
  useEffect(() => {
    const fn = () => force((n) => n + 1);
    listeners.add(fn);
    return () => void listeners.delete(fn);
  }, []);
  return loading === key ? "loading" : current?.key === key ? "playing" : "idle";
}
