import { MutationCache, QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expect, test, vi } from 'vitest';

import '@/shared/i18n';

import type { AccountRead } from '@/shared/api';

import { mutationErrorText } from '@/shared/lib/query-client';
import { toastError } from '@/shared/ui';

import { AccountsPage } from './AccountsPage';

// On an account that has no mobile device yet the phone button asks to add one: a new
// Telegram sign-in, so it is confirmed first, and only then is the phone opened.

vi.mock('@/shared/ui', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/shared/ui')>()),
  toastError: vi.fn(),
}));

const DESKTOP: AccountRead = {
  account_id: 'acc-1',
  status: 'alive',
  created_at: 'now',
  updated_at: 'now',
  proxy_id: 'p1',
  proxy_type: 'socks5',
  devices: ['desktop'],
};
const WITH_PHONE: AccountRead = { ...DESKTOP, devices: ['desktop', 'mobile'] };
const DEVICES = '/api/v1/accounts/acc-1/devices';
const OPEN = '/api/v1/accounts/acc-1/open-mobile';

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

// The server as the page sees it: the account gains its phone once the device is added.
function routeApi(options: { addDevice?: () => Response; gate?: Promise<void> } = {}) {
  let account = DESKTOP;
  vi.mocked(fetch).mockImplementation((input) => {
    const { pathname } = new URL((input as Request).url);
    if (pathname === '/api/v1/accounts/stats') {
      return Promise.resolve(json({ total: 1, active: 1, idle: 0, needs_code: 0, problem: 0 }));
    }
    if (pathname === '/api/v1/accounts') {
      return Promise.resolve(json({ items: [account], next_cursor: null }));
    }
    if (pathname === '/api/v1/accounts/emulator') return Promise.resolve(json({ enabled: true }));
    if (pathname === '/api/v1/proxies') return Promise.resolve(json({ proxies: [] }));
    if (pathname === `${OPEN}/progress`) {
      return Promise.resolve(
        json({ account_id: 'acc-1', phone_id: 'telebuba-acc-1', stage: 'pod' }),
      );
    }
    if (pathname === OPEN) {
      return Promise.resolve(json({ account_id: 'acc-1', status: 'started', signed_in: true }));
    }
    if (pathname === DEVICES) {
      return (options.gate ?? Promise.resolve()).then(() => {
        const answer = (options.addDevice ?? (() => json(WITH_PHONE)))();
        if (answer.ok) account = WITH_PHONE;
        return answer;
      });
    }
    return Promise.resolve(json(account));
  });
}

async function renderPage() {
  vi.mocked(toastError).mockClear();
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
    mutationCache: new MutationCache({
      onError: (error, _variables, _context, mutation) => {
        if (!mutation.meta?.inlineError) toastError(mutationErrorText(error));
      },
    }),
  });
  render(
    <QueryClientProvider client={queryClient}>
      <AccountsPage />
    </QueryClientProvider>,
  );
  await waitFor(() => {
    expect(screen.getByText('acc-1')).toBeInTheDocument();
  });
}

function calls(path: string): Request[] {
  return vi
    .mocked(fetch)
    .mock.calls.map(([input]) => input as Request)
    .filter((request) => new URL(request.url).pathname === path);
}

async function askToAdd(): Promise<HTMLElement> {
  const add = await screen.findByRole('button', { name: 'Добавить телефон и открыть' });
  await waitFor(() => {
    expect(add).toBeEnabled();
  });
  await userEvent.click(add);
  return screen.findByRole('dialog');
}

test('the phone button of an account without a phone asks before anything is sent', async () => {
  routeApi();
  await renderPage();

  const dialog = await askToAdd();

  expect(within(dialog).getByText('Добавить телефон для acc-1?')).toBeInTheDocument();
  expect(within(dialog).getByText(/Это новый вход/)).toBeInTheDocument();
  expect(calls(DEVICES)).toHaveLength(0);
  expect(calls(OPEN)).toHaveLength(0);
});

test('cancelling adds nothing and opens nothing', async () => {
  routeApi();
  await renderPage();
  const dialog = await askToAdd();

  await userEvent.click(within(dialog).getByRole('button', { name: 'Отмена' }));

  await waitFor(() => {
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });
  expect(calls(DEVICES)).toHaveLength(0);
  expect(calls(OPEN)).toHaveLength(0);
});

test('confirming signs the mobile device in, then opens the phone', async () => {
  routeApi();
  await renderPage();
  const dialog = await askToAdd();

  await userEvent.click(within(dialog).getByRole('button', { name: 'Добавить и открыть' }));

  await waitFor(() => {
    expect(calls(OPEN)).toHaveLength(1);
  });
  const added = calls(DEVICES);
  expect(added).toHaveLength(1);
  expect(added[0]!.method).toBe('POST');
  // The confirm gave way to the phone's own dialog, and the row now opens its phone.
  expect(await screen.findByText(/Готово: Telegram на телефоне вошёл/)).toBeInTheDocument();
  expect(screen.queryByText('Добавить телефон для acc-1?')).not.toBeInTheDocument();
  expect(await screen.findByRole('button', { name: 'Открыть на телефоне' })).toBeEnabled();
  expect(toastError).not.toHaveBeenCalled();
});

test('while the device signs in the dialog says so and cannot be dismissed', async () => {
  let release = () => {};
  routeApi({
    gate: new Promise<void>((resolve) => {
      release = resolve;
    }),
  });
  await renderPage();
  const dialog = await askToAdd();

  await userEvent.click(within(dialog).getByRole('button', { name: 'Добавить и открыть' }));

  expect(await within(dialog).findByRole('status')).toHaveTextContent(/ждём код в основной сессии/);
  expect(within(dialog).getByRole('button', { name: 'Отмена' })).toBeDisabled();
  await userEvent.keyboard('{Escape}');
  expect(screen.getByText('Добавить телефон для acc-1?')).toBeInTheDocument();
  expect(calls(OPEN)).toHaveLength(0);

  release();
  await waitFor(() => {
    expect(calls(OPEN)).toHaveLength(1);
  });
});

test('a phone the stale row did not show yet is opened, not refused', async () => {
  routeApi({
    addDevice: () =>
      json({ error: { code: 'bad_request', message: 'device_already_present' } }, 400),
  });
  await renderPage();
  const dialog = await askToAdd();

  await userEvent.click(within(dialog).getByRole('button', { name: 'Добавить и открыть' }));

  await waitFor(() => {
    expect(calls(OPEN)).toHaveLength(1);
  });
  expect(screen.queryByText('Добавить телефон для acc-1?')).not.toBeInTheDocument();
  expect(toastError).not.toHaveBeenCalled();
});

test('a refused sign-in is said in the dialog, and no phone is opened', async () => {
  routeApi({
    addDevice: () => json({ error: { code: 'bad_request', message: 'device_twofa_missing' } }, 400),
  });
  await renderPage();
  const dialog = await askToAdd();

  await userEvent.click(within(dialog).getByRole('button', { name: 'Добавить и открыть' }));

  expect(await within(dialog).findByRole('alert')).toHaveTextContent(/облачным паролем/);
  expect(calls(OPEN)).toHaveLength(0);
  expect(toastError).not.toHaveBeenCalled();
  // Still there to try again once the cause is dealt with.
  expect(within(dialog).getByRole('button', { name: 'Добавить и открыть' })).toBeEnabled();
});
