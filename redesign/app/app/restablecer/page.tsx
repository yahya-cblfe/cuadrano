"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { AuthFrame, PASSWORD_RULE, passwordOk } from "@/components/Auth";
import { api } from "@/lib/api";
export default function Restablecer() {
  const [token, setToken] = useState<string | null>(null);
  const [pw, setPw] = useState(""); const [pw2, setPw2] = useState("");
  const [busy, setBusy] = useState(false); const [err, setErr] = useState(""); const [done, setDone] = useState(false);
  useEffect(() => { setToken(new URLSearchParams(location.search).get("token") ?? ""); }, []);
  const go = async () => {
    if (!passwordOk(pw)) return setErr(PASSWORD_RULE); if (pw !== pw2) return setErr("Las contraseñas no coinciden.");
    setBusy(true); setErr("");
    try { await api.resetPassword({ token: token!, password: pw }); setDone(true); } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  return (<AuthFrame title="Nueva contraseña">
    {token === null ? null : !token ? (<p className="err">El enlace no es válido o ha caducado. <Link href="/recuperar">Pide uno nuevo</Link>.</p>) : done ? (
      <><p>Contraseña cambiada.</p><Link className="btn block" href="/entrar">Entrar</Link></>) : (<>
      <label>Contraseña nueva<input className="input" type="password" autoComplete="new-password" value={pw} onChange={(e) => setPw(e.target.value)} /></label>
      <label>Repite la contraseña<input className="input" type="password" autoComplete="new-password" value={pw2} onChange={(e) => setPw2(e.target.value)} onKeyDown={(e) => e.key === "Enter" && go()} /></label>
      <p className={"small " + (pw && !passwordOk(pw) ? "err" : "muted")}>{PASSWORD_RULE}</p>
      {err && <p className="err small" role="alert">{err}</p>}
      <button className="btn block" disabled={busy} onClick={go}>{busy ? "Guardando…" : "Guardar contraseña"}</button></>)}
  </AuthFrame>);
}
