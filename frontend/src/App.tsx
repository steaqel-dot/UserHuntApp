import { useEffect } from 'react';
import { HashRouter, MemoryRouter, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom';
import { ApiError } from './api/client';
import { useMe } from './api/hooks';
import { IAlert, IShield } from './components/Icons';
import { TabBar } from './components/TabBar';
import { ErrorState, Loading } from './components/ui';
import { useT } from './i18n';
import { BOT_USERNAME, insideTelegram, setAppLinks, tg } from './lib/telegram';
import Home from './pages/Home';
import Tools from './pages/Tools';
import Search from './pages/Search';
import SearchJob from './pages/SearchJob';
import Monitor from './pages/Monitor';
import Shop from './pages/Shop';
import Profile from './pages/Profile';
import UsernamePage from './pages/Username';
import History from './pages/History';
import Favorites from './pages/Favorites';
import Purchases from './pages/Purchases';
import Referrals from './pages/Referrals';
import Support from './pages/Support';
import Admin from './pages/admin/Admin';

const ROOTS = ['/', '/tools', '/profile'];

/** Wires Telegram's native BackButton to the router. */
function BackButtonSync() {
  const loc = useLocation();
  const nav = useNavigate();
  useEffect(() => {
    const bb = tg?.BackButton;
    if (!bb) return;
    const onBack = () => nav(-1);
    if (ROOTS.includes(loc.pathname)) bb.hide();
    else bb.show();
    bb.onClick(onBack);
    return () => {
      bb.offClick(onBack);
    };
  }, [loc.pathname, nav]);
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [loc.pathname]);
  return null;
}

/** Handles deep links: startapp=u_<name> opens a card, support / sup_<id> open the support chat
 * (user / admin side), ref_<code> is processed server-side on first auth. */
function StartParam() {
  const nav = useNavigate();
  useEffect(() => {
    // the bot's «Open» button passes it as ?sp= (web_app buttons carry no start_param)
    const sp = tg?.initDataUnsafe.start_param || new URLSearchParams(location.search).get('sp') || undefined;
    if (sp?.startsWith('u_')) nav(`/u/${sp.slice(2)}`);
    else if (sp === 'support') nav('/support');
    else if (sp?.startsWith('sup_')) nav(`/admin/support/${sp.slice(4)}`);
  }, []);
  return null;
}

function Shell() {
  const { t, setLang } = useT();
  const me = useMe();

  useEffect(() => {
    if (me.data?.language) setLang(me.data.language);
  }, [me.data?.language, setLang]);
  if (me.data) setAppLinks(me.data.bot_username, me.data.mini_app_short_name);

  if (!insideTelegram) {
    return (
      <div className="page center-screen">
        <div className="state">
          <div className="ico">
            <IShield size={26} />
          </div>
          <h2 style={{ fontSize: 22, fontWeight: 800 }}>UserHunt</h2>
          <p>{t('err.outside', { bot: BOT_USERNAME })}</p>
          <a className="btn primary" href={`https://t.me/${BOT_USERNAME}`}>
            @{BOT_USERNAME}
          </a>
        </div>
      </div>
    );
  }

  if (me.isPending) {
    return (
      <div className="page safe-top">
        <div className="skeleton" style={{ height: 90, borderRadius: 22 }} />
        <Loading rows={4} />
      </div>
    );
  }
  if (me.isError) {
    return (
      <div className="page center-screen">
        <ErrorState error={me.error} onRetry={() => me.refetch()} />
      </div>
    );
  }
  if (me.data.is_blocked) {
    return (
      <div className="page center-screen">
        <div className="state err">
          <div className="ico">
            <IAlert size={26} />
          </div>
          <p>{t('err.BLOCKED')}</p>
        </div>
      </div>
    );
  }

  return (
    <div className="app">
      <BackButtonSync />
      <StartParam />
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/tools" element={<Tools />} />
        <Route path="/search" element={<Search />} />
        <Route path="/search/:id" element={<SearchJob />} />
        <Route path="/monitor" element={<Monitor />} />
        <Route path="/shop" element={<Shop />} />
        <Route path="/profile" element={<Profile />} />
        <Route path="/u/:username" element={<UsernamePage />} />
        <Route path="/history" element={<History />} />
        <Route path="/favorites" element={<Favorites />} />
        <Route path="/purchases" element={<Purchases />} />
        <Route path="/referrals" element={<Referrals />} />
        <Route path="/support" element={<Support />} />
        {me.data.is_admin && <Route path="/admin/*" element={<Admin />} />}
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
      <TabBar />
    </div>
  );
}

// The offline demo may open inside a sandboxed preview (about:srcdoc), where hash URLs cannot be built.
const Router = import.meta.env.MODE === 'demo' ? MemoryRouter : HashRouter;

export default function App() {
  return (
    <Router>
      <Shell />
    </Router>
  );
}

export function isAuthError(e: unknown) {
  return e instanceof ApiError && e.status === 401;
}
