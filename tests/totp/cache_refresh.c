/* Templates around the actual production functions extracted by the runner. */
#include <stdio.h>
#include "ejudge/config.h"
#include "ejudge/ej_types.h"
#include "ejudge/ejudge_cfg.h"
#include "ejudge/http_request.h"
#include "ejudge/session_cache.h"
#include "ejudge/metrics_contest.h"
#include "ejudge/userlist_clnt.h"
#include "ejudge/userlist_proto.h"
#include "ejudge/new_server_proto.h"
#include "ejudge/errlog.h"
#include "ejudge/xalloc.h"
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define rdtscll(x) ((x) = 0)
struct id_cache main_id_cache;
struct metrics_desc metrics;
static struct ejudge_cfg config;
struct ejudge_cfg *ejudge_config = &config;
struct userlist_clnt *ul_conn;
static int mode, rpc_count, open_failure;

static void
ns_drain_auth_notifications(struct http_request_info *phr)
{
  (void) phr;
}

int
ns_open_ul_connection(struct server_framework_state *state)
{
  (void) state;
  if (open_failure) {
    nsc_clear(&main_id_cache.s);
    return -1;
  }
  return 0;
}

int
userlist_clnt_get_cookie_2(struct userlist_clnt *client, int cmd, const ej_ip_t *ip,
                           int ssl, ej_cookie_t cookie, ej_cookie_t key,
                           struct UserlistGetCookieResult *result)
{
  (void) client; (void) cmd; (void) ip; (void) ssl;
  ++rpc_count;
  if (mode == 2) return -ULS_ERR_DISCONNECT;
  if (mode == 3) {
    idc_invalidate(&main_id_cache, 2);
    return -ULS_ERR_NO_COOKIE;
  }
  /* Stress the callback contract: even a complete cache clear may occur
   * while the caller waits for this response. Reusing its old slot loses
   * hash-table accounting; the caller must find/insert it again. */
  nsc_clear(&main_id_cache.s);
  result->data = calloc(1, sizeof(*result->data) + 2);
  assert(result->data);
  result->data->reply_id = ULS_LOGIN_COOKIE;
  result->data->user_id = 42;
  result->data->cookie = cookie;
  result->data->client_key = key;
  result->data->contest_id = 1;
  result->data->expire = time(NULL) + 3600;
  result->data->login_len = result->data->name_len = 1;
  memcpy(result->data->data, "x\0y\0", 4);
  result->login = (unsigned char *) result->data->data;
  result->name = result->login + 2;
  return ULS_LOGIN_COOKIE;
}

/* ACTUAL_CACHE_FUNCTIONS */

static void
seed(int command)
{
  nsc_clear(&main_id_cache.s);
  struct new_session_info *entry = nsc_insert(&main_id_cache.s, 1, 2);
  entry->cmd = command;
  entry->user_id = 2;
  entry->expire_time = time(NULL) + 3600;
  entry->refresh_time = 0;
  entry->login = (unsigned char *) strdup("old");
  entry->name = (unsigned char *) strdup("Old");
  rpc_count = open_failure = 0;
}

int
main(void)
{
  idc_init(&main_id_cache);
  FILE *log = tmpfile();
  assert(log);
  int (*checks[])(struct http_request_info *) = { priv_check_cached_session, unpriv_check_cached_session };
  int commands[] = { ULS_PRIV_GET_COOKIE, ULS_TEAM_GET_COOKIE };
  for (int i = 0; i < 2; ++i) {
    struct http_request_info phr = { .session_id = 1, .client_key = 2, .log_f = log };
    config.totp_key_dir = (unsigned char *) "/test-only";
    seed(commands[i]); mode = 1;
    assert(checks[i](&phr) == 0 && rpc_count == 1 && phr.user_id == 42);
    assert(main_id_cache.s.used == 1);
    struct new_session_info *fresh = nsc_find(&main_id_cache.s, 1, 2);
    assert(fresh && fresh == phr.nsi && fresh->cmd == commands[i]);
    free(phr.login); free(phr.name);
    phr.login = phr.name = NULL;
    seed(commands[i]); mode = 2;
    assert(checks[i](&phr) == -NEW_SRV_ERR_USERLIST_SERVER_DOWN);
    config.totp_key_dir = NULL;
    assert(checks[i](&phr) == 0 && phr.user_id == 2);
    free(phr.login); free(phr.name);
    phr.login = phr.name = NULL;
    config.totp_key_dir = (unsigned char *) "/test-only";
    seed(commands[i]); open_failure = 1;
    assert(checks[i](&phr) == -NEW_SRV_ERR_USERLIST_SERVER_DOWN);
    seed(commands[i]); mode = 3;
    assert(checks[i](&phr) == -NEW_SRV_ERR_INV_SESSION);
    assert(!nsc_find(&main_id_cache.s, 1, 2));
  }
  seed(ULS_TEAM_GET_COOKIE);
  struct new_session_info *held = nsc_find(&main_id_cache.s, 1, 2);
  unsigned char *held_login = held->login;
  struct new_session_info *other = nsc_insert(&main_id_cache.s, 3, 4);
  other->user_id = 3; other->cmd = ULS_TEAM_GET_COOKIE; other->refresh_time = 99;
  unsigned char token[32] = { 1 };
  struct cached_token_info *key = tc_insert(&main_id_cache.t, token, 1);
  key->used = 1; key->user_id = 2; key->cmd = ULS_GET_API_KEY; key->refresh_time = 99;
  key->login = (unsigned char *) strdup("token-user");
  unsigned char *key_login = key->login;
  idc_invalidate(&main_id_cache, 2);
  assert(held == nsc_find(&main_id_cache.s, 1, 2) && held->login == held_login && !strcmp((char *) held_login, "old"));
  assert(!held->cmd && !held->refresh_time && other->cmd == ULS_TEAM_GET_COOKIE && other->refresh_time == 99);
  assert(key == tc_find(&main_id_cache.t, token, 1) && key->login == key_login && !key->cmd && !key->refresh_time);
  idc_invalidate(&main_id_cache, 0);
  assert(!other->cmd && !other->refresh_time);
  nsc_clear(&main_id_cache.s); tc_clear(&main_id_cache.t);
  free(main_id_cache.s.info); free(main_id_cache.t.info);
  fclose(log);
  puts("PASS: notification during RPC, cache accounting, targeted pointer lifetime and fail-closed TOTP/legacy fallback");
}
