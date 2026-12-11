import { createContext, useCallback, useContext, useEffect, useRef, useState, type ButtonHTMLAttributes, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { ApiError } from '../api/client';
import { useT, type TKey } from '../i18n';
import { BOT_USERNAME, haptic } from '../lib/telegram';
import { IAlert, IInfo } from './Icons';

// ---------- Button ----------
export function Button({
  variant = 'primary',
  size,
  block,
  loading,
  className = '',
  children,
  disabled,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: 'primary' | 'secondary' | 'ghost' | 'danger';
  size?: 'sm';
  block?: boolean;
  loading?: boolean;
}) {
  return (
    <button className={`btn ${variant} ${size ?? ''} ${block ? 'block' : ''} ${className}`} disabled={disabled || loading} {...rest}>
      {loading ? <span className="spinner" /> : children}
    </button>
  );
}

// ---------- Toast ----------
type ToastKind = 'info' | 'error' | 'success';
const ToastCtx = createContext<(msg: string, kind?: ToastKind) => void>(() => {});

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toast, setToast] = useState<{ msg: string; kind: ToastKind; id: number } | null>(null);
  const show = useCallback((msg: string, kind: ToastKind = 'info') => {
    if (kind === 'error') haptic.error();
    if (kind === 'success') haptic.success();
    setToast({ msg, kind, id: Date.now() });
  }, []);
  useEffect(() => {
    if (!toast) return;
    const h = setTimeout(() => setToast(null), 3200);
    return () => clearTimeout(h);
  }, [toast]);
  return (
    <ToastCtx.Provider value={show}>
      {children}
      {toast &&
        createPortal(
          <div className="toast-wrap">
            <div key={toast.id} className={`toast ${toast.kind}`}>
              {toast.msg}
            </div>
          </div>,
          document.body,
        )}
    </ToastCtx.Provider>
  );
}
export const useToast = () => useContext(ToastCtx);

/** Maps an API error to a localized message. */
export function useErrorText() {
  const { t } = useT();
  return (e: unknown) => {
    if (e instanceof ApiError) {
      const key = `err.${e.code}` as TKey;
      const details = e.details && typeof e.details === 'object' ? (e.details as Record<string, string | number>) : {};
      const translated = t(key, { ...details, bot: BOT_USERNAME });
      if (translated !== key) return translated;
      return e.message || t('err.generic');
    }
    return t('err.generic');
  };
}

// ---------- Sheet ----------
export function Sheet({ open, onClose, title, children }: { open: boolean; onClose: () => void; title?: string; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  const drag = useRef<{ id: number; y0: number; t0: number; dy: number } | null>(null);
  if (!open) return null;

  const setY = (y: number) => {
    if (ref.current) ref.current.style.transform = y ? `translateY(${y}px)` : '';
  };
  // Pull the grabber down to close; let go early and it springs back.
  const down = (e: React.PointerEvent) => {
    drag.current = { id: e.pointerId, y0: e.clientY, t0: performance.now(), dy: 0 };
    e.currentTarget.setPointerCapture(e.pointerId);
    ref.current?.classList.remove('settle');
    ref.current?.classList.add('dragging');
  };
  const move = (e: React.PointerEvent) => {
    const d = drag.current;
    if (!d || d.id !== e.pointerId) return;
    const raw = e.clientY - d.y0;
    d.dy = raw > 0 ? raw : raw / 6; // resist dragging upwards
    setY(d.dy);
  };
  const up = (e: React.PointerEvent) => {
    const d = drag.current;
    if (!d || d.id !== e.pointerId) return;
    drag.current = null;
    const el = ref.current;
    el?.classList.remove('dragging');
    el?.classList.add('settle');
    const speed = d.dy / Math.max(performance.now() - d.t0, 1);
    if (d.dy > 110 || (d.dy > 30 && speed > 0.6)) {
      setY(el?.offsetHeight ?? 600);
      haptic.tap();
      setTimeout(onClose, 220);
    } else setY(0);
  };

  return createPortal(
    <div className="overlay" onClick={onClose}>
      <div ref={ref} className="sheet" onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true">
        <div className="grab-zone" onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up}>
          <div className="grab" />
        </div>
        {title && <h3>{title}</h3>}
        {children}
      </div>
    </div>,
    document.body,
  );
}

// ---------- States ----------
export function Loading({ rows = 3 }: { rows?: number }) {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      {Array.from({ length: rows }).map((_, i) => (
        <div key={i} className="skeleton" style={{ height: 60 }} />
      ))}
    </div>
  );
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { t } = useT();
  const text = useErrorText()(error);
  return (
    <div className="state err">
      <div className="ico">
        <IAlert size={26} />
      </div>
      <p>{text}</p>
      {onRetry && (
        <Button variant="secondary" size="sm" onClick={onRetry}>
          {t('common.retry')}
        </Button>
      )}
    </div>
  );
}

export function Empty({ icon, text, action }: { icon: ReactNode; text: string; action?: ReactNode }) {
  return (
    <div className="state">
      <div className="ico">{icon}</div>
      <p>{text}</p>
      {action}
    </div>
  );
}

export function Notice({ kind = 'info', children }: { kind?: 'info' | 'warn' | 'err'; children: ReactNode }) {
  return (
    <div className={`notice ${kind === 'info' ? '' : kind}`}>
      {kind === 'info' ? <IInfo size={18} /> : <IAlert size={18} />}
      <div>{children}</div>
    </div>
  );
}

// ---------- form bits ----------
export function Seg<T extends string>({ value, options, onChange }: { value: T; options: { v: T; l: string }[]; onChange: (v: T) => void }) {
  return (
    <div className="seg">
      {options.map((o) => (
        <button
          key={o.v}
          type="button"
          className={o.v === value ? 'on' : ''}
          onClick={() => {
            haptic.select();
            onChange(o.v);
          }}
        >
          {o.l}
        </button>
      ))}
    </div>
  );
}

export function Stepper({ value, min, max, onChange }: { value: number; min: number; max: number; onChange: (n: number) => void }) {
  return (
    <div className="stepper">
      <button type="button" onClick={() => value > min && (haptic.select(), onChange(value - 1))} aria-label="-">
        −
      </button>
      <span>{value}</span>
      <button type="button" onClick={() => value < max && (haptic.select(), onChange(value + 1))} aria-label="+">
        +
      </button>
    </div>
  );
}

export function Switch({ checked, onChange, label }: { checked: boolean; onChange: (v: boolean) => void; label: string }) {
  return (
    <label className="switch">
      <span>{label}</span>
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      <span className="track" />
    </label>
  );
}
