// The mark of the keyboard's use, which the tooltips of a focus wait for (tests/tooltips.spec.ts shows them).
import { watchKeyboard } from './keyboard';

const marked = () => document.documentElement.hasAttribute('data-keyboard');

test('a press of a key marks the page, and a press of a pointer or a finger takes the mark away, wherever it is handled', () => {
  const button = document.body.appendChild(document.createElement('button'));
  // A control that keeps its events to itself is watched all the same.
  for (const type of ['keydown', 'pointerdown']) button.addEventListener(type, (e) => e.stopPropagation());
  watchKeyboard();
  expect(marked()).toBe(false);
  button.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', bubbles: true }));
  expect(marked()).toBe(true);
  button.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
  expect(marked()).toBe(true);
  button.dispatchEvent(new Event('pointerdown', { bubbles: true }));
  expect(marked()).toBe(false);
  button.dispatchEvent(new Event('click', { bubbles: true }));
  expect(marked()).toBe(false);
});
