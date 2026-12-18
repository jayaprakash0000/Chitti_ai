"use client";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import Core from "./Core";

type Mode = "login" | "register" | "forgot" | "reset";

export default function Auth({ onDone }: { onDone: () => void }) {
  const [mode, setMode] = useState<Mode>("login");
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");
  const [canReset, setCanReset] = useState(false);
  const [token, setToken] = useState("");

  useEffect(() => {
    api<{ password_reset: boolean }>("/auth/options").then((o) => setCanReset(o.password_reset)).catch(() => {});
    const t = new URLSearchParams(window.location.search).get("reset");
    if (t) { setToken(t); setMode("reset"); }
  }, []);

  const go = (m: Mode) => { setMode(m); setError(""); setInfo(""); };
  const submit = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    setError(""); setInfo("");
    if (mode === "forgot") {
      api("/auth/forgot", "POST", { email: f.get("email") })
        .then(() => setInfo("If that account exists, a reset link is on its way."), ).catch((x) => setError(x.message));
    } else if (mode === "reset") {
      api("/auth/reset", "POST", { token, password: f.get("password") })
        .then(() => { window.history.replaceState({}, "", "/"); setToken(""); go("login"); setInfo("Password changed. Please sign in."); })
        .catch((x) => setError(x.message));
    } else {
      api(`/auth/${mode}`, "POST", { email: f.get("email"), password: f.get("password") }).then(onDone).catch((x) => setError(x.message));
    }
  };
  const title = { login: "Sign in", register: "Create account", forgot: "Send reset link", reset: "Set new password" }[mode];
  return (
    <main className="auth">
      <Core persona="1.0" state="IDLE" />
      <h1>Chitti AI</h1>
      <form className="stack" onSubmit={submit}>
        {mode !== "reset" && <input name="email" type="email" required placeholder="Email" aria-label="Email" autoComplete="email" />}
        {mode !== "forgot" && <input name="password" type="password" required minLength={10} placeholder={mode === "reset" ? "New password (10+ characters)" : "Password (10+ characters)"}
          aria-label="Password" autoComplete={mode === "login" ? "current-password" : "new-password"} />}
        <button className="btn">{title}</button>
      </form>
      {error && <p className="error" role="alert">{error}</p>}
      {info && <p role="status">{info}</p>}
      {(mode === "login" || mode === "register") && (
        <button className="link" onClick={() => go(mode === "login" ? "register" : "login")}>
          {mode === "login" ? "New here? Create an account" : "I already have an account"}
        </button>
      )}
      {mode === "login" && canReset && <button className="link" onClick={() => go("forgot")}>Forgot password?</button>}
      {mode === "forgot" && <button className="link" onClick={() => go("login")}>Back to sign in</button>}
    </main>
  );
}
