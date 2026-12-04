// «Взять эмодзи из поста»: the operator cannot type emoji ids by hand, so they paste a
// link to a message that has some and get its text back with <tg-emoji> tags, which the
// editor inserts at the caret. The read goes through the first account of the campaign.
import { useMutation } from '@tanstack/react-query';
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';

import { importChatBroadcastCustomEmojiMutation } from '@/entities/chat-broadcast';
import { mutationErrorText } from '@/shared/lib';
import { Button, Icon, IconButton, Input, Notice } from '@/shared/ui';

type Result = { tone: 'success' | 'warning'; count: number };

export function EmojiImport({
  accountId,
  onImported,
}: {
  accountId: string | undefined;
  onImported: (text: string) => void;
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [link, setLink] = useState('');
  const [result, setResult] = useState<Result | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const formId = useId();
  // A refusal is shown here, in place; a toast over the dialog would say it twice.
  const run = useMutation({
    ...importChatBroadcastCustomEmojiMutation(),
    meta: { inlineError: true },
  });

  const clearNotice = () => {
    setResult(null);
    setFailure(null);
  };

  const submit = () => {
    if (accountId === undefined || link.trim() === '') return;
    clearNotice();
    void run
      .mutateAsync({ body: { link: link.trim(), account_id: accountId } })
      .then((imported) => {
        if (imported.count === 0) {
          setResult({ tone: 'warning', count: 0 });
          return;
        }
        onImported(imported.text);
        setResult({ tone: 'success', count: imported.count });
        setLink('');
        setOpen(false);
      })
      .catch((error: unknown) => {
        setFailure(mutationErrorText(error));
      });
  };

  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2">
        <Button
          size="sm"
          variant="ghost"
          disabled={accountId === undefined}
          aria-expanded={open}
          aria-controls={formId}
          onClick={() => {
            clearNotice();
            setOpen((value) => !value);
          }}
        >
          <Icon name="sparkles" size={14} />
          {t('chatBroadcast.settings.messages.emojiImport')}
        </Button>
        {accountId === undefined ? (
          <span className="type-small">{t('chatBroadcast.settings.messages.emojiNoAccount')}</span>
        ) : null}
      </div>
      {open ? (
        <p className="type-small">{t('chatBroadcast.settings.messages.emojiHowTo')}</p>
      ) : null}
      {open ? (
        <form
          id={formId}
          className="flex items-center gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            submit();
          }}
        >
          <Input
            size="sm"
            value={link}
            placeholder={t('chatBroadcast.settings.messages.emojiLinkPlaceholder')}
            aria-label={t('chatBroadcast.settings.messages.emojiLinkLabel')}
            onChange={(event) => {
              clearNotice();
              setLink(event.target.value);
            }}
          />
          <Button
            size="sm"
            variant="primary"
            type="submit"
            disabled={link.trim() === '' || run.isPending}
          >
            {t('chatBroadcast.settings.messages.emojiInsert')}
          </Button>
          <IconButton
            size="sm"
            aria-label={t('chatBroadcast.settings.messages.emojiClose')}
            onClick={() => {
              clearNotice();
              setOpen(false);
            }}
          >
            <Icon name="close" size={14} />
          </IconButton>
        </form>
      ) : null}
      {failure === null ? null : (
        <Notice tone="danger" bordered={false} role="alert">
          {failure}
        </Notice>
      )}
      {result === null ? null : (
        <Notice tone={result.tone} bordered={false} role="status">
          {result.count === 0
            ? t('chatBroadcast.settings.messages.emojiNone')
            : t('chatBroadcast.settings.messages.emojiInserted', { count: result.count })}
        </Notice>
      )}
    </div>
  );
}
