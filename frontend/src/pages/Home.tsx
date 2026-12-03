import { useNavigate } from "react-router-dom";
import { useJobs, useMe, useMonitors } from "../api/hooks";
import {
  IChevron,
  IHistory,
  IRadar,
  ISearch,
  IStar,
  IWand,
} from "../components/Icons";
import { UsernameCheckForm } from "../components/UsernameInput";
import { Button, Empty, ErrorState, Loading } from "../components/ui";
import { JobRow } from "./History";
import { useT } from "../i18n";
import { num } from "../lib/format";
import { useQuickCheck } from "../lib/useQuickCheck";

export default function Home() {
  const { t, lang } = useT();
  const nav = useNavigate();
  const me = useMe().data!;
  const jobs = useJobs();
  const monitors = useMonitors();
  const quick = useQuickCheck();
  const recent = jobs.data?.pages.flatMap((p) => p.items).slice(0, 3) ?? [];

  return (
    <div className="page">
      <div className="topbar">
        <div className="brand">
          <span className="brand-mark">@</span>
          UserHunt
        </div>
        <button
          className="avatar"
          onClick={() => nav("/profile")}
          aria-label={t("tab.profile")}
        >
          {me.photo_url ? (
            <img src={me.photo_url} alt="" />
          ) : (
            me.first_name.slice(0, 1).toUpperCase()
          )}
        </button>
      </div>

      <div>
        <h1 className="page-title">
          {t("home.hello", { name: me.first_name })}
        </h1>
        <p className="page-sub">{t("home.subtitle")}</p>
      </div>

      <UsernameCheckForm onSubmit={quick.run} pending={quick.pending} />

      <div className="balance-card">
        <div style={{ position: "relative", zIndex: 1 }}>
          <div className="lbl">{t("common.balance")}</div>
          <div className="val">
            {num(me.balance, lang)}
            <small>{t("common.requestsWord", { n: me.balance })}</small>
          </div>
        </div>
        <div className="acts">
          <Button size="sm" onClick={() => nav("/shop")}>
            <IStar size={16} /> {t("home.buy")}
          </Button>
          <Button size="sm" variant="ghost" onClick={() => nav("/purchases")}>
            <IHistory size={16} /> {t("home.historyShort")}
          </Button>
        </div>
      </div>

      <div className="section-title">{t("home.actions")}</div>
      <div className="tiles">
        <button className="tile" onClick={() => nav("/search?tab=auto")}>
          <div className="row-icon">
            <ISearch size={19} />
          </div>
          <div>
            <div className="t">{t("home.auto")}</div>
            <div className="s">{t("home.autoHint")}</div>
          </div>
        </button>
        <button className="tile" onClick={() => nav("/search?tab=generator")}>
          <div className="row-icon">
            <IWand size={19} />
          </div>
          <div>
            <div className="t">{t("home.generator")}</div>
            <div className="s">{t("home.generatorHint")}</div>
          </div>
        </button>
        <button className="tile" onClick={() => nav("/monitor")}>
          <div className="row-icon">
            <IRadar size={19} />
          </div>
          <div>
            <div className="t">{t("home.monitor")}</div>
            <div className="s">
              {monitors.data
                ? t("home.monitorsCount", {
                    used: monitors.data.slots_used,
                    total: monitors.data.slots_total,
                  })
                : t("home.monitorHint")}
            </div>
          </div>
        </button>
        <button className="tile" onClick={() => nav("/shop")}>
          <div className="row-icon">
            <IStar size={19} />
          </div>
          <div>
            <div className="t">{t("home.buy")}</div>
            <div className="s">{t("home.buyHint")}</div>
          </div>
        </button>
      </div>

      <div className="section-title">
        {t("home.recent")}
        {recent.length > 0 && (
          <button
            style={{
              background: "none",
              border: 0,
              color: "var(--accent)",
              padding: 0,
              cursor: "pointer",
            }}
            onClick={() => nav("/history")}
          >
            {t("search.history")} <IChevron size={14} />
          </button>
        )}
      </div>
      {jobs.isPending ? (
        <Loading rows={2} />
      ) : jobs.isError ? (
        <ErrorState error={jobs.error} onRetry={() => jobs.refetch()} />
      ) : recent.length === 0 ? (
        <div className="card tinted">
          <Empty icon={<ISearch size={24} />} text={t("home.noRecent")} />
        </div>
      ) : (
        <div className="list">
          {recent.map((j) => (
            <JobRow key={j.id} job={j} />
          ))}
        </div>
      )}
    </div>
  );
}
