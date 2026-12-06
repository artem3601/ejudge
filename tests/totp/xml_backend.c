/* Exercise the actual XML plugin against a disposable user database. */

#include "ejudge/ejudge_cfg.h"
#include "ejudge/random.h"
#include "ejudge/uldb_plugin.h"
#include "ejudge/userlist.h"

#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static void *
open_database(const char *path)
{
  struct ejudge_cfg cfg = {};
  cfg.db_path = (unsigned char *) path;
  struct common_plugin_data *data = uldb_plugin_xml.b.init();
  assert(data);
  assert(uldb_plugin_xml.b.prepare(data, &cfg, NULL) == 0);
  assert(uldb_plugin_xml.open(data) == 0);
  assert(uldb_plugin_xml.check(data) == 1);
  return data;
}

int
main(void)
{
  assert(getuid() != 0);
  assert(random_init() == 0);
  char directory[] = "/tmp/ejudge-totp-xml-XXXXXX";
  assert(mkdtemp(directory));
  char path[256];
  snprintf(path, sizeof(path), "%s/users.xml", directory);
  FILE *f = fopen(path, "w");
  assert(f);
  fputs("<userlist><user id=\"1\"><login>totp-test</login></user></userlist>", f);
  assert(fclose(f) == 0);
  void *data = open_database(path);
  struct userlist_totp value;
  assert(uldb_plugin_xml.get_totp(data, 1, &value) == 0);
  assert(value.revision == 0 && value.last_step == -1);
  value.revision = 1;
  value.required = 1;
  assert(uldb_plugin_xml.put_totp(data, 1, 0, &value) == 1);
  assert(uldb_plugin_xml.put_totp(data, 1, 0, &value) == 0);
  assert(uldb_plugin_xml.close(data) == 0);
  data = open_database(path);
  assert(uldb_plugin_xml.get_totp(data, 1, &value) == 1);
  assert(value.revision == 1 && value.required == 1 && value.enabled == 0);
  value.revision = 2;
  value.enabled = 1;
  value.key_id = 7;
  value.last_step = 12345;
  memset(value.secret, 0xab, sizeof(value.secret));
  assert(uldb_plugin_xml.put_totp(data, 1, 1, &value) == 1);
  assert(chmod(directory, 0500) == 0);
  value.revision = 3;
  value.last_step = 12346;
  assert(uldb_plugin_xml.put_totp(data, 1, 2, &value) == -1);
  assert(chmod(directory, 0700) == 0);
  assert(uldb_plugin_xml.get_totp(data, 1, &value) == 1);
  assert(value.revision == 2 && value.last_step == 12345);

  const struct userlist_user *user = NULL;
  assert(uldb_plugin_xml.get_user_full(data, 1, &user) == 1);
  assert(user && !strcmp((const char *) user->login, "totp-test"));
  char *public_text = NULL;
  size_t public_size = 0;
  f = open_memstream(&public_text, &public_size);
  assert(f);
  userlist_real_unparse_user(user, f, USERLIST_MODE_ALL, -1, 0);
  assert(fclose(f) == 0);
  assert(!strstr(public_text, "<totp>"));
  free(public_text);

  ej_ip_t ip = {};
  const struct userlist_cookie *cookie = NULL;
  assert(uldb_plugin_xml.new_cookie_2(data, 1, &ip, 0, 0, 0, 0,
                                    0, 0, 0, 0, 0, 0, 0, 0, &cookie) == 0);
  assert(cookie && cookie->mfa_level == 0);
  ej_cookie_t sid = cookie->cookie, client_key = cookie->client_key;
  assert(uldb_plugin_xml.set_cookie_mfa(data, cookie, 1) == 0);
  assert(uldb_plugin_xml.close(data) == 0);
  data = open_database(path);
  assert(uldb_plugin_xml.get_totp(data, 1, &value) == 1);
  assert(value.revision == 2 && value.last_step == 12345 && value.secret[0] == 0xab);
  assert(uldb_plugin_xml.get_cookie(data, sid, client_key, &cookie) == 0);
  assert(cookie && cookie->mfa_level == 1);
  value.revision = 3;
  value.last_step = 12346;
  assert(uldb_plugin_xml.put_totp_revoke(data, 1, 2, &value) == 1);
  assert(uldb_plugin_xml.get_cookie(data, sid, client_key, &cookie) < 0);
  assert(uldb_plugin_xml.close(data) == 0);
  assert(unlink(path) == 0);
  assert(rmdir(directory) == 0);
  random_cleanup();
  puts("PASS: XML legacy load, durable TOTP state, stale revision, write failure, privacy and MFA cookie");
  return 0;
}
