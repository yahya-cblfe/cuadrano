"use client";
import Link from "next/link";
import { useState } from "react";
import { AuthFrame } from "@/components/Auth";
import { api } from "@/lib/api";
export default function Recuperar() {
  const [email, setEmail] = useState(""); const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false); const [err, setErr] = useState("");
  const go = async () => { if (!email) return setErr("Escribe tu correo."); setBusy(true); setErr("");
    try { await api.forgotPassword({ email }); setSent(true); } catch (e) { setErr((e as Error).message); } finally { setBusy(false); } };
  return (<AuthFrame title="He olvidado mi contraseña">
    {sent ? (<p>Si existe una cuenta con <strong>{email}</strong>, te hemos enviado un enlace para crear una contraseña nueva. Caduca en 1 hora.</p>) : (<>
      <p className="muted">Te enviaremos un enlace para crear una contraseña nueva.</p>
      <label>Correo electrónico<input className="input" type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} onKeyDown={(e) => e.key === "Enter" && go()} /></label>
      {err && <p className="err small" role="alert">{err}</p>}
      <button className="btn block" disabled={busy} onClick={go}>{busy ? "Enviando…" : "Enviar enlace"}</button></>)}
    <p className="small center"><Link href="/entrar">Volver a entrar</Link></p>
  </AuthFrame>);
}
