import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../auth";
import { Btn, ErrorBanner, TextField, useAction } from "../components/ui";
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
        <div className="login-brand">
          <img className="login-mark" src="/brand/mira-logo-256.png" alt="" />
          <img className="login-word" src="/brand/mira-wordmark-120.png" alt="Mira Agent" />
        </div>
        <h1 style={{ fontSize: "var(--text-heading-3-size)" }}>{mode === "login" ? "Sign in" : "Create a teacher account"}</h1>
        <ErrorBanner error={error} />
        <form onSubmit={submit} className="stack">
          {mode === "register" ? <TextField label="Name" value={name} onChange={setName} required autoComplete="name" /> : null}
          <TextField label="Email" type="email" value={email} onChange={setEmail} required autoComplete="username" autoFocus />
          <TextField label="Password" type="password" value={password} onChange={setPassword} required
            description={mode === "register" ? "8 characters or more" : undefined}
            autoComplete={mode === "login" ? "current-password" : "new-password"} />
          <Btn variant="primary" size="lg" type="submit" disabled={busy || !email || !password}>
            {mode === "login" ? "Sign in" : "Create account"}
          </Btn>
        </form>
        <div className="login-foot">
          {config?.allow_signup ? (
            mode === "login" ? (
              <span>Teacher without an account? <button type="button" className="linkish" onClick={() => setMode("register")}>Register</button></span>
            ) : (
              <span><button type="button" className="linkish" onClick={() => setMode("login")}>Back to sign in</button></span>
            )
          ) : null}
          <span>Students receive their sign-in details from their teacher.</span>
        </div>
      </div>
    </div>
  );
}
