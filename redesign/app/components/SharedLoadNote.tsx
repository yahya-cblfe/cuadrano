/** Aviso discreto: el escaneo de Gmail/Drive, las subidas y Telegram comparten el mismo procesamiento. Solo para planes con fuentes (no se muestra en tarjetas bloqueadas). */
export function SharedLoadNote() {
  return (<p className="note"><svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"><circle cx="12" cy="12" r="9" /><path d="M12 11v5M12 7.5v.01" /></svg><span>Si escaneas Gmail/Drive y subes facturas o las envías por Telegram a la vez, todo tardará más: comparten el mismo procesamiento.</span></p>);
}
