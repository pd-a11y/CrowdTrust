import { iconFor, titleFor } from './icon';

test('toolbar icon and title by band', () => {
  expect(iconFor('fake')).toEqual({ 16: 'icons/toolbar-fake-16.png', 32: 'icons/toolbar-fake-32.png' });
  expect(iconFor(null)).toEqual({ 16: 'icons/icon-16.png', 32: 'icons/icon-32.png' });
  expect(titleFor('uncertain', 51)).toBe('CrowdTrust: Trust Index 51, Uncertain');
});
