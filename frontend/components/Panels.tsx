"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { useInstall } from "@/lib/install";
import { LANGUAGES, speaker } from "@/lib/speech";
import type { ClassicBehaviourId, ClassicBehaviourMeta, Persona, PersonaSettings, Settings } from "@/lib/types";
import Icon from "./Icon";

function useList<T>(path: string) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(() => api<T>(path).then(setData).catch((e) => setError(e.message)), [path]);
  useEffect(() => { void load(); }, [load]);
  const act = (p: Promise<unknown>) => p.then(() => { setError(""); return load(); }).catch((e) => setError(e.message));
  return { data, error, load, act };
}

const Err = ({ text }: { text: string }) => (text ? <p className="error" role="alert">{text}</p> : null);

interface Memory { id: string; content: string; category: string; status: string; sensitive: boolean }

export function MemoryPanel() {
  const { data, error, act } = useList<Memory[]>("/memories");
  const [draft, setDraft] = useState({ content: "", category: "general", sensitive: false });
  const save = (m: Omit<Memory, "status" | "id"> & { id?: string }) => {
    const consent = !m.sensitive || confirm("This is marked sensitive. Store it in Chitti's memory?");
    if (consent) void act(api(m.id ? `/memories/${m.id}` : "/memories", m.id ? "PUT" : "POST", { ...m, consent }));
  };
  return (
    <section>
      <h2>Memory</h2>
      <p className="muted">Shared by both personalities. Proposed items are not used until you approve them.</p>
      <form className="stack" onSubmit={(e) => { e.preventDefault(); save(draft); setDraft({ content: "", category: "general", sensitive: false }); }}>
        <textarea required maxLength={1000} placeholder="Something Chitti should remember" value={draft.content} onChange={(e) => setDraft({ ...draft, content: e.target.value })} />
        <div className="row">
          <select value={draft.category} onChange={(e) => setDraft({ ...draft, category: e.target.value })} aria-label="Category">
            {["general", "preference", "goal", "project", "learning"].map((c) => <option key={c}>{c}</option>)}
          </select>
          <label><input type="checkbox" checked={draft.sensitive} onChange={(e) => setDraft({ ...draft, sensitive: e.target.checked })} /> sensitive</label>
          <button className="btn">Save</button>
        </div>
      </form>
      <Err text={error} />
      <ul className="list">
        {data?.map((m) => (
          <li key={m.id}>
            <p>{m.content}</p>
            <small>{m.category}{m.sensitive ? " · sensitive" : ""}{m.status === "pending" ? " · waiting for approval" : ""}</small>
            <div className="row">
              {m.status === "pending" && <button className="btn" onClick={() => act(api(`/memories/${m.id}/approve`, "POST"))}>Approve</button>}
              <button className="btn ghost" onClick={() => { const content = prompt("Correct this memory", m.content); if (content) save({ ...m, content }); }}>Edit</button>
              <button className="btn ghost" onClick={() => act(api(`/memories/${m.id}`, "DELETE"))}>Delete</button>
            </div>
          </li>
        ))}
        {data?.length === 0 && <li className="muted">Nothing saved yet.</li>}
      </ul>
    </section>
  );
}

interface Doc { id: string; name: string; size: number; status: string; error: string }

export function upload(file: File, progress: (pct: number) => void): Promise<Doc> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/documents");
    xhr.setRequestHeader("X-Chitti", "1");
    xhr.upload.onprogress = (e) => e.lengthComputable && progress(Math.round((e.loaded / e.total) * 100));
    xhr.onerror = () => reject(new Error("Network error during upload."));
    xhr.onload = () => {
      let body: any = null;
      try { body = JSON.parse(xhr.responseText); } catch { /* non-JSON proxy error */ }
      if (xhr.status !== 200) reject(new Error(body?.detail ?? `Upload failed (${xhr.status}).`));
      else resolve(body);
    };
    const form = new FormData();
    form.append("file", file);
    xhr.send(form);
  });
}

