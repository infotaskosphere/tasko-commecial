// What the Compliance Tracker board shows: states, order, departments.
import assert from 'node:assert/strict';
import { byUrgency, daysTo, lanesOf, stateOf, whenText } from '../src/lib/complianceBoard.js';

const now = new Date(2027, 0, 2, 23, 30);
const item = (id, category, due_date, total, done, more = {}) => ({ id, name: id, category, due_date, _stats: { total, done, na: 0 }, ...more });
assert.equal(daysTo('2027-01-02', now), 0);
assert.equal(daysTo('2027-01-31T00:00:00+00:00', now), 29);
assert.equal(daysTo('', now), null);
const key = (i) => stateOf(i, now).key;
assert.equal(key(item('a', 'ROC', '2026-12-31', 5, 3)), 'late');
assert.equal(key(item('a', 'ROC', '2026-12-31', 5, 5)), 'done');
assert.equal(key(item('a', 'ROC', '2026-12-31', 5, 3, { is_closed: true })), 'closed');
assert.equal(key(item('a', 'ROC', '2027-01-31', 5, 3)), 'soon');
assert.equal(key(item('a', 'ROC', '2027-03-31', 5, 3)), 'later');
assert.equal(key(item('a', 'ROC', null, 0, 0)), 'later');
assert.equal(stateOf({ due_date: '2026-12-01', _stats: { total: 4, done: 3, na: 1 } }, now).key, 'done'); // not applicable is not left to do
assert.equal(whenText({ key: 'late', days: -1 }), '1 day late');
assert.equal(whenText({ key: 'soon', days: 0 }), 'Due today');
const rows = [item('closed', 'ROC', '2020-01-01', 1, 0, { is_closed: true }), item('done', 'ROC', '2020-01-01', 1, 1), item('later', 'ROC', '2090-01-01', 1, 0),
  item('late', 'ROC', '2020-01-01', 1, 0), item('unknown', 'FEMA', '2090-01-01', 1, 0), item('gst', 'GST', '2090-01-01', 2, 1)];
assert.deepEqual([...rows].sort(byUrgency).slice(-2).map(r => r.id), ['done', 'closed']);
const lanes = lanesOf(rows);
assert.deepEqual(lanes.map(l => l.key), ['ROC', 'GST', 'OTHER']);
assert.deepEqual(lanes[0].items.map(r => r.id), ['late', 'later', 'done', 'closed']);
assert.deepEqual([lanes[0].late, lanes[1].pct], [1, 50]);
console.log('compliance board: all checks passed');
