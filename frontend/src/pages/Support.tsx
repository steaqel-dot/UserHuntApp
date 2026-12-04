import { useEffect } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { useMe, useSendSupport, useSupport } from '../api/hooks';
import { Chat } from '../components/Chat';
import { IChat } from '../components/Icons';
import { ErrorState, Loading, useErrorText, useToast } from '../components/ui';
import { useT, type TKey } from '../i18n';

const TOPICS: TKey[] = ['support.topic.stars', 'support.topic.search', 'support.topic.monitor', 'support.topic.other'];

export default function Support() {
  const { t } = useT();
  const chat = useSupport();
  const send = useSendSupport();
  const toast = useToast();
  const errText = useErrorText();
  const qc = useQueryClient();
  const unread = useMe().data?.support_unread ?? 0;
  // opening the chat marks the answers as read on the server: refresh the profile badge
  useEffect(() => {
    if (chat.isSuccess && unread > 0) qc.invalidateQueries({ queryKey: ['me'] });
  }, [chat.dataUpdatedAt, chat.isSuccess, unread, qc]);

  return (
    <div className="page support-page">
      <div className="sup-head">
        <div className="sup-ava">
          <IChat size={22} />
        </div>
        <div>
          <h1 className="page-title">{t('support.title')}</h1>
          <div className="muted">{t('support.sub')}</div>
        </div>
      </div>
      {chat.isPending ? (
        <Loading rows={3} />
      ) : chat.isError ? (
        <ErrorState error={chat.error} onRetry={() => chat.refetch()} />
      ) : (
        <Chat
          items={chat.data.items}
          peerName=""
          sending={send.isPending}
          onSend={(v) =>
            send.mutateAsync(v).catch((e) => {
              toast(errText(e), 'error');
              throw e;
            })
          }
          empty={(fill) => (
            <div className="sup-empty">
              <div className="ico">👋</div>
              <b>{t('support.hello')}</b>
              <p>{t('support.helloSub')}</p>
              <div className="sup-topics">
                {TOPICS.map((k) => (
                  <button key={k} onClick={() => fill(t(k) + ': ')}>
                    {t(k)}
                  </button>
                ))}
              </div>
            </div>
          )}
        />
      )}
    </div>
  );
}
