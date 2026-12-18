import type { ClassicBehaviourId, Persona, Settings } from "./types";

export const LANGUAGES = [["auto", "Auto"], ["en-IN", "English (India)"], ["en-US", "English (US)"], ["te-IN", "తెలుగు"], ["hi-IN", "हिन्दी"], ["ta-IN", "தமிழ்"]];

export type UtteranceTone = "question" | "excited" | "playful" | "reassuring" | "explanatory" | "affirmation" | "neutral";
export type UserMood = "distressed" | "excited" | "curious" | "humorous" | "neutral";

interface BehaviourVoiceProfile {
  rateScale: number;
  pitchOffset: number;
  expressiveness: number;
  pauseScale: number;
}

export const BEHAVIOUR_VOICE: Record<ClassicBehaviourId, BehaviourVoiceProfile> = {
  classic_gentleman: { rateScale: 1.02, pitchOffset: -0.07, expressiveness: 0.9, pauseScale: 0.95 },
  friendly_companion: { rateScale: 1.06, pitchOffset: -0.03, expressiveness: 1.2, pauseScale: 0.8 },
  professional_assistant: { rateScale: 1.05, pitchOffset: -0.11, expressiveness: 0.55, pauseScale: 0.8 },
  playful_companion: { rateScale: 1.08, pitchOffset: 0.01, expressiveness: 1.4, pauseScale: 0.75 },
  calm_mentor: { rateScale: 0.97, pitchOffset: -0.09, expressiveness: 0.8, pauseScale: 1.05 },
};

/** Markdown to plain text, keeping paragraph breaks so the voice can pause between them. */
export function plainText(markdown: string) {
  return markdown.replace(/```[\s\S]*?```/g, " Code block shown on screen. ")
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1").replace(/[#*_`>|~]/g, "")
    .replace(/[ \t]+/g, " ").replace(/\s*\n\s*\n\s*/g, "\n\n").replace(/\n/g, " ").trim();
}

/** What a person would actually say: no links, emoji, markdown symbols or awkward formatting read out loud. */
export function toSpoken(markdown: string) {
  const pre = markdown
    .replace(/```[\s\S]*?```/g, " Code block shown on screen. ")
    .replace(/\s*(?:->|=>|→)\s*/g, " to ")
    .replace(/\s*!=\s*/g, " not equal to ");
  return plainText(pre)
    .replace(/https?:\/\/\S+/g, "the link")
    .replace(/\p{Extended_Pictographic}️?/gu, "")
    .replace(/\$([0-9]+(?:\.[0-9]+)?)/g, "$1 dollars")
    .replace(/(-?\d+(?:\.\d+)?)\s*°\s*C\b/gi, "$1 degrees Celsius")
    .replace(/(-?\d+(?:\.\d+)?)\s*°\s*F\b/gi, "$1 degrees Fahrenheit")
    .replace(/\be\.g\./gi, "for example").replace(/\bi\.e\./gi, "that is").replace(/\betc\./gi, "and so on")
    .replace(/\bvs\.?\b/gi, "versus").replace(/&/g, " and ").replace(/(\d)\s*%/g, "$1 percent")
    .replace(/\s*[—–]\s*/g, ", ")
    .replace(/\s+--\s+/g, ", ")
    .replace(/\(\s*([^()]{1,80})\s*\)/g, ", $1, ")
    .replace(/(^|\s)[•●▪-]\s+/g, "$1")
    .replace(/\s+,/g, ",")
    .replace(/\s{2,}/g, " ").trim();
}

export function detectUserMood(text: string): UserMood {
  const s = text.toLowerCase();
  if (!s.trim()) return "neutral";
  if (/\b(sad|upset|stressed|anxious|worried|overwhelmed|frustrated|stuck|tired|hurt|failed|struggling|afraid|lonely|sorry|depressed)\b/.test(s)) return "distressed";
  if (/\b(awesome|amazing|excited|won|passed|yay|great news|thrilled|happy|love it)\b/.test(s)) return "excited";
  if (/\b(joke|funny|haha|lol|roast|tease|meme|playful)\b/.test(s)) return "humorous";
  if (/\?|\b(why|how|explain|what is|teach|help me understand)\b/.test(s)) return "curious";
  return "neutral";
}

