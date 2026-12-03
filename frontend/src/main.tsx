import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';
import { ApiError } from './api/client';
import { ToastProvider } from './components/ui';
import { I18nProvider } from './i18n';
import { initTelegram } from './lib/telegram';
import { watchForUpdates } from './lib/updates';
import './styles/app.css';

initTelegram();
watchForUpdates();

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      // Do not retry client errors (auth, validation, not found); retry network/5xx twice.
      retry: (count, err) => !(err instanceof ApiError && err.status >= 400 && err.status < 500) && count < 2,
      refetchOnWindowFocus: false,
    },
    mutations: { retry: false },
  },
});

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <I18nProvider>
        <ToastProvider>
          <App />
        </ToastProvider>
      </I18nProvider>
    </QueryClientProvider>
  </StrictMode>,
);
