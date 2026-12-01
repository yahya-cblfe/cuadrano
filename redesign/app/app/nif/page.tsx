"use client";
import { useState } from "react";
import { AuthFrame } from "@/components/Auth";
import { api } from "@/lib/api";
import { isNifError, NIF_ERROR, nifTakenMsg, nifValido, normNif } from "@/lib/nif";
/** Last sign-up step when the account has no NIF yet (e.g. Google sign-up). Shell sends here until it is saved. */
export default function PasoNif() {
  const [nif, setNif] = useState(""); const [nifErr, setNifErr] = useState(false); const [taken, setTaken] = useState("");
  const [busy, setBusy] = useState(false); const [err, setErr] = useState("");
  const bad = nif.trim() !== "" && !nifValido(nif);
  const go = async () => {
    if (!nifValido(nif)) return setNifErr(true);
    setBusy(true); setErr("");
    try { await api.updateFiscal({ nif: normNif(nif) }); location.href = "/" + location.search; }   // full load: Inicio/Shell refetch /me (trial starts with the first NIF); keeps ?checkout=
    catch (e) { if (isNifError(e)) setNifErr(true); else if (nifTakenMsg(e)) setTaken(nifTakenMsg(e)); else setErr((e as Error).message); } finally { setBusy(false); }
  };
  return (<AuthFrame title="Un último paso">
    <p className="muted">Necesitamos el NIF o CIF de tu negocio para saber qué facturas son ingresos y cuáles gastos.</p>
    <label>NIF / CIF<input className="input" autoFocus autoComplete="off" autoCapitalize="characters" placeholder="12345678Z o B12345674" aria-invalid={nifErr || bad} aria-describedby="niferr" value={nif} onChange={(e) => { setNif(e.target.value); setNifErr(false); setTaken(""); }} onBlur={() => nif.trim() && setNifErr(!nifValido(nif))} onKeyDown={(e) => e.key === "Enter" && go()} />
      {(nifErr || (bad && nif.length >= 9)) ? <span id="niferr" className="err small" role="alert">{NIF_ERROR}</span> : taken && <span id="niferr" className="err small" role="alert">{taken}</span>}</label>
    {err && <p className="err small" role="alert">{err}</p>}
    <button className="btn block" disabled={busy || !nif.trim() || bad || !!taken} onClick={go}>{busy ? "Guardando…" : "Continuar"}</button>
  </AuthFrame>);
}
