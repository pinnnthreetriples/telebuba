// Premium (custom) emoji inside a message's text, mirroring the backend's one format:
// <tg-emoji emoji-id="123">👍</tg-emoji>. The id is 1..2**63-1 and stays a string (a JS
// number loses precision past 2**53); the fallback is 1..16 characters with no `<`/`>`
// and no whitespace or control character (the exact set the backend's grammar excludes;
// ZWJ and variation selectors stay allowed, emoji are built from them). "Plain text" is
// the text with every tag replaced by its fallback — the length Telegram's limits and the
// preview reason about. Lengths count code points, as the server's do, so an astral emoji
// is one character.
const MAX_ID = 2n ** 63n - 1n;

export const MAX_CUSTOM_EMOJI = 100;
export const MAX_TEXT = 4096;
export const MAX_CAPTION = 1024;

export type CustomEmojiScan = {
  // The text with every well-formed tag replaced by its fallback.
  plain: string;
  // Well-formed tags.
  count: number;
  // Some `<tg-emoji` that is not part of a whole, well-formed tag.
  malformed: boolean;
};

export type Piece = { text: string; emojiId: string | null };

// The same grammar as services/chat_broadcast/custom_emoji.py, character for character.
// With the `u` flag the {1,16} counts code points, as the server's does.
const FALLBACK = String.raw`[^<>{}|\x00-\x20\x7f-\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]{1,16}`;
const TAG = new RegExp(
  String.raw`<tg-emoji emoji-id="([0-9]{1,19})">(${FALLBACK})</tg-emoji>`,
  'gu',
);
const OPEN = /<tg-emoji/giu;

function validId(id: string): boolean {
  const value = BigInt(id);
  return value > 0n && value <= MAX_ID;
}

// Text and well-formed tags, in order; a plain piece has `emojiId: null`.
export function pieces(text: string): Piece[] {
  const out: Piece[] = [];
  let last = 0;
  for (const match of text.matchAll(TAG)) {
    const [whole, id = '', fallback = ''] = match;
    if (!validId(id)) continue;
    if (match.index > last) out.push({ text: text.slice(last, match.index), emojiId: null });
    out.push({ text: fallback, emojiId: id });
    last = match.index + whole.length;
  }
  if (last < text.length) out.push({ text: text.slice(last), emojiId: null });
  return out;
}

export function scanCustomEmoji(text: string): CustomEmojiScan {
  if (!text.includes('<')) {
    return { plain: text, count: 0, malformed: false };
  }
  const parts = pieces(text);
  const count = parts.filter((part) => part.emojiId !== null).length;
  return {
    plain: parts.map((part) => part.text).join(''),
    count,
    malformed: (text.match(OPEN) ?? []).length > count,
  };
}

export function plainLength(text: string): number {
  return [...scanCustomEmoji(text).plain].length;
}

// What blocks a message from being saved, by the backend's refusal code.
export type EmojiProblem = 'invalid_custom_emoji' | 'too_many_custom_emoji';
export type LengthProblem = 'text_too_long' | 'caption_too_long';

export function emojiProblem(scan: CustomEmojiScan): EmojiProblem | null {
  if (scan.malformed) return 'invalid_custom_emoji';
  return scan.count > MAX_CUSTOM_EMOJI ? 'too_many_custom_emoji' : null;
}

export function lengthProblem(text: string, hasPhoto: boolean): LengthProblem | null {
  const length = plainLength(text);
  if (hasPhoto) return length > MAX_CAPTION ? 'caption_too_long' : null;
  return length > MAX_TEXT ? 'text_too_long' : null;
}

// Inserts `piece` at the caret (replacing a selection); an empty field is replaced.
export function insertAt(
  text: string,
  piece: string,
  start: number,
  end: number,
): { text: string; caret: number } {
  if (text === '') return { text: piece, caret: piece.length };
  const from = Math.max(0, Math.min(start, end, text.length));
  const to = Math.min(text.length, Math.max(start, end));
  return { text: text.slice(0, from) + piece + text.slice(to), caret: from + piece.length };
}
