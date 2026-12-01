"use client";
import type { ReactNode } from "react";
import { Mark } from "./Logo";
import { api, isMock } from "@/lib/api";
export const PASSWORD_RULE = "Mínimo 10 caracteres, con letras y números.";
export const passwordOk = (p: string) => p.length >= 10 && /[A-Za-zÀ-ÿ]/.test(p) && /\d/.test(p);
export function AuthFrame({ title, children }: { title: string; children: ReactNode }) {
  return (<main className="auth"><div className="authbox fadein">
    {isMock && <p className="demo-inline">Modo demostración · no se envía nada</p>}
    <a href="https://cuadrano.com" className="brand big"><Mark size={28} />Cuadrano</a>
    <h1 className="h1">{title}</h1>{children}
    <p className="muted small center legal-links"><a href="https://cuadrano.com/privacidad">Privacidad</a> · <a href="https://cuadrano.com/terminos">Términos</a></p>
  </div></main>);
}
export function GoogleButton({ label = "Iniciar sesión con Google", disabled = false, extra }: { label?: string; disabled?: boolean; extra?: () => Record<string, string> }) {
  if (disabled) return (<><button type="button" className="btn ghost block" disabled><span className="g" aria-hidden="true">G</span>{label}</button>
    <p className="muted tiny center">Con Google solo vemos tu nombre y tu correo.</p>
    <div className="or"><span>o con tu correo</span></div></>);
  return (<><a className="btn ghost block" href={api.googleLoginUrl("/", extra ? extra() : {})} onClick={extra ? (e) => { e.currentTarget.href = api.googleLoginUrl("/", extra()); } : undefined}><span className="g" aria-hidden="true">G</span>{label}</a>
    <p className="muted tiny center">Con Google solo vemos tu nombre y tu correo.</p>
    <div className="or"><span>o con tu correo</span></div></>);
}
