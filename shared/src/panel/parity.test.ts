import { applyFixes, lines, screen } from '../test/parity';
import { renderSheet } from '../ui/sheets';
import { links, on, sheetOn, sheets, states } from '../test/states';
import { renderView } from './view';

test.each(Object.entries(states))('%s matches its screen', (name, view) => {
  const expected = applyFixes(screen(`panel/${name}.html`)).querySelector('.ct-panel')!;
  expect(lines(renderView(view, on, links))).toEqual(lines(expected));
});

test.each(Object.entries(sheets))('%s matches its screen', (name, { view, sheet }) => {
  const expected = applyFixes(screen(`panel/${name}.html`)).querySelector('.ct-panel')!;
  const panel = renderView(view, on, links);
  panel.append(renderSheet(sheet, sheetOn, 'https://crowdtrust.test/how-it-works.html#data'));
  expect(lines(panel)).toEqual(lines(expected));
});