export function FilesPanel({ selected, toggle }: { selected: string[]; toggle: (id: string) => void }) {
  const { data, error, act, load } = useList<Doc[]>("/documents");
  const [progress, setProgress] = useState("");
  const [failure, setFailure] = useState("");
  const watching = useRef(new Set<string>());
  const busy = data?.some((d) => d.status === "processing");
  // Indexing runs in the background; poll until every file is ready or failed.
  useEffect(() => {
    if (!busy) return;
    const t = setInterval(load, 1500);
    return () => clearInterval(t);
  }, [busy, load]);
  useEffect(() => {
    for (const d of data ?? []) {
      if (!watching.current.has(d.id) || d.status === "processing") continue;
      watching.current.delete(d.id);
      if (d.status === "ready") toggle(d.id);
      else setFailure(`${d.name}: ${d.error || "processing failed"}`);
    }
  }, [data, toggle]);
  const add = async (file?: File) => {
    if (!file) return;
    setFailure("");
    try {
      const doc = await upload(file, (p) => setProgress(p < 100 ? `Uploading ${p}%` : "Uploaded. Extracting and indexing…"));
      watching.current.add(doc.id);
    } catch (e) { setFailure((e as Error).message); }
    setProgress("");
    void load();
  };
  return (
    <section>
      <h2>Files</h2>
      <p className="muted">PDF, DOCX, DOC, TXT, CSV, XLSX, JSON, images and audio. Ticked files are attached to your next message.</p>
      <input type="file" aria-label="Upload a file" accept=".pdf,.docx,.doc,.txt,.md,.csv,.json,.xlsx,.png,.jpg,.jpeg,.webp,.mp3,.wav,.m4a,.webm,.ogg" onChange={(e) => { void add(e.target.files?.[0]); e.target.value = ""; }} />
      {progress && <p role="status">{progress}</p>}
      <Err text={failure || error} />
      <ul className="list">
        {data?.map((d) => (
          <li key={d.id}>
            <label><input type="checkbox" disabled={d.status !== "ready"} checked={selected.includes(d.id)} onChange={() => toggle(d.id)} /> {d.name}</label>
            <small>{(d.size / 1024).toFixed(0)} KB · {d.status === "processing" ? "indexing…" : d.status}{d.error && ` · ${d.error}`}</small>
            {d.name.match(/\.(mp3|wav|m4a|webm|ogg)$/i) && <audio controls preload="none" src={`/api/documents/${d.id}/audio`} />}
            <div className="row">
              <a className="btn ghost" href={`/api/documents/${d.id}/download`}>Download</a>
              <button className="btn ghost" onClick={() => confirm(`Delete ${d.name}?`) && act(api(`/documents/${d.id}`, "DELETE")).then(() => selected.includes(d.id) && toggle(d.id))}>Delete</button>
            </div>
          </li>
        ))}
        {data?.length === 0 && <li className="muted">No files yet.</li>}
      </ul>
    </section>
  );
}

interface Task { id: string; tool: string; args: Record<string, unknown>; status: string; result: string; created_at: string }
interface Note { id: string; kind: string; text: string; due_at: string | null; done: boolean }

