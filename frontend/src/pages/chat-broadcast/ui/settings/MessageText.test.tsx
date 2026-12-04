import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expect, test, vi } from 'vitest';

import type { AccountRead, ChatBroadcastSettingsRead } from '@/shared/api';

import { SETTINGS_READ } from '../../model/fixtures.test-helpers';
import { callsTo, FLEET, renderPage, routeApi } from '../ChatBroadcastPage.testHelpers';

import { SettingsDialog } from './SettingsDialog';

const IMPORT = '/api/v1/chat-broadcast/custom-emoji/import';
const TAG = '<tg-emoji emoji-id="5368324170671202286">👍</tg-emoji>';
const PHOTO = { media_id: `${'a'.repeat(64)}.png`, name: 'bot.png' };

function read(
  text: string,
  over: Partial<ChatBroadcastSettingsRead> = {},
  photo: typeof PHOTO | null = null,
): ChatBroadcastSettingsRead {
  return {
    ...SETTINGS_READ,
    ...over,
    settings: { targets: ['@alpha'], messages: [{ kind: 'text', text, photo, post: '' }] },
  };
}

function open(settings: ChatBroadcastSettingsRead, fleet: unknown[] = FLEET) {
  renderPage(
    <SettingsDialog
      read={settings}
      fleet={fleet as AccountRead[]}
      onClose={vi.fn()}
      onSaved={vi.fn()}
    />,
  );
}

const field = () => screen.getByRole<HTMLTextAreaElement>('textbox', { name: 'Текст сообщения' });

async function importFrom(user: ReturnType<typeof userEvent.setup>, link = 't.me/chan/5') {
  await user.click(screen.getByRole('button', { name: 'Премиум-эмодзи из поста' }));
  await user.type(screen.getByRole('textbox', { name: 'Ссылка на пост с премиум-эмодзи' }), link);
  await user.click(screen.getByRole('button', { name: 'Вставить' }));
}

test('a text with tags shows how many there are and that only Premium accounts show them', () => {
  routeApi();
  open(read(`Привет ${TAG}${TAG}`));

  expect(screen.getByText('Премиум-эмодзи: 2')).toBeInTheDocument();
  expect(screen.getByText(/Видны только с аккаунтов с Telegram Premium/)).toBeInTheDocument();
  expect(screen.queryByText(/Без Premium/)).toBeNull();
});

test('only accounts known to lack Premium are counted; unknown does not count', () => {
  routeApi();
  const fleet = [
    { ...FLEET[0], premium: true },
    { ...FLEET[1], premium: false },
    { ...FLEET[2], premium: null },
  ];
  open(read(TAG, { account_ids: ['a1', 'a2', 'a3'] }), fleet);

  expect(
    screen.getByText('Без Premium выбран 1 аккаунт: он отправит обычное эмодзи.'),
  ).toBeInTheDocument();
});

test('a text without tags shows no emoji notice', () => {
  routeApi();
  open(read('Просто текст'));
  expect(screen.queryByText(/Премиум-эмодзи:/)).toBeNull();
});

test('a broken tag is an inline error and blocks Confirm in the check window', async () => {
  routeApi();
  open(read('Привет <tg-emoji emoji-id="x">👍</tg-emoji>'));
  const user = userEvent.setup();

  expect(screen.getByRole('alert')).toHaveTextContent('Тег премиум-эмодзи повреждён');
  expect(field()).toBeInvalid();

  await user.click(screen.getByRole('button', { name: 'Сохранить' }));
  const preview = await screen.findByRole('dialog', { name: 'Проверьте, как пойдёт рассылка' });
  expect(within(preview).getByText(/Тег премиум-эмодзи повреждён/)).toBeInTheDocument();
  expect(within(preview).getByRole('button', { name: 'Подтвердить' })).toBeDisabled();
});

test('more than 100 tags is refused', () => {
  routeApi();
  open(read(TAG.repeat(101)));
  expect(screen.getByRole('alert')).toHaveTextContent('больше 100 премиум-эмодзи');
});

test('a caption past 1024 plain characters is refused, the same text without a photo is not', () => {
  routeApi();
  const text = 'a'.repeat(1025);
  open(read(text, {}, PHOTO));
  expect(screen.getByRole('alert')).toHaveTextContent('Подпись к фото длиннее 1024');
});

test('the same long text without a photo has no caption error', () => {
  routeApi();
  open(read('a'.repeat(1025)));
  expect(screen.queryByRole('alert')).toBeNull();
});

