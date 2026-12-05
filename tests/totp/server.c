/* Exercise the real ej-users RPC handlers; all accounts are disposable. */
#include "ejudge/userlist_clnt.h"
#include "ejudge/userlist_proto.h"
#include "ejudge/totp.h"
#include "ejudge/userlist.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static const char *socket_path;
static int
exchange(struct userlist_clnt *client, size_t size, void *packet, void **reply, size_t *reply_size)
{
  assert(userlist_clnt_send_packet(client, size, packet) == 0);
  assert(userlist_clnt_read_and_notify(client, reply_size, reply) == 0);
  assert(*reply_size >= sizeof(short));
  return *(short *) *reply;
}

static struct userlist_clnt *
connect_client(int admin)
{
  struct userlist_clnt *client = userlist_clnt_open(socket_path);
  assert(client);
  if (admin) assert(userlist_clnt_admin_process(client, NULL, NULL, NULL) == ULS_UID_2);
  return client;
}

static void
malformed_api_packets(void)
{
  for (int mode = 0; mode < 5; ++mode) {
    struct userlist_clnt *client = connect_client(0);
    size_t size = sizeof(struct userlist_pk_api_key_data) + sizeof(struct userlist_pk_api_key) + 2;
    struct userlist_pk_api_key_data *data = calloc(1, size);
    assert(data);
    data->request_id = ULS_CREATE_API_KEY;
    data->api_key_count = 1;
    data->string_pool_size = 2;
    if (mode == 0) size = sizeof(*data);
    if (mode == 1) data->api_keys[0].payload_offset = -1;
    if (mode == 2) {
      data->api_keys[0].payload_offset = 1;
      ((char *) (data->api_keys + 1))[1] = 'x';
    }
    if (mode == 3) data->api_key_count = 100000;
    if (mode == 4) data->api_key_count = 0;
    assert(userlist_clnt_send_packet(client, size, data) == 0);
    void *reply = NULL;
    size_t reply_size = 0;
    assert(userlist_clnt_read_and_notify(client, &reply_size, &reply) < 0);
    free(reply);
    free(data);
    userlist_clnt_close(client);
  }
  puts("PASS: malformed API packets are rejected before dispatch");
}

static void
malformed_password_packets(void)
{
  for (int mode = 0; mode < 4; ++mode) {
    struct userlist_clnt *client = connect_client(0);
    size_t size = sizeof(struct userlist_pk_set_password);
    struct userlist_pk_set_password *data = calloc(1, size);
    assert(data);
    data->request_id = ULS_PRIV_SET_REG_PASSWD;
    data->user_id = 2;
    if (mode == 0) data->old_len = 255;
    if (mode == 1) data->data[0] = 'x';
    if (mode == 2) data->data[1] = 'x';
    if (mode == 3) data->data[2] = 'x';
    assert(userlist_clnt_send_packet(client, size, data) == 0);
    void *reply = NULL;
    size_t reply_size = 0;
    assert(userlist_clnt_read_and_notify(client, &reply_size, &reply) < 0);
    free(reply);
    free(data);
    userlist_clnt_close(client);
  }
  puts("PASS: malformed password packets rejected without reading outside their fields");
}

static int
primary(struct userlist_clnt *client, int command, int wrap, int enroll,
        const char *login, const char *password, void **reply, size_t *reply_size)
{
  int size = sizeof(struct userlist_pk_do_login) + strlen(login) + strlen(password);
  int prefix = wrap ? sizeof(struct userlist_pk_totp_begin) : 0;
  unsigned char *packet = calloc(1, size + prefix);
  assert(packet);
  struct userlist_pk_do_login *data = (void *) (packet + prefix);
  data->request_id = command;
  data->client_key = 1234567;
  data->login_length = strlen(login);
  data->password_length = strlen(password);
  memcpy(data->data, login, strlen(login) + 1);
  memcpy(data->data + strlen(login) + 1, password, strlen(password) + 1);
  if (wrap) {
    struct userlist_pk_totp_begin *begin = (void *) packet;
    begin->request_id = ULS_TOTP_BEGIN;
    begin->enroll = enroll;
    begin->packet_size = size;
  }
  int result;
  if (wrap) {
    struct userlist_pk_totp_challenge challenge;
    struct UserlistGetCookieResult login = {};
    result = userlist_clnt_totp_begin(client, enroll, size, data, &challenge, &login);
    if (result == ULS_TOTP_CHALLENGE) {
      *reply_size = sizeof(challenge);
      *reply = malloc(sizeof(challenge));
      assert(*reply);
      memcpy(*reply, &challenge, sizeof(challenge));
    } else if (result == ULS_LOGIN_COOKIE || result == ULS_LOGIN_OK) {
      *reply = login.data;
      *reply_size = sizeof(*login.data) + login.data->login_len + login.data->name_len;
    } else { *reply = NULL; *reply_size = 0; }
  } else {
    result = exchange(client, size, packet, reply, reply_size);
  }
  memset(packet, 0, size + prefix);
  free(packet);
  return result;
}

