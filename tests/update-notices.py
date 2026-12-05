#!/usr/bin/env python3
"""Maintain fork attribution in Ejudge-owned copyright notices."""
import argparse
from collections import Counter
from pathlib import Path
import re


NOTICE = 'Modified by Artem Mirijanyan.'
VENDOR = {'libbacktrace', 'libdwarf', 'md4c'}
HISTORY = {'ChangeLog', 'NEWS', 'NEWS.RUS', 'OLDNEWS', 'COPYING', 'COPYING.RUS'}
OWNER = re.compile(r'copyright.*(?:Alexander Chernov|Ejudge fork contributors)', re.I)
HEADER = re.compile(r'^(\s*)(/\*|\*|//|#|dnl)\s*copyright', re.I)
YEAR = re.compile(r'(?P<start>(?:19|20)\d{2})(?:-(?P<end>(?:19|20)\d{2}))?(?=\s+Alexander Chernov)')


def update(text):
    lines = text.splitlines(keepends=True)
    header = None
    for index, line in enumerate(lines):
        if not OWNER.search(line):
            continue
        def year(match):
            start = match.group('start')
            end = match.group('end') or start
            if int(end) >= 2026:
                return match.group(0)
            return start + '-2026'
        lines[index] = YEAR.sub(year, line)
        match = HEADER.match(line)
        if header is None and match:
            prefix = match.group(1)
            kind = match.group(2)
            if kind == '/*' and '*/' in line:
                addition = prefix + '/* ' + NOTICE + ' */\n'
            elif kind in ('/*', '*'):
                addition = (prefix + (' * ' if kind == '/*' else '* ')) + NOTICE + '\n'
            else:
                addition = prefix + kind + ' ' + NOTICE + '\n'
            header = index, addition
    if header is not None:
        index, addition = header
        if index + 1 >= len(lines) or NOTICE not in lines[index + 1]:
            lines.insert(index + 1, addition)
    return ''.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1] / 'ejudge'
    changed = Counter()
    for path in sorted(root.rglob('*')):
        relative = path.relative_to(root)
        if (not path.is_file() or path.is_symlink() or relative.parts[0] in VENDOR
                or path.name in HISTORY or path.suffix in ('.tgz', '.tbz', '.png', '.jpg', '.gif', '.zip')):
            continue
        try:
            raw = path.read_bytes()
            if b'\0' in raw:
                continue
            text = raw.decode('utf-8')
        except UnicodeDecodeError:
            continue
        result = update(text)
        if result == text:
            continue
        changed[relative.parts[0]] += 1
        if args.write:
            # Preserve line endings, executable bits and everything outside notices.
            if b'\r\n' in raw:
                result = result.replace('\r\n', '\n').replace('\n', '\r\n')
            path.write_bytes(result.encode('utf-8'))
    print(('Updated' if args.write else 'Pending') + ' notice files:', sum(changed.values()))
    for directory, count in sorted(changed.items()):
        print(directory + ':', count)
    if changed and not args.write:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