test('the import inserts at the caret, keeps focus there and reports the count', async () => {
  const api = routeApi();
  api.emojiImport = { status: 200, body: { text: TAG, count: 1 } };
  open(read('abcd'));
  const user = userEvent.setup();
  act(() => {
    field().focus();
    field().setSelectionRange(2, 2);
  });

  await importFrom(user);

  await waitFor(() => {
    expect(field()).toHaveValue(`ab${TAG}cd`);
  });
  const body = (await callsTo(IMPORT, 'POST')[0]!.clone().json()) as Record<string, string>;
  expect(body).toEqual({ link: 't.me/chan/5', account_id: 'a1' });
  expect(screen.getByText('Вставлено премиум-эмодзи: 1.')).toBeInTheDocument();
  expect(field()).toHaveFocus();
  expect(field().selectionStart).toBe(2 + TAG.length);
  expect(screen.getByText('Не сохранено')).toBeInTheDocument();
});

test('the import replaces an empty field', async () => {
  const api = routeApi();
  api.emojiImport = { status: 200, body: { text: `x${TAG}`, count: 1 } };
  open(read(''));

  await importFrom(userEvent.setup());

  await waitFor(() => {
    expect(field()).toHaveValue(`x${TAG}`);
  });
});

test('a post without premium emoji says so and inserts nothing', async () => {
  const api = routeApi();
  api.emojiImport = { status: 200, body: { text: 'plain', count: 0 } };
  open(read('abc'));

  await importFrom(userEvent.setup());

  expect(await screen.findByText(/В этом сообщении нет премиум-эмодзи/)).toBeInTheDocument();
  expect(field()).toHaveValue('abc');
});

test('a refused import shows its code translated, in place', async () => {
  const api = routeApi();
  api.emojiImport = {
    status: 400,
    body: { error: { code: 'bad_request', message: 'post_unavailable' } },
  };
  open(read('abc'));

  await importFrom(userEvent.setup());

  expect(await screen.findByText(/Этот аккаунт не может прочитать пост/)).toBeInTheDocument();
  expect(field()).toHaveValue('abc');
});

test('the import is disabled, with a hint, while no account is selected', () => {
  routeApi();
  open(read('abc', { account_ids: [] }));

  expect(screen.getByRole('button', { name: 'Премиум-эмодзи из поста' })).toBeDisabled();
  expect(screen.getByText('Сначала выберите аккаунт в начале настроек.')).toBeInTheDocument();
});

function twoMessages(): ChatBroadcastSettingsRead {
  return {
    ...SETTINGS_READ,
    settings: {
      targets: ['@alpha'],
      messages: [
        { kind: 'text', text: 'first', photo: null, post: '' },
        { kind: 'text', text: 'second', photo: null, post: '' },
      ],
    },
  };
}

test('an import that finishes after another message was edited keeps that edit', async () => {
  const api = routeApi();
  let release: () => void = () => undefined;
  api.emojiImportGate = new Promise<void>((resolve) => {
    release = resolve;
  });
  api.emojiImport = { status: 200, body: { text: TAG, count: 1 } };
  open(twoMessages());
  const user = userEvent.setup();

  await importFrom(user);
  // While the request is pending the operator opens the second message and types in it.
  await user.click(screen.getByRole('button', { name: /^2 /u }));
  await user.type(field(), ' edited');
  await act(async () => {
    release();
    await Promise.resolve();
  });

  await user.click(screen.getByRole('button', { name: /^1 /u }));
  await waitFor(() => {
    expect(field().value).toContain(TAG);
  });
  await user.click(screen.getByRole('button', { name: /^2 /u }));
  expect(field()).toHaveValue('second edited');
});

test('the import form wires aria-controls and drops a stale notice when closed', async () => {
  const api = routeApi();
  api.emojiImport = { status: 200, body: { text: 'plain', count: 0 } };
  open(read('abc'));
  const user = userEvent.setup();

  await importFrom(user);
  expect(await screen.findByText(/В этом сообщении нет премиум-эмодзи/)).toBeInTheDocument();
  const toggle = screen.getByRole('button', { name: 'Премиум-эмодзи из поста' });
  expect(toggle).toHaveAttribute('aria-expanded', 'true');
  const controlled = toggle.getAttribute('aria-controls');
  expect(controlled).not.toBeNull();
  expect(document.getElementById(controlled ?? '')).not.toBeNull();

  await user.click(screen.getByRole('button', { name: 'Закрыть' }));
  expect(screen.queryByText(/В этом сообщении нет премиум-эмодзи/)).toBeNull();
});

test('editing the link clears the last failure', async () => {
  const api = routeApi();
  api.emojiImport = {
    status: 400,
    body: { error: { code: 'bad_request', message: 'post_unavailable' } },
  };
  open(read('abc'));
  const user = userEvent.setup();

  await importFrom(user);
  expect(await screen.findByText(/Этот аккаунт не может прочитать пост/)).toBeInTheDocument();
  await user.type(screen.getByRole('textbox', { name: 'Ссылка на пост с премиум-эмодзи' }), '1');

  expect(screen.queryByText(/Этот аккаунт не может прочитать пост/)).toBeNull();
});
