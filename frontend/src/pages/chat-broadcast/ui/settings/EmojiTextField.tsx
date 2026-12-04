// A message's text field that shows premium emoji as emoji, not as <tg-emoji> tags. The
// stored text keeps the tags; the field paints each one as a chip the caret skips over
// and Backspace removes whole. Copy, cut and paste carry the tags, so a premium emoji
// moved inside the field stays premium.
import { useImperativeHandle, useLayoutEffect, useRef } from 'react';
import type { ClipboardEvent, Ref } from 'react';

import { areaBase } from '@/shared/design-system';
import { cn } from '@/shared/lib/cn';

import { insertAt } from '../../model/customEmoji';

import { offsetAt, paint, placeCaret, serialize } from './emojiField';

export type Span = { start: number; end: number };
export type EmojiTextFieldHandle = {
  // The last selection in the field, in stored-text indexes; the end when there was none.
  selection: () => Span;
  // Focuses the field with the caret at a stored-text index.
  place: (caret: number) => void;
};

export function EmojiTextField({
  value,
  onChange,
  invalid,
  label,
  placeholder,
  chipLabel,
  ref,
}: {
  value: string;
  onChange: (text: string) => void;
  invalid: boolean;
  label: string;
  placeholder: string;
  chipLabel: string;
  ref?: Ref<EmojiTextFieldHandle>;
}) {
  const box = useRef<HTMLDivElement>(null);
  // The text the field itself last reported: a value equal to it needs no repaint.
  const shown = useRef<string | null>(null);
  const saved = useRef<Span | null>(null);
  const pending = useRef<number | null>(null);

  const live = (): Span | null => {
    const root = box.current;
    const selection = root?.ownerDocument.getSelection();
    if (!root || !selection || selection.rangeCount === 0) return null;
    const range = selection.getRangeAt(0);
    if (!root.contains(range.startContainer) || !root.contains(range.endContainer)) return null;
    return {
      start: offsetAt(root, range.startContainer, range.startOffset),
      end: offsetAt(root, range.endContainer, range.endOffset),
    };
  };

  useImperativeHandle(ref, () => ({
    selection: () => live() ?? saved.current ?? { start: value.length, end: value.length },
    place: (caret) => {
      const root = box.current;
      if (!root) return;
      root.focus();
      placeCaret(root, caret);
    },
  }));

  useLayoutEffect(() => {
    const root = box.current;
    if (!root || value === shown.current) return;
    paint(root, value, chipLabel);
    shown.current = value;
    if (pending.current !== null) {
      placeCaret(root, pending.current);
      pending.current = null;
    }
  }, [value, chipLabel]);

  // Replaces the selection with `piece` in the stored text; the repaint puts the caret.
  const replaceSelection = (piece: string) => {
    const span = live() ?? { start: value.length, end: value.length };
    const placed = insertAt(value, piece, span.start, span.end);
    pending.current = placed.caret;
    onChange(placed.text);
  };

  const copy = (event: ClipboardEvent<HTMLDivElement>, cut: boolean) => {
    const span = live();
    if (span === null || span.start === span.end) return;
    event.preventDefault();
    const from = Math.min(span.start, span.end);
    const to = Math.max(span.start, span.end);
    event.clipboardData.setData('text/plain', value.slice(from, to));
    if (cut) replaceSelection('');
  };

  return (
    <div
      ref={box}
      role="textbox"
      aria-multiline="true"
      aria-label={label}
      aria-invalid={invalid || undefined}
      data-placeholder={placeholder}
      contentEditable="plaintext-only"
      suppressContentEditableWarning
      className={cn(
        areaBase({ size: 'sm', invalid }),
        'border-line break-words whitespace-pre-wrap',
        'empty:before:text-content-placeholder empty:before:content-[attr(data-placeholder)]',
        invalid && 'border-danger',
      )}
      onInput={(event) => {
        const root = event.currentTarget;
        const text = serialize(root);
        // The browser leaves a lone <br> in a field emptied by hand; drop it so the
        // placeholder shows.
        if (text === '' && root.childNodes.length > 0) root.replaceChildren();
        shown.current = text;
        onChange(text);
      }}
      onBlur={() => {
        saved.current = live() ?? saved.current;
      }}
      onCopy={(event) => {
        copy(event, false);
      }}
      onCut={(event) => {
        copy(event, true);
      }}
      onPaste={(event) => {
        event.preventDefault();
        replaceSelection(event.clipboardData.getData('text/plain'));
      }}
    />
  );
}
