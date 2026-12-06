#!/usr/bin/env python3
"""Check the actual framework invalidator without opening a server or socket."""
import argparse
from pathlib import Path
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    args = parser.parse_args()
    text = (args.source / 'lib/server_framework.c').read_text()
    begin = text.index('void\nnsf_invalidate_client_auth(')
    end = text.index('\nstatic const struct client_auth *', begin)
    function = text[begin:end]
    code = '''#include <stdio.h>
#include "ejudge/ej_types.h"
#include "ejudge/server_framework.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
struct server_framework_state { struct ws_client_state *ws_first; };
'''
    code += function
    code += '''
int main(void) {
  char login1[] = "first", name1[] = "First";
  char login2[] = "second", name2[] = "Second";
  char anonymous[] = "anonymous";
  struct client_auth first = { .user_id = 2, .role = 6, .priv_level = 2,
    .caps = 123, .expire_time = 1000, .contest_id = 7, .login = (void *) login1, .name = (void *) name1 };
  struct client_auth second = { .user_id = 3, .role = 6, .priv_level = 2,
    .caps = 456, .expire_time = 2000, .contest_id = 8, .login = (void *) login2, .name = (void *) name2 };
  struct client_auth anon = { .user_id = 0, .session_id = 12345, .login = (void *) anonymous };
  struct ws_client_state a = { .auth = &first }, b = { .auth = &second }, c = { .auth = &anon };
  a.b.next = &b.b;
  b.b.next = &c.b;
  struct server_framework_state state = { .ws_first = &a };
  const struct client_auth *held = a.auth;
  nsf_invalidate_client_auth(&state, 2);
  assert(held == a.auth && !held->user_id && !held->caps && !held->priv_level && !held->role);
  assert(!held->expire_time && !held->contest_id && held->login == (void *) login1 && !login1[0] && !name1[0]);
  assert(second.user_id == 3 && second.caps == 456 && !strcmp(login2, "second"));
  assert(anon.session_id == 12345 && !strcmp(anonymous, "anonymous"));
  nsf_invalidate_client_auth(&state, 0);
  assert(!second.user_id && !second.caps && !second.expire_time && !login2[0]);
  assert(anon.session_id == 12345 && !strcmp(anonymous, "anonymous"));
  nsf_invalidate_client_auth(NULL, 0);
  puts("PASS: targeted WebSocket revocation, retained pointer lifetime, unrelated and anonymous clients");
}
'''
    with tempfile.TemporaryDirectory(prefix='ejudge-totp-connection-') as directory:
        path = Path(directory)
        (path / 'test.c').write_text(code)
        subprocess.run(['cc', '-std=gnu17', '-D_GNU_SOURCE', '-Wall', '-Wextra', '-Werror',
                        '-I' + str(args.source / 'include'), str(path / 'test.c'),
                        '-o', str(path / 'test')], check=True, timeout=30)
        subprocess.run([str(path / 'test')], check=True, timeout=5)


if __name__ == '__main__':
    main()
