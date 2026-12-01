/**
 * Marks the page while the reader uses the keyboard: `data-keyboard` on the root element, from a press of a key until the
 * next press of a pointer or a finger. A tooltip shows at once on the keyboard's focus (package README), and
 * `:focus-visible` alone does not say that in Safari: a focus the code moves after a tap, as to the Close button of a
 * dialog that opens, is visible there too (`shared/src/styles/fixes.css` hides that tooltip).
 */
export function watchKeyboard(): void {
  const root = document.documentElement;
  addEventListener('keydown', () => root.toggleAttribute('data-keyboard', true), { capture: true });
  addEventListener('pointerdown', () => root.toggleAttribute('data-keyboard', false), { capture: true });
}
