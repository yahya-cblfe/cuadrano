export function Mark({ size = 22 }: { size?: number }) {
  return (<svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true"><g fill="none" stroke="currentColor" strokeWidth="3"><rect x="1.5" y="1.5" width="29" height="29" /><path d="M16 1.5v29M1.5 16h29" /></g><rect x="16" y="16" width="14.5" height="14.5" fill="currentColor" /></svg>);
}