export function TasksPanel() {
  const tasks = useList<Task[]>("/tasks");
  const notes = useList<Note[]>("/notes");
  return (
    <section>
      <h2>Tasks</h2>
      <Err text={tasks.error || notes.error} />
      <ul className="list">
        {tasks.data?.map((t) => (
          <li key={t.id}>
            <p><b>{t.tool}</b> — {t.status.replaceAll("_", " ")}</p>
            <pre className="args">{JSON.stringify(t.args, null, 1)}</pre>
            {t.status === "awaiting_confirmation" ? (
              <div className="row">
                <button className="btn" onClick={() => tasks.act(api(`/tasks/${t.id}/decision`, "POST", { approve: true }))}>Approve and run</button>
                <button className="btn ghost" onClick={() => tasks.act(api(`/tasks/${t.id}/decision`, "POST", { approve: false }))}>Cancel</button>
              </div>
            ) : <small>{t.result.slice(0, 200)}</small>}
          </li>
        ))}
        {tasks.data?.length === 0 && <li className="muted">No actions run yet.</li>}
      </ul>
      <h2>Notes and reminders</h2>
      <ul className="list">
        {notes.data?.map((n) => (
          <li key={n.id}>
            <p style={{ textDecoration: n.done ? "line-through" : undefined }}>{n.text}</p>
            <small>{n.kind}{n.due_at && ` · ${new Date(n.due_at).toLocaleString()}`}</small>
            <div className="row">
              {!n.done && <button className="btn ghost" onClick={() => notes.act(api(`/notes/${n.id}/done`, "POST"))}>Done</button>}
              <button className="btn ghost" onClick={() => notes.act(api(`/notes/${n.id}`, "DELETE"))}>Delete</button>
            </div>
          </li>
        ))}
        {notes.data?.length === 0 && <li className="muted">Ask Chitti to take a note or set a reminder.</li>}
      </ul>
    </section>
  );
}

interface Dash { provider: string; model: string; provider_connected: boolean; services: { web_search: string | null; email: boolean; server_voice: boolean };
  usage: { provider: string; model: string; input_tokens: number; output_tokens: number }[];
  recent: { id: string; title: string; persona: string }[]; counts: Record<string, number> }

