import { useEffect, useRef } from 'react';
import type { ButtonHTMLAttributes, ReactNode } from 'react';
import { ArrowUpRight, Inbox, X } from 'lucide-react';
export function Button({ children, variant = 'primary', className = '', ...props }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: 'primary' | 'secondary' | 'ghost' }) {
  return <button className={`button button-${variant} ${className}`} {...props}>{children}</button>;
}
export function Badge({ children, tone = 'neutral' }: { children: ReactNode; tone?: 'green' | 'amber' | 'blue' | 'neutral' }) { return <span className={`badge badge-${tone}`}><span className="badge-dot" />{children}</span>; }
const AVATAR_HUES = [245, 265, 290, 320, 175, 200, 25, 145];
export function Avatar({ name }: { name: string }) {
  const hue = AVATAR_HUES[[...name].reduce((sum, ch) => sum + ch.charCodeAt(0), 0) % AVATAR_HUES.length];
  const initials = name.split(/\s+/).filter(Boolean).slice(0, 2).map(part => part[0]).join('').toUpperCase();
  return <span className="person-avatar" aria-hidden="true" style={{ background: `linear-gradient(135deg, hsl(${hue} 80% 62%), hsl(${hue + 30} 75% 52%))` }}>{initials}</span>;
}
export function PageHeading({ eyebrow, title, description, action }: { eyebrow: string; title: string; description: string; action?: ReactNode }) {
  return <div className="page-heading"><div><p className="eyebrow">{eyebrow}</p><h1>{title}</h1><p className="page-description">{description}</p></div>{action && <div className="heading-action">{action}</div>}</div>;
}
export function EmptyState({ title, description, icon }: { title: string; description: string; icon?: ReactNode }) { return <div className="empty-state"><div className="empty-icon">{icon ?? <Inbox size={27} />}</div><h2>{title}</h2><p>{description}</p><span className="foundation-label">PLANNED MODULE <ArrowUpRight size={13} /></span></div>; }
export function Dialog({ title, children, onClose }: { title: string; children: ReactNode; onClose: () => void }) {
  const ref = useRef<HTMLElement>(null);
  const close = useRef(onClose);
  useEffect(() => { close.current = onClose; }, [onClose]);
  useEffect(() => {
    const trigger = document.activeElement as HTMLElement | null;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    ref.current?.querySelector<HTMLElement>('button')?.focus();
    const trap = (e: KeyboardEvent) => {
      if (e.key === 'Escape') { close.current(); return; }
      if (e.key !== 'Tab') return;
      const items = Array.from(ref.current?.querySelectorAll<HTMLElement>('button:not(:disabled), a, input:not(:disabled), select:not(:disabled)') ?? []);
      if (e.shiftKey && document.activeElement === items[0]) { e.preventDefault(); items.at(-1)?.focus(); }
      else if (!e.shiftKey && document.activeElement === items.at(-1)) { e.preventDefault(); items[0]?.focus(); }
    };
    window.addEventListener('keydown', trap);
    return () => { window.removeEventListener('keydown', trap); document.body.style.overflow = previousOverflow; trigger?.focus(); };
  }, []);
  return <div className="dialog-backdrop" onClick={onClose}><section ref={ref} role="dialog" aria-modal="true" aria-labelledby="dialog-title" className="dialog" onClick={e => e.stopPropagation()}><div className="panel-heading"><h2 id="dialog-title">{title}</h2><button className="icon-button" onClick={onClose} aria-label="Close dialog"><X size={20} /></button></div>{children}</section></div>;
}
