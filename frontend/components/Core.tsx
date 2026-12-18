"use client";
import type { CoreState, Persona } from "@/lib/types";

/** The AI core. Every motion is keyed off a real application state via data-state. */
export default function Core({ persona, state, level = 0, size = 180 }: { persona: Persona; state: CoreState; level?: number; size?: number }) {
  const scale = 1 + level * 0.35;
  return (
    <div className={`core core-${persona === "1.0" ? "soft" : "mech"}`} data-state={state} style={{ width: size, height: size }} role="img" aria-label={`Chitti is ${state.toLowerCase().replace("_", " ")}`}>
      <svg viewBox="0 0 200 200" width="100%" height="100%">
        {persona === "1.0" ? (
          <>
            <circle className="halo" cx="100" cy="100" r="88" />
            <circle className="ring r1" cx="100" cy="100" r="72" strokeDasharray="130 40 60 40" />
            <circle className="ring r2" cx="100" cy="100" r="60" strokeDasharray="4 12" />
          </>
        ) : (
          <>
            <circle className="ring r1" cx="100" cy="100" r="92" strokeDasharray="2 6" />
            <circle className="ring r2 thick" cx="100" cy="100" r="78" strokeDasharray="70 25 20 25" />
            <circle className="ring r3" cx="100" cy="100" r="64" strokeDasharray="8 4" />
            <polygon className="ring r1" points="100,48 145,74 145,126 100,152 55,126 55,74" />
          </>
        )}
        <circle className="orb" cx="100" cy="100" r="34" style={{ transform: `scale(${scale})` }} />
        {persona === "2.0" && <polygon className="chip" points="82,114 80,88 91,101 100,83 109,101 120,88 118,114" />}
      </svg>
    </div>
  );
}
