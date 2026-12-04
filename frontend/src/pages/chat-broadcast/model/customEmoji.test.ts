import { expect, test } from 'vitest';

import {
  emojiProblem,
  insertAt,
  lengthProblem,
  pieces,
  plainLength,
  scanCustomEmoji,
} from './customEmoji';
import { resolveText } from './preview';

const tag = (id: string, fallback: string) => `<tg-emoji emoji-id="${id}">${fallback}</tg-emoji>`;

test('a tag becomes its fallback in the plain text and is counted', () => {
  const scan = scanCustomEmoji(`Привет ${tag('5368324170671202286', '👍')}!`);
  expect(scan).toEqual({ plain: 'Привет 👍!', count: 1, malformed: false });
});

test('text without tags is returned as it is', () => {
  expect(scanCustomEmoji('a < b > c')).toEqual({ plain: 'a < b > c', count: 0, malformed: false });
});

test('astral, flag, skin-tone and ZWJ fallbacks count as one character each', () => {
  const text = [tag('1', '🔥'), tag('2', '👍🏽'), tag('3', '🇺🇦'), tag('4', '👨‍👩‍👧')].join('');
  const scan = scanCustomEmoji(text);
  expect(scan.count).toBe(4);
  expect(scan.plain).toBe('🔥👍🏽🇺🇦👨‍👩‍👧');
  expect(plainLength(tag('1', '🔥'))).toBe(1);
  expect(plainLength('🔥🔥')).toBe(2);
});

test('an id past 2**53 is kept exact, as a string', () => {
  const id = '9223372036854775807';
  const [piece] = pieces(tag(id, '🔥'));
  expect(piece).toEqual({ text: '🔥', emojiId: id });
});

test('an id of 0 or past 2**63-1, or a blank fallback, is malformed', () => {
  for (const bad of [
    tag('0', '🔥'),
    tag('9223372036854775808', '🔥'),
    tag('99999999999999999999', '🔥'),
    tag('5', '   '),
  ]) {
    expect(scanCustomEmoji(bad).malformed, bad).toBe(true);
    expect(scanCustomEmoji(bad).count, bad).toBe(0);
  }
});

test('a broken, unclosed, wrong-case or over-long tag is malformed, a good one beside it still counts', () => {
  const good = tag('7', '🔥');
  for (const bad of [
    '<tg-emoji emoji-id="7">🔥',
    '<tg-emoji emoji-id="abc">🔥</tg-emoji>',
    '<TG-EMOJI emoji-id="7">🔥</TG-EMOJI>',
    `<tg-emoji emoji-id="7">${'a'.repeat(17)}</tg-emoji>`,
    '<tg-emoji emoji-id="7"></tg-emoji>',
    '<tg-emoji emoji-id="7"><b>x</b></tg-emoji>',
  ]) {
    const scan = scanCustomEmoji(`${good}${bad}`);
    expect(scan.malformed, bad).toBe(true);
    expect(scan.count, bad).toBe(1);
  }
});

test('more than 100 tags is refused, exactly 100 is not', () => {
  expect(emojiProblem(scanCustomEmoji(tag('7', '🔥').repeat(100)))).toBeNull();
  expect(emojiProblem(scanCustomEmoji(tag('7', '🔥').repeat(101)))).toBe('too_many_custom_emoji');
  expect(emojiProblem(scanCustomEmoji('<tg-emoji'))).toBe('invalid_custom_emoji');
});

test('the 4096 and 1024 limits judge the plain text, not the raw one', () => {
  const tagged = tag('7', '🔥').repeat(100) + 'a'.repeat(4096 - 100);
  expect(lengthProblem(tagged, false)).toBeNull();
  expect(lengthProblem(tagged + 'a', false)).toBe('text_too_long');
  expect(lengthProblem('a'.repeat(1024), true)).toBeNull();
  expect(lengthProblem('a'.repeat(1025), true)).toBe('caption_too_long');
  expect(lengthProblem('a'.repeat(1025), false)).toBeNull();
});

test('pieces keeps text and tags in order', () => {
  expect(pieces(`a${tag('1', '🔥')}b`)).toEqual([
    { text: 'a', emojiId: null },
    { text: '🔥', emojiId: '1' },
    { text: 'b', emojiId: null },
  ]);
});

test('a tag inside a {a|b} option survives the preview picking a variant', () => {
  const text = `{${tag('1', '🔥')}|😀} go`;
  expect(resolveText(text, 0, '@x')).toBe(`${tag('1', '🔥')} go`);
  expect(resolveText(text, 1, '@x')).toBe('😀 go');
});

test('insertAt puts the piece at the caret, replaces a selection or an empty field', () => {
  expect(insertAt('', 'X', 0, 0)).toEqual({ text: 'X', caret: 1 });
  expect(insertAt('abcd', 'XY', 2, 2)).toEqual({ text: 'abXYcd', caret: 4 });
  expect(insertAt('abcd', 'X', 1, 3)).toEqual({ text: 'aXd', caret: 2 });
  expect(insertAt('ab', 'X', 99, 99)).toEqual({ text: 'abX', caret: 3 });
});

const ch = (code: number) => String.fromCharCode(code);

test('an id of non-ASCII digits is malformed', () => {
  for (const id of ['١٢٣', '１２３']) {
    const bad = tag(id, '🔥');
    expect(scanCustomEmoji(bad), id).toEqual({ plain: bad, count: 0, malformed: true });
  }
});

test('a fallback with a newline, NBSP, BOM, line separator or a space is malformed', () => {
  for (const code of [0x0a, 0x09, 0xa0, 0xfeff, 0x2028, 0x3000, 0x200a, 0x20]) {
    const bad = tag('1', `a${ch(code)}b`);
    expect(scanCustomEmoji(bad).malformed, String(code)).toBe(true);
    expect(scanCustomEmoji(bad).count, String(code)).toBe(0);
  }
});

test('joiners, variation selectors and skin tones stay valid fallbacks', () => {
  const family = `👨${ch(0x200d)}👩${ch(0x200d)}👧`;
  for (const fallback of [family, '👍🏽', `❤${ch(0xfe0f)}`, '🇺🇦', 'x'.repeat(16)]) {
    expect(scanCustomEmoji(tag('1', fallback)), fallback).toEqual({
      plain: fallback,
      count: 1,
      malformed: false,
    });
  }
});

test('the fallback limit is 16 code points, not 16 UTF-16 units', () => {
  expect(scanCustomEmoji(tag('1', '🔥'.repeat(16))).count).toBe(1);
  expect(scanCustomEmoji(tag('1', '🔥'.repeat(17))).malformed).toBe(true);
});

test('a variable or spintax inside a tag is malformed', () => {
  for (const fallback of ['{group_title}', '{a|b}', '|', '{']) {
    const bad = `<tg-emoji emoji-id="5">${fallback}</tg-emoji>`;
    expect(scanCustomEmoji(bad).malformed, fallback).toBe(true);
  }
});
