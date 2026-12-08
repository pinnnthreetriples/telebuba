import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expect, test, vi } from 'vitest';

import '@/shared/i18n';

import type { AccountRead } from '@/shared/api';

import { AccountsTable } from './AccountsTable';

// The row's phone button: it opens a phone the account has, offers to add one it lacks
// (where that phone could start), and otherwise is disabled with its reason.

const BASE: AccountRead = {
  account_id: 'acc-1',
  status: 'alive',
  proxy_id: 'p1',
  proxy_type: 'socks5',
  created_at: 'now',
  updated_at: 'now',
};
const OPEN = 'Открыть на телефоне';
const ADD = 'Добавить телефон и открыть';

function table(
  account: AccountRead,
  handlers: { onAddMobile?: (account: AccountRead) => void; emulatorEnabled?: boolean } = {},
) {
  const onOpenMobile = vi.fn();
  const onOpen = vi.fn();
  render(
    <AccountsTable
      data={[account]}
      onCheck={vi.fn()}
      onDelete={vi.fn()}
      onOpen={onOpen}
      onOpenMobile={onOpenMobile}
      onAddMobile={handlers.onAddMobile}
      emulatorEnabled={handlers.emulatorEnabled ?? true}
      busyIds={new Set()}
      checkResults={{}}
    />,
  );
  return { onOpenMobile, onOpen };
}

test('an account with a phone opens it', async () => {
  const onAddMobile = vi.fn();
  const { onOpenMobile, onOpen } = table(
    { ...BASE, devices: ['desktop', 'mobile'] },
    { onAddMobile },
  );

  await userEvent.click(screen.getByRole('button', { name: OPEN }));

  expect(onOpenMobile).toHaveBeenCalledWith('acc-1');
  expect(onAddMobile).not.toHaveBeenCalled();
  expect(onOpen).not.toHaveBeenCalled();
});

test('an account without a phone offers to add one, and never opens what is not there', async () => {
  const onAddMobile = vi.fn();
  const account: AccountRead = { ...BASE, devices: ['desktop'] };
  const { onOpenMobile, onOpen } = table(account, { onAddMobile });

  const add = screen.getByRole('button', { name: ADD });
  expect(add).toBeEnabled();
  expect(add.parentElement).toHaveAttribute('title', ADD);
  await userEvent.click(add);

  expect(onAddMobile).toHaveBeenCalledWith(account);
  expect(onOpenMobile).not.toHaveBeenCalled();
  expect(onOpen).not.toHaveBeenCalled();
});

test.each([
  ['an https proxy', { proxy_type: 'https' as const }],
  ['no proxy at all', { proxy_id: null, proxy_type: null }],
])('a phone is not offered on %s: its pod could not start', (_name, proxy) => {
  table({ ...BASE, ...proxy, devices: ['desktop'] }, { onAddMobile: vi.fn() });

  const phone = screen.getByRole('button', { name: OPEN });
  expect(phone).toBeDisabled();
  expect(phone).toHaveAccessibleDescription(
    'Телефону нужен прокси SOCKS5 — назначьте его аккаунту',
  );
});

test('with no way to add one the missing phone is only named', () => {
  table({ ...BASE, devices: ['desktop'] });

  const phone = screen.getByRole('button', { name: OPEN });
  expect(phone).toBeDisabled();
  expect(phone).toHaveAccessibleDescription('У аккаунта нет мобильного устройства');
});

test('the emulator switched off disables the button whatever the account has', () => {
  table({ ...BASE, devices: ['desktop'] }, { onAddMobile: vi.fn(), emulatorEnabled: false });

  const phone = screen.getByRole('button', { name: OPEN });
  expect(phone).toBeDisabled();
  expect(phone).toHaveAccessibleDescription('Эмулятор выключен (EMULATOR__ENABLED)');
});
