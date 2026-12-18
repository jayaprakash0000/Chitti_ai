"use client";
import { useCallback, useRef, useState } from "react";
import { streamChat } from "./api";
import type { Message, Run } from "./types";

/** Runs live outside any view, so switching personality never cancels a reply in progress. */
export function useChat(onFinished: (cid: string, message: Message | null) => void) {
  const [runs, setRuns] = useState<Record<string, Run>>({});
  const controllers = useRef(new Map<string, AbortController>());
  const done = useRef(onFinished);
  done.current = onFinished;

  const patch = (cid: string, fn: (r: Run) => Run) => setRuns((all) => ({ ...all, [cid]: fn(all[cid] ?? { state: "PROCESSING", text: "", tools: [] }) }));

  const send = useCallback(async (cid: string, body: object) => {
    if (controllers.current.has(cid)) return;
    const controller = new AbortController();
    controllers.current.set(cid, controller);
    patch(cid, () => ({ state: "PROCESSING", text: "", tools: [] }));
    let message: Message | null = null;
    try {
      await streamChat(cid, body, controller.signal, (event, d) => {
        if (event === "delta") patch(cid, (r) => ({ ...r, state: "PROCESSING", text: r.text + d.text }));
        else if (event === "state") patch(cid, (r) => ({ ...r, state: d.state }));
        else if (event === "notice") patch(cid, (r) => ({ ...r, notice: d.message }));
        else if (event === "tool") patch(cid, (r) => ({ ...r, tools: d.status === "running" ? [...r.tools, d]
          : [...r.tools.filter((t) => !(t.name === d.name && t.status === "running")), d] }));
        else if (event === "error") patch(cid, (r) => ({ ...r, state: "ERROR", error: d.message }));
        else if (event === "done") { message = d.message; patch(cid, (r) => ({ ...r, state: "COMPLETED" })); }
      });
    } catch (e) {
      if (!controller.signal.aborted) patch(cid, (r) => ({ ...r, state: "ERROR", error: (e as Error).message }));
      else await new Promise((r) => setTimeout(r, 400)); // let the server save the partial reply
    } finally {
      controllers.current.delete(cid);
      setRuns((all) => {
        const r = all[cid];
        if (r?.state === "ERROR") return all;
        const { [cid]: _, ...rest } = all;
        return rest;
      });
      done.current(cid, message);
    }
  }, []);

  const stop = useCallback((cid: string) => controllers.current.get(cid)?.abort(), []);
  return { runs, send, stop };
}
