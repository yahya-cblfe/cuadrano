"use client";
import Link from "next/link";
import { useEffect, useState, type KeyboardEvent } from "react";
import { AuthFrame, GoogleButton } from "@/components/Auth";
import { api } from "@/lib/api";
import { afterAuth } from "@/lib/checkout";
export default function Entrar() {
  const [email, setEmail] = useState(""); const [pw, setPw] = useState("");
  const [busy, setBusy] = useState(false); const [err, setErr] = useState("");
  const [code, setCode] = useState(""); const [needCode, setNeedCode] = useState(false); const [needVerify, setNeedVerify] = useState(false);   // verificación en dos pasos
  const go = async () => {
    if (!email || !pw) return setErr("Escribe tu correo y tu contraseña.");
    if (needCode && !code.trim()) return setErr("Escribe el código de 6 cifras de tu app de autenticación.");
    setBusy(true); setErr("");
    try {
      if (needVerify) { afterAuth(await api.verifyEmail({ email, code: code.trim() })); return; }   // código de confirmación del correo
      afterAuth(await api.login({ email, password: pw, ...(needCode ? { code: code.trim() } : {}) }));
    }
    catch (e) { const x = e as Error & { code?: string }; if (x.code === "totp_required") setNeedCode(true); if (x.code === "email_unverified") { setNeedCode(true); setNeedVerify(true); } setErr(x.message); }
    finally { setBusy(false); }
  };
  useEffect(() => {   // vuelta de /auth/google/callback con ?error=google_login|google_signup|google_unavailable|totp_required&message=…
    const q = new URLSearchParams(location.search), e = q.get("error");
    if (!e) return;
    const msg = q.get("message");
    setErr(e === "google_unavailable" ? "El inicio de sesión con Google no está disponible ahora mismo. Entra con tu correo y contraseña."
      : e === "access_denied" ? "Google no ha permitido el inicio de sesión. Mientras la app está en pruebas, solo pueden entrar las cuentas autorizadas. Escríbenos y te añadimos."
      : msg || "No hemos podido iniciar sesión con Google. Vuelve a intentarlo.");
    q.delete("error"); q.delete("message"); const rest = q.toString();
    history.replaceState(null, "", location.pathname + (rest ? "?" + rest : "") + location.hash);
  }, []);
  const enter = (e: KeyboardEvent) => { if (e.key === "Enter") go(); };
  return (<AuthFrame title="Entrar">
    <GoogleButton />
    <label>Correo electrónico<input className="input" type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} onKeyDown={enter} /></label>
    <label><span className="between">Contraseña<Link href="/recuperar" className="small">He olvidado mi contraseña</Link></span><input className="input" type="password" autoComplete="current-password" value={pw} onChange={(e) => setPw(e.target.value)} onKeyDown={enter} /></label>
    {needCode && <label>Código de verificación<input className="input" inputMode="numeric" autoComplete="one-time-code" placeholder="123 456" autoFocus value={code} onChange={(e) => setCode(e.target.value)} onKeyDown={enter} /><span className="muted small">{needVerify ? "El que te hemos enviado por correo." : "El de tu app de autenticación, o uno de tus códigos de recuperación."}</span></label>}
    {err && <p className="err small" role="alert">{err}</p>}
    <button className="btn block" disabled={busy} onClick={go}>{busy ? "Entrando…" : "Entrar"}</button>
    <p className="small center">¿No tienes cuenta? <Link href="/registro">Crear cuenta</Link></p>
  </AuthFrame>);
}
