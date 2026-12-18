"use client";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { groupConversations } from "@/lib/group";
import { useInstall } from "@/lib/install";
import { listen, type Recording, speaker } from "@/lib/speech";
import type { Conversation, CoreState, Message, Persona, Settings } from "@/lib/types";
import { useChat } from "@/lib/useChat";
import Auth from "./Auth";
import Core from "./Core";
import Icon from "./Icon";
import Markdown from "./Markdown";
import { CalendarPanel, ConnectPanel, Dashboard, FilesPanel, MemoryPanel, SettingsPanel, TasksPanel } from "./Panels";
import Transition from "./Transition";
import Waveform from "./Waveform";

type Panel = "" | "dashboard" | "memory" | "files" | "tasks" | "calendar" | "connect" | "settings";

const SUGGESTIONS: Record<Persona, string[]> = {
  "1.0": ["Explain something to me simply", "Help me debug my code", "Plan my study week", "Summarize a document for me"],
  "2.0": ["Give me a problem worth conquering", "Challenge my idea", "Research something thoroughly", "Plan my campaign"],
};

export default function App() {
  const [auth, setAuth] = useState<"loading" | "in" | "out">("loading");
  const [settings, setSettings] = useState<Settings | null>(null);
  const load = useCallback(() => api<Settings>("/settings").then((s) => { setSettings(s); setAuth("in"); })
    .catch(() => setAuth("out")), []);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => { if (process.env.NODE_ENV === "production" && "serviceWorker" in navigator) void navigator.serviceWorker.register("/sw.js").catch(() => {}); }, []);
  if (auth === "loading") return <main className="auth"><p>Starting Chitti…</p></main>;
  if (auth === "out" || !settings) return <Auth onDone={load} />;
  return <Workspace settings={settings} setSettings={setSettings} onLogout={() => { speaker.stop(); setSettings(null); setAuth("out"); }} />;
}

