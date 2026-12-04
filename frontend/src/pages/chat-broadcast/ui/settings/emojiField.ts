// The DOM side of the message field: the text is stored with <tg-emoji> tags, the field
// shows each tag as a non-editable chip with its emoji. `paint` turns text into nodes,
// `serialize` turns nodes back into text, and the two offset helpers map a caret between
// a DOM position and an index in the stored text.
import { pieces } from '../../model/customEmoji';

const CHIP_CLASS = 'rounded-md bg-info-tint px-1';

const tag = (id: string, fallback: string) => `<tg-emoji emoji-id="${id}">${fallback}</tg-emoji>`;

export function paint(root: HTMLElement, text: string, label: string): void {
  const nodes: Node[] = pieces(text).map((piece) => {
    if (piece.emojiId === null) return document.createTextNode(piece.text);
    const chip = document.createElement('span');
    chip.setAttribute('contenteditable', 'false');
    chip.setAttribute('role', 'img');
    chip.setAttribute('aria-label', label);
    chip.title = label;
    chip.dataset.emojiId = piece.emojiId;
    chip.className = CHIP_CLASS;
    chip.textContent = piece.text;
    return chip;
  });
  // A trailing newline shows as an empty line only with something after it.
  if (text.endsWith('\n')) nodes.push(document.createElement('br'));
  root.replaceChildren(...nodes);
}

function textOf(node: Node, out: string): string {
  if (node.nodeType === Node.TEXT_NODE) return node.nodeValue ?? '';
  if (!(node instanceof HTMLElement)) return '';
  const id = node.dataset.emojiId;
  if (id !== undefined) return tag(id, node.textContent ?? '');
  if (node.tagName === 'BR') return '\n';
  // A browser that wraps new lines in blocks: each block after the first is a new line.
  const prefix = (node.tagName === 'DIV' || node.tagName === 'P') && out !== '' ? '\n' : '';
  return prefix + serializeNodes([...node.childNodes]);
}

function serializeNodes(nodes: Node[]): string {
  // The browser's placeholder <br> after the last line is not a line of its own.
  const kids = nodes.at(-1) instanceof HTMLBRElement ? nodes.slice(0, -1) : nodes;
  let out = '';
  for (const node of kids) out += textOf(node, out);
  return out;
}

export function serialize(root: Node): string {
  return serializeNodes([...root.childNodes]);
}

// The stored-text index of a DOM position inside `root`. A position inside a chip counts
// as after it: the chip is one piece.
export function offsetAt(root: HTMLElement, node: Node, offset: number): number {
  const range = document.createRange();
  range.setStart(root, 0);
  const chip = (node instanceof Element ? node : node.parentElement)?.closest('[data-emoji-id]');
  if (chip && root.contains(chip)) range.setEndAfter(chip);
  else range.setEnd(node, offset);
  const before = range.cloneContents();
  let out = '';
  for (const kid of before.childNodes) out += textOf(kid, out);
  return out.length;
}

// Puts the caret at a stored-text index; an index inside a tag lands after its chip.
export function placeCaret(root: HTMLElement, index: number): void {
  const selection = root.ownerDocument.getSelection();
  if (selection === null) return;
  const range = document.createRange();
  let count = 0;
  for (const node of root.childNodes) {
    const size = textOf(node, count === 0 ? '' : 'x').length;
    if (node.nodeType === Node.TEXT_NODE && index <= count + size) {
      // An index inside the chip before this text lands at the text's start.
      range.setStart(node, Math.max(0, index - count));
      selection.removeAllRanges();
      selection.addRange(range);
      return;
    }
    if (index <= count) {
      range.setStartBefore(node);
      selection.removeAllRanges();
      selection.addRange(range);
      return;
    }
    count += size;
  }
  const last = root.lastChild;
  if (last instanceof HTMLBRElement) range.setStartBefore(last);
  else range.setStart(root, root.childNodes.length);
  selection.removeAllRanges();
  selection.addRange(range);
}
