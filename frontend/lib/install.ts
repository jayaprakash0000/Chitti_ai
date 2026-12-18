"use client";
import { useEffect, useState } from "react";

// The browser fires this once, early. Capture it at load so a later screen can still offer the install.
let deferred: any = null;
const listeners = new Set<() => void>();
if (typeof window !== "undefined") {
  window.addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); deferred = e; listeners.forEach((f) => f()); });
  window.addEventListener("appinstalled", () => { deferred = null; listeners.forEach((f) => f()); });
}

export function useInstall() {
  const [, tick] = useState(0);
  const [standalone, setStandalone] = useState(false);
  useEffect(() => {
    setStandalone(window.matchMedia("(display-mode: standalone)").matches || Boolean((navigator as any).standalone));
    const f = () => tick((n) => n + 1);
    listeners.add(f);
    return () => { listeners.delete(f); };
  }, []);
  const ios = typeof navigator !== "undefined" && /iphone|ipad|ipod/i.test(navigator.userAgent);
  return {
    canInstall: Boolean(deferred) && !standalone,
    installed: standalone,
    iosHint: ios && !standalone,
    install: async () => { if (deferred) { await deferred.prompt(); deferred = null; listeners.forEach((f) => f()); } },
  };
}
