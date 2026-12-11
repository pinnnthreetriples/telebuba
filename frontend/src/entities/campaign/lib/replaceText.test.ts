import { expect, test } from 'vitest';

import { renderReplaceText, replaceOptions, replaceRuleProblem } from './replaceText';

const first = (options: string[]) => options[0] ?? '';
const last = (options: string[]) => options[options.length - 1] ?? '';

test('a template takes one option from every group, nested ones included', () => {
  const text = '{Привет|Здравствуйте}, {см. {мой|этот} профиль|пишите}';
  expect(renderReplaceText('template', text, first)).toBe('Привет, см. мой профиль');
  expect(renderReplaceText('template', text, last)).toBe('Здравствуйте, пишите');
});

test('variants send one line exactly as written', () => {
  const text = '\n  оставить {так|этак}  \nвторой\n';
  expect(replaceOptions('variants', text)).toEqual(['оставить {так|этак}', 'второй']);
  expect(renderReplaceText('variants', text, first)).toBe('оставить {так|этак}');
  expect(renderReplaceText('variants', text, last)).toBe('второй');
});

test('braces without a choice are ordinary text, as on the server', () => {
  expect(renderReplaceText('template', 'Привет {друг}, {a|b}', first)).toBe('Привет {друг}, a');
  expect(renderReplaceText('template', '{a|{b}}', first)).toBe('{a|{b}}');
});

test('a rule that yields nothing has no text', () => {
  expect(renderReplaceText('template', '   ', first)).toBeNull();
  expect(renderReplaceText('variants', '\n \n', first)).toBeNull();
  expect(renderReplaceText('template', '{|}', first)).toBeNull();
});

test('the default pick always lands on one of the options', () => {
  const seen = new Set<string | null>();
  for (let i = 0; i < 40; i += 1) seen.add(renderReplaceText('variants', 'a\nb'));
  expect([...seen].every((value) => value === 'a' || value === 'b')).toBe(true);
});

test('the form names what the server would refuse', () => {
  const rule = { enabled: true, delayMin: 5, delayMax: 15, mode: 'template', text: 'hi' } as const;
  expect(replaceRuleProblem(rule)).toBeNull();
  expect(replaceRuleProblem({ ...rule, delayMin: 0 })).toBe('delay');
  expect(replaceRuleProblem({ ...rule, delayMax: 48 * 60 })).toBe('delay');
  expect(replaceRuleProblem({ ...rule, delayMin: 1.5 })).toBe('delay');
  expect(replaceRuleProblem({ ...rule, delayMin: 20 })).toBe('range');
  expect(replaceRuleProblem({ ...rule, text: 'x'.repeat(4001) })).toBe('tooLong');
  expect(replaceRuleProblem({ ...rule, text: '  ' })).toBe('text');
  // Options exist, yet one draw of them is empty.
  expect(replaceRuleProblem({ ...rule, text: '{|}' })).toBe('text');
  expect(replaceRuleProblem({ ...rule, text: '{ |привет}' })).toBe('text');
  expect(replaceRuleProblem({ ...rule, text: '{a|} б' })).toBeNull();
  expect(replaceRuleProblem({ ...rule, mode: 'variants', text: '{|}' })).toBeNull();
  // Off, the draft may stay empty.
  expect(replaceRuleProblem({ ...rule, enabled: false, text: '' })).toBeNull();
});
