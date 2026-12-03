import { useState } from "react";
import { useT, type TKey } from "../i18n";
import { normalizeUsername, usernameIssue } from "../lib/format";
import { IArrowRight } from "./Icons";

export function UsernameCheckForm({
  onSubmit,
  pending,
  autoFocus,
}: {
  onSubmit: (u: string) => void;
  pending: boolean;
  autoFocus?: boolean;
}) {
  const { t } = useT();
  const [raw, setRaw] = useState("");
  const u = normalizeUsername(raw);
  const issue = u ? usernameIssue(u) : null;
  const showIssue =
    u.length > 0 &&
    issue &&
    !(
      issue === "short" &&
      u.length < 4 &&
      document.activeElement?.tagName === "INPUT"
    );

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (u && !issue) onSubmit(u);
      }}
    >
      <div className={`searchbar ${showIssue ? "invalid" : ""}`}>
        <span className="at">@</span>
        <input
          value={raw}
          onChange={(e) => setRaw(e.target.value)}
          placeholder={t("home.quickPlaceholder")}
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
          autoFocus={autoFocus}
          enterKeyHint="search"
          maxLength={40}
          aria-label={t("home.quickCheck")}
        />
        <button
          type="submit"
          className="go"
          disabled={!u || !!issue || pending}
          aria-label={t("home.check")}
        >
          {pending ? <span className="spinner" /> : <IArrowRight size={20} />}
        </button>
      </div>
      {showIssue ? (
        <div className="hint error searchbar-hint">
          {t(`search.invalid.${issue}` as TKey)}
        </div>
      ) : (
        <div className="hint searchbar-hint">{t("home.cost")}</div>
      )}
    </form>
  );
}
