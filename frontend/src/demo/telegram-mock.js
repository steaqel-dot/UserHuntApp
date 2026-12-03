// Demo-only Telegram.WebApp stand-in for the static preview.
(function () {
  var noop = function () {};
  var btn = { show: noop, hide: noop, onClick: noop, offClick: noop, isVisible: false };
  window.Telegram = {
    WebApp: {
      initData: 'demo',
      initDataUnsafe: { user: { id: 777, first_name: 'Alex', username: 'alex', language_code: 'ru' } },
      version: '8.0', platform: 'web', colorScheme: 'light', themeParams: {},
      isExpanded: true, isFullscreen: false, viewportStableHeight: window.innerHeight,
      safeAreaInset: { top: 0, bottom: 0, left: 0, right: 0 }, contentSafeAreaInset: { top: 0, bottom: 0, left: 0, right: 0 },
      isVersionAtLeast: function () { return true; },
      ready: noop, expand: noop, requestFullscreen: noop, disableVerticalSwipes: noop,
      setHeaderColor: noop, setBackgroundColor: noop, setBottomBarColor: noop,
      onEvent: noop, offEvent: noop,
      BackButton: btn, MainButton: btn,
      HapticFeedback: { impactOccurred: noop, notificationOccurred: noop, selectionChanged: noop },
      openInvoice: function (u, cb) { setTimeout(function () { cb && cb('paid'); }, 700); },
      showConfirm: function (m, cb) { cb && cb(window.confirm(m)); },
      requestWriteAccess: function (cb) { cb && cb(true); },
      shareMessage: function (id, cb) { cb && cb(true); },
      openLink: function (u) { window.open(u, '_blank'); },
      openTelegramLink: function (u) { window.open(u, '_blank'); },
    },
  };
})();