export function Dashboard({ persona, compact }: { persona: Persona; compact?: boolean }) {
  const { data, error, load } = useList<Dash>(`/dashboard?persona=${persona}`);
  useEffect(() => { const t = setInterval(load, 15000); return () => clearInterval(t); }, [load]);
  if (!data) return <Err text={error} />;
  const total = data.usage.reduce((a, u) => a + u.input_tokens + u.output_tokens, 0);
  const rows: [string, string][] = [
    ["Personality", persona === "2.0" ? "Emperor" : "Classic"],
    ["Model", data.model ? `${data.provider} · ${data.model}` : "not selected"],
    ["Provider", data.provider_connected ? "key configured" : "no API key"],
    ["Web search", data.services.web_search ?? "not configured"],
    ["Tokens used", total.toLocaleString()],
    ["Memories", `${data.counts.memories} active, ${data.counts.pending_memories} pending`],
    ["Files", String(data.counts.documents)],
    ["Awaiting you", `${data.counts.waiting_tasks} task(s)`],
  ];
  return (
    <section>
      <h2>{compact ? "Telemetry" : "Dashboard"}</h2>
      <dl className="stats">{rows.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
      {!compact && <>
        <h3>Usage by model</h3>
        <ul className="list">{data.usage.map((u) => <li key={u.provider + u.model}>{u.provider} · {u.model}: {u.input_tokens} in, {u.output_tokens} out</li>)}
          {!data.usage.length && <li className="muted">No tokens used yet.</li>}</ul>
        <h3>Recent conversations</h3>
        <ul className="list">{data.recent.map((c) => <li key={c.id}>{c.persona} — {c.title}</li>)}</ul>
      </>}
    </section>
  );
}

const FALLBACK_BEHAVIOURS: ClassicBehaviourMeta[] = [
  { id: "classic_gentleman", name: "Classic Gentleman", description: "Alfred-inspired: polite, mature, warm, refined, composed and subtly humorous.", icon: "gentleman", preview_text: "Very good. Allow me to assist you—I am entirely at your service.", voice: { rate: 1.02, pitch: 1.06 } },
  { id: "friendly_companion", name: "Friendly Companion", description: "Casual, cheerful, approachable and supportive for natural everyday conversation.", icon: "smile", preview_text: "Hey! Really glad you're here—what are we working on together today?", voice: { rate: 1.06, pitch: 1.1 } },
  { id: "professional_assistant", name: "Professional Assistant", description: "Organized, intelligent, concise, respectful and focused on accuracy and productivity.", icon: "briefcase", preview_text: "Everything is organized and ready. Let us focus on your top priority.", voice: { rate: 1.05, pitch: 1.0 } },
  { id: "playful_companion", name: "Playful Companion", description: "Witty, humorous, curious and expressive with clever remarks—always respectful.", icon: "sparkles", preview_text: "Oh, an intriguing challenge already? Tell me everything—I promise only mild mischief.", voice: { rate: 1.08, pitch: 1.14 } },
  { id: "calm_mentor", name: "Calm Mentor", description: "Patient, thoughtful and encouraging—explains difficult concepts clearly without harshness.", icon: "compass", preview_text: "Take your time. Let us walk through this step by step together.", voice: { rate: 0.97, pitch: 1.02 } },
];

const BEHAVIOUR_ICONS = new Set(["gentleman", "smile", "briefcase", "sparkles", "compass"]);

interface ProviderInfo { configured: boolean; key_var: string; default_model?: string; masked?: string; base_url?: string }

const PROVIDER_LABELS: Record<string, string> = {
  gemini: "Google Gemini",
  openai: "OpenAI / Compatible",
  anthropic: "Anthropic Claude",
};

export function SettingsPanel({ settings, onChange, onLogout, onNotify }: {
  settings: Settings; onChange: (s: Settings) => void; onLogout: () => void; onNotify?: (message: string) => void;
}) {
  const providers = useList<Record<string, ProviderInfo>>("/providers");
  const [models, setModels] = useState<Record<string, string[]>>({});
  const [keyDrafts, setKeyDrafts] = useState<Record<string, string>>({});
  const [baseUrlDraft, setBaseUrlDraft] = useState("");
  const [savingKey, setSavingKey] = useState("");
  const [voices, setVoices] = useState<SpeechSynthesisVoice[]>([]);
  const [status, setStatus] = useState("");
  const inst = useInstall();
  const behaviours = settings.classic_behaviours?.length ? settings.classic_behaviours : FALLBACK_BEHAVIOURS;
  const activeBehaviour = settings.classic_behaviour || "classic_gentleman";
  useEffect(() => {
    const url = providers.data?.openai?.base_url ?? "";
    setBaseUrlDraft((prev) => prev || url);
  }, [providers.data]);
  useEffect(() => {
    if (typeof speechSynthesis === "undefined") return;
    const read = () => setVoices(speechSynthesis.getVoices());
    read();
    speechSynthesis.addEventListener?.("voiceschanged", read);
    return () => speechSynthesis.removeEventListener?.("voiceschanged", read);
  }, []);
  const save = (patch: object, message = "Saved.") => api<Settings>("/settings", "PUT", patch)
    .then((s) => { onChange(s); setStatus(message); if (message !== "Saved.") onNotify?.(message); })
    .catch((e) => setStatus(e.message));
  const saveApiKey = async (name: string) => {
    const raw = (keyDrafts[name] ?? "").trim();
    if (!raw) return;
    setSavingKey(name);
    try {
      await api("/providers/keys", "PUT", { provider: name, api_key: raw, ...(name === "openai" ? { base_url: baseUrlDraft } : {}) });
      setKeyDrafts((d) => ({ ...d, [name]: "" }));
      await providers.load();
      setModels((m) => { const next = { ...m }; delete next[name]; return next; });
      const label = PROVIDER_LABELS[name] ?? name;
      try {
        const list = await api<string[]>(`/providers/${name}/models`);
        setModels((m) => ({ ...m, [name]: list }));
        const msg = `${label} API key saved (${list.length} models ready).`;
        setStatus(msg);
        onNotify?.(msg);
      } catch (verifyErr) {
        setStatus(`${label} API key saved, but model check returned: ${(verifyErr as Error).message}`);
      }
    } catch (e) {
      setStatus((e as Error).message);
    } finally {
      setSavingKey("");
    }
  };
  const removeApiKey = async (name: string) => {
    setSavingKey(name);
    try {
      await api(`/providers/keys/${name}`, "DELETE");
      if (name === "openai") setBaseUrlDraft("");
      await providers.load();
      setModels((m) => { const next = { ...m }; delete next[name]; return next; });
      const msg = `${PROVIDER_LABELS[name] ?? name} API key removed.`;
      setStatus(msg);
      onNotify?.(msg);
    } catch (e) {
      setStatus((e as Error).message);
    } finally {
      setSavingKey("");
    }
  };
  const selectBehaviour = (id: ClassicBehaviourId) => {
    if (id === activeBehaviour) return;
    onChange({ ...settings, classic_behaviour: id });
    void save({ classic_behaviour: id }, "Classic Behaviour Updated.");
  };
  const loadModels = (name: string) => {
    if (name && !models[name]) api<string[]>(`/providers/${name}/models`).then((m) => setModels((x) => ({ ...x, [name]: m }))).catch((e) => setStatus(e.message));
  };
  const persona = (p: Persona, patch: Partial<PersonaSettings>) => {
    const next = { ...settings.personas[p], ...patch };
    onChange({ ...settings, personas: { ...settings.personas, [p]: next } });
    void save({ personas: { [p]: next } });
  };
  const toggle = (key: keyof Settings, label: string) => (
    <label key={key}><input type="checkbox" checked={Boolean(settings[key])} onChange={(e) => { onChange({ ...settings, [key]: e.target.checked }); void save({ [key]: e.target.checked }); }} /> {label}</label>
  );
  return (
    <section className="settings">
      <h2>Settings</h2>
      <p role="status" className="muted">{status}</p>
      <fieldset>
        <legend>Phone app</legend>
        {inst.installed ? <p className="muted">Installed. You are using the app.</p>
          : inst.canInstall ? <button className="btn" onClick={() => void inst.install()}>Install Chitti on this device</button>
          : inst.iosHint ? <p className="muted">On iPhone: tap the Share button in Safari, then "Add to Home Screen".</p>
          : <p className="muted">Open this page in Chrome on your phone and choose "Install app" or "Add to Home screen" from the browser menu. Installing needs a secure (https) address.</p>}
      </fieldset>
      <fieldset className="apikeys">
        <legend>API Keys</legend>
        <p className="muted">Add your AI provider API key here. Keys are saved locally in .env and never shown back in full.</p>
        {["gemini", "openai", "anthropic"].map((name) => {
          const info = providers.data?.[name];
          const label = PROVIDER_LABELS[name] ?? name;
          const draft = keyDrafts[name] ?? "";
          return (
            <div key={name} className="keyrow">
              <div className="keyhead">
                <strong>{label}</strong>
                <small className={info?.configured ? "keystatus ok" : "keystatus"}>
                  {info?.configured ? `Configured ${info.masked || ""}` : "Not set"}
                </small>
              </div>
              <div className="row">
                <input
                  type="password"
                  autoComplete="off"
                  aria-label={`${label} API key`}
                  placeholder={`Paste ${info?.key_var ?? `${name.toUpperCase()}_API_KEY`}`}
                  value={draft}
                  onChange={(e) => setKeyDrafts((d) => ({ ...d, [name]: e.target.value }))}
                />
                <button
                  type="button"
                  className="btn"
                  disabled={!draft.trim() || savingKey === name}
                  onClick={() => void saveApiKey(name)}
                >
                  {savingKey === name ? "Saving…" : "Save key"}
                </button>
                {info?.configured && (
                  <button
                    type="button"
                    className="btn ghost"
                    disabled={savingKey === name}
                    onClick={() => void removeApiKey(name)}
                  >
                    Remove
                  </button>
                )}
              </div>
              {name === "openai" && (
                <input
                  type="url"
                  aria-label="OpenAI compatible base URL"
                  placeholder="Optional custom base URL (leave blank for official OpenAI)"
                  value={baseUrlDraft}
                  onChange={(e) => setBaseUrlDraft(e.target.value)}
                />
              )}
            </div>
          );
        })}
      </fieldset>
      <fieldset className="personality">
        <legend>Personality — Chitti 1.0 Behaviour</legend>
        <p className="muted">Choose how Chitti 1.0 thinks and speaks. Chitti 2.0 remains completely independent.</p>
        <div className="behaviours" role="radiogroup" aria-label="Chitti 1.0 Behaviour">
          {behaviours.map((b) => {
            const selected = activeBehaviour === b.id;
            const iconName = (BEHAVIOUR_ICONS.has(b.icon) ? b.icon : "gentleman") as "gentleman" | "smile" | "briefcase" | "sparkles" | "compass";
            return (
              <div key={b.id} className={`bcard ${selected ? "selected" : ""}`}>
                <button
                  type="button"
                  role="radio"
                  aria-checked={selected}
                  className="bselect"
                  onClick={() => selectBehaviour(b.id)}
                >
                  <span className="bicon" aria-hidden><Icon name={iconName} size={18} /></span>
                  <span className="binfo">
                    <strong>{b.name}</strong>
                    <small>{b.description}</small>
                  </span>
                  {selected && <span className="bbadge"><Icon name="check" size={14} /> Active</span>}
                </button>
                <button
                  type="button"
                  className="btn ghost bpreview"
                  aria-label={`Preview ${b.name}`}
                  onClick={() => void speaker.speak(b.preview_text, "1.0", settings, b.id)}
                >
                  <Icon name="play" size={14} /> Preview
                </button>
              </div>
            );
          })}
        </div>
      </fieldset>
      {(["1.0", "2.0"] as Persona[]).map((p) => {
        const c = settings.personas[p];
        return (
          <fieldset key={p}>
            <legend>{p === "2.0" ? "Emperor" : "Classic"}</legend>
            <label>AI provider
              <select value={c.provider} onChange={(e) => persona(p, { provider: e.target.value, model: "" })}>
                {Object.entries(providers.data ?? {}).map(([n, v]) => <option key={n} value={n}>{n}{v.configured ? "" : ` (set ${v.key_var})`}</option>)}
              </select>
            </label>
            <label>Model
              <input list={`models-${p}`} defaultValue={c.model} key={c.provider + c.model} placeholder="Click to list models" onFocus={() => loadModels(c.provider)} onBlur={(e) => e.target.value !== c.model && persona(p, { model: e.target.value.trim() })} />
              <datalist id={`models-${p}`}>{models[c.provider]?.map((m) => <option key={m} value={m} />)}</datalist>
            </label>
            <label>Temperature (blank = provider default)
              <input type="number" min={0} max={2} step={0.1} defaultValue={c.temperature ?? ""} onBlur={(e) => persona(p, { temperature: e.target.value === "" ? null : Number(e.target.value) })} />
            </label>
            <label>Max reply tokens
              <input type="number" min={64} max={64000} defaultValue={c.max_tokens} onBlur={(e) => persona(p, { max_tokens: Number(e.target.value) || 4096 })} />
            </label>
            <label>Fallback provider
              <select value={c.fallback_provider} onChange={(e) => persona(p, { fallback_provider: e.target.value, fallback_model: "" })}>
                <option value="">none</option><option>openai</option><option>anthropic</option><option>gemini</option>
              </select>
            </label>
            {c.fallback_provider && <label>Fallback model
              <input list={`fb-${p}`} defaultValue={c.fallback_model} onFocus={() => loadModels(c.fallback_provider)} onBlur={(e) => persona(p, { fallback_model: e.target.value.trim() })} />
              <datalist id={`fb-${p}`}>{models[c.fallback_provider]?.map((m) => <option key={m} value={m} />)}</datalist>
            </label>}
            <label>Device voice (automatic picks the most natural one installed)
              <select value={c.voice_name} onChange={(e) => persona(p, { voice_name: e.target.value })}>
                <option value="">automatic</option>{voices.map((v) => <option key={v.name} value={v.name}>{v.name} ({v.lang})</option>)}
              </select>
            </label>
            <button type="button" className="btn ghost" onClick={() => void speaker.speak(p === "2.0" ? "Kneel, or at least sit up straight. I have things to explain." : (behaviours.find((b) => b.id === activeBehaviour)?.preview_text ?? "Very good. Allow me to assist you—I am entirely at your service."), p, settings)}>Hear this voice</button>
            <label>Speed {c.rate}<input type="range" min={0.5} max={2} step={0.05} value={c.rate} onChange={(e) => persona(p, { rate: Number(e.target.value) })} /></label>
            <label>Pitch {c.pitch}<input type="range" min={0} max={2} step={0.05} value={c.pitch} onChange={(e) => persona(p, { pitch: Number(e.target.value) })} /></label>
          </fieldset>
        );
      })}
      <fieldset>
        <legend>Voice</legend>
        <label>Language<select value={settings.language} onChange={(e) => save({ language: e.target.value })}>{LANGUAGES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
        <label>Engine<select value={settings.voice_engine} onChange={(e) => save({ voice_engine: e.target.value })}><option value="browser">This browser</option><option value="server">Server (needs OpenAI key; auto language)</option></select></label>
        <label>Volume<input type="range" min={0} max={1} step={0.05} defaultValue={settings.volume} onPointerUp={(e) => save({ volume: Number(e.currentTarget.value) })} onKeyUp={(e) => save({ volume: Number(e.currentTarget.value) })} /></label>
        {toggle("autoplay", "Speak replies automatically")}
      </fieldset>
      <fieldset>
        <legend>Privacy and behaviour</legend>
        {toggle("memory_enabled", "Use long-term memory")}
        {toggle("memory_auto_save", "Save non-sensitive memories without asking")}
        {toggle("web_enabled", "Allow web access")}
        {toggle("cinematic", "Cinematic activation")}
        {toggle("reduced_motion", "Reduce motion")}
        <label>Delete my uploaded files automatically after (days, 0 = keep)
          <input type="number" min={0} max={3650} defaultValue={settings.file_retention_days} onBlur={(e) => save({ file_retention_days: Number(e.target.value) || 0 })} />
        </label>
        <label>Transition seconds<input type="number" min={1.5} max={8} step={0.5} defaultValue={settings.transition_seconds} onBlur={(e) => save({ transition_seconds: Number(e.target.value) })} /></label>
      </fieldset>
      <div className="row">
        <a className="btn ghost" href="/api/account/export" download="chitti-export.json">Export my data</a>
        <button className="btn ghost" onClick={() => api("/auth/logout", "POST").then(onLogout)}>Sign out</button>
        <button className="btn danger" onClick={() => { const password = prompt("Permanently delete your account and all data. Enter your password:"); if (password) api("/account/delete", "POST", { password }).then(onLogout).catch((e) => setStatus(e.message)); }}>Delete account</button>
      </div>
    </section>
  );
}


interface CalEvent { id: string; title: string; location: string; starts_at: string; ends_at: string }

export function CalendarPanel() {
  const { data, error, act } = useList<CalEvent[]>("/calendar");
  const [form, setForm] = useState({ title: "", start: "", end: "", location: "" });
  const iso = (local: string) => (local ? new Date(local).toISOString() : "");
  const add = (e: React.FormEvent) => {
    e.preventDefault();
    void act(api("/calendar", "POST", { title: form.title, starts_at: iso(form.start), ends_at: iso(form.end), location: form.location }))
      .then(() => setForm({ title: "", start: "", end: "", location: "" }));
  };
  return (
    <section>
      <h2>Calendar</h2>
      <p className="muted">Chitti's own calendar. Export it to Google, Apple or Outlook, or connect Google in the Connect panel.</p>
      <form className="stack" onSubmit={add}>
        <input required maxLength={200} placeholder="Title" aria-label="Event title" value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} />
        <label>Starts<input required type="datetime-local" value={form.start} onChange={(e) => setForm({ ...form, start: e.target.value })} /></label>
        <label>Ends (optional)<input type="datetime-local" value={form.end} onChange={(e) => setForm({ ...form, end: e.target.value })} /></label>
        <input maxLength={200} placeholder="Location (optional)" aria-label="Location" value={form.location} onChange={(e) => setForm({ ...form, location: e.target.value })} />
        <div className="row"><button className="btn">Add event</button><a className="btn ghost" href="/api/calendar.ics" download="chitti.ics">Export .ics</a></div>
      </form>
      <Err text={error} />
      <ul className="list">
        {data?.map((ev) => (
          <li key={ev.id}>
            <p>{ev.title}</p>
            <small>{new Date(ev.starts_at).toLocaleString()} – {new Date(ev.ends_at).toLocaleTimeString()}{ev.location && ` · ${ev.location}`}</small>
            <button className="btn ghost" onClick={() => act(api(`/calendar/${ev.id}`, "DELETE"))}>Delete</button>
          </li>
        ))}
        {data?.length === 0 && <li className="muted">No events. Ask Chitti to schedule one, or add it above.</li>}
      </ul>
    </section>
  );
}

interface Conn { google: { configured: boolean; connected: boolean }; email_send: boolean; email_read: boolean }

function b64ToBytes(b64: string) {
  const pad = "=".repeat((4 - (b64.length % 4)) % 4);
  const raw = atob((b64 + pad).replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}

export function ConnectPanel() {
  const { data, error, act } = useList<Conn>("/connections");
  const [note, setNote] = useState("");
  const connect = () => api<{ url: string }>("/connections/google/start", "POST").then((r) => { window.location.href = r.url; }).catch((e) => setNote(e.message));
  const enablePush = async () => {
    try {
      if (!("serviceWorker" in navigator) || !("PushManager" in window)) throw new Error("This browser does not support push notifications.");
      const { key } = await api<{ key: string | null }>("/push/key");
      if (!key) throw new Error("Push is not configured on the server (VAPID_PUBLIC_KEY / VAPID_PRIVATE_KEY).");
      if ((await Notification.requestPermission()) !== "granted") throw new Error("Notification permission was not granted.");
      const reg = await navigator.serviceWorker.register("/sw.js");
      await navigator.serviceWorker.ready;
      const sub = (await reg.pushManager.getSubscription()) ?? await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64ToBytes(key) });
      await api("/push/subscribe", "POST", sub.toJSON());
      setNote("Push reminders are on for this device.");
    } catch (e) { setNote((e as Error).message); }
  };
  const Row = ({ label, ok, hint }: { label: string; ok: boolean; hint: string }) => (
    <li><p>{label}: <b>{ok ? "available" : "not available"}</b></p>{!ok && <small>{hint}</small>}</li>
  );
  return (
    <section>
      <h2>Connect</h2>
      <Err text={error} />
      {data && (
        <ul className="list">
          <li>
            <p>Google Calendar: <b>{data.google.connected ? "connected" : data.google.configured ? "not connected" : "not configured"}</b></p>
            {!data.google.configured && <small>Server needs GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, APP_URL and SECRET_KEY.</small>}
            <div className="row">
              {data.google.configured && !data.google.connected && <button className="btn" onClick={connect}>Connect Google</button>}
              {data.google.connected && <button className="btn ghost" onClick={() => act(api("/connections/google", "DELETE"))}>Disconnect</button>}
            </div>
          </li>
          <Row label="Sending email" ok={data.email_send} hint="Needs SMTP_HOST, SMTP_FROM and your address in EMAIL_ALLOWED_USERS." />
          <Row label="Reading email" ok={data.email_read} hint="Needs IMAP_HOST and your address in EMAIL_ALLOWED_USERS." />
          <li><p>Reminders while the app is closed</p><button className="btn" onClick={enablePush}>Enable on this device</button></li>
        </ul>
      )}
      {note && <p role="status">{note}</p>}
    </section>
  );
}