function Workspace({ settings, setSettings, onLogout }: { settings: Settings; setSettings: (s: Settings) => void; onLogout: () => void }) {
  const [persona, setPersona] = useState<Persona>("1.0");
  const [transition, setTransition] = useState<Persona | null>(null);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [active, setActive] = useState<Record<Persona, string | null>>({ "1.0": null, "2.0": null });
  const [messages, setMessages] = useState<Record<string, Message[]>>({});
  const [query, setQuery] = useState("");
  const [archived, setArchived] = useState(false);
  const [panel, setPanel] = useState<Panel>("");
  const [drawer, setDrawer] = useState(false);
  const [input, setInput] = useState("");
  const [editing, setEditing] = useState<string | null>(null);
  const [attached, setAttached] = useState<string[]>([]);
  const [recording, setRecording] = useState(false);
  const [voiceMode, setVoiceMode] = useState(false);
  const [heard, setHeard] = useState("");
  const [pending, setPending] = useState(false);
  const [speech, setSpeech] = useState({ speaking: false, paused: false });
  const [toast, setToast] = useState("");
  const recorder = useRef<Recording | null>(null);
  const level = useRef(0);
  const silent = useRef(0);
  const [micLevel, setMicLevel] = useState(0);
  const bottom = useRef<HTMLDivElement>(null);
  const install = useInstall();
  const systemReduced = useReducedMotion();
  const reduced = settings.reduced_motion || Boolean(systemReduced);
  const cid = active[persona];
  const speaksAloud = settings.autoplay || voiceMode;
  const live = useRef({ persona, active, settings, speaksAloud, voiceMode });
  live.current = { persona, active, settings, speaksAloud, voiceMode };

  const refreshList = useCallback(() => {
    api<Conversation[]>(`/conversations?persona=${persona}&q=${encodeURIComponent(query)}&archived=${archived}`)
      .then(setConversations).catch((e) => setToast(e.message));
  }, [persona, query, archived]);
  useEffect(refreshList, [refreshList]);

  const loadMessages = useCallback((id: string) => api<Message[]>(`/conversations/${id}/messages`)
    .then((m) => setMessages((all) => ({ ...all, [id]: m }))).catch((e) => setToast(e.message)), []);
  useEffect(() => { if (cid) void loadMessages(cid); }, [cid, loadMessages]);

  const { runs, send, stop } = useChat((id, message) => {
    void loadMessages(id);
    refreshList();
    const { persona: p, active: a, settings: s, speaksAloud: aloud } = live.current;
    const lastUser = (messages[id] ?? []).findLast((m) => m.role === "user")?.content ?? "";
    if (message && aloud && a[p] === id) speaker.feed(message.content, true, p, s, lastUser);
  });
  const run = cid ? runs[cid] : undefined;
  const busy = Boolean(run && run.state !== "ERROR" && run.state !== "COMPLETED");
  const shown = cid ? messages[cid] ?? [] : [];
  const lastUserText = shown.findLast((m) => m.role === "user")?.content ?? "";

  // Speak sentences as they arrive, so Chitti starts talking before the reply is finished.
  useEffect(() => {
    if (cid && run?.text && speaksAloud && !recording) speaker.feed(run.text, false, persona, settings, lastUserText);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [run?.text]);
  useEffect(() => {
    const p = new URLSearchParams(window.location.search).get("connected");
    if (p) { setToast(p === "google" ? "Google Calendar connected." : "Google connection failed."); setPanel("connect"); window.history.replaceState({}, "", "/"); }
  }, []);
  useEffect(() => speaker.subscribe((speaking, paused) => setSpeech({ speaking, paused })), []);
  useEffect(() => { speaker.onError = setToast; }, []);
  useEffect(() => { bottom.current?.scrollIntoView({ block: "end" }); }, [shown.length, run?.text]);
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") { speaker.stop(); setDrawer(false); } };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, []);
  // Reminders alert while the app is open.
  useEffect(() => {
    const seen = new Set<string>();
    const check = () => api<{ id: string; text: string; due_at: string | null; done: boolean }[]>("/notes").then((notes) => {
      const due = notes.find((n) => !n.done && n.due_at && new Date(n.due_at) <= new Date() && !seen.has(n.id));
      if (due) { seen.add(due.id); setToast(`Reminder: ${due.text}`); }
    }).catch(() => {});
    void check();
    const t = setInterval(check, 30000);
    return () => clearInterval(t);
  }, []);

  const state: CoreState = recording ? "LISTENING" : run?.state === "ERROR" ? "ERROR" : busy ? run!.state
    : speech.speaking && !speech.paused ? "SPEAKING" : "IDLE";

  const ensureConversation = async () => {
    if (cid) return cid;
    const c = await api<Conversation>("/conversations", "POST", { persona });
    setActive((a) => ({ ...a, [persona]: c.id }));
    return c.id;
  };

  const submit = async (text: string, extra: { regenerate?: boolean } = {}) => {
    if (busy || (!text.trim() && !extra.regenerate)) return;
    speaker.stop();
    try {
      const id = await ensureConversation();
      const body = { content: text, document_ids: attached, edit_message_id: editing, spoken: live.current.speaksAloud,
        timezone: Intl.DateTimeFormat().resolvedOptions().timeZone, ...extra };
      const at = editing ? (messages[id] ?? []).findIndex((m) => m.id === editing) : -1;
      setMessages((all) => {
        let list = all[id] ?? [];
        if (at >= 0) list = list.slice(0, at);
        if (extra.regenerate) list = list.slice(0, list.map((m) => m.role).lastIndexOf("user") + 1);
        else list = [...list, { id: "pending", role: "user", content: text, meta: {} }];
        return { ...all, [id]: list };
      });
      setInput(""); setEditing(null); setAttached([]);
      void send(id, body);
    } catch (e) { setToast((e as Error).message); }
  };
  const submitRef = useRef(submit);
  submitRef.current = submit;

  const mic = async () => {
    if (recording) { recorder.current?.stop(); return; }
    try {
      recorder.current = await listen(settings, {
        partial: setInput,
        final: (t) => setInput(t),
        level: (n) => { level.current = n; setMicLevel(n); },
        error: setToast,
        end: () => setRecording(false),
      });
      setRecording(true);
    } catch (e) { setToast((e as Error).message); }
  };

  // Hands-free conversation: listen, answer out loud, then listen again.
  useEffect(() => {
    if (!voiceMode || busy || recording || pending || speech.speaking || transition) return;
    const t = setTimeout(async () => {
      try {
        recorder.current = await listen(settings, {
          partial: setHeard,
          final: (text) => {
            setHeard("");
            if (!live.current.voiceMode) return;
            silent.current = 0;
            setPending(true);
            void submitRef.current(text).finally(() => setPending(false));
          },
          level: (n) => { level.current = n; setMicLevel(n); },
          error: (m) => { setToast(m); setVoiceMode(false); },
          end: () => setRecording(false),
          silence: () => { if (++silent.current >= 4) { setToast("I didn't hear anything, so I stopped listening."); setVoiceMode(false); } },
        }, true);
        setRecording(true);
      } catch (e) { setToast((e as Error).message); setVoiceMode(false); }
    }, 450);
    return () => clearTimeout(t);
  }, [voiceMode, busy, recording, pending, speech.speaking, transition, settings]);

  const startVoice = () => { silent.current = 0; setHeard(""); setPanel(""); setDrawer(false); setVoiceMode(true); };
  const endVoice = () => { setVoiceMode(false); recorder.current?.stop(); speaker.stop(); setHeard(""); };
  const tapOrb = () => { if (speech.speaking) speaker.stop(); else if (recording) recorder.current?.stop(); };

  const savePref = (patch: Partial<Settings>) => {
    setSettings({ ...settings, ...patch });
    api("/settings", "PUT", patch).catch((e) => setToast(e.message));
  };

  const switchTo = (p: Persona) => {
    if (p === persona || transition) return;
    endVoice(); recorder.current?.stop();
    setPanel(""); setDrawer(false); setEditing(null); setQuery("");
    setTransition(p);
  };

  const patchConversation = (c: Conversation, patch: object) => api(`/conversations/${c.id}`, "PATCH", patch).then(refreshList).catch((e) => setToast(e.message));
  const exportConversation = async (c: Conversation) => {
    const list = await api<Message[]>(`/conversations/${c.id}/messages`);
    const md = `# ${c.title}\n\n` + list.map((m) => `**${m.role === "user" ? "Me" : "Chitti"}:**\n\n${m.content}\n`).join("\n");
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([md], { type: "text/markdown" }));
    a.download = `${c.title.replace(/[^\p{L}\p{N} _-]/gu, "").slice(0, 60) || "conversation"}.md`;
    a.click();
    URL.revokeObjectURL(a.href);
  };

  const two = persona === "2.0";
  const nav: [Panel, string][] = [["dashboard", two ? "Domain" : "Overview"], ["memory", two ? "Archives" : "Memory"], ["files", two ? "Vault" : "Files"], ["tasks", two ? "Decrees" : "Tasks"], ["calendar", two ? "Court" : "Calendar"], ["connect", two ? "Allies" : "Connect"], ["settings", two ? "Command" : "Settings"]];
  const groups = groupConversations(conversations.filter((c) => c.persona === persona));
  const voiceLabel = recording ? "Listening…" : busy ? "Thinking…" : speech.speaking ? "Speaking… tap to interrupt" : "One moment…";

  return (
    <div className={`app ${two ? "two" : "one"} ${reduced ? "reduced" : ""}`} data-persona={persona}>
      <header>
        <button className="icon menu" onClick={() => setDrawer(!drawer)} aria-label="Show conversations"><Icon name="menu" /></button>
        <h1>Chitti</h1>
        <div className="modes" role="group" aria-label="Personality">
          <button aria-pressed={!two} onClick={() => switchTo("1.0")}>Classic</button>
          <button aria-pressed={two} onClick={() => switchTo("2.0")}>Emperor</button>
        </div>
        <button className={`icon aloud ${settings.autoplay ? "on" : ""}`} aria-pressed={settings.autoplay} onClick={() => { if (settings.autoplay) speaker.stop(); savePref({ autoplay: !settings.autoplay }); }}
          aria-label="Read replies aloud" title={settings.autoplay ? "Reading replies aloud: on" : "Reading replies aloud: off"}>
          <Icon name={settings.autoplay ? "volume" : "mute"} />
        </button>
      </header>

      {drawer && <div className="backdrop" onClick={() => setDrawer(false)} />}
      <aside className={drawer ? "open" : ""}>
        <button className="newchat" onClick={() => { setActive((a) => ({ ...a, [persona]: null })); setDrawer(false); setInput(""); }}><Icon name="plus" size={18} /> New chat</button>
        <input type="search" placeholder="Search chats" aria-label="Search conversations" value={query} onChange={(e) => setQuery(e.target.value)} />
        <div className="chats">
          {groups.map(([name, list]) => (
            <section key={name}>
              <h3>{name}</h3>
              <ul>
                {list.map((c) => (
                  <li key={c.id} className={c.id === cid ? "on" : ""}>
                    <button className="title" onClick={() => { setActive((a) => ({ ...a, [persona]: c.id })); setDrawer(false); }}>{c.title}{runs[c.id] && runs[c.id].state !== "ERROR" ? " …" : ""}</button>
                    <details>
                      <summary aria-label="Conversation actions">⋯</summary>
                      <div>
                        <button onClick={() => { const title = prompt("Rename", c.title); if (title) void patchConversation(c, { title }); }}>Rename</button>
                        <button onClick={() => patchConversation(c, { pinned: !c.pinned })}>{c.pinned ? "Unpin" : "Pin"}</button>
                        <button onClick={() => patchConversation(c, { archived: !c.archived })}>{c.archived ? "Unarchive" : "Archive"}</button>
                        <button onClick={() => void exportConversation(c)}>Export</button>
                        <button onClick={() => confirm("Delete this conversation?") && api(`/conversations/${c.id}`, "DELETE").then(() => { stop(c.id); if (c.id === cid) setActive((a) => ({ ...a, [persona]: null })); refreshList(); })}>Delete</button>
                      </div>
                    </details>
                  </li>
                ))}
              </ul>
            </section>
          ))}
          {groups.length === 0 && <p className="muted pad">{archived ? "No archived chats." : "No chats yet."}</p>}
        </div>
        <label className="muted pad"><input type="checkbox" checked={archived} onChange={(e) => setArchived(e.target.checked)} /> Show archived</label>
        <nav>
          {install.canInstall && <button onClick={() => void install.install()}><Icon name="download" size={16} /> Install app</button>}
          {nav.map(([id, label]) => <button key={id} className={panel === id ? "on" : ""} onClick={() => { setPanel(panel === id ? "" : id); setDrawer(false); }}>{label}</button>)}
        </nav>
      </aside>

      <main>
        <div className="scroll">
          {shown.length === 0 && !run && (
            <div className="hero">
              <Core persona={persona} state={state} level={micLevel} size={two ? 150 : 130} />
              <h2>{two ? "At your service. Try to keep up." : "Hi, what's on your mind?"}</h2>
              <div className="chips">
                {SUGGESTIONS[persona].map((t) => <button key={t} onClick={() => void submit(t)}>{t}</button>)}
              </div>
            </div>
          )}
          {shown.map((m) => m.role === "user" ? (
            <motion.div key={m.id} className="msg user" initial={reduced ? false : { opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }}>
              <div className="bubble">{m.content}</div>
              <div className="actions">
                <button aria-label="Copy" title="Copy" onClick={() => void navigator.clipboard.writeText(m.content)}><Icon name="copy" size={16} /></button>
                {m.id !== "pending" && !busy && <button aria-label="Edit" title="Edit" onClick={() => { setEditing(m.id); setInput(m.content); }}><Icon name="edit" size={16} /></button>}
              </div>
            </motion.div>
          ) : (
            <motion.article key={m.id} className="msg assistant" initial={reduced ? false : { opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }}>
              <span className="avatar"><Core persona={persona} state="IDLE" size={30} /></span>
              <div className="body">
                <Markdown text={m.content} />
                {!!m.meta.documents?.length && <p className="refs">From your files: {m.meta.documents.map((d) => `${d.name} (${d.location})`).join("; ")}</p>}
                {!!m.meta.sources?.length && <ul className="refs">{m.meta.sources.map((s) => <li key={s.url}><a href={s.url} target="_blank" rel="noopener noreferrer nofollow">{s.title}</a> — {s.site}{s.published && ` · ${s.published}`}</li>)}</ul>}
                {m.meta.stopped && <small className="muted">Stopped early.</small>}
                <div className="actions">
                  <button aria-label="Copy" title="Copy" onClick={() => void navigator.clipboard.writeText(m.content)}><Icon name="copy" size={16} /></button>
                  <button aria-label="Read aloud" title="Read aloud" onClick={() => (speech.speaking ? speaker.stop() : void speaker.speak(m.content, persona, settings, undefined, lastUserText))}><Icon name={speech.speaking ? "stop" : "volume"} size={16} /></button>
                  {m === shown.at(-1) && !busy && <button aria-label="Regenerate" title="Regenerate" onClick={() => submit("", { regenerate: true })}><Icon name="refresh" size={16} /></button>}
                  {m.meta.model && <span>{m.meta.model}</span>}
                </div>
              </div>
            </motion.article>
          ))}
          {run && (
            <article className="msg assistant live">
              <span className="avatar"><Core persona={persona} state={run.state} size={30} /></span>
              <div className="body">
                {run.tools.map((t, i) => <small key={i} className="toolline">{t.name.replaceAll("_", " ")}: {t.status.replaceAll("_", " ")}</small>)}
                {run.notice && <small className="muted">{run.notice}</small>}
                {run.text ? <Markdown text={run.text} /> : !run.error && <span className="dots" role="status" aria-label="Thinking"><i /><i /><i /></span>}
                {run.error && <div className="error" role="alert">{run.error} <button className="link" onClick={() => submit("", { regenerate: true })}>Retry</button></div>}
              </div>
            </article>
          )}
          <div ref={bottom} />
        </div>

        <div className="composer">
          <div className="voicebar">
            {(recording || speech.speaking) && !voiceMode && <><Waveform level={level} speaking={speech.speaking && !recording} /><small role="status">{recording ? "Listening…" : speech.paused ? "Paused" : "Speaking…"}</small></>}
            {speech.speaking && !voiceMode && <>
              <button className="chip" onClick={() => (speech.paused ? speaker.resume() : speaker.pause())}>{speech.paused ? "Resume" : "Pause"}</button>
              <button className="chip" onClick={() => speaker.stop()}>Stop voice</button>
            </>}
            {editing && <button className="chip" onClick={() => { setEditing(null); setInput(""); }}>Cancel edit</button>}
            {!!attached.length && <small className="muted">{attached.length} file(s) attached</small>}
          </div>
          <form className="pill" onSubmit={(e) => { e.preventDefault(); void submit(input); }}>
            <button type="button" className="icon" onClick={() => setPanel("files")} aria-label="Attach files"><Icon name="plus" /></button>
            <textarea rows={1} value={input} aria-label="Message" placeholder={two ? "Speak. The Emperor is listening." : "Ask anything"} onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void submit(input); } }} />
            <button type="button" className={`icon ${recording ? "rec" : ""}`} onClick={mic} aria-pressed={recording} aria-label={recording ? "Stop recording" : "Start voice input"}><Icon name="mic" /></button>
            {busy ? <button type="button" className="send" aria-label="Stop" onClick={() => cid && stop(cid)}><Icon name="stop" size={18} /></button>
              : input.trim() ? <button className="send" aria-label="Send"><Icon name="send" size={18} /></button>
              : <button type="button" className="send" aria-label="Start voice conversation" onClick={startVoice}><Icon name="waves" size={18} /></button>}
          </form>
        </div>
      </main>

      {two && (
        <div className="telemetry">
          <Core persona="2.0" state={state} level={micLevel} size={170} />
          <p className="statename">{state.replace("_", " ")}</p>
          <Dashboard persona="2.0" compact />
        </div>
      )}

      <AnimatePresence>
        {panel && (
          <motion.div key="panel" className="panel" initial={{ x: reduced ? 0 : 60, opacity: 0 }} animate={{ x: 0, opacity: 1 }} exit={{ opacity: 0 }}>
            <button className="chip close" onClick={() => setPanel("")}>Close</button>
            {panel === "dashboard" && <Dashboard persona={persona} />}
            {panel === "memory" && <MemoryPanel />}
            {panel === "files" && <FilesPanel selected={attached} toggle={(id) => setAttached((a) => (a.includes(id) ? a.filter((x) => x !== id) : [...a, id]))} />}
            {panel === "tasks" && <TasksPanel />}
            {panel === "calendar" && <CalendarPanel />}
            {panel === "connect" && <ConnectPanel />}
            {panel === "settings" && <SettingsPanel settings={settings} onChange={setSettings} onLogout={onLogout} onNotify={setToast} />}
          </motion.div>
        )}
      </AnimatePresence>

      {voiceMode && (
        <div className="voicemode" role="dialog" aria-label="Voice conversation">
          <button className="orb" onClick={tapOrb} aria-label="Tap to interrupt"><Core persona={persona} state={state} level={micLevel} size={240} /></button>
          <p className="vstatus" role="status">{voiceLabel}</p>
          <p className="vheard">{recording ? heard : run?.text.slice(-160)}</p>
          <button className="send end" onClick={endVoice} aria-label="End voice conversation"><Icon name="x" size={22} /></button>
        </div>
      )}

      <AnimatePresence>
        {transition && <Transition key={transition} to={transition} settings={settings} reduced={reduced} onSwap={() => setPersona(transition)} onDone={() => setTransition(null)} />}
      </AnimatePresence>
      {toast && <div className="toast" role="alert">{toast} <button onClick={() => setToast("")} aria-label="Dismiss"><Icon name="x" size={14} /></button></div>}
    </div>
  );
}
