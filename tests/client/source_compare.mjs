/* Copyright (C) 2026 Ejudge fork contributors. */
/* Modified by Artem Mirijanyan. */
/* Distributed under the GNU GPL, version 2 or any later version. */

import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import vm from 'node:vm';

const context = vm.createContext({ document: { getElementById() { return null; } } });
vm.runInContext(await readFile('ejudge/style/source_compare.js', 'utf8'), context);
const diff = context.compareSourceLines;

function expected_distance(left, right) {
    let row = Array.from({ length: right.length + 1 }, (_, index) => index);
    for (let i = 0; i < left.length; ++i) {
        const next = [i + 1];
        for (let j = 0; j < right.length; ++j)
            next.push(left[i] === right[j] ? row[j] : Math.min(row[j + 1], next[j]) + 1);
        row = next;
    }
    return row[right.length];
}

const sequences = [[]];
for (let length = 1; length <= 5; ++length) {
    for (let mask = 0; mask < 2 ** length; ++mask)
        sequences.push(Array.from({ length }, (_, bit) => mask & (1 << bit) ? 'a' : 'b'));
}
for (const left of sequences) for (const right of sequences) {
    const edits = diff(left, right);
    assert(edits);
    let i = 0, j = 0, distance = 0;
    for (const edit of edits) {
        if (edit.type !== 'added') assert.equal(edit.left, i++);
        if (edit.type !== 'deleted') assert.equal(edit.right, j++);
        if (edit.type === 'equal') assert.equal(left[edit.left], right[edit.right]);
        else ++distance;
    }
    assert.equal(i, left.length);
    assert.equal(j, right.length);
    assert.equal(distance, expected_distance(left, right));
}
assert.equal(diff(Array(10001).fill('a'), Array(10001).fill('a')), null);
assert.equal(diff(Array(300).fill('a'), Array(300).fill('b')), null);
assert(diff(Array(5000).fill('a'), Array(5000).fill('a')));
assert.equal(diff(['a', ''], ['a']).filter(edit => edit.type !== 'equal').length, 1);
console.log('PASS: browser diff, 3969 exhaustive repeated-line pairs, minimal edits, reconstruction, EOF and work limits');
