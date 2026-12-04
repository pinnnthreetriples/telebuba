import { expect, test } from 'vitest';

import { offsetAt, paint, placeCaret, serialize } from './emojiField';

const TAG = '<tg-emoji emoji-id="5368324170671202286">👍</tg-emoji>';

function painted(text: string): HTMLDivElement {
  const root = document.createElement('div');
  document.body.append(root);
  paint(root, text, 'Премиум-эмодзи');
  return root;
}

test('a tag shows as its emoji in a non-editable chip, never as the tag', () => {
  const root = painted(`a${TAG}b`);
  expect(root.textContent).toBe('a👍b');
  const chip = root.querySelector('[data-emoji-id]')!;
  expect(chip.getAttribute('contenteditable')).toBe('false');
  expect(chip.getAttribute('aria-label')).toBe('Премиум-эмодзи');
});

test.each([
  ['plain', 'abc'],
  ['tags and lines', `x${TAG}\n${TAG}${TAG} y`],
  ['a trailing newline', `a${TAG}\n`],
  ['a broken tag stays text', '<tg-emoji emoji-id="x">👍</tg-emoji>'],
  ['empty', ''],
])('paint and serialize round-trip: %s', (_name, text) => {
  expect(serialize(painted(text))).toBe(text);
});

test('lines a browser wrapped in blocks come back as newlines', () => {
  const root = document.createElement('div');
  root.innerHTML = 'one<div>two</div><div><br></div><div>four</div>';
  expect(serialize(root)).toBe('one\ntwo\n\nfour');
});

test('a caret inside a chip counts as after it', () => {
  const root = painted(`ab${TAG}cd`);
  const chip = root.querySelector('[data-emoji-id]')!;
  expect(offsetAt(root, chip.firstChild!, 1)).toBe(2 + TAG.length);
  expect(offsetAt(root, root.firstChild!, 1)).toBe(1);
});

test('placing the caret inside a tag lands after its chip', () => {
  const root = painted(`ab${TAG}cd`);
  placeCaret(root, 5);
  const range = document.getSelection()!.getRangeAt(0);
  expect(offsetAt(root, range.startContainer, range.startOffset)).toBe(2 + TAG.length);
});
