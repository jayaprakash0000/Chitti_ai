import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import Core from "@/components/Core";
import Markdown from "@/components/Markdown";
import { SettingsPanel } from "@/components/Panels";
import Transition, { ACTIVATION_LINES } from "@/components/Transition";
import { parseSSE } from "@/lib/api";
import { analyzeUtterance, chunks, cutPoint, detectLanguage, detectUserMood, pickVoice, plainText, prosody, sentences, speaker, toSpoken } from "@/lib/speech";
import type { ClassicBehaviourId, Settings } from "@/lib/types";

afterEach(() => { cleanup(); vi.useRealTimers(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

const persona = { provider: "openai", model: "m", temperature: null, max_tokens: 100, fallback_provider: "", fallback_model: "", voice_name: "", rate: 1, pitch: 1 };
const settings: Settings = { classic_behaviour: "classic_gentleman", language: "auto", volume: 1, autoplay: true, voice_engine: "browser", memory_enabled: true, memory_auto_save: false,
  web_enabled: true, cinematic: true, transition_seconds: 3.5, reduced_motion: false, file_retention_days: 0, personas: { "1.0": persona, "2.0": persona } };

describe("stream and speech helpers", () => {
  it("keeps incomplete SSE blocks", () => {
    const seen: string[] = [];
    const rest = parseSSE('event: delta\ndata: {"text":"a"}\n\nevent: do', (e) => seen.push(e));
    expect(seen).toEqual(["delta"]);
    expect(rest).toBe("event: do");
  });
  it("only streams whole sentences outside code blocks", () => {
    expect(cutPoint("Hello there. How are", false)).toBe(13);
    expect(cutPoint("Hello there", false)).toBe(0);
    expect(cutPoint("Here:\n\n```py\nx = 1. y\n``` done. ok", false)).toBe("Here:\n\n```py\nx = 1. y\n``` done. ".length);
    expect(cutPoint("tail", true)).toBe(4);
  });
  it("prefers natural voices and avoids robotic ones", () => {
    const voices = [{ name: "eSpeak English", lang: "en-US" }, { name: "Samantha", lang: "en-US" },
      { name: "Microsoft Aria Online (Natural)", lang: "en-US", localService: false }, { name: "Google हिन्दी", lang: "hi-IN" }];
    expect(pickVoice(voices, "en-US")?.name).toBe("Microsoft Aria Online (Natural)");
    expect(pickVoice(voices, "hi-IN")?.name).toBe("Google हिन्दी");
    expect(pickVoice(voices, "te-IN")).toBeUndefined();
    expect(pickVoice(voices, "en-US", "Samantha")?.name).toBe("Samantha");
  });
  it("speaks like a person: no links or symbols, natural pauses, smooth flow and varied pace", () => {
    expect(toSpoken("See https://x.org/a for 50% off & more 😀")).toBe("See the link for 50 percent off and more");
    expect(toSpoken("It costs $25 at 20°C — nice -> fast")).toBe("It costs 25 dollars at 20 degrees Celsius, nice to fast");
    const c = chunks("First one. Is it two? Yes!\n\nNew paragraph here.", "browser");
    expect(c.map((x) => x.pause)).toEqual([30, 90, 180, 180]);
    expect(c.map((x) => x.tone)).toEqual(["neutral", "question", "excited", "neutral"]);
    expect(chunks("Sure. Let me check that right away.", "browser")).toHaveLength(1);
    expect(chunks("A. B. C.", "server")).toHaveLength(1);
    const a = prosody("Hello there.", 0, 1, 1), b = prosody("Hello there.", 1, 1, 1);
    expect(a.rate).not.toBe(b.rate);
    expect(prosody("Really?", 0, 1, 1).pitch).toBeGreaterThan(prosody("Really.", 0, 1, 1).pitch * 1.05);
  });
  it("modulates voice differently across all five Chitti 1.0 behaviours and emotional contexts", () => {
    const modes: ClassicBehaviourId[] = ["classic_gentleman", "friendly_companion", "professional_assistant", "playful_companion", "calm_mentor"];
    const profiles = modes.map((m) => prosody("Let us explore this idea together.", 0, 1, 1.15, m));
    expect(new Set(profiles.map((p) => p.rate.toFixed(3))).size).toBe(5);
    expect(detectUserMood("I feel stressed and overwhelmed")).toBe("distressed");
    expect(analyzeUtterance("Don't worry, we will go step by step.")).toBe("reassuring");
    const playful = prosody("Haha, plot twist!", 0, 1, 1.15, "playful_companion");
    const calm = prosody("Don't worry, take a deep breath.", 0, 1, 1.15, "calm_mentor", "distressed");
    expect(playful.rate).toBeGreaterThan(calm.rate);
    expect(playful.pitch).toBeGreaterThan(calm.pitch);
  });
  it("deduplicates repeated streamed sentences and stops cleanly", () => {
    const synthMock = { cancel: vi.fn(), pause: vi.fn(), resume: vi.fn(), speak: vi.fn(), getVoices: () => [], addEventListener: vi.fn(), removeEventListener: vi.fn() };
    vi.stubGlobal("speechSynthesis", synthMock);
    speaker.feed("Hello friend. ", false, "1.0", settings);
    speaker.feed("Hello friend. Hello friend. ", true, "1.0", settings);
    speaker.stop();
    expect(synthMock.cancel).toHaveBeenCalled();
  });
  it("cleans and splits text", () => {
    expect(sentences("CHITTI 2.0. Hello.")).toEqual(["CHITTI 2.0.", "Hello."]);
    expect(plainText("**Hi** [x](http://y) ```js\n1\n```")).toBe("Hi x Code block shown on screen.");
    expect(sentences("One. Two! " + "a ".repeat(200)).every((s) => s.length <= 220)).toBe(true);
    expect(detectLanguage("నమస్తే", "auto")).toBe("te-IN");
    expect(detectLanguage("வணக்கம்", "en-US")).toBe("ta-IN");
  });
});

describe("components", () => {
  it("core reflects state", () => {
    render(<Core persona="2.0" state="SEARCHING" />);
    expect(screen.getByRole("img").getAttribute("data-state")).toBe("SEARCHING");
  });
  it("markdown does not render raw HTML or remote images", () => {
    const { container } = render(<Markdown text={'<img src=x onerror=alert(1)> ![a](http://evil/x.png)'} />);
    expect(container.querySelector("img")).toBeNull();
  });
  it("activation speaks the four lines once, then finishes", async () => {
    vi.useFakeTimers();
    const spoken: string[] = [];
    vi.spyOn(speaker, "speak").mockImplementation(async (t) => { spoken.push(t); });
    const onDone = vi.fn(), onSwap = vi.fn();
    render(<Transition to="2.0" settings={settings} reduced={false} onSwap={onSwap} onDone={onDone} />);
    await act(() => vi.advanceTimersByTimeAsync(20000));
    expect(spoken).toEqual(ACTIVATION_LINES);
    expect(onDone).toHaveBeenCalledTimes(1);
  });
  it("cannot be blocked by a silent speech engine", async () => {
    vi.useFakeTimers();
    vi.spyOn(speaker, "speak").mockImplementation(() => new Promise(() => {}));
    const onDone = vi.fn();
    render(<Transition to="2.0" settings={settings} reduced={false} onSwap={() => {}} onDone={onDone} />);
    await act(() => vi.advanceTimersByTimeAsync(30000));
    expect(onDone).toHaveBeenCalledTimes(1);
  });
  it("can be skipped", () => {
    const onDone = vi.fn(), onSwap = vi.fn();
    render(<Transition to="1.0" settings={settings} reduced={false} onSwap={onSwap} onDone={onDone} />);
    fireEvent.click(screen.getByText("Skip"));
    expect(onSwap).toHaveBeenCalled();
    expect(onDone).toHaveBeenCalledTimes(1);
  });
  it("renders Chitti 1.0 behaviour selector, previews voice, and updates settings", async () => {
    const updated: Settings = { ...settings, classic_behaviour: "playful_companion" };
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      if (url === "/api/providers") return new Response(JSON.stringify({ openai: { configured: true, key_var: "OPENAI_API_KEY" } }), { status: 200 });
      if (url === "/api/settings" && init?.method === "PUT") return new Response(JSON.stringify(updated), { status: 200 });
      return new Response("{}", { status: 200 });
    }));
    const speakSpy = vi.spyOn(speaker, "speak").mockResolvedValue();
    const onChange = vi.fn(), onNotify = vi.fn();
    render(<SettingsPanel settings={settings} onChange={onChange} onLogout={() => {}} onNotify={onNotify} />);
    for (const label of ["Classic Gentleman", "Friendly Companion", "Professional Assistant", "Playful Companion", "Calm Mentor"]) {
      expect(screen.getByText(label)).toBeTruthy();
    }
    fireEvent.click(screen.getByRole("button", { name: "Preview Calm Mentor" }));
    expect(speakSpy).toHaveBeenCalledWith(expect.any(String), "1.0", settings, "calm_mentor");
    fireEvent.click(screen.getByRole("radio", { name: /Playful Companion/i }));
    await screen.findByText("Classic Behaviour Updated.");
    expect(onNotify).toHaveBeenCalledWith("Classic Behaviour Updated.");
    expect(onChange).toHaveBeenCalled();
  });
  it("allows adding and removing an API key from Settings", async () => {
    let configured = false;
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      if (url === "/api/providers") {
        return new Response(JSON.stringify({
          gemini: { configured, key_var: "GEMINI_API_KEY", masked: configured ? "••••5678" : "" },
          openai: { configured: false, key_var: "OPENAI_API_KEY", masked: "" },
          anthropic: { configured: false, key_var: "ANTHROPIC_API_KEY", masked: "" },
        }), { status: 200 });
      }
      if (url === "/api/providers/keys" && init?.method === "PUT") {
        configured = true;
        return new Response(JSON.stringify({ ok: true, provider: "gemini", configured: true, masked: "••••5678" }), { status: 200 });
      }
      if (url === "/api/providers/gemini/models") {
        return new Response(JSON.stringify(["gemini-flash-latest", "gemini-2.5-pro"]), { status: 200 });
      }
      if (url === "/api/providers/keys/gemini" && init?.method === "DELETE") {
        configured = false;
        return new Response(JSON.stringify({ ok: true, provider: "gemini", configured: false, masked: "" }), { status: 200 });
      }
      return new Response("{}", { status: 200 });
    }));
    const onNotify = vi.fn();
    render(<SettingsPanel settings={settings} onChange={() => {}} onLogout={() => {}} onNotify={onNotify} />);
    const input = await screen.findByLabelText("Google Gemini API key");
    fireEvent.change(input, { target: { value: "AIzaTestKey12345678" } });
    fireEvent.click(screen.getAllByRole("button", { name: "Save key" })[0]);
    await screen.findByText("Google Gemini API key saved (2 models ready).");
    await screen.findByText("Configured ••••5678");
    fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    await screen.findByText("Google Gemini API key removed.");
  });
});
