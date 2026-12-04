import { render, screen } from '@testing-library/react';
import { expect, test, vi } from 'vitest';

import '@/shared/i18n';

import type { AccountRead } from '@/shared/api';

import { draftOf } from '../../model/draft';
import { SETTINGS_READ } from '../../model/fixtures.test-helpers';

import { Preview } from './Preview';

function show(text: string) {
  // Reduced motion: the whole scenario is on screen at once instead of playing.
  vi.stubGlobal('matchMedia', () => ({ matches: true }));
  const draft = draftOf({
    ...SETTINGS_READ,
    settings: { targets: ['@alpha'], messages: [{ kind: 'text', text, photo: null, post: '' }] },
  });
  render(
    <Preview
      draft={draft}
      accounts={[] as AccountRead[]}
      ownTitles={[]}
      saving={false}
      onEdit={vi.fn()}
      onConfirm={vi.fn()}
    />,
  );
}

test('a premium emoji shows as its fallback, marked, and never as a raw tag', () => {
  show('Hi <tg-emoji emoji-id="5368324170671202286">👍</tg-emoji>!');

  const mark = screen.getAllByRole('img', { name: 'Премиум-эмодзи' })[0]!;
  expect(mark).toHaveTextContent('👍');
  expect(mark).toHaveAttribute('title', 'Премиум-эмодзи');
  expect(document.body.textContent).not.toContain('tg-emoji');
});

test('a tag inside a variant is shown when that variant is picked', () => {
  show('{<tg-emoji emoji-id="1">🔥</tg-emoji>|😀} go');

  expect(screen.getAllByRole('img', { name: 'Премиум-эмодзи' })[0]).toHaveTextContent('🔥');
  expect(document.body.textContent).not.toContain('tg-emoji');
});