static int
finish(struct userlist_clnt *client, const struct userlist_pk_totp_challenge *challenge,
       const char *code, int wrong_binding, void **reply, size_t *reply_size)
{
  struct userlist_pk_totp_finish data = { .request_id = ULS_TOTP_FINISH };
  data.client_key = challenge->client_key + wrong_binding;
  memcpy(data.challenge, challenge->challenge, sizeof(data.challenge));
  memcpy(data.code, code, 7);
  struct UserlistGetCookieResult login = {};
  int result = userlist_clnt_totp_finish(client, &data, &login);
  *reply = login.data;
  *reply_size = login.data ? sizeof(*login.data) + login.data->login_len + login.data->name_len : 0;
  return result;
}

static int
control(struct userlist_clnt *client, int command, int uid, int required)
{
  struct userlist_pk_totp_control data = {
    .request_id = command, .user_id = uid, .required = required, .confirm_user_id = uid,
  };
  void *reply = NULL;
  size_t size = 0;
  int result = exchange(client, sizeof(data), &data, &reply, &size);
  free(reply);
  if (result < 0) fprintf(stderr, "control %d user %d: %d\n", command, uid, result);
  return result;
}

static void
check_cookie_proof(struct userlist_clnt *admin, const struct userlist_pk_login_ok *login)
{
  ej_ip_t ip = {};
  struct userlist_cookie request = {
    .user_id = login->user_id,
  };
  struct userlist_cookie created = {};
  assert(userlist_clnt_create_cookie(admin, ULS_CREATE_COOKIE, &request, &created)
         == -ULS_ERR_TOTP_REQUIRED);
  assert(userlist_clnt_create_cookie_authenticated(admin, ULS_CREATE_COOKIE,
    &request, &created, &ip, 0, login->cookie, login->client_key) == ULS_LOGIN_COOKIE);
  assert(created.user_id == login->user_id && created.cookie);
  struct UserlistGetCookieResult checked = {};
  assert(userlist_clnt_get_cookie_2(admin, ULS_GET_COOKIE, &ip, 0,
    created.cookie, created.client_key, &checked) == ULS_LOGIN_COOKIE);
  assert(checked.data && checked.data->user_id == login->user_id);
  free(checked.data);
  request.user_id = 1;
  assert(userlist_clnt_create_cookie_authenticated(admin, ULS_CREATE_COOKIE,
    &request, &created, &ip, 0, login->cookie, login->client_key) == -ULS_ERR_NO_PERMS);
  request.user_id = login->user_id;
  request.recovery = 1;
  assert(userlist_clnt_create_cookie_authenticated(admin, ULS_CREATE_COOKIE,
    &request, &created, &ip, 0, login->cookie, login->client_key) == -ULS_ERR_NO_PERMS);
  request.recovery = 0;
  request.is_ws = 1;
  assert(userlist_clnt_create_cookie_authenticated(admin, ULS_CREATE_COOKIE,
    &request, &created, &ip, 0, login->cookie, login->client_key) == -ULS_ERR_NO_PERMS);
  puts("PASS: own cookie exchange preserves MFA; wrong owner and credential contexts rejected");
}

static void
check_api_proof(struct userlist_clnt *admin, const struct userlist_pk_login_ok *login)
{
  if (!getenv("EJUDGE_TOTP_TEST_SQL") || !*getenv("EJUDGE_TOTP_TEST_SQL")) return;
  struct userlist_api_key params = { .user_id = 2, .all_contests = 1 };
  struct userlist_api_key *keys = NULL;
  int count = 0;
  assert(userlist_clnt_api_key_request(admin, ULS_CREATE_API_KEY, 1, &params,
                                       &count, &keys, NULL) == -ULS_ERR_TOTP_REQUIRED);
  ej_ip_t ip = {};
  assert(userlist_clnt_create_api_key_authenticated(admin, &ip, 0, login->cookie,
    login->client_key, &params, &count, &keys) == 1);
  assert(count == 1 && keys && keys[0].user_id == 2);
  userlist_api_key_free(&keys[0]);
  free(keys); keys = NULL;
  params.user_id = 1;
  assert(userlist_clnt_create_api_key_authenticated(admin, &ip, 0, login->cookie,
    login->client_key, &params, &count, &keys) == -ULS_ERR_NO_PERMS);
  params.user_id = 2;
  params.role = USER_ROLE_ADMIN;
  assert(userlist_clnt_create_api_key_authenticated(admin, &ip, 0, login->cookie,
    login->client_key, &params, &count, &keys) == -ULS_ERR_NO_PERMS);
  puts("PASS: API key requires full MFA session, correct owner and permitted role");
}

