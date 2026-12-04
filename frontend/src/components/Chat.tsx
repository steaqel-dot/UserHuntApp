import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import type { SupportMsg } from "../api/types";
import { useT } from "../i18n";
import { haptic } from "../lib/telegram";
import { ISend } from "./Icons";

function time(iso: string, lang: string) {
  const d = new Date(iso);
  const today = new Date().toDateString() === d.toDateString();
  return d.toLocaleString(
    lang === "ru" ? "ru-RU" : "en-US",
    today
      ? { hour: "2-digit", minute: "2-digit" }
      : { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" },
  );
}

/**
 * Support conversation. `adminView` flips the sides: in the admin panel the admin's own messages
 * are on the right.
 */
export function Chat({
  items,
  adminView = false,
  sending,
  onSend,
  empty,
  peerName,
}: {
  items: SupportMsg[];
  adminView?: boolean;
  sending: boolean;
  onSend: (text: string) => Promise<unknown>;
  empty?: (fill: (text: string) => void) => ReactNode;
  peerName: string;
}) {
  const { t, lang } = useT();
  const [text, setText] = useState("");
  const end = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLTextAreaElement>(null);

  useLayoutEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [items.length]);
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(140, el.scrollHeight)}px`;
  }, [text]);

  async function send() {
    const v = text.trim();
    if (!v || sending) return;
    try {
      await onSend(v);
      setText("");
      haptic.tap();
    } catch {
      /* the caller shows the error; keep the draft */
    }
  }

  return (
    <div className="chat">
      {items.length === 0 && empty ? (
        empty((v) => {
          setText(v);
          box.current?.focus();
        })
      ) : (
        <div className="chat-list">
          {items.map((m) => {
            const mine = m.from_admin === adminView;
            return (
              <div key={m.id} className={`bubble ${mine ? "mine" : "theirs"}`}>
                {!mine && (
                  <b className="who">
                    {m.from_admin ? t("support.team") : peerName}
                  </b>
                )}
                <p>{m.text}</p>
                <time>
                  {time(m.created_at, lang)}
                  {mine && (
                    <i className={m.read ? "seen" : ""}>
                      {m.read ? "✓✓" : "✓"}
                    </i>
                  )}
                </time>
              </div>
            );
          })}
          <div ref={end} />
        </div>
      )}
      {/* pages animate with transforms, which would pin a fixed bar to the page instead of the screen */}
      {createPortal(
        <div className="chat-bar">
          <textarea
            ref={box}
            rows={1}
            maxLength={2000}
            value={text}
            placeholder={t("support.placeholder")}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (
                e.key === "Enter" &&
                !e.shiftKey &&
                !("ontouchstart" in window)
              ) {
                e.preventDefault();
                send();
              }
            }}
          />
          <button
            className="chat-send"
            disabled={!text.trim() || sending}
            onClick={send}
            aria-label={t("support.send")}
          >
            {sending ? <span className="spinner" /> : <ISend size={20} />}
          </button>
        </div>,
        document.body,
      )}
    </div>
  );
}
