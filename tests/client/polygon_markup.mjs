/* Copyright (C) 2026 Ejudge fork contributors. */
/* Modified by Artem Mirijanyan. */
/* Distributed under the GNU GPL, version 2 or any later version. */

import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import vm from 'node:vm';

const source = await readFile(new URL('../../ejudge/style/statement.js', import.meta.url), 'utf8');
const begin = source.indexOf('    function polygon_cases(text)');
const end = source.indexOf('    function copy_text', begin);
assert(begin >= 0 && end > begin);
const parse = vm.runInNewContext('(' + source.slice(begin, end).trim() + ')');
const sample = '\\multitest\n2\n\\testcase\n3\n1 2 3\n\\testcase\n2\n10 20\n';
const result = JSON.parse(JSON.stringify(parse(sample)));
assert.equal(result.count, 2);
assert.deepEqual(result.parts, [
    {id:null, text:'2\n'}, {id:'1', text:'3\n1 2 3\n'}, {id:'2', text:'2\n10 20\n'}
]);
for (const text of ['2\n1 2\n', '\\multitest\n', '\\multitest\n\\testcase\n',
    '\\multitest\n\\testcase\n1\n\\testcase\n', '\\multitest\n\\TestCase\n1\n',
    '\\multitest\n\\testcase \n1\n']) assert.equal(parse(text), null);
for (const text of ['  a\tb  \n', '<tag>&value!\\x\n', 'строка\nвторая строка', '0']) {
    const parsed = parse('\\multitest\nheader\n\\testcase\n' + text);
    assert.equal(parsed.parts[1].text, text);
}
console.log('PASS: actual Polygon marker parser, common header, case boundaries, exact whitespace/Unicode and invalid/unmarked fallback');
