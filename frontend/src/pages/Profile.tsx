import type { ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { useMe, useSetLanguage } from "../api/hooks";
import type { Lang } from "../api/types";
import {
  IChevron,
  IGift,
  IGlobe,
  IHeart,
  IHistory,
  IRadar,
  IReceipt,
  IShield,
} from "../components/Icons";
import { Seg, useErrorText, useToast } from "../components/ui";
import { useT } from "../i18n";
import { num } from "../lib/format";

function NavRow({
  icon,
  title,
  sub,
  to,
}: {
  icon: ReactNode;
  title: string;
  sub?: string;
  to: string;
}) {
  const nav = useNavigate();
  return (
    <button className="row" onClick={() => nav(to)}>
      <div className="row-icon">{icon}</div>
      <div className="grow">
        <div className="title">{title}</div>
        {sub && <div className="sub">{sub}</div>}
      </div>
      <IChevron className="chev" size={18} />
    </button>
  );
}

export default function Profile() {
  const { t, lang, setLang } = useT();
  const me = useMe().data!;
  const setLanguage = useSetLanguage();
  const toast = useToast();
  const errText = useErrorText();

  async function changeLang(l: Lang) {
    const prev = lang;
    setLang(l);
    try {
      await setLanguage.mutateAsync(l);
    } catch (e) {
      setLang(prev);
      toast(errText(e), "error");
    }
  }

  return (
    <div className="page">
      <div className="profile-head">
        <div className="avatar xl">
          {me.photo_url ? (
            <img src={me.photo_url} alt="" />
          ) : (
            me.first_name.slice(0, 1).toUpperCase()
          )}
        </div>
        <div style={{ minWidth: 0 }}>
          <h1 className="page-title">{me.first_name}</h1>
          {me.username && (
            <div className="muted" style={{ marginTop: 4 }}>
              @{me.username}
            </div>
          )}
        </div>
      </div>

      <div className="stats">
        <div className="stat">
          <div className="v">{num(me.balance, lang)}</div>
          <div className="l">{t("common.requestsWord", { n: me.balance })}</div>
        </div>
        <div className="stat">
          <div className="v">
            {me.monitors_used}/{me.monitor_slots}
          </div>
          <div className="l">{t("monitor.slots")}</div>
        </div>
      </div>

      <div className="list">
        <NavRow
          icon={<IHistory size={18} />}
          title={t("profile.history")}
          to="/history"
        />
        <NavRow
          icon={<IReceipt size={18} />}
          title={t("profile.purchases")}
          sub={t("profile.operations")}
          to="/purchases"
        />
        <NavRow
          icon={<IHeart size={18} />}
          title={t("profile.favorites")}
          sub={me.favorites_count ? String(me.favorites_count) : undefined}
          to="/favorites"
        />
        <NavRow
          icon={<IRadar size={18} />}
          title={t("profile.monitoring")}
          sub={t("monitor.slotsUsed", {
            used: me.monitors_used,
            total: me.monitor_slots,
          })}
          to="/monitor"
        />
        <NavRow
          icon={<IGift size={18} />}
          title={t("profile.referrals")}
          to="/referrals"
        />
      </div>

      <div
        className="card"
        style={{ display: "flex", flexDirection: "column", gap: 14 }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 14 }}>
          <div className="row-icon">
            <IGlobe size={18} />
          </div>
          <b>{t("profile.language")}</b>
        </div>
        <Seg
          value={lang}
          onChange={changeLang}
          options={[
            { v: "ru", l: "Русский" },
            { v: "en", l: "English" },
          ]}
        />
      </div>

      {me.is_admin && (
        <div className="list">
          <NavRow
            icon={<IShield size={18} />}
            title={t("profile.admin")}
            to="/admin"
          />
        </div>
      )}

      <p className="footnote">UserHunt · ID {me.id}</p>
    </div>
  );
}
