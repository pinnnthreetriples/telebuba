// A text message's field: the text with premium emoji shown as emoji, the premium-emoji import beside it, and what the
// text says about its tags (how many, who can show them, what Save would refuse).
import { useLayoutEffect, useRef } from 'react';
import { useTranslation } from 'react-i18next';

import type { AccountRead } from '@/shared/api';
import { Notice } from '@/shared/ui';

import { emojiProblem, insertAt, lengthProblem, scanCustomEmoji } from '../../model/customEmoji';
import type { MessageDraft } from '../../model/draft';

import { EmojiImport } from './EmojiImport';
import { EmojiTextField, type EmojiTextFieldHandle } from './EmojiTextField';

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
  const fieldRef = useRef<EmojiTextFieldHandle>(null);
  const caret = useRef<number | null>(null);
  // The import resolves later: it must insert into what the field says THEN.
  const latest = useRef(message);
  latest.current = message;

  useLayoutEffect(() => {
    const field = fieldRef.current;
    if (caret.current === null || field === null) return;
    field.place(caret.current);
    caret.current = null;
  }, [message.text]);

  const insert = (piece: string) => {
    const current = latest.current;
    const end = current.text.length;
    const span = fieldRef.current?.selection() ?? { start: end, end };
    const placed = insertAt(current.text, piece, span.start, span.end);
    caret.current = placed.caret;
    onChange({ ...current, text: placed.text });
  };

  const scan = scanCustomEmoji(message.text);
  const problems = [emojiProblem(scan), lengthProblem(message.text, message.photo !== null)];
  const noPremium = accounts.filter((account) => account.premium === false).length;

  return (
    <>
      <EmojiTextField
        ref={fieldRef}
        value={message.text}
        invalid={problems.some((problem) => problem !== null)}
        placeholder={t('chatBroadcast.settings.messages.textPlaceholder')}
        label={t('chatBroadcast.settings.messages.textLabel')}
        chipLabel={t('chatBroadcast.preview.premiumEmoji')}
        onChange={(text) => {
          onChange({ ...message, text });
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
