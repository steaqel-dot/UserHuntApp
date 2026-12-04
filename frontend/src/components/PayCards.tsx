import type { CryptoAsset, TonWallet } from "../api/types";
import { useT } from "../i18n";
import { num } from "../lib/format";
import { haptic } from "../lib/telegram";

/** How a top-up is paid, as a stack of cards: Telegram Stars (gold), USDT (green) and GRAM (blue).
 * The chosen card lies on top of the stack, open; the others show only their stripe — tap one to
 * bring it forward. The crypto cards show what the connected wallet really holds. */

export type Method = "xtr" | CryptoAsset;

const NAME: Record<Method, string> = {
  xtr: "Telegram Stars",
  gram: "GRAM",
  usdt: "USDT",
};
const STRIPE = 54; // visible part of a card that is not chosen
const OPEN = 196; // height of the chosen card

export const coins = (v: number, a: CryptoAsset) => {
  const d = a === "gram" ? (v >= 100 ? 2 : 3) : 2;
  return String(Math.floor(v * 10 ** d + 1e-9) / 10 ** d);
};

export const coinsUp = (v: number, a: CryptoAsset) => {
  const d = a === "gram" ? 3 : 2;
  return String(Math.ceil(v * 10 ** d - 1e-9) / 10 ** d);
};

const short = (a: string) =>
  a.length > 12 ? `${a.slice(0, 4)}…${a.slice(-4)}` : a;

export function Logo({ m, size = 30 }: { m: Method; size?: number }) {
  return (
    <span className={`pc-logo ${m}`} style={{ width: size, height: size }}>
      {m === "gram" ? (
        <svg
          viewBox="0 0 24 24"
          width={size * 0.56}
          height={size * 0.56}
          fill="none"
        >
          <path
            d="M5 6h14l-7 13z"
            stroke="currentColor"
            strokeWidth="2.4"
            strokeLinejoin="round"
          />
          <path d="M12 6v13" stroke="currentColor" strokeWidth="2.4" />
        </svg>
      ) : m === "usdt" ? (
        <b style={{ fontSize: size * 0.58 }}>$</b>
      ) : (
        <span style={{ fontSize: size * 0.55 }}>⭐</span>
      )}
    </span>
  );
}

function Mark({ m }: { m: Method }) {
  if (m === "gram")
    return (
      <svg className="pc-mark" viewBox="0 0 24 24" fill="none">
        <path
          d="M3 4h18L12 21z"
          stroke="#fff"
          strokeWidth="1.6"
          strokeLinejoin="round"
        />
        <path d="M12 4v17" stroke="#fff" strokeWidth="1.6" />
      </svg>
    );
  return (
    <span className={`pc-mark ${m === "usdt" ? "dollar" : "star"}`}>
      {m === "usdt" ? "$" : "★"}
    </span>
  );
}

export function PayCards({
  methods,
  method,
  onMethod,
  balance,
  checks,
  address,
  name,
  bal,
  balError,
  rates,
  need,
  onConnect,
}: {
  methods: Method[];
  method: Method;
  onMethod: (m: Method) => void;
  /** stars on the UserHunt balance */
  balance: number;
  checks: number;
  /** undefined while the wallet session is restored, null when none is connected */
  address: string | null | undefined;
  name: string | null;
  bal?: TonWallet;
  balError: boolean;
  rates: Record<CryptoAsset, number | null> | null;
  /** coins the chosen amount costs in the chosen crypto */
  need: number | null;
  onConnect: () => void;
}) {
  const { t, lang } = useT();
  const order = [...methods.filter((m) => m !== method), method];
  const have = (m: Method) => (m !== "xtr" && bal ? bal[m] : null);

  const stripeRight = (m: Method) => {
    if (m === "xtr") return t("pay.instant");
    if (address === null) return t("wallet.connect");
    const h = have(m);
    return h != null ? coins(h, m) : "…";
  };

  const open = (m: Method) => {
    if (m === "xtr")
      return (
        <>
          <div className="pc-k">{t("pay.yourBalance")}</div>
          <div className="pc-big">
            {num(balance, lang)}
            <small>⭐</small>
          </div>
          <div className="pc-usd">{t("shop.checksApprox", { n: checks })}</div>
          <div className="pc-ft">
            <span>{t("pay.instantLong")}</span>
          </div>
        </>
      );
    if (address === null)
      return (
        <div className="pc-empty">
          <b>{t("wallet.connectTitle")}</b>
          <span>{t("wallet.connectSub")}</span>
          <button type="button" onClick={onConnect}>
            {t("wallet.connect")}
          </button>
        </div>
      );
    const h = have(m);
    const usd = bal ? bal[`${m}_usd`] : null;
    const rate = rates?.[m];
    const short_ = need != null && h != null && h < need ? need - h : 0;
    return (
      <>
        <div className="pc-k">{t("pay.inWallet")}</div>
        <div className="pc-big">
          {h != null ? (
            coins(h, m)
          ) : balError ? (
            "—"
          ) : (
            <span className="pc-skel" />
          )}
          <small>{NAME[m]}</small>
        </div>
        <div className="pc-usd">
          {balError
            ? t("wallet.err")
            : usd != null
              ? `≈ $${usd.toFixed(2)}`
              : " "}
        </div>
        <div className="pc-ft">
          {rate ? (
            <span>
              {t("wallet.rate", { c: NAME[m], r: num(Math.floor(rate), lang) })}
            </span>
          ) : null}
          {short_ > 0 ? (
            <span className="warn">
              {t("wallet.short", { n: coinsUp(short_, m) })}
            </span>
          ) : name ? (
            <span>{name}</span>
          ) : null}
        </div>
      </>
    );
  };

  return (
    <div
      className="pc-stack"
      style={{ height: (order.length - 1) * STRIPE + OPEN }}
    >
      {methods.map((m) => {
        const i = order.indexOf(m);
        const on = m === method;
        return (
          <div
            key={m}
            className={`pc ${m}${on ? " on" : ""}`}
            style={{ top: i * STRIPE, zIndex: i + 1, height: OPEN }}
            role={on ? undefined : "button"}
            tabIndex={on ? undefined : 0}
            aria-label={on ? undefined : NAME[m]}
            onClick={() => {
              if (on) return;
              haptic.select();
              onMethod(m);
            }}
          >
            <Mark m={m} />
            <div className="pc-hd">
              <Logo m={m} />
              {NAME[m]}
              {on && m !== "xtr" && (bal?.address || address) ? (
                <span className="pc-chip mono">
                  {short(bal?.address || address!)}
                </span>
              ) : (
                <span className="pc-chip">{stripeRight(m)}</span>
              )}
            </div>
            {on && <div className="pc-body">{open(m)}</div>}
          </div>
        );
      })}
    </div>
  );
}
