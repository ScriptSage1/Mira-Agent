import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../auth";
import { ErrorBanner, useAction } from "../components/ui";
import PixelSky from "../components/PixelSky";

export default function Login() {
  const { login, register, config } = useAuth();
  const nav = useNavigate();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const { busy, error, run } = useAction();

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    run(async () => {
      if (mode === "login") await login(email, password);
      else await register(name, email, password);
      nav("/");
    });
  };

  return (
    <div className="login-wrap">
      <PixelSky />
      <div className="login-card">
        <div className="login-form">
        <div className="login-brand">
          <img className="login-mark" src="/brand/mira-logo-256.png" alt="" />
          <img className="login-word" src="/brand/mira-wordmark-120.png" alt="Mira Agent" />
        </div>
        <ErrorBanner error={error} />
        <form onSubmit={submit} className="stack">
          {mode === "register" ? (
            <label className="field">
              Name
              <input value={name} onChange={(e) => setName(e.target.value)} required autoComplete="name" />
            </label>
          ) : null}
          <label className="field">
            Email
            <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoComplete="username" />
          </label>
          <label className="field">
            Password
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
              minLength={mode === "register" ? 8 : undefined}
              autoComplete={mode === "login" ? "current-password" : "new-password"}
            />
          </label>
          <button className="primary" disabled={busy} type="submit" style={{ width: "100%", justifyContent: "center" }}>
            {mode === "login" ? "Sign in" : "Create teacher account"}
          </button>
        </form>
        {config?.allow_signup ? (
          <p className="small muted" style={{ marginTop: 12 }}>
            {mode === "login" ? (
              <>
                Teacher without an account? <a href="#" onClick={(e) => (e.preventDefault(), setMode("register"))}>Register</a>
              </>
            ) : (
              <a href="#" onClick={(e) => (e.preventDefault(), setMode("login"))}>Back to sign in</a>
            )}
          </p>
        ) : null}
        <p className="small faint" style={{ marginTop: 8 }}>Students receive their sign-in details from their teacher.</p>
      </div>
        </div>
    </div>
  );
}
