import type { ReactNode } from "react";
export function Loading({ label = "Cargando…", rows = 4 }: { label?: string; rows?: number }) {
  return (<div className="loading" role="status" aria-live="polite"><span className="sr">{label}</span>{Array.from({ length: rows }).map((_, i) => <div key={i} className="sk" style={{ width: `${90 - i * 12}%` }} />)}</div>);
}
export function ErrorBox({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (<div className="errorbox" role="alert"><strong>Algo no ha cuadrado.</strong><p>{message}</p>{onRetry && <button className="btn sm ghost" onClick={onRetry}>Reintentar</button>}</div>);
}
export function Empty({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (<div className="empty"><strong>{title}</strong>{children && <p>{children}</p>}{action}</div>);
}
