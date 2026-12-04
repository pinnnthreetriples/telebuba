// A text message's field: the textarea, the premium-emoji import beside it, and what the
// text says about its tags (how many, who can show them, what Save would refuse).
import { useLayoutEffect, useRef } from 'react';
import { useTranslation } from 'react-i18next';

import type { AccountRead } from '@/shared/api';
import { Notice, Textarea } from '@/shared/ui';

import { emojiProblem, insertAt, lengthProblem, scanCustomEmoji } from '../../model/customEmoji';
import type { MessageDraft } from '../../model/draft';

import { EmojiImport } from './EmojiImport';

export function MessageText({
  message,
  accounts,
  onChange,
}: {
  message: MessageDraft;
  // The campaign's chosen accounts, in the order the operator picked them.
  accounts: AccountRead[];
  onChange: (next: MessageDraft) => void;
}) {
  const { t } = useTranslation();
  const areaRef = useRef<HTMLTextAreaElement>(null);
  const caret = useRef<number | null>(null);
  // The import resolves later: it must insert into what the field says THEN.
  const latest = useRef(message);
  latest.current = message;

  useLayoutEffect(() => {
    const area = areaRef.current;
    if (caret.current === null || area === null) return;
    area.focus();
    area.setSelectionRange(caret.current, caret.current);
    caret.current = null;
  }, [message.text]);

  const insert = (piece: string) => {
    const current = latest.current;
    const area = areaRef.current;
    const end = current.text.length;
    const placed = insertAt(
      current.text,
      piece,
      area?.selectionStart ?? end,
      area?.selectionEnd ?? end,
    );
    caret.current = placed.caret;
    onChange({ ...current, text: placed.text });
  };

  const scan = scanCustomEmoji(message.text);
  const problems = [emojiProblem(scan), lengthProblem(message.text, message.photo !== null)];
  const noPremium = accounts.filter((account) => account.premium === false).length;

  return (
    <>
      <Textarea
        ref={areaRef}
        size="sm"
        value={message.text}
        invalid={problems.some((problem) => problem !== null)}
        placeholder={t('chatBroadcast.settings.messages.textPlaceholder')}
        aria-label={t('chatBroadcast.settings.messages.textLabel')}
        onChange={(event) => {
          onChange({ ...message, text: event.target.value });
        }}
      />
      <EmojiImport accountId={accounts[0]?.account_id} onImported={insert} />
      {problems.map((problem) =>
        problem === null ? null : (
          <Notice key={problem} tone="danger" bordered={false} role="alert">
            {t(`shell.code.${problem}`)}
          </Notice>
        ),
      )}
      {scan.count === 0 ? null : (
        <Notice tone="info" bordered={false}>
          <div className="type-body-medium">
            {t('chatBroadcast.settings.messages.emojiCount', { count: scan.count })}
          </div>
          <div>{t('chatBroadcast.settings.messages.emojiPremiumOnly')}</div>
          {noPremium === 0 ? null : (
            <div>{t('chatBroadcast.settings.messages.emojiNoPremium', { count: noPremium })}</div>
          )}
        </Notice>
      )}
    </>
  );
}