static void
decode_secret(const char *text, unsigned char secret[20])
{
  const char *alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  unsigned int bits = 0;
  int count = 0, offset = 0;
  for (int i = 0; i < 32; ++i) {
    const char *p = strchr(alphabet, text[i]);
    assert(p);
    bits = (bits << 5) | (p - alphabet);
    count += 5;
    if (count >= 8) { count -= 8; secret[offset++] = bits >> count; }
  }
  assert(offset == 20);
}

int
main(int argc, char **argv)
{
  assert(argc == 2 || argc == 3);
  socket_path = argv[1];
  if (argc == 3 && !strcmp(argv[2], "password")) {
    const unsigned char password[] = "test-password", changed[] = "protected-password";
    const unsigned char operator_password[] = "operator-password", empty[] = "", wrong[] = "wrong";
    struct userlist_clnt *admin = connect_client(1);
    struct userlist_clnt *client = connect_client(0);
    void *reply = NULL;
    size_t size = 0;
    assert(control(admin, ULS_TOTP_REQUIRE, 2, 1) == ULS_OK);
    assert(primary(client, ULS_DO_LOGIN, 1, 0, "plain", "test-password", &reply, &size) == ULS_TOTP_CHALLENGE);
    struct userlist_pk_totp_challenge challenge = *(struct userlist_pk_totp_challenge *) reply;
    free(reply);
    unsigned char secret[20];
    decode_secret(challenge.secret, secret);
    char code[7];
    assert(totp_get_code(secret, time(NULL) / TOTP_PERIOD, code) == 0);
    assert(finish(client, &challenge, code, 0, &reply, &size) == ULS_LOGIN_COOKIE);
    struct userlist_pk_login_ok login = *(struct userlist_pk_login_ok *) reply;
    free(reply);
    ej_ip_t ip = {};
    assert(userlist_clnt_set_passwd(admin, ULS_PRIV_SET_REG_PASSWD, 2, 0, 0,
      password, changed, NULL) == -ULS_ERR_TOTP_REQUIRED);
    assert(userlist_clnt_set_passwd_authenticated(admin, ULS_PRIV_SET_REG_PASSWD, 2, 0, 0,
      password, changed, NULL, &ip, 0, login.cookie, login.client_key,
      (const unsigned char *) code) == -ULS_ERR_TOTP_INVALID);
    assert(totp_get_code(secret, time(NULL) / TOTP_PERIOD + 1, code) == 0);
    assert(userlist_clnt_set_passwd_authenticated(admin, ULS_PRIV_SET_REG_PASSWD, 1, 0, 0,
      operator_password, changed, NULL, &ip, 0, login.cookie, login.client_key,
      (const unsigned char *) code) == -ULS_ERR_NO_PERMS);
    assert(userlist_clnt_set_passwd_authenticated(admin, ULS_PRIV_SET_REG_PASSWD, 2, 0, 0,
      password, changed, NULL, &ip, 0, login.cookie, login.client_key,
      (const unsigned char *) code) == ULS_OK);
    struct UserlistGetCookieResult checked = {};
    assert(userlist_clnt_get_cookie_2(admin, ULS_GET_COOKIE, &ip, 0, login.cookie,
      login.client_key, &checked) < 0);
    assert(userlist_clnt_set_passwd(admin, ULS_PRIV_SET_REG_PASSWD_PLAIN, 2, 0, 1,
      empty, password, wrong) == -ULS_ERR_NO_PERMS);
    assert(userlist_clnt_set_passwd(admin, ULS_PRIV_SET_REG_PASSWD_PLAIN, 2, 0, 1,
      empty, password, operator_password) == ULS_OK);
    struct userlist_pk_totp_control status_request = { .request_id = ULS_TOTP_STATUS, .user_id = 2 };
    struct userlist_pk_totp_status status = {};
    assert(userlist_clnt_totp_control(admin, &status_request, &status) == ULS_TOTP_STATUS_DATA);
    assert(status.enabled && status.required);
    userlist_clnt_close(client);
    client = connect_client(0);
    assert(primary(client, ULS_DO_LOGIN, 1, 0, "plain", "test-password", &reply, &size) == ULS_TOTP_CHALLENGE);
    assert(!((struct userlist_pk_totp_challenge *) reply)->enroll);
    free(reply);
    assert(control(admin, ULS_TOTP_REQUIRE, 2, 0) == ULS_OK);
    userlist_clnt_close(client);
    userlist_clnt_close(admin);
    puts("PASS: own password needs fresh TOTP; administrative reset needs no extra TOTP and preserves the factor");
    return 0;
  }
  if (argc == 3 && !strcmp(argv[2], "expiry")) {
    struct userlist_clnt *client = connect_client(0);
    void *reply = NULL;
    size_t size = 0;
    assert(primary(client, ULS_DO_LOGIN, 1, 1, "plain", "test-password", &reply, &size) == ULS_TOTP_CHALLENGE);
    struct userlist_pk_totp_challenge challenge = *(struct userlist_pk_totp_challenge *) reply;
    free(reply);
    unsigned char secret[20];
    char code[7];
    decode_secret(challenge.secret, secret);
    assert(totp_get_code(secret, time(NULL) / TOTP_PERIOD, code) == 0);
    FILE *f = fopen("/fixture/advance-clock", "w");
    assert(f && fclose(f) == 0);
    assert(finish(client, &challenge, code, 0, &reply, &size) == -ULS_ERR_TOTP_EXPIRED);
    free(reply);
    userlist_clnt_close(client);
    puts("PASS: expired challenge cannot create a session");
    return 0;
  }
  if (argc == 3 && !strcmp(argv[2], "missing-key")) {
    struct userlist_clnt *client = connect_client(0);
    void *reply = NULL;
    size_t size = 0;
    assert(primary(client, ULS_DO_LOGIN, 1, 1, "plain", "test-password", &reply, &size) == -ULS_ERR_TOTP_UNAVAILABLE);
    free(reply);
    userlist_clnt_close(client);
    puts("PASS: enrollment fails closed without a valid protected key");
    return 0;
  }
  if (argc == 3) {
    assert(getuid() == 0);
    struct userlist_clnt *root = connect_client(0);
    assert(control(root, ULS_TOTP_RESET, 2, 0) == ULS_OK);
    userlist_clnt_close(root);
    puts("PASS: root console reset");
    return 0;
  }
  assert(getuid() != 0);
  malformed_api_packets();
  malformed_password_packets();
  void *reply = NULL;
  size_t size = 0;
  struct userlist_clnt *client = connect_client(0);
  assert(primary(client, ULS_DO_LOGIN, 0, 0, "plain", "test-password", &reply, &size) == ULS_LOGIN_COOKIE);
  struct userlist_pk_login_ok old_login = *(struct userlist_pk_login_ok *) reply;
  free(reply);
  userlist_clnt_close(client);
  struct userlist_clnt *admin = connect_client(1);
  struct userlist_pk_create_user_2 create = {};
  const unsigned char created_login[] = "created-without-totp", created_password[] = "created-password";
  int created_user_id = 0;
  assert(userlist_clnt_create_user_2(admin, ULS_CREATE_USER_2, &create,
    created_login, NULL, created_password, NULL, NULL, &created_user_id) == ULS_LOGIN_OK);
  assert(created_user_id > 2);
  puts("PASS: administrator creates a user without a TOTP confirmation");
  struct userlist_clnt *watcher = connect_client(1);
  assert(userlist_clnt_totp_watch(watcher) == ULS_OK);
  assert(control(admin, ULS_TOTP_REQUIRE, 2, 1) == ULS_OK);
  int notified_contest = -1;
  assert(userlist_clnt_read_notification(watcher, &notified_contest) == ULS_NOTIFICATION);
  assert(notified_contest == -2);
  userlist_clnt_close(watcher);
  struct userlist_pk_check_cookie check = {
    .request_id = ULS_GET_COOKIE, .cookie = old_login.cookie, .client_key = old_login.client_key,
  };
  assert(exchange(admin, sizeof(check), &check, &reply, &size) < 0);
  free(reply);
  client = connect_client(0);
  assert(primary(client, ULS_DO_LOGIN, 0, 0, "plain", "test-password", &reply, &size) == -ULS_ERR_TOTP_REQUIRED);
  free(reply);
  assert(primary(client, ULS_DO_LOGIN, 1, 0, "plain", "wrong", &reply, &size) == -ULS_ERR_INVALID_PASSWORD);
  free(reply);
  assert(primary(client, ULS_DO_LOGIN, 1, 0, "plain", "test-password", &reply, &size) == ULS_TOTP_CHALLENGE);
  assert(size == sizeof(struct userlist_pk_totp_challenge));
  struct userlist_pk_totp_challenge challenge = *(struct userlist_pk_totp_challenge *) reply;
  free(reply);
  assert(challenge.enroll == 1 && challenge.user_id == 2 && strlen(challenge.secret) == 32);
  unsigned char secret[20];
  decode_secret(challenge.secret, secret);
  char code[7];
  assert(totp_get_code(secret, time(NULL) / TOTP_PERIOD, code) == 0);
  assert(finish(client, &challenge, code, 1, &reply, &size) == -ULS_ERR_TOTP_EXPIRED);
  free(reply);
  assert(finish(client, &challenge, code, 0, &reply, &size) == ULS_LOGIN_COOKIE);
  assert(size >= sizeof(struct userlist_pk_login_ok));
  struct userlist_pk_login_ok login = *(struct userlist_pk_login_ok *) reply;
  free(reply);
  assert(login.user_id == 2 && login.cookie && login.client_key == challenge.client_key);
  check_cookie_proof(admin, &login);
  check_api_proof(admin, &login);
  struct userlist_pk_totp_control unauthorized = {
    .request_id = ULS_TOTP_REQUIRE, .user_id = 2, .required = 0,
    .cookie = login.cookie, .client_key = login.client_key,
  };
  assert(userlist_clnt_totp_control(admin, &unauthorized, NULL) == -ULS_ERR_NO_PERMS);
  assert(control(admin, ULS_TOTP_REQUIRE, 2, 1) == ULS_OK);
  struct UserlistGetCookieResult kept = {};
  ej_ip_t origin = {};
  assert(userlist_clnt_get_cookie_2(admin, ULS_GET_COOKIE, &origin, 0, login.cookie, login.client_key, &kept) == ULS_LOGIN_COOKIE);
  free(kept.data);
  puts("PASS: ordinary session cannot authorize policy changes; unchanged policy keeps the session");
  assert(finish(client, &challenge, code, 0, &reply, &size) == -ULS_ERR_TOTP_EXPIRED);
  free(reply);
  assert(control(client, ULS_TOTP_RESET, 2, 0) == -ULS_ERR_NO_PERMS);
  assert(control(client, ULS_TOTP_REQUIRE, 2, 0) == -ULS_ERR_NO_PERMS);
  userlist_clnt_close(client);
  client = connect_client(0);
  assert(primary(client, ULS_DO_LOGIN, 1, 1, "plain", "test-password", &reply, &size) == -ULS_ERR_NO_PERMS);
  free(reply);
  assert(primary(client, ULS_DO_LOGIN, 1, 0, "plain", "test-password", &reply, &size) == ULS_TOTP_CHALLENGE);
  challenge = *(struct userlist_pk_totp_challenge *) reply;
  free(reply);
  assert(!challenge.enroll && !challenge.secret[0]);
  assert(finish(client, &challenge, code, 0, &reply, &size) == -ULS_ERR_TOTP_INVALID);
  free(reply);
  /* A future step inside the allowed clock window avoids sleeping 30s. */
  assert(totp_get_code(secret, time(NULL) / TOTP_PERIOD + 1, code) == 0);
  assert(finish(client, &challenge, code, 0, &reply, &size) == ULS_LOGIN_COOKIE);
  free(reply);
  userlist_clnt_close(client);
  assert(control(admin, ULS_TOTP_REQUIRE, 2, 0) == ULS_OK);
  client = connect_client(0);
  assert(primary(client, ULS_DO_LOGIN, 0, 0, "plain", "test-password", &reply, &size) == -ULS_ERR_TOTP_REQUIRED);
  free(reply);
  assert(primary(client, ULS_DO_LOGIN, 1, 0, "plain", "test-password", &reply, &size) == ULS_TOTP_CHALLENGE);
  challenge = *(struct userlist_pk_totp_challenge *) reply;
  free(reply);
  for (int i = 0; i < 5; ++i) {
    int result = finish(client, &challenge, "xxxxxx", 0, &reply, &size);
    assert(result == (i == 4 ? -ULS_ERR_TOTP_RATE_LIMIT : -ULS_ERR_TOTP_INVALID));
    free(reply);
  }
  assert(primary(client, ULS_DO_LOGIN, 1, 0, "plain", "test-password", &reply, &size) == -ULS_ERR_TOTP_RATE_LIMIT);
  free(reply);
  userlist_clnt_close(client);
  userlist_clnt_close(admin);
  puts("PASS: legacy login, mandatory enrollment, binding, valid codes, replay, self-reset denial, policy and attempt limits");
  return 0;
}
