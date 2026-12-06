#!/usr/bin/env python3
"""Exercise actual cookie-cache refresh functions with an invalidating RPC."""
import argparse
from pathlib import Path
import subprocess
import tempfile


def extract(text, marker):
    start = text.index(marker)
    end = text.index('\nstatic ', start + len(marker))
    return text[start:end]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    args = parser.parse_args()
    source = (args.source / 'lib/new_server_html.c').read_text()
    snippets = [extract(source, 'void\nns_invalidate_session('),
                extract(source, 'static void\ncopy_nsi_to_phr('),
                extract(source, 'static int\npriv_check_cached_session('),
                extract(source, 'static int\nunpriv_check_cached_session(')]
    code = (Path(__file__).with_name('cache_refresh.c')).read_text()
    code = code.replace('/* ACTUAL_CACHE_FUNCTIONS */', '\n'.join(snippets))
    with tempfile.TemporaryDirectory(prefix='ejudge-totp-cache-') as directory:
        path = Path(directory)
        (path / 'test.c').write_text(code)
        subprocess.run(['cc', '-std=gnu17', '-D_GNU_SOURCE', '-g', '-O1', '-Wall', '-Wextra', '-Werror',
                        '-Wno-pointer-sign', '-fsanitize=address,undefined',
                        '-I' + str(args.source / 'include'), str(path / 'test.c'),
                        str(args.source / 'lib/session_cache.c'), str(args.source / 'libcommon.a'),
                        str(args.source / 'libplatform.a'), str(args.source / 'libcommon.a'),
                        '-lz', '-lm', '-ldl', '-lexpat', '-luuid',
                        '-L' + str(args.source / 'libbacktrace/.libs'), '-lbacktrace',
                        '-o', str(path / 'test')], check=True, timeout=60)
        subprocess.run([str(path / 'test')], check=True, timeout=10)


if __name__ == '__main__':
    main()
