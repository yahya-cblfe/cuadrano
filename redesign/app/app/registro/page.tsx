"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { AuthFrame, GoogleButton, PASSWORD_RULE, passwordOk } from "@/components/Auth";
import { api } from "@/lib/api";
import { isNifError, NIF_ERROR, nifTakenMsg, nifValido, normNif } from "@/lib/nif";
import { afterAuth, goCheckout, normPeriod, type Period } from "@/lib/checkout";
export default function Registro() {
  const [name, setName] = useState(""); const [email, setEmail] = useState(""); const [pw, setPw] = useState("");
  const [acepta, setAcepta] = useState(false);
  const [plan, setPlan] = useState<"free" | "pro" | "founder" | undefined>();
  const [period, setPeriod] = useState<Period>("mes");
  const [busy, setBusy] = useState(false); const [err, setErr] = useState(""); const [payFail, setPayFail] = useState(false); const [verify, setVerify] = useState(false); const [vcode, setVcode] = useState(""); const [vmsg, setVmsg] = useState("");
  useEffect(() => {
    const q = new URLSearchParams(location.search), v = q.get("plan");
    if (v === "free" || v === "pro" || v === "founder") setPlan(v);
    setPeriod(normPeriod(q.get("period")));
    if (q.get("error") === "terms_required") setErr("Acepta los Términos y la Política de privacidad para continuar.");
  }, []);
  const ok = passwordOk(pw);
  const [nif, setNif] = useState(""); const [nifErr, setNifErr] = useState(false); const [nifTaken, setNifTaken] = useState("");
  const nifBad = nif.trim() !== "" && !nifValido(nif);
  const go = async () => {
    if (!name || !email) return setErr("Completa tu nombre y tu correo.");
    if (!nif.trim() || !nifValido(nif)) { setNifErr(true); return setErr(""); }
    if (!ok) return setErr(PASSWORD_RULE);
    if (!acepta) return setErr("Acepta los Términos y la Política de privacidad para continuar.");
    setBusy(true); setErr("");
    try {
      const r = await api.register({ name, email, password: pw, acepta_terminos: true, terminos_aceptados_en: new Date().toISOString(), nif: normNif(nif), ...(plan ? { plan, period } : {}) });
      if (r?.verify) { setVerify(true); return; }   // no session until the e-mail is verified; the backend keeps checkout_pendiente
      if (r?.checkout) {
        try { if (await goCheckout(period)) return; }
        catch { setPayFail(true); return; }
      }
      location.href = "/";
    } catch (e) { if (isNifError(e)) setNifErr(true); else if (nifTakenMsg(e)) setNifTaken(nifTakenMsg(e)); else setErr((e as Error).message); } finally { setBusy(false); }
  };
  const confirm = async () => {
    if (!vcode.trim()) return setErr("Escribe el código de 6 cifras.");
    setBusy(true); setErr("");
    try { afterAuth(await api.verifyEmail({ email, code: vcode.trim() })); } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  if (verify) return (<AuthFrame title="Revisa tu correo">
    <p>Te hemos enviado un código de 6 cifras a <strong>{email}</strong> para confirmar tu cuenta.</p>
    <label>Código<input className="input" inputMode="numeric" autoComplete="one-time-code" placeholder="123 456" autoFocus value={vcode} onChange={(e) => setVcode(e.target.value)} onKeyDown={(e) => e.key === "Enter" && confirm()} /></label>
    {err && <p className="err small" role="alert">{err}</p>}
    {vmsg && <p className="muted small" role="status">{vmsg}</p>}
    <button className="btn block" disabled={busy} onClick={confirm}>{busy ? "Comprobando…" : "Confirmar"}</button>
    <p className="muted small">{plan === "pro" || plan === "founder" ? "Al confirmarla te llevaremos al pago de Pro. 14 días gratis. Pones tu tarjeta y no se cobra nada hasta el día 15. Cancela cuando quieras." : "Al confirmarla entrarás en tu cuenta."} ¿No te ha llegado? <button type="button" className="linkbtn" onClick={() => api.resendEmailCode({ email }).catch(() => {}).finally(() => setVmsg("Si hay una cuenta pendiente de confirmar con este correo, te hemos enviado un código nuevo."))}>Reenviar código</button></p>
  </AuthFrame>);
  return (<AuthFrame title="Crear cuenta">
    {(plan === "pro" || plan === "founder") && <p className="muted small">Plan elegido: <strong>{plan === "pro" ? "Pro" : "Pro · Fundador"}</strong> · pago {period === "año" ? "anual" : "mensual"}</p>}
    {(plan === "pro" || plan === "founder") && <p className="muted small">14 días gratis. Pones tu tarjeta y no se cobra nada hasta el día 15. Cancela cuando quieras.</p>}
    <GoogleButton label="Registrarse con Google" disabled={!acepta} extra={() => ({ acepta_terminos: "true", terminos_aceptados_en: new Date().toISOString(), ...(plan ? { plan, period } : {}) })} />
    <label>Nombre<input className="input" autoComplete="name" placeholder="Tu nombre o el de tu negocio" value={name} onChange={(e) => setName(e.target.value)} /></label>
    <label>Correo electrónico<input className="input" type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} /></label>
    <label>NIF / CIF<input className="input" autoComplete="off" autoCapitalize="characters" placeholder="12345678Z o B12345674" aria-invalid={nifErr || nifBad} aria-describedby="niferr" value={nif} onChange={(e) => { setNif(e.target.value); setNifErr(false); setNifTaken(""); }} onBlur={() => nif.trim() && setNifErr(!nifValido(nif))} />
      {(nifErr || (nifBad && nif.length >= 9)) ? <span id="niferr" className="err small" role="alert">{NIF_ERROR}</span> : nifTaken ? <span id="niferr" className="err small" role="alert">{nifTaken}</span> : <span id="niferr" className="muted small">El de tu negocio. Lo usamos para saber qué es ingreso y qué es gasto.</span>}</label>
    <label>Contraseña<input className="input" type="password" autoComplete="new-password" aria-describedby="pwrule" value={pw} onChange={(e) => setPw(e.target.value)} onKeyDown={(e) => e.key === "Enter" && go()} /></label>
    <p id="pwrule" className={"small " + (pw && !ok ? "err" : "muted")}>{pw && ok ? "✓ " : ""}{PASSWORD_RULE}</p>
    {err && <p className="err small" role="alert">{err}</p>}
    {payFail && <div className="errorbox" role="alert"><strong>Tu cuenta está creada, pero no hemos podido abrir el pago.</strong><p>Vuelve a intentarlo; también puedes hacerlo luego desde Ajustes → Plan.</p>
      <div className="actions"><button className="btn" disabled={busy} onClick={async () => { setBusy(true); try { if (!(await goCheckout(period))) location.href = "/"; } catch { setPayFail(true); } finally { setBusy(false); } }}>{busy ? "Redirigiendo…" : "Reintentar pago"}</button><a className="btn ghost" href="/">Ahora no</a></div></div>}
    <label className="check" style={{ flexDirection: "row", alignItems: "flex-start", gap: 8, fontWeight: 400 }}><input type="checkbox" required checked={acepta} onChange={(e) => setAcepta(e.target.checked)} /><span>Acepto los <a href="https://cuadrano.com/terminos" target="_blank" rel="noopener">Términos</a> y la <a href="https://cuadrano.com/privacidad" target="_blank" rel="noopener">Política de privacidad</a></span></label>
    <button className="btn block" disabled={busy || !acepta || nifBad || !!nifTaken} onClick={go}>{busy ? "Creando…" : plan === "pro" ? "Crear cuenta · Pro" : plan === "founder" ? "Crear cuenta · Fundador" : "Crear cuenta gratis"}</button>
    <p className="small center">¿Ya tienes cuenta? <Link href="/entrar">Entrar</Link></p>
  </AuthFrame>);
}