export function analyzeUtterance(text: string, userMood: UserMood = "neutral"): UtteranceTone {
  const t = text.trim();
  const s = t.toLowerCase();
  if (/\?$/.test(t)) return "question";
  if (/\b(sorry|understand|don't worry|do not worry|take a deep breath|no rush|it'?s okay|here for you|step by step|you'?ve got this|hang in there|calm)\b/.test(s) || userMood === "distressed") {
    return "reassuring";
  }
  if (/^(certainly|very good|of course|allow me|at your service|indeed|my pleasure)\b/i.test(t)) return "affirmation";
  if (/\b(haha|heh|mischief|plot twist|dare|wink|secretly|clever|pun|joke|tease|brace yourself|guilty)\b/.test(s)) return "playful";
  if (/!$/.test(t) || /\b(amazing|awesome|fantastic|brilliant|wonderful|congratulations|great news|delighted|thrilled)\b/.test(s)) return "excited";
  if (t.length > 90 || /\b(because|therefore|for example|first,|second,|means that|here'?s how|works by)\b/.test(s)) return "explanatory";
  return "neutral";
}

/** Short utterances avoid browsers cutting off long speech. */
export function sentences(text: string, max = 220): string[] {
  const out: string[] = [];
  for (let part of text.split(/(?<=[.!?।])\s+/) /* not at decimals such as 2.0 */) {
    while (part.length > max) {
      const cut = part.lastIndexOf(" ", max);
      const at = cut > 0 ? cut : max;
      out.push(part.slice(0, at).trim());
      part = part.slice(at);
    }
    if (part.trim()) out.push(part.trim());
  }
  return out;
}

export interface Chunk { text: string; pause: number; tone: UtteranceTone }

/** Sentences with natural conversational pauses and emotional tone tagging. */
export function chunks(text: string, engine: "browser" | "server", userMood: UserMood = "neutral"): Chunk[] {
  const raw: Chunk[] = [];
  for (const paragraph of text.split(/\n{2,}/)) {
    const parts = sentences(paragraph, engine === "server" ? 320 : 220);
    parts.forEach((t, i) => {
      const tone = analyzeUtterance(t, userMood);
      const isEnd = i === parts.length - 1;
      const pause = isEnd ? 180 : tone === "question" ? 90 : 30;
      raw.push({ text: t, pause, tone });
    });
  }
  if (engine === "server") {
    // Merge adjacent compatible sentences up to 680 chars so neural TTS flows without segment gaps.
    const merged: Chunk[] = [];
    for (const c of outOrRaw(raw)) {
      const last = merged.at(-1);
      const compatible = last && last.pause < 180 && (last.tone === c.tone || (last.tone === "neutral" && c.tone === "explanatory") || (last.tone === "affirmation" && c.tone === "neutral"));
      if (compatible && last.text.length + c.text.length < 680) {
        last.text += " " + c.text;
        last.pause = c.pause;
      } else {
        merged.push({ ...c });
      }
    }
    return merged;
  }
  // In browser mode, merge tiny same-tone fragments (<55 chars) so speech flows naturally without micro-stutters.
  const smooth: Chunk[] = [];
  for (const c of raw) {
    const last = smooth.at(-1);
    if (last && last.pause < 180 && last.tone === c.tone && last.text.length < 55 && last.text.length + c.text.length < 180) {
      last.text += " " + c.text;
      last.pause = c.pause;
    } else {
      smooth.push({ ...c });
    }
  }
  return smooth;
}

function outOrRaw(items: Chunk[]): Chunk[] {
  return items;
}

export function detectLanguage(text: string, preferred: string) {
  if (/[ఀ-౿]/.test(text)) return "te-IN";
  if (/[ऀ-ॿ]/.test(text)) return "hi-IN";
  if (/[஀-௿]/.test(text)) return "ta-IN";
  return preferred.startsWith("en") ? preferred : "en-IN";
}

/** Higher is more human. Neural and cloud voices beat the old robotic system voices. */
export function voiceScore(v: { name: string; lang: string; localService?: boolean }, lang: string) {
  const same = v.lang.replace("_", "-");
  let score = same === lang ? 40 : same.startsWith(lang.slice(0, 2)) ? 20 : -100;
  if (/natural|neural|online|premium|enhanced|wavenet|studio|siri/i.test(v.name)) score += 50;
  if (/google/i.test(v.name)) score += 25;
  if (/compact|espeak|robot|fred|zarvox|trinoids|bad news|whisper|bubbles|cellos|albert|junior|ralph/i.test(v.name)) score -= 80;
  if (v.localService === false) score += 10; // network voices are usually the better ones
  return score;
}

export function pickVoice<T extends { name: string; lang: string; localService?: boolean }>(voices: T[], lang: string, preferred = "") {
  const named = voices.find((v) => v.name === preferred && v.lang.startsWith(lang.slice(0, 2)));
  if (named) return named;
  return voices.filter((v) => v.lang.replace("_", "-").startsWith(lang.slice(0, 2)))
    .sort((a, b) => voiceScore(b, lang) - voiceScore(a, lang)).find((v) => voiceScore(v, lang) > -50);
}

/** Dynamic human-like prosody combining personality style, emotional tone, user mood, and natural cadence variation. */
export function prosody(
  text: string,
  index: number,
  baseRate: number,
  basePitch: number,
  behaviour?: ClassicBehaviourId,
  userMood: UserMood = "neutral",
) {
  const profile = behaviour ? BEHAVIOUR_VOICE[behaviour] : null;
  const expr = profile?.expressiveness ?? 1.0;
  const wobble = Math.sin(index * 2.399 + text.length) * 0.035 * expr;
  let rate = baseRate * (profile?.rateScale ?? 1.0) * (1 + wobble);
  let pitch = (basePitch + (profile?.pitchOffset ?? 0)) * (1 - wobble / 2);

  const tone = analyzeUtterance(text, userMood);
  if (tone === "question") {
    pitch *= 1 + 0.09 * expr;
    rate *= 1 + 0.02 * expr;
  } else if (tone === "excited") {
    rate *= 1 + 0.05 * expr;
    pitch *= 1 + 0.06 * expr;
  } else if (tone === "playful") {
    rate *= 1 + 0.04 * expr;
    pitch *= 1 + 0.07 * expr;
  } else if (tone === "reassuring") {
    rate *= 1 - 0.05 * expr;
    pitch *= 1 - 0.03 * expr;
  } else if (tone === "explanatory") {
    rate *= 0.98;
  } else if (tone === "affirmation") {
    pitch *= 1 + 0.02 * expr;
  }

  if (text.length > 130) rate *= 0.98;
  return { rate: Math.min(2, Math.max(0.5, rate)), pitch: Math.min(2, Math.max(0, pitch)), tone };
}

type Listener = (speaking: boolean, paused: boolean) => void;
const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

class Speaker {
  private token = 0;
  private audio: HTMLAudioElement | null = null;
  private listeners = new Set<Listener>();
  private queue: Chunk[] = [];
  private drainer: Promise<void> | null = null;
  private streaming = false;
  private fed = 0;
  private count = 0;
  private seen = new Set<string>();
  private prefetched = new Map<string, Promise<Blob>>();
  private preloadedAudio = new Map<string, { audio: HTMLAudioElement; url: string }>();
  private activeBehaviour: ClassicBehaviourId | undefined;
  private activeMood: UserMood = "neutral";
  speaking = false;
  paused = false;
  /** Incremented on real speech progress, used to drive the waveform. */
  pulse = 0;
  onError: (message: string) => void = () => {};

  subscribe(fn: Listener) { this.listeners.add(fn); return () => { this.listeners.delete(fn); }; }
  private set(speaking: boolean, paused = false) { this.speaking = speaking; this.paused = paused; this.listeners.forEach((f) => f(speaking, paused)); }

  stop() {
    this.token++;
    this.queue = [];
    this.streaming = false;
    this.fed = 0;
    this.count = 0;
    this.seen.clear();
    this.prefetched.clear();
    for (const entry of this.preloadedAudio.values()) URL.revokeObjectURL(entry.url);
    this.preloadedAudio.clear();
    this.audio?.pause();
    this.audio = null;
    if (typeof speechSynthesis !== "undefined") speechSynthesis.cancel();
    this.set(false);
  }
  pause() { this.audio ? this.audio.pause() : speechSynthesis.pause(); this.set(true, true); }
  resume() { this.audio ? void this.audio.play() : speechSynthesis.resume(); this.set(true, false); }

  /** Speak sentences while the reply is still streaming in. */
  feed(full: string, final: boolean, persona: Persona, s: Settings, userText = "") {
    if (!this.streaming) {
      this.stop();
      this.streaming = true;
      this.activeMood = detectUserMood(userText);
    }
    const cut = cutPoint(full.slice(this.fed), final, full.slice(0, this.fed));
    if (cut > 0) {
      const part = toSpoken(full.slice(this.fed, this.fed + cut));
      this.fed += cut;
      if (part && !this.seen.has(part)) {
        this.seen.add(part);
        this.enqueue(part, persona, s, undefined, this.activeMood);
      }
    }
    if (final) this.streaming = false;
  }
  /** True if this speaker already voiced (or is voicing) the streamed reply. */
  get streamed() { return this.fed > 0; }

  /** Speak a whole text and resolve when it has finished (or was stopped). */
  async speak(text: string, persona: Persona, s: Settings, overrideBehaviour?: ClassicBehaviourId, userText = "") {
    this.stop();
    const clean = toSpoken(text);
    if (!clean) return;
    this.activeMood = detectUserMood(userText);
    this.enqueue(clean, persona, s, overrideBehaviour, this.activeMood);
    await this.drainer;
  }

  private enqueue(text: string, persona: Persona, s: Settings, overrideBehaviour?: ClassicBehaviourId, mood: UserMood = "neutral") {
    this.activeBehaviour = persona === "1.0" ? (overrideBehaviour ?? s.classic_behaviour) : undefined;
    this.queue.push(...chunks(text, s.voice_engine, mood));
    this.drainer ??= this.drain(persona, s);
  }

  private async drain(persona: Persona, s: Settings) {
    const mine = this.token;
    const beh = persona === "1.0" ? (this.activeBehaviour ?? s.classic_behaviour) : undefined;
    const pauseScale = beh ? BEHAVIOUR_VOICE[beh].pauseScale : 1.0;
    this.set(true);
    try {
      while (this.queue.length && mine === this.token) {
        const item = this.queue.shift()!;
        if (s.voice_engine === "server") await this.server(item, this.queue[0], persona, s, mine, beh);
        else await this.browser(item, persona, s, mine, beh);
        const gap = Math.round(item.pause * pauseScale);
        if (mine === this.token && this.queue.length && gap >= 40) await wait(gap);
      }
    } catch (e) {
      if (mine === this.token) this.onError(e instanceof Error ? e.message : "Speech playback failed.");
    } finally {
      if (mine === this.token) { this.queue = []; this.drainer = null; this.set(false); }
      else this.drainer = null;
    }
  }

  private cacheKey(item: Chunk, persona: Persona, beh?: ClassicBehaviourId) {
    return `${persona}:${beh ?? ""}:${item.tone}:${this.activeMood}:${item.text}`;
  }

  private fetchAudio(item: Chunk, persona: Persona, s: Settings, beh?: ClassicBehaviourId): Promise<Blob> {
    const key = this.cacheKey(item, persona, beh);
    let p = this.prefetched.get(key);
    if (!p) {
      p = fetch("/api/voice/speech", { method: "POST", headers: { "X-Chitti": "1", "Content-Type": "application/json" },
        body: JSON.stringify({
          text: item.text.slice(0, 4096),
          persona,
          speed: s.personas[persona].rate,
          ...(persona === "1.0" ? { behaviour: beh ?? s.classic_behaviour, tone: item.tone, user_mood: this.activeMood } : {}),
        }) })
        .then(async (res) => {
          if (!res.ok) throw new Error((await res.json().catch(() => null))?.detail ?? "Speech service failed.");
          return res.blob();
        });
      this.prefetched.set(key, p);
    }
    return p;
  }

  private async prepareAudio(item: Chunk, persona: Persona, s: Settings, beh?: ClassicBehaviourId) {
    const key = this.cacheKey(item, persona, beh);
    const ready = this.preloadedAudio.get(key);
    if (ready) {
      this.preloadedAudio.delete(key);
      return ready;
    }
    const blob = await this.fetchAudio(item, persona, s, beh);
    this.prefetched.delete(key);
    const url = URL.createObjectURL(blob);
    const audio = new Audio(url);
    audio.preload = "auto";
    return { audio, url };
  }

  private async server(item: Chunk, next: Chunk | undefined, persona: Persona, s: Settings, mine: number, beh?: ClassicBehaviourId) {
    const current = this.prepareAudio(item, persona, s, beh);
    if (next) {
      const nextKey = this.cacheKey(next, persona, beh);
      void this.prepareAudio(next, persona, s, beh)
        .then((prepared) => { if (mine === this.token) this.preloadedAudio.set(nextKey, prepared); else URL.revokeObjectURL(prepared.url); })
        .catch(() => {});
    }
    const { audio, url } = await current;
    if (mine !== this.token) { URL.revokeObjectURL(url); return; }
    this.audio = audio;
    audio.volume = s.volume;
    audio.ontimeupdate = () => { this.pulse++; };
    try {
      await new Promise<void>((resolve, reject) => {
        audio.onended = () => resolve();
        audio.onerror = () => reject(new Error("Could not play audio on this device."));
        const off = this.subscribe((speaking) => { if (!speaking) { off(); resolve(); } });
        audio.play().catch(() => reject(new Error("The browser blocked audio playback. Tap the speaker button to play.")));
      });
    } finally { URL.revokeObjectURL(url); }
  }

  private async browser(item: Chunk, persona: Persona, s: Settings, mine: number, beh?: ClassicBehaviourId) {
    if (typeof speechSynthesis === "undefined") throw new Error("This browser has no speech synthesis.");
    const cfg = s.personas[persona];
    const lang = detectLanguage(item.text, s.language);
    const voices = speechSynthesis.getVoices();
    const voice = pickVoice(voices, lang, cfg.voice_name);
    if (voices.length && !voice) throw new Error(`No ${lang} voice is installed on this device.`);
    const { rate, pitch } = persona === "1.0"
      ? prosody(item.text, this.count++, cfg.rate, cfg.pitch, beh, this.activeMood)
      : prosody(item.text, this.count++, cfg.rate, cfg.pitch);
    await new Promise<void>((resolve, reject) => {
      if (mine !== this.token) return resolve();
      const u = new SpeechSynthesisUtterance(item.text);
      u.lang = lang;
      if (voice) u.voice = voice;
      u.rate = rate; u.pitch = pitch; u.volume = s.volume;
      u.onboundary = () => { this.pulse++; };
      u.onend = () => resolve();
      u.onerror = (e) => (["interrupted", "canceled"].includes(e.error) ? resolve() : reject(new Error(`Speech failed: ${e.error}`)));
      speechSynthesis.speak(u);
    });
  }
}

/** How much of `raw` is ready to speak: whole sentences only, and never the inside of a code block. */
export function cutPoint(raw: string, final: boolean, before = ""): number {
  const fences = (before.match(/```/g) ?? []).length;
  if (final) return raw.length;
  let inCode = fences % 2 === 1, cut = 0;
  for (const m of raw.matchAll(/```|[.!?।]\s|\n\n/g)) {
    const at = m.index! + m[0].length;
    if (m[0] === "```") inCode = !inCode;
    else if (!inCode) cut = at;
  }
  return cut;
}

export const speaker = new Speaker();

export interface Recording { stop: () => void }

const MIC_ERRORS: Record<string, string> = {
  NotAllowedError: "Microphone permission was denied. Allow it in your browser's site settings.",
  NotFoundError: "No microphone was found.",
  NotReadableError: "The microphone is being used by another application.",
};

/**
 * Listens through the microphone. The browser engine transcribes live; the server engine records and uploads.
 * With `hands` set, listening ends by itself after the speaker stops talking, and silence is reported quietly.
 */
export async function listen(s: Settings, on: {
  partial: (t: string) => void; final: (t: string) => void; level: (n: number) => void;
  error: (m: string) => void; end: () => void; silence?: () => void;
}, hands = false): Promise<Recording> {
  speaker.stop(); // talking over Chitti interrupts it
  let stream: MediaStream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
  } catch (e) {
    throw new Error(MIC_ERRORS[(e as DOMException).name] ?? "Could not access the microphone (HTTPS or localhost is required).");
  }
  const ctx = new AudioContext();
  const analyser = ctx.createAnalyser();
  analyser.fftSize = 256;
  ctx.createMediaStreamSource(stream).connect(analyser);
  const data = new Uint8Array(analyser.fftSize);
  let heardVoice = false, quietSince = Date.now(), stopNow: () => void = () => {};
  const startedAt = Date.now();
  const timer = setInterval(() => {
    analyser.getByteTimeDomainData(data);
    const level = Math.min(1, Math.sqrt(data.reduce((a, v) => a + ((v - 128) / 128) ** 2, 0) / data.length) * 4);
    on.level(level);
    if (level > 0.12) { heardVoice = true; quietSince = Date.now(); }
    // Server engine has no built-in end-of-speech detection, so stop after a natural pause.
    if (hands && s.voice_engine === "server" && ((heardVoice && Date.now() - quietSince > 1300) || Date.now() - startedAt > 9000 && !heardVoice)) stopNow();
  }, 60);
  let closed = false;
  const cleanup = () => {
    if (closed) return;
    closed = true;
    clearInterval(timer);
    stream.getTracks().forEach((t) => t.stop());
    void ctx.close();
    on.level(0);
    on.end();
  };

  if (s.voice_engine === "server") {
    const rec = new MediaRecorder(stream);
    const parts: Blob[] = [];
    rec.ondataavailable = (e) => parts.push(e.data);
    rec.onstop = async () => {
      const spoke = heardVoice;
      cleanup();
      if (hands && !spoke) return on.silence?.();
      const form = new FormData();
      const ext = rec.mimeType.includes("mp4") ? "m4a" : "webm";
      form.append("file", new Blob(parts, { type: rec.mimeType }), `speech.${ext}`);
      form.append("language", s.language);
      const res = await fetch("/api/voice/transcribe", { method: "POST", headers: { "X-Chitti": "1" }, body: form }).catch(() => null);
      const body = await res?.json().catch(() => null);
      res?.ok ? on.final(body.text) : on.error(body?.detail ?? "Transcription failed.");
    };
    stopNow = () => rec.state !== "inactive" && rec.stop();
    rec.start();
    return { stop: stopNow };
  }

  const Ctor = (window as any).SpeechRecognition ?? (window as any).webkitSpeechRecognition;
  if (!Ctor) { cleanup(); throw new Error("This browser has no speech recognition. Use Chrome or Edge, or choose server voice in Settings."); }
  const r = new Ctor();
  r.lang = s.language === "auto" ? navigator.language : s.language; // browser engine cannot auto-detect
  r.interimResults = true;
  let heard = "", quiet = false;
  r.onresult = (e: any) => { heard = Array.from(e.results as ArrayLike<any>).map((x) => x[0].transcript).join(""); on.partial(heard); };
  r.onerror = (e: any) => {
    if (e.error === "aborted") return;
    if (e.error === "no-speech") { quiet = true; return hands ? undefined : on.error("I did not hear anything."); }
    on.error(`Speech recognition failed: ${e.error}`);
  };
  r.onend = () => { cleanup(); if (heard.trim()) on.final(heard.trim()); else if (hands && quiet) on.silence?.(); else if (hands) on.silence?.(); };
  r.start();
  stopNow = () => r.stop();
  return { stop: stopNow };
}
