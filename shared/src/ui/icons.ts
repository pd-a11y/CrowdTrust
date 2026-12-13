import { s } from './h';

const files = import.meta.glob('@ui/assets/icons/material/*.svg', { query: '?raw', import: 'default', eager: true }) as Record<string, string>;

const paths: Record<string, string> = {};
for (const [file, svg] of Object.entries(files)) {
  const name = file.split('/').pop()!.replace('.svg', '');
  paths[name] = /\sd="([^"]+)"/.exec(svg)![1]!;
}

export type IconName =
  | 'account_circle' | 'add' | 'arrow_back' | 'arrow_forward' | 'block' | 'cancel' | 'cancel-fill' | 'check' | 'check_circle' | 'check_circle-fill'
  | 'close' | 'do_not_disturb_on-fill' | 'flag' | 'how_to_vote-fill' | 'info-fill' | 'link' | 'lock-fill' | 'menu' | 'pause_circle-fill'
  | 'schedule-fill' | 'search_off' | 'thumb_down' | 'thumb_up' | 'thumb_up-fill';

/**
 * Material Symbols from the package, drawn as the screens draw them. `flip` turns the drawing by a half-turn: the
 * filled thumb_down, which the package has no file for, is the filled thumb_up upside down.
 */
export function icon(name: IconName, extraClass = '', flip = false): SVGElement {
  return s(
    'svg',
    { class: extraClass ? `ct-icon ${extraClass}` : 'ct-icon', viewBox: '0 -960 960 960', 'aria-hidden': 'true', focusable: 'false' },
    s('path', { d: paths[name], transform: flip ? 'rotate(180 480 -480)' : null }),
  );
}

export function marker(): SVGElement {
  return s(
    'svg',
    { class: 'ct-strip__marker', viewBox: '0 0 12 10', 'aria-hidden': 'true', focusable: 'false' },
    s('path', { d: 'M1.2.4h9.6a.9.9 0 0 1 .78 1.35L6.78 9.1a.9.9 0 0 1-1.56 0L.42 1.75A.9.9 0 0 1 1.2.4z' }),
  );
}
