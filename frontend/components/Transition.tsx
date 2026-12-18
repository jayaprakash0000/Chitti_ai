"use client";
import { motion } from "framer-motion";
import { useEffect, useRef, useState } from "react";
import { speaker } from "@/lib/speech";
import type { Persona, Settings } from "@/lib/types";
import Core from "./Core";

export const ACTIVATION_LINES = ["CHITTI 2.0.", "RED CHIP ACTIVATED.", "ALL SYSTEMS OPERATIONAL.", "Well, well... Did you miss me?"];
export const RETURN_LINES = ["Oh! You're back. Ready to continue?"];
const UP = ["UPGRADE REQUEST DETECTED", "INITIALIZING ADVANCED INTELLIGENCE...", "NEURAL NETWORK INITIALIZATION", "MEMORY SYNCHRONIZATION", "ADVANCED INTELLIGENCE ONLINE", "RED CHIP ACTIVATED", "ALL SYSTEMS OPERATIONAL"];
const DOWN = ["ADVANCED MODE DEACTIVATED", "RESTORING ORIGINAL PERSONALITY..."];

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

export default function Transition({ to, settings, reduced, onSwap, onDone }: {
  to: Persona; settings: Settings; reduced: boolean; onSwap: () => void; onDone: () => void;
}) {
  const up = to === "2.0";
  const stages = up ? UP : DOWN;
  const [stage, setStage] = useState(0);
  const [subtitle, setSubtitle] = useState("");
  const skipped = useRef(false);
  const started = useRef(false);
  const finished = useRef(false);
  const total = reduced || !settings.cinematic ? 0.6 : up ? settings.transition_seconds : Math.min(settings.transition_seconds, 3);

  const finish = () => {
    if (finished.current) return;
    finished.current = true;
    onSwap();
    onDone();
  };
  const skip = () => { skipped.current = true; speaker.stop(); finish(); };

  useEffect(() => {
    if (started.current) return; // exactly once per activation
    started.current = true;
    void (async () => {
      for (let i = 0; i < stages.length; i++) {
        if (skipped.current) return;
        setStage(i);
        await wait((total * 1000) / stages.length);
      }
      onSwap();
      for (const line of up ? ACTIVATION_LINES : RETURN_LINES) {
        if (skipped.current) return;
        setSubtitle(line);
        const started = Date.now();
        // A speech engine that never reports completion must not block the app.
        if (settings.autoplay) await Promise.race([speaker.speak(line, to, settings), wait(5000)]);
        const rest = (settings.autoplay ? 350 : 1100) - (settings.autoplay ? 0 : Date.now() - started);
        await wait(Math.max(rest, 250));
      }
      if (!skipped.current) finish();
    })();
    const key = (e: KeyboardEvent) => e.key === "Escape" && skip();
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const still = reduced || !settings.cinematic;
  return (
    <motion.div className={`overlay ${up ? "up" : "down"} ${still ? "still" : ""}`} role="dialog" aria-label="Personality transition"
      style={{ ["--dur" as string]: `${total}s` }} initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
      {!still && <div className="scan" />}
      {!still && <div className="circuit" />}
      {!still && Array.from({ length: 36 }, (_, i) => (
        <span key={i} className="particle" style={{ ["--a" as string]: `${i * 10}deg`, animationDelay: `${(i % 9) * 0.13}s` }} />
      ))}
      <Core persona={up && stage < 2 ? "1.0" : up ? "2.0" : stage === 0 ? "2.0" : "1.0"} state={up ? "ACTIVATING" : "DEACTIVATING"} size={240} />
      <p className="stage" aria-live="polite">{stages[stage]}</p>
      <p className="subtitle" aria-live="assertive">{subtitle}</p>
      <small>Cinematic presentation</small>
      <button className="btn skip" onClick={skip} autoFocus>Skip</button>
    </motion.div>
  );
}
