"use client";
import { useEffect, useRef } from "react";
import { speaker } from "@/lib/speech";

/** Mic bars follow measured input level; speaking bars follow real playback progress events. */
export default function Waveform({ level, speaking }: { level: React.RefObject<number>; speaking: boolean }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const canvas = ref.current!;
    const g = canvas.getContext("2d");
    if (!g) return;
    const bars: number[] = Array(48).fill(0);
    let last = speaker.pulse, energy = 0;
    const timer = setInterval(() => {
      if (speaker.pulse !== last) { energy = 1; last = speaker.pulse; }
      energy *= 0.8;
      const v = speaking ? energy : level.current ?? 0;
      bars.push(v); bars.shift();
      g.clearRect(0, 0, canvas.width, canvas.height);
      g.fillStyle = getComputedStyle(canvas).color;
      bars.forEach((b, i) => { const h = 2 + b * (canvas.height - 2); g.fillRect(i * 6, (canvas.height - h) / 2, 3, h); });
    }, 60);
    return () => clearInterval(timer);
  }, [level, speaking]);
  return <canvas ref={ref} width={288} height={32} className="wave" aria-hidden />;
}
