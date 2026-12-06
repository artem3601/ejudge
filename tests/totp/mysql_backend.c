/* Run only against a disposable database created by mysql_backend.py. */

#include "ejudge/common_plugin.h"
#include "ejudge/ejudge_cfg.h"
#include "ejudge/random.h"
#include "ejudge/uldb_plugin.h"
#include "ejudge/userlist.h"
#include "plugins/common-mysql/common_mysql.h"

#include <assert.h>
#include <stdio.h>
#include <string.h>

extern struct common_mysql_iface plugin_common_mysql;
extern struct uldb_plugin_iface plugin_uldb_mysql;

int
main(int argc, char **argv)
{
  assert(argc == 3);
  assert(random_init() == 0);
  struct ejudge_cfg *cfg = ejudge_cfg_parse(argv[1], 1);
  assert(cfg);
  assert(plugin_register_builtin(&plugin_common_mysql.b, cfg));
  const struct common_loaded_plugin *plugin = plugin_register_builtin(&plugin_uldb_mysql.b, cfg);
  assert(plugin);
  struct uldb_plugin_iface *iface = (struct uldb_plugin_iface *) plugin->iface;
  void *data = plugin->data;
  assert(iface->open(data) == 0);
  if (!strcmp(argv[2], "create") || !strcmp(argv[2], "check")) {
    if (!strcmp(argv[2], "create")) assert(iface->create(data) == 0);
    assert(iface->check(data) == 1);
    assert(iface->check(data) == 1);
    puts("PASS: fresh schema or upgrade to 26 and repeated check");
    return 0;
  }
  struct userlist_totp value = {};
  if (!strcmp(argv[2], "prepare")) {
    assert(iface->get_totp(data, 1, &value) == 0);
    value.revision = 1;
    value.required = 1;
    assert(iface->put_totp(data, 1, 0, &value) == 1);
    assert(iface->put_totp(data, 1, 0, &value) == 0);
    assert(iface->get_totp(data, 1, &value) == 1);
    assert(value.revision == 1 && value.required == 1 && value.enabled == 0);
    value.revision = 2;
    value.enabled = 1;
    value.key_id = 7;
    value.last_step = 12345;
    memset(value.secret, 0xab, sizeof(value.secret));
    assert(iface->put_totp(data, 1, 1, &value) == 1);
    struct userlist_user *imported = userlist_parse_user_str("<user id=\"2\"><login>totp-import</login></user>");
    assert(imported);
    struct userlist_totp imported_totp = {};
    imported_totp.revision = 17;
    imported_totp.required = 1;
    imported_totp.last_step = -1;
    assert(userlist_set_totp(imported, &imported_totp) == 0);
    int serial = 0;
    assert(iface->insert(data, imported, &serial) == 0);
    assert(iface->get_totp(data, 2, &imported_totp) == 1);
    assert(imported_totp.required == 1 && imported_totp.revision == 1);
    userlist_free(&imported->b);
    puts("PASS: SQL enrollment state and rejection of stale revision");
  } else if (!strcmp(argv[2], "cas")) {
    value.revision = 3;
    value.required = 1;
    value.enabled = 1;
    value.key_id = 7;
    value.last_step = 12346;
    memset(value.secret, 0xab, sizeof(value.secret));
    int result = iface->put_totp(data, 1, 2, &value);
    assert(result == 0 || result == 1);
    puts(result ? "APPLIED" : "CONFLICT");
    return result ? 0 : 3;
  } else if (!strcmp(argv[2], "verify")) {
    assert(iface->get_totp(data, 1, &value) == 1);
    assert(value.revision == 3 && value.last_step == 12346 && value.secret[0] == 0xab);
    const struct userlist_cookie *cookie = NULL;
    ej_ip_t ip = {};
    assert(iface->new_cookie_2(data, 1, &ip, 0, 0, 0, 0,
                              0, 0, 0, 0, 0, 0, 0, 0, &cookie) == 0);
    assert(cookie && cookie->mfa_level == 0);
    assert(iface->set_cookie_mfa(data, cookie, 1) == 0);
    assert(cookie->mfa_level == 1);
    ej_cookie_t sid = cookie->cookie, client_key = cookie->client_key;
    struct userlist_api_key new_key = {};
    new_key.user_id = 1;
    memset(new_key.token, 0x12, sizeof(new_key.token));
    memset(new_key.secret, 0x34, sizeof(new_key.secret));
    const struct userlist_api_key *api_key = NULL;
    assert(iface->new_api_key(data, &new_key, &api_key) == 1);
    assert(iface->get_api_key(data, new_key.token, &api_key) == 1);
    assert(iface->get_api_key_secret(data, new_key.secret, &api_key) == 1);
    value.revision = 4;
    assert(iface->put_totp_revoke(data, 1, 3, &value) == 1);
    assert(iface->get_cookie(data, sid, client_key, &cookie) < 0);
    assert(iface->get_api_key(data, new_key.token, &api_key) == 0);
    assert(iface->get_api_key_secret(data, new_key.secret, &api_key) == 0);
    assert(iface->new_cookie_2(data, 1, &ip, 0, 0, 0, 0,
                              0, 0, 0, 0, 0, 0, 0, 0, &cookie) == 0);
    assert(iface->set_cookie_mfa(data, cookie, 1) == 0);
    sid = cookie->cookie; client_key = cookie->client_key;
    assert(iface->put_totp_revoke(data, 1, 3, &value) == 0);
    assert(iface->get_cookie(data, sid, client_key, &cookie) == 0);
    puts("PASS: SQL step persists across processes and MFA cookie is marked");
    puts("PASS: atomic state update revokes cached cookies and both API key indexes");
  } else if (!strcmp(argv[2], "rollback")) {
    assert(iface->get_totp(data, 1, &value) == 1 && value.revision == 4);
    value.revision = 5;
    assert(iface->put_totp_revoke(data, 1, 4, &value) == -1);
    assert(iface->get_totp(data, 1, &value) == 1 && value.revision == 4);
    puts("PASS: failed revocation rolls back MFA state");
  } else {
    return 2;
  }
  assert(iface->close(data) == 0);
  return 0;
}
