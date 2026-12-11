// The comment auto-replace rule, as the form sees it. The engine chooses the real text
// on the server; this mirrors its rules so the preview shows what a comment could
// become and the form can refuse a rule the server would answer with a 422.
export type ReplaceMode = 'template' | 'variants';

// The schema's own bounds, restated because the generated client carries neither.
// 47 hours: Telegram stops accepting edits two days after a message is sent.
export const REPLACE_DELAY_MIN = 1;
export const REPLACE_DELAY_MAX = 47 * 60;
export const REPLACE_TEXT_MAX = 4000;

// Innermost {a|b} group. Braces without a `|` are ordinary text — the server's rule.
const GROUP = /\{([^{}]*\|[^{}]*)\}/;

export type Pick = (options: string[]) => string;

const randomPick: Pick = (options) => options[Math.floor(Math.random() * options.length)] ?? '';

// The texts a rule chooses between, before any {a|b} group is resolved.
export function replaceOptions(mode: ReplaceMode, text: string): string[] {
  if (mode === 'variants') {
    return text
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter((line) => line !== '');
  }
  const stripped = text.trim();
  return stripped === '' ? [] : [stripped];
}

// One text the rule could send, or null when it yields nothing. Only `template` reads
// {a|b}: a ready variant that happens to contain braces is sent as written.
export function renderReplaceText(
  mode: ReplaceMode,
  text: string,
  pick: Pick = randomPick,
): string | null {
  const options = replaceOptions(mode, text);
  if (options.length === 0) return null;
  let chosen = pick(options);
  if (mode === 'template') {
    for (let match = GROUP.exec(chosen); match !== null; match = GROUP.exec(chosen)) {
      const option = pick((match[1] ?? '').split('|'));
      chosen = chosen.slice(0, match.index) + option + chosen.slice(match.index + match[0].length);
    }
  }
  const result = chosen.trim();
  return result === '' ? null : result;
}

// The emptiest text the rule could ever send: '' means some draw sends nothing, and the
// server refuses such a rule.
export function shortestReplaceText(mode: ReplaceMode, text: string): string {
  const least: Pick = (options) =>
    options.reduce((a, b) => (b.trim().length < a.trim().length ? b : a));
  const drawn = replaceOptions(mode, text).map(
    (option) => renderReplaceText('template', mode === 'template' ? option : '', least) ?? '',
  );
  if (mode === 'variants') return drawn.length === 0 ? '' : 'x';
  return drawn.reduce((a, b) => (b.length < a.length ? b : a), drawn[0] ?? '');
}

export type ReplaceRuleProblem = 'delay' | 'range' | 'text' | 'tooLong';

export function replaceRuleProblem(rule: {
  enabled: boolean;
  delayMin: number;
  delayMax: number;
  mode: ReplaceMode;
  text: string;
}): ReplaceRuleProblem | null {
  const inBounds = (value: number) =>
    Number.isInteger(value) && value >= REPLACE_DELAY_MIN && value <= REPLACE_DELAY_MAX;
  if (!inBounds(rule.delayMin) || !inBounds(rule.delayMax)) return 'delay';
  if (rule.delayMin > rule.delayMax) return 'range';
  if (rule.text.length > REPLACE_TEXT_MAX) return 'tooLong';
  // A switched-off rule may keep an empty draft; an enabled one must have something to send.
  if (rule.enabled && shortestReplaceText(rule.mode, rule.text) === '') return 'text';
  return null;
}
