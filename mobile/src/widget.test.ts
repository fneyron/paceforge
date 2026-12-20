import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readWidget, widgetText } from './widget';

const dial = (key: string, fill = 0.5) => ({ key, label: 'Sommeil', value: '96', unit: '%', fill, sub: 'x', tone: 'ok' });
const ok = { widget: { day: '2026-12-20', dials: [dial('sommeil'), dial('recup'), dial('entrainement', 1.4)], today: "Aujourd'hui : Footing 45 min", done: false } };

test('the widget keeps only what it draws, the fill held to one turn', () => {
  const w = readWidget(ok);
  assert.ok(w);
  assert.equal(w.dials.length, 3);
  assert.equal(w.dials[2].fill, 1);
  assert.deepEqual(Object.keys(w.dials[0]).sort(), ['fill', 'key', 'label', 'unit', 'value']);
  assert.deepEqual(JSON.parse(widgetText(w)).today, "Aujourd'hui : Footing 45 min");
});

test('anything else is refused', () => {
  assert.equal(readWidget({}), null);
  assert.equal(readWidget({ widget: { ...ok.widget, day: 'hier' } }), null);
  assert.equal(readWidget({ widget: { ...ok.widget, dials: [dial('autre')] } }), null);
  assert.equal(readWidget({ widget: { ...ok.widget, today: 'x'.repeat(500) } }), null);
  assert.ok(readWidget({ widget: { ...ok.widget, dials: [], today: '' } }), 'no consent, no plan: an empty widget');
});
