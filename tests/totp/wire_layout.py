#!/usr/bin/env python3

"""Ensure TOTP does not change existing userlist binary packet layouts."""

import argparse
from pathlib import Path
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('upstream', type=Path)
    parser.add_argument('--config', type=Path, help='generated config.h from the target build')
    args = parser.parse_args()
    code = '''#include "ejudge/userlist.h"
#include "ejudge/userlist_proto.h"
#include <stdio.h>
int main(void) {
  printf("%zu %zu %zu %zu %zu %zu %zu\\n", sizeof(struct userlist_user),
    sizeof(struct userlist_user_info), sizeof(struct userlist_member),
    sizeof(struct userlist_list), sizeof(struct userlist_pk_do_login),
    sizeof(struct userlist_pk_login_ok), sizeof(struct userlist_pk_check_cookie));
  return 0;
}
'''
    with tempfile.TemporaryDirectory(prefix='ejudge-wire-layout-') as directory:
        source = Path(directory) / 'layout.c'
        binary = Path(directory) / 'layout'
        config = args.config or args.source / 'include/ejudge/config.h'
        header = Path(directory) / 'include/ejudge/config.h'
        header.parent.mkdir(parents=True)
        header.write_bytes(config.read_bytes())
        source.write_text(code)
        layouts = []
        for tree in (args.upstream, args.source):
            subprocess.run(['cc', '-std=gnu17', '-I' + str(Path(directory) / 'include'),
                            '-I' + str(tree / 'include'),
                            str(source), '-o', str(binary)], check=True, timeout=30)
            layouts.append(subprocess.check_output([str(binary)], text=True, timeout=5).strip())
        assert layouts[0] == layouts[1], layouts
        print('PASS: existing userlist structures and login/cookie packet sizes match upstream')


if __name__ == '__main__':
    main()
