/* -*- mode: c -*- */
/* Copyright (C) 2026 Ejudge fork contributors.
 * Modified by Artem Mirijanyan.
 * This file is part of Ejudge, distributed under the GNU GPL, version 2
 * or (at your option) any later version. */

/* Included after the legacy authentication handlers: their permission and
 * password checks remain the authority for the first factor. */
static void
cmd_totp_begin(struct client_state *p, int pkt_len, void *vdata)
{
  struct userlist_pk_totp_begin *data = vdata;
  if (pkt_len < sizeof(*data) || data->reserved || data->enroll < 0 || data->enroll > 1
      || data->packet_size < sizeof(short) || data->packet_size > 1024
      || pkt_len != sizeof(*data) + data->packet_size) {
    CONN_BAD("invalid TOTP begin packet");
    return;
  }
  short command;
  memcpy(&command, data->data, sizeof(command));
  void (*handler)(struct client_state *, int, void *) = NULL;
  switch (command) {
  case ULS_DO_LOGIN: handler = cmd_login; break;
  case ULS_CHECK_USER: handler = cmd_check_user; break;
  case ULS_CHECK_USER_2: handler = cmd_check_user_2; break;
  case ULS_TEAM_LOGIN: handler = cmd_team_login; break;
  case ULS_TEAM_CHECK_USER: handler = cmd_team_check_user; break;
  case ULS_PRIV_LOGIN: handler = cmd_priv_login; break;
  case ULS_PRIV_CHECK_USER: handler = cmd_priv_check_user; break;
  case ULS_PRIV_CHECK_USER_2: handler = cmd_priv_check_user_2; break;
  case ULS_CREATE_COOKIE: handler = cmd_create_cookie; break;
  case ULS_PRIV_CREATE_COOKIE: handler = cmd_priv_create_cookie; break;
  default:
    CONN_BAD("invalid TOTP primary command");
    return;
  }
  int size = data->packet_size;
  void *copy = xmalloc(size);
  memcpy(copy, data->data, size);
  memset(data->data, 0, size);
  if (command == ULS_CREATE_COOKIE || command == ULS_PRIV_CREATE_COOKIE) {
    if (size != sizeof(struct userlist_pk_cookie_login)) goto invalid;
  } else {
    struct userlist_pk_do_login *login = copy;
    if (size < sizeof(*login)
        || size != sizeof(*login) + login->login_length + login->password_length
        || strnlen((char *) login->data, login->login_length + 1) != login->login_length
        || strnlen((char *) login->data + login->login_length + 1,
                   login->password_length + 1) != login->password_length) goto invalid;
  }
  struct totp_primary_request request = { p, command, data->enroll };
  totp_primary_request = &request;
  handler(p, size, copy);
  totp_primary_request = NULL;
  memset(copy, 0, size);
  xfree(copy);
  return;

invalid:
  memset(copy, 0, size);
  xfree(copy);
  CONN_BAD("invalid TOTP primary packet");
}

#if CONF_ENABLE_TOTP - 0 == 1

enum { TOTP_PENDING_MAX = 4096, TOTP_PENDING_USER_MAX = 4,
       TOTP_PENDING_TTL = 180, TOTP_ATTEMPTS_MAX = 5, TOTP_LOCK_SECONDS = 600 };
struct totp_pending
{
  struct totp_cookie_context context;
  int peer_uid;
  int enroll;
  int attempts;
  time_t deadline;
  unsigned int key_id;
  unsigned char id[32];
  unsigned char fingerprint[32];
  unsigned char secret[TOTP_SECRET_SIZE];
};
static struct totp_pending *totp_pending[TOTP_PENDING_MAX];

static time_t
totp_monotonic_time(void)
{
  struct timespec now;
  if (clock_gettime(CLOCK_MONOTONIC, &now) < 0) return -1;
  return now.tv_sec;
}

static void
totp_pending_free(int index)
{
  if (!totp_pending[index]) return;
  OPENSSL_cleanse(totp_pending[index], sizeof(*totp_pending[index]));
  xfree(totp_pending[index]);
  totp_pending[index] = NULL;
}

static void
totp_expire_pending(void)
{
  time_t now = totp_monotonic_time();
  for (int i = 0; i < TOTP_PENDING_MAX; ++i) {
    if (totp_pending[i] && (now < 0 || totp_pending[i]->deadline <= now)) totp_pending_free(i);
  }
}

/* Keys are immutable raw 32-byte files. Only the decimal id in "active"
 * changes on rotation; old ids must remain available until re-enrollment. */
static int
totp_read_key(unsigned int *p_key_id, unsigned char key[TOTP_KEY_SIZE])
{
  int dir_fd = -1, fd = -1, result = -1;
  struct stat st;
  char name[32], text[32];
  unsigned int key_id = *p_key_id;
  if (!config->totp_key_dir) goto done;
  dir_fd = open((char *) config->totp_key_dir, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
  if (dir_fd < 0 || fstat(dir_fd, &st) < 0 || (st.st_mode & 077)
      || (st.st_uid != 0 && st.st_uid != geteuid())) goto done;
  if (!key_id) {
    fd = openat(dir_fd, "active", O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK);
    if (fd < 0 || fstat(fd, &st) < 0 || !S_ISREG(st.st_mode) || (st.st_mode & 077)
        || (st.st_uid != 0 && st.st_uid != geteuid()) || st.st_nlink != 1
        || st.st_size <= 0 || st.st_size >= sizeof(text)) goto done;
    ssize_t count = read(fd, text, sizeof(text) - 1);
    if (count != st.st_size) goto done;
    text[count] = 0;
    close(fd); fd = -1;
    unsigned long long value = 0;
    int i = 0;
    for (; text[i] >= '0' && text[i] <= '9'; ++i) {
      value = value * 10 + text[i] - '0';
      if (value > UINT32_MAX) goto done;
    }
    if (!i || !value || (text[i] && (text[i] != '\n' || text[i + 1]))) goto done;
    key_id = value;
  }
  snprintf(name, sizeof(name), "%u.key", key_id);
  fd = openat(dir_fd, name, O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK);
  if (fd < 0 || fstat(fd, &st) < 0 || !S_ISREG(st.st_mode) || (st.st_mode & 077)
      || (st.st_uid != 0 && st.st_uid != geteuid()) || st.st_nlink != 1
      || st.st_size != TOTP_KEY_SIZE) goto done;
  if (read(fd, key, TOTP_KEY_SIZE) != TOTP_KEY_SIZE) goto done;
  *p_key_id = key_id;
  result = 0;

done:
  if (fd >= 0) close(fd);
  if (dir_fd >= 0) close(dir_fd);
  if (result < 0) OPENSSL_cleanse(key, TOTP_KEY_SIZE);
  return result;
}

static int
totp_fingerprint(const struct totp_cookie_context *context,
                 const struct userlist_totp *state, unsigned char output[32])
{
  const struct userlist_user *u = NULL;
  const struct userlist_user_info *ui = NULL;
  const struct userlist_contest *reg = NULL;
  const struct contest_desc *cnts = NULL;
  if (default_get_user_info_3(context->user_id, context->auth_contest_id, &u, &ui, &reg) < 0
      || !u || !u->login || u->is_banned || u->is_locked) return -1;
  opcap_t global_caps = 0, contest_caps = 0;
  ejudge_cfg_opcaps_find(config, u->login, &global_caps);
  if (context->auth_contest_id > 0) {
    if (contests_get(context->auth_contest_id, &cnts) < 0 || !cnts) return -1;
    opcaps_find(&cnts->capabilities, u->login, &contest_caps);
  }
  int fields[] = { u->id, u->passwd_method, u->is_privileged, u->is_banned, u->is_locked,
    ui ? ui->team_passwd_method : -1, reg ? reg->status : -1, reg ? reg->flags : 0,
    state->enabled, state->required, config->require_admin_totp,
    cnts ? cnts->disable_team_password : 0, cnts ? cnts->closed : 0 };
  const unsigned char *strings[] = { u->login, u->passwd, ui ? ui->team_passwd : NULL };
  EVP_MD_CTX *md = EVP_MD_CTX_new();
  unsigned int size = 0;
  int result = -1;
  if (!md || EVP_DigestInit_ex(md, EVP_sha256(), NULL) != 1
      || EVP_DigestUpdate(md, fields, sizeof(fields)) != 1
      || EVP_DigestUpdate(md, &global_caps, sizeof(global_caps)) != 1
      || EVP_DigestUpdate(md, &contest_caps, sizeof(contest_caps)) != 1
      || EVP_DigestUpdate(md, &state->key_id, sizeof(state->key_id)) != 1
      || EVP_DigestUpdate(md, state->secret, sizeof(state->secret)) != 1) goto done;
  for (int i = 0; i < sizeof(strings) / sizeof(strings[0]); ++i) {
    const unsigned char *s = strings[i] ? strings[i] : (const unsigned char *) "";
    if (EVP_DigestUpdate(md, s, strlen((char *) s) + 1) != 1) goto done;
  }
  if (EVP_DigestFinal_ex(md, output, &size) == 1 && size == 32) result = 0;

done:
  EVP_MD_CTX_free(md);
  return result;
}

static int
totp_start_primary(struct client_state *p, const struct totp_cookie_context *context)
{
  struct userlist_totp state = {};
  struct totp_pending *pending = NULL;
  unsigned char key[TOTP_KEY_SIZE] = {}, plain[TOTP_SECRET_SIZE] = {};
  struct userlist_pk_totp_challenge answer = { .reply_id = ULS_TOTP_CHALLENGE };
  int error = ULS_ERR_TOTP_UNAVAILABLE;
  int slot = -1, oldest = -1, count = 0;
  time_t now = totp_monotonic_time();
  if (now < 0 || !totp_backend_available()
      || dflt_iface->get_totp(uldb_default->data, context->user_id, &state) < 0) goto done;
  if (state.enabled && totp_primary_request->enroll) { error = ULS_ERR_NO_PERMS; goto done; }
  if (state.locked_until > time(NULL)) { error = ULS_ERR_TOTP_RATE_LIMIT; goto done; }
  for (int i = 0; i < TOTP_PENDING_MAX; ++i) {
    if (totp_pending[i] && totp_pending[i]->deadline <= now) totp_pending_free(i);
    if (!totp_pending[i]) { if (slot < 0) slot = i; continue; }
    if (totp_pending[i]->context.user_id == context->user_id) {
      ++count;
      if (oldest < 0 || totp_pending[i]->deadline < totp_pending[oldest]->deadline) oldest = i;
    }
  }
  if (count >= TOTP_PENDING_USER_MAX) { totp_pending_free(oldest); slot = oldest; }
  if (slot < 0) { error = ULS_ERR_TOTP_RATE_LIMIT; goto done; }
  pending = xcalloc(1, sizeof(*pending));
  pending->context = *context;
  pending->peer_uid = p->peer_uid;
  pending->enroll = !state.enabled;
  pending->deadline = now + TOTP_PENDING_TTL;
  pending->key_id = state.enabled ? state.key_id : 0;
  if (totp_read_key(&pending->key_id, key) < 0
      || RAND_bytes(pending->id, sizeof(pending->id)) != 1
      || totp_fingerprint(context, &state, pending->fingerprint) < 0) goto done;
  if (!pending->context.client_key) {
    do {
      if (RAND_bytes((unsigned char *) &pending->context.client_key,
                     sizeof(pending->context.client_key)) != 1) goto done;
    } while (!pending->context.client_key);
  }
  if (pending->enroll) {
    if (totp_generate_secret(pending->secret) < 0) goto done;
    totp_encode_secret(pending->secret, answer.secret);
  } else {
    struct totp_secret sealed;
    memcpy(&sealed, state.secret, sizeof(sealed));
    if (totp_open_secret(key, context->user_id, state.key_id, &sealed, plain) < 0) goto done;
  }
  const unsigned char *login = default_get_login(context->user_id);
  if (!login || strlen((const char *) login) >= sizeof(answer.login)) goto done;
  strcpy(answer.login, (const char *) login);
  answer.user_id = context->user_id;
  answer.enroll = pending->enroll;
  answer.client_key = pending->context.client_key;
  memcpy(answer.challenge, pending->id, sizeof(answer.challenge));
  totp_pending[slot] = pending;
  pending = NULL;
  enqueue_reply_to_client(p, sizeof(answer), &answer);
  error = 0;

done:
  OPENSSL_cleanse(key, sizeof(key));
  OPENSSL_cleanse(plain, sizeof(plain));
  OPENSSL_cleanse(&answer, sizeof(answer));
  if (pending) { OPENSSL_cleanse(pending, sizeof(*pending)); xfree(pending); }
  if (error) send_reply(p, -error);
  return 1;
}

static int
totp_revoke_available(void)
{
  return totp_backend_available()
    && dflt_iface->b.b.size >= offsetof(struct uldb_plugin_iface, put_totp_revoke) + sizeof(dflt_iface->put_totp_revoke)
    && dflt_iface->put_totp_revoke;
}

static void
totp_forget_sessions(int user_id, struct client_state *actor)
{
  for (struct client_state *q = first_client; q; q = q->next) {
    if (q->auth_watch) {
      if (q == actor || q->write_len >= 1024 * 1024) {
        if (!q->auth_changed) q->auth_changed = user_id;
        else if (q->auth_changed != user_id) q->auth_changed = -1;
      } else {
        struct userlist_pk_notification notification = { .reply_id = ULS_NOTIFICATION, .contest_id = -user_id };
        int size = sizeof(notification);
        q->write_buf = xrealloc(q->write_buf, q->write_len + 4 + size);
        memcpy(q->write_buf + q->write_len, &size, 4);
        memcpy(q->write_buf + q->write_len + 4, &notification, size);
        q->write_len += 4 + size;
        /* A peer selected as readable earlier in this iteration must first
         * receive this invalidation, before a queued request is processed. */
        q->processed = 1;
      }
    }
    if (q->user_id != user_id || !q->cookie) continue;
    q->user_id = 0;
    q->contest_id = 0;
    q->priv_level = 0;
    q->cookie = q->client_key = 0;
    q->cnts_login = 0;
  }
  for (int i = 0; i < TOTP_PENDING_MAX; ++i) {
    if (totp_pending[i] && totp_pending[i]->context.user_id == user_id) totp_pending_free(i);
  }
  update_all_user_contests(user_id);
}

static void
cmd_totp_finish(struct client_state *p, int pkt_len, void *vdata)
{
  if (pkt_len != sizeof(struct userlist_pk_totp_finish)) { CONN_BAD("invalid TOTP finish packet"); return; }
  struct userlist_pk_totp_finish data;
  memcpy(&data, vdata, sizeof(data));
  OPENSSL_cleanse(vdata, sizeof(data));
  int slot = -1, error = ULS_ERR_TOTP_EXPIRED;
  unsigned char key[TOTP_KEY_SIZE] = {}, plain[TOTP_SECRET_SIZE] = {}, fingerprint[32] = {};
  struct userlist_totp state = {};
  struct totp_cookie_context context;
  time_t now = totp_monotonic_time();
  for (int i = 0; i < TOTP_PENDING_MAX; ++i) {
    if (totp_pending[i] && CRYPTO_memcmp(totp_pending[i]->id, data.challenge, sizeof(data.challenge)) == 0) { slot = i; break; }
  }
  if (slot < 0) goto done;
  struct totp_pending *pending = totp_pending[slot];
  context = pending->context;
  if (now < 0 || pending->deadline <= now) { totp_pending_free(slot); goto done; }
  if (pending->peer_uid != p->peer_uid || context.client_key != data.client_key
      || context.ssl != data.ssl || ipv6cmp(&context.ip, &data.origin_ip)) goto done;
  error = ULS_ERR_TOTP_UNAVAILABLE;
  if (dflt_iface->get_totp(uldb_default->data, context.user_id, &state) < 0) goto done;
  if (totp_fingerprint(&context, &state, fingerprint) < 0
      || CRYPTO_memcmp(fingerprint, pending->fingerprint, sizeof(fingerprint))) {
    totp_pending_free(slot); error = ULS_ERR_TOTP_EXPIRED; goto done;
  }
  time_t wall_time = time(NULL);
  if (state.locked_until > wall_time) { error = ULS_ERR_TOTP_RATE_LIMIT; goto done; }
  unsigned int key_id = pending->key_id;
  if (totp_read_key(&key_id, key) < 0) goto done;
  int enroll = pending->enroll;
  if (enroll) {
    if (!totp_revoke_available()) goto done;
    memcpy(plain, pending->secret, sizeof(plain));
  } else {
    struct totp_secret sealed;
    memcpy(&sealed, state.secret, sizeof(sealed));
    if (totp_open_secret(key, context.user_id, state.key_id, &sealed, plain) < 0) goto done;
  }
  /* Reserving the attempt first prevents concurrent failures from avoiding
   * the account-wide limit. A CAS loser never checks a candidate code. */
  if (state.revision >= LLONG_MAX - 1) goto done;
  long long revision = state.revision;
  if (state.locked_until) { state.failed_attempts = 0; state.locked_until = 0; }
  ++state.failed_attempts;
  if (state.failed_attempts >= TOTP_ATTEMPTS_MAX) state.locked_until = wall_time + TOTP_LOCK_SECONDS;
  ++state.revision;
  if (dflt_iface->put_totp(uldb_default->data, context.user_id, revision, &state) != 1) goto done;
  ++pending->attempts;
  int64_t step = -1;
  int valid = data.code[6] ? 0 : totp_verify(plain, data.code, wall_time, state.last_step, &step);
  if (valid != 1) {
    error = valid < 0 ? ULS_ERR_TOTP_UNAVAILABLE : ULS_ERR_TOTP_INVALID;
    if (state.locked_until) error = ULS_ERR_TOTP_RATE_LIMIT;
    if (pending->attempts >= TOTP_ATTEMPTS_MAX) totp_pending_free(slot);
    goto done;
  }
  time_t deadline = pending->deadline;
  revision = state.revision++;
  state.failed_attempts = 0;
  state.locked_until = 0;
  state.last_step = step;
  if (enroll) {
    struct totp_secret sealed;
    if (totp_seal_secret(key, context.user_id, key_id, plain, &sealed) < 0) goto done;
    memcpy(state.secret, &sealed, sizeof(sealed));
    state.key_id = key_id;
    state.enabled = 1;
  }
  int result;
  if (enroll) {
    result = dflt_iface->put_totp_revoke(uldb_default->data, context.user_id, revision, &state);
    /* Even an uncertain COMMIT must invalidate in-process authorization. */
    totp_forget_sessions(context.user_id, p);
  } else {
    result = dflt_iface->put_totp(uldb_default->data, context.user_id, revision, &state);
    totp_pending_free(slot);
  }
  if (result != 1) goto done;
  now = totp_monotonic_time();
  if (now < 0 || now >= deadline || (context.expire && context.expire <= wall_time)) {
    error = ULS_ERR_TOTP_EXPIRED; goto done;
  }
  const struct userlist_user *u = NULL;
  const struct userlist_user_info *ui = NULL;
  const struct userlist_contest *reg = NULL;
  if (default_get_user_info_3(context.user_id, context.auth_contest_id, &u, &ui, &reg) < 0 || !u) goto done;
  const unsigned char *name = ui && ui->name ? ui->name : u->login;
  size_t login_len = strlen((char *) u->login), name_len = strlen((char *) name);
  if (login_len > 255 || name_len > 255) goto done;
  size_t size = sizeof(struct userlist_pk_login_ok) + login_len + name_len;
  struct userlist_pk_login_ok *answer = xcalloc(1, size);
  /* Backend calls may evict cached users, so finish copying before them. */
  answer->user_id = context.user_id;
  const struct contest_desc *cnts = NULL;
  if (context.auth_contest_id > 0) contests_get(context.auth_contest_id, &cnts);
  answer->passwd_method = context.team_login && ui && cnts && !cnts->disable_team_password
    && reg && !(reg->flags & USERLIST_UC_PRIVILEGED) ? ui->team_passwd_method : u->passwd_method;
  answer->reg_status = reg ? reg->status : 0;
  answer->reg_flags = reg ? reg->flags : 0;
  answer->login_len = login_len;
  answer->name_len = name_len;
  memcpy(answer->data, u->login, login_len + 1);
  memcpy(answer->data + login_len + 1, name, name_len + 1);
  const struct userlist_cookie *cookie = NULL;
  current_mfa_user_id = context.user_id;
  result = default_new_cookie_2(context.user_id, &context.ip, context.ssl, context.cookie,
    context.client_key, context.expire, context.contest_id, context.locale_id, context.priv_level,
    context.role, 0, context.team_login, context.is_ws, context.is_job, &cookie);
  current_mfa_user_id = 0;
  current_mfa_expire = 0;
  if (result < 0) { xfree(answer); goto done; }
  answer->reply_id = ULS_LOGIN_COOKIE;
  answer->cookie = cookie->cookie;
  answer->client_key = cookie->client_key;
  answer->contest_id = cookie->contest_id;
  answer->locale_id = cookie->locale_id;
  answer->priv_level = cookie->priv_level;
  answer->role = cookie->role;
  answer->team_login = cookie->team_login;
  answer->is_ws = cookie->is_ws;
  answer->is_job = cookie->is_job;
  answer->expire = cookie->expire;
  if (context.command == ULS_DO_LOGIN || context.command == ULS_TEAM_LOGIN || context.command == ULS_PRIV_LOGIN) {
    p->user_id = context.user_id;
    p->contest_id = context.contest_id;
    p->priv_level = context.priv_level;
    p->cookie = cookie->cookie;
    p->client_key = cookie->client_key;
    p->ip = context.ip;
    p->ssl = context.ssl;
    p->cnts_login = context.command == ULS_TEAM_LOGIN;
  }
  enqueue_reply_to_client(p, size, answer);
  xfree(answer);
  default_touch_login_time(context.user_id, context.auth_contest_id, wall_time);
  info("TOTP_FINISH: user %d -> OK", context.user_id);
  error = 0;

done:
  OPENSSL_cleanse(key, sizeof(key));
  OPENSSL_cleanse(plain, sizeof(plain));
  OPENSSL_cleanse(fingerprint, sizeof(fingerprint));
  OPENSSL_cleanse(&data, sizeof(data));
  if (error) send_reply(p, -error);
}

#else

static int
totp_start_primary(struct client_state *p, const struct totp_cookie_context *context)
{
  send_reply(p, -ULS_ERR_TOTP_UNAVAILABLE);
  return 1;
}

static void
cmd_totp_finish(struct client_state *p, int pkt_len, void *vdata)
{
  send_reply(p, -ULS_ERR_TOTP_UNAVAILABLE);
}

#endif

/* A successful proof authorizes one invocation, never a reusable elevation. */
static void
totp_password_changed(struct client_state *p, int user_id)
{
#if CONF_ENABLE_TOTP - 0 == 1
  if (config->totp_key_dir || config->require_admin_totp) totp_forget_sessions(user_id, p);
#endif
}

static int
totp_before_password(struct client_state *p, int user_id, int actor_user_id, int command)
{
  if (current_password_user_id == user_id && current_password_command == command) return 0;
  if ((command == ULS_PRIV_SET_REG_PASSWD_PLAIN || command == ULS_PRIV_SET_REG_PASSWD_SHA1
       || command == ULS_PRIV_SET_CNTS_PASSWD_PLAIN || command == ULS_PRIV_SET_CNTS_PASSWD_SHA1)
      && (actor_user_id > 0 ? actor_user_id : p->user_id) != user_id) return 0;
  int target = totp_needed(user_id, 0);
  int actor = actor_user_id > 0 ? totp_needed(actor_user_id, 0) : 0;
  if (target < 0 || actor < 0) { send_reply(p, -ULS_ERR_TOTP_UNAVAILABLE); return 1; }
  if (target || actor) { send_reply(p, -ULS_ERR_TOTP_REQUIRED); return 1; }
  return 0;
}

#if CONF_ENABLE_TOTP - 0 == 1
static int
totp_consume_code(int user_id, const char code[7])
{
  unsigned char key[TOTP_KEY_SIZE] = {}, plain[TOTP_SECRET_SIZE] = {};
  struct userlist_totp state = {};
  int error = ULS_ERR_TOTP_UNAVAILABLE;
  time_t now = time(NULL);
  if (!totp_backend_available()
      || dflt_iface->get_totp(uldb_default->data, user_id, &state) < 0) goto done;
  if (!state.enabled) { error = ULS_ERR_TOTP_REQUIRED; goto done; }
  if (state.locked_until > now) { error = ULS_ERR_TOTP_RATE_LIMIT; goto done; }
  unsigned int key_id = state.key_id;
  struct totp_secret sealed;
  memcpy(&sealed, state.secret, sizeof(sealed));
  if (totp_read_key(&key_id, key) < 0
      || totp_open_secret(key, user_id, key_id, &sealed, plain) < 0
      || state.revision >= LLONG_MAX - 1) goto done;
  long long revision = state.revision;
  if (state.locked_until) { state.failed_attempts = 0; state.locked_until = 0; }
  ++state.failed_attempts;
  if (state.failed_attempts >= TOTP_ATTEMPTS_MAX) state.locked_until = now + TOTP_LOCK_SECONDS;
  ++state.revision;
  if (dflt_iface->put_totp(uldb_default->data, user_id, revision, &state) != 1) goto done;
  int64_t step = -1;
  int valid = code[6] ? 0 : totp_verify(plain, code, now, state.last_step, &step);
  if (valid != 1) {
    error = valid < 0 ? ULS_ERR_TOTP_UNAVAILABLE : ULS_ERR_TOTP_INVALID;
    if (state.locked_until) error = ULS_ERR_TOTP_RATE_LIMIT;
    goto done;
  }
  revision = state.revision++;
  state.failed_attempts = 0;
  state.locked_until = 0;
  state.last_step = step;
  if (dflt_iface->put_totp(uldb_default->data, user_id, revision, &state) == 1) error = 0;

done:
  OPENSSL_cleanse(key, sizeof(key));
  OPENSSL_cleanse(plain, sizeof(plain));
  return error ? -error : 0;
}
#endif

static void
cmd_totp_set_passwd(struct client_state *p, int pkt_len, void *vdata)
{
  struct userlist_pk_totp_set_password *data = vdata;
  if (pkt_len < sizeof(*data) || data->packet_size < sizeof(struct userlist_pk_set_password)
      || data->packet_size > 1024 || pkt_len != sizeof(*data) + data->packet_size
      || data->code[6]) { CONN_BAD("invalid TOTP password packet"); return; }
  int size = data->packet_size;
  struct userlist_pk_set_password *request = xmalloc(size);
  memcpy(request, data->data, size);
  memset(data->data, 0, size);
  if (check_pk_set_password(p, size, request) < 0) goto done;
  int command = request->request_id;
  int reset = command == ULS_PRIV_SET_REG_PASSWD_PLAIN || command == ULS_PRIV_SET_REG_PASSWD_SHA1
    || command == ULS_PRIV_SET_CNTS_PASSWD_PLAIN || command == ULS_PRIV_SET_CNTS_PASSWD_SHA1;
  int team = command == ULS_PRIV_SET_TEAM_PASSWD || command == ULS_PRIV_SET_CNTS_PASSWD_PLAIN
    || command == ULS_PRIV_SET_CNTS_PASSWD_SHA1;
  if (!reset && command != ULS_PRIV_SET_REG_PASSWD && command != ULS_PRIV_SET_TEAM_PASSWD) {
    CONN_BAD("invalid TOTP password command"); goto done;
  }
  if (is_admin(p, "TOTP_SET_PASSWD") < 0) goto done;
  const struct userlist_cookie *cookie = NULL;
  if (default_get_cookie(data->cookie, data->client_key, &cookie) < 0 || !cookie
      || cookie->expire <= time(NULL) || cookie->is_job || cookie->is_ws
      || cookie->ssl != data->ssl || ipv6cmp(&cookie->ip, &data->origin_ip)) {
    send_reply(p, -ULS_ERR_NO_PERMS); goto done;
  }
  int actor = cookie->user_id, priv_level = cookie->priv_level;
  int cookie_contest_id = cookie->contest_id, team_login = cookie->team_login;
  if (!request->user_id) request->user_id = actor;
  const struct contest_desc *cnts = NULL;
  if (request->contest_id > 0
      && full_get_contest(p, "TOTP_SET_PASSWD", &request->contest_id, &cnts) < 0) goto done;
  const struct userlist_user *u = NULL;
  if (default_get_user_info_1(request->user_id, &u) < 0 || !u) {
    send_reply(p, -ULS_ERR_BAD_UID); goto done;
  }
  if (!reset && actor == request->user_id) {
    if ((cnts && cnts->disable_password_change && !priv_level)
        || (team && (cookie_contest_id != request->contest_id || !team_login))
        || (!team && team_login && (!cnts || !cnts->disable_team_password))
        || (cookie_contest_id > 0 && cookie_contest_id != request->contest_id)) {
      send_reply(p, -ULS_ERR_NO_PERMS); goto done;
    }
  } else {
    opcap_t caps = 0, contest_caps = 0;
    get_global_uid_caps(config, actor, &caps);
    if (team && cnts) get_uid_caps(&cnts->capabilities, actor, &contest_caps);
    int bit = (team ? is_privileged_cnts_user(u, cnts) : is_privileged_user(u)) >= 0
      ? OPCAP_PRIV_EDIT_PASSWD : OPCAP_EDIT_PASSWD;
    if (priv_level <= 0 || opcaps_check(caps | contest_caps, bit) < 0
        || (cookie_contest_id > 0 && cookie_contest_id != request->contest_id)) {
      send_reply(p, -ULS_ERR_NO_PERMS); goto done;
    }
  }
  if ((reset && request->admin_user_id != actor) || (!reset && request->admin_user_id)) {
    send_reply(p, -ULS_ERR_NO_PERMS); goto done;
  }
  int needed = actor == request->user_id ? totp_needed(actor, priv_level) : 0;
  if (needed < 0) { send_reply(p, -ULS_ERR_TOTP_UNAVAILABLE); goto done; }
  if (needed) {
#if CONF_ENABLE_TOTP - 0 == 1
    int result = totp_consume_code(actor, data->code);
    memset(data->code, 0, sizeof(data->code));
    if (result < 0) { send_reply(p, result); goto done; }
#else
    send_reply(p, -ULS_ERR_TOTP_UNAVAILABLE); goto done;
#endif
  }
  current_password_user_id = request->user_id;
  current_password_command = command;
  info("TOTP_SET_PASSWD: actor %d, user %d, command %d", actor, request->user_id, command);
  if (reset) cmd_priv_set_passwd_2(p, size, request);
  else cmd_priv_set_passwd(p, size, request);
  current_password_user_id = current_password_command = 0;

done:
  memset(data->code, 0, sizeof(data->code));
  memset(request, 0, size);
  xfree(request);
}

static int
totp_control_user(struct client_state *p, int pkt_len, void *vdata,
                  const struct userlist_user **p_user)
{
  struct userlist_pk_totp_control *data = vdata;
  if (pkt_len != sizeof(*data) || data->user_id <= 0) {
    CONN_BAD("invalid TOTP control packet");
    return -1;
  }
  if (!totp_backend_available()) { send_reply(p, -ULS_ERR_TOTP_UNAVAILABLE); return -1; }
  if (default_get_user_info_1(data->user_id, p_user) < 0 || !*p_user) {
    send_reply(p, -ULS_ERR_BAD_UID); return -1;
  }
  return 0;
}

static void
cmd_totp_status(struct client_state *p, int pkt_len, void *vdata)
{
  const struct userlist_user *u = NULL;
  if (totp_control_user(p, pkt_len, vdata, &u) < 0) return;
  struct userlist_pk_totp_control *data = vdata;
  const struct userlist_cookie *cookie = NULL;
  int own = default_get_cookie(data->cookie, data->client_key, &cookie) >= 0
    && cookie && cookie->user_id == data->user_id && cookie->expire > time(NULL);
  if (!own && p->peer_uid != 0) {
    if (is_admin(p, "TOTP_STATUS") < 0 || is_db_capable(p, OPCAP_LIST_USERS, "TOTP_STATUS") < 0) return;
  }
  struct userlist_totp state = {};
  if (dflt_iface->get_totp(uldb_default->data, data->user_id, &state) < 0) {
    send_reply(p, -ULS_ERR_TOTP_UNAVAILABLE); return;
  }
  struct userlist_pk_totp_status answer = {
    .reply_id = ULS_TOTP_STATUS_DATA, .user_id = data->user_id,
    .required = state.required, .enabled = state.enabled,
  };
  enqueue_reply_to_client(p, sizeof(answer), &answer);
}

static void
cmd_totp_change(struct client_state *p, int pkt_len, void *vdata, int reset)
{
  const struct userlist_user *u = NULL;
  if (totp_control_user(p, pkt_len, vdata, &u) < 0) return;
  struct userlist_pk_totp_control *data = vdata;
  int actor_user_id = p->user_id;
  if (reset) {
    if (p->peer_uid != 0 || data->confirm_user_id != data->user_id) {
      send_reply(p, -ULS_ERR_NO_PERMS); return;
    }
  } else {
    if (data->required < 0 || data->required > 1) { send_reply(p, -ULS_ERR_NO_PERMS); return; }
    int capability = is_privileged_user(u) >= 0 ? OPCAP_PRIV_EDIT_USER : OPCAP_EDIT_USER;
    if (is_admin(p, "TOTP_REQUIRE") < 0 || is_db_capable(p, capability, "TOTP_REQUIRE") < 0) return;
    if (data->cookie) {
      const struct userlist_cookie *authorization = NULL;
      if (default_get_cookie(data->cookie, data->client_key, &authorization) < 0 || !authorization
          || authorization->expire <= time(NULL) || authorization->priv_level <= 0
          || authorization->is_ws || authorization->is_job) {
        send_reply(p, -ULS_ERR_NO_PERMS); return;
      }
      actor_user_id = authorization->user_id;
      opcap_t capabilities = 0;
      if (get_global_uid_caps(config, actor_user_id, &capabilities) < 0
          || opcaps_check(capabilities, capability) < 0) {
        send_reply(p, -ULS_ERR_NO_PERMS); return;
      }
    }
  }
#if CONF_ENABLE_TOTP - 0 == 1
  if (!totp_revoke_available()) { send_reply(p, -ULS_ERR_TOTP_UNAVAILABLE); return; }
  if (!reset && data->required) {
    unsigned int key_id = 0;
    unsigned char key[TOTP_KEY_SIZE];
    int result = totp_read_key(&key_id, key);
    OPENSSL_cleanse(key, sizeof(key));
    if (result < 0) { send_reply(p, -ULS_ERR_TOTP_UNAVAILABLE); return; }
  }
  struct userlist_totp state = {};
  if (dflt_iface->get_totp(uldb_default->data, data->user_id, &state) < 0) {
    send_reply(p, -ULS_ERR_TOTP_UNAVAILABLE); return;
  }
  if (state.revision == LLONG_MAX) { send_reply(p, -ULS_ERR_TOTP_UNAVAILABLE); return; }
  if (!reset && state.required == data->required) { send_reply(p, ULS_OK); return; }
  long long revision = state.revision++;
  if (reset) {
    state.enabled = 0;
    state.key_id = 0;
    memset(state.secret, 0, sizeof(state.secret));
    state.last_step = -1;
    state.failed_attempts = 0;
    state.locked_until = 0;
  } else {
    state.required = data->required;
  }
  int result = dflt_iface->put_totp_revoke(uldb_default->data, data->user_id, revision, &state);
  totp_forget_sessions(data->user_id, p);
  if (result != 1) { send_reply(p, -ULS_ERR_TOTP_UNAVAILABLE); return; }
  info("TOTP_%s: actor %d, peer uid %d, user %d -> OK", reset ? "RESET" : "REQUIRE", actor_user_id, p->peer_uid, data->user_id);
  send_reply(p, ULS_OK);
#else
  (void) actor_user_id;
  send_reply(p, -ULS_ERR_TOTP_UNAVAILABLE);
#endif
}

static void
cmd_totp_require(struct client_state *p, int pkt_len, void *vdata)
{
  cmd_totp_change(p, pkt_len, vdata, 0);
}

static void
cmd_totp_reset(struct client_state *p, int pkt_len, void *vdata)
{
  cmd_totp_change(p, pkt_len, vdata, 1);
}

/* An explicit subscription keeps legacy clients unaware of contest id 0. */
static void
cmd_totp_watch(struct client_state *p, int pkt_len, void *vdata)
{
  if (pkt_len != sizeof(struct userlist_packet)) { CONN_BAD("invalid TOTP watch packet"); return; }
  if (is_admin(p, "TOTP_WATCH") < 0 || is_db_capable(p, OPCAP_LIST_USERS, "TOTP_WATCH") < 0) return;
  p->auth_watch = 1;
  send_reply(p, ULS_OK);
}

/* A bearer API key cannot prove MFA to mint another credential. Only an
 * existing full session can authorize this narrowly scoped wrapper. */
static void
cmd_totp_authorized(struct client_state *p, int pkt_len, void *vdata)
{
  struct userlist_pk_totp_authorized *data = vdata;
  if (pkt_len < sizeof(*data) || data->reserved || data->packet_size < sizeof(short)
      || data->packet_size > MAX_EXPECTED_LEN - sizeof(*data)
      || pkt_len != sizeof(*data) + data->packet_size) {
    CONN_BAD("invalid TOTP authorized packet"); return;
  }
  int size = data->packet_size;
  void *copy = xmalloc(size);
  memcpy(copy, data->data, size);
  short command;
  memcpy(&command, copy, sizeof(command));
  int user_id = 0, role = 0;
  if (command == ULS_CREATE_API_KEY) {
    struct userlist_pk_api_key_data *request = copy;
    if (check_pk_api_key_data(p, size, copy) < 0) { xfree(copy); return; }
    if (request->api_key_count != 1) { xfree(copy); send_reply(p, -ULS_ERR_PROTOCOL); return; }
    user_id = request->api_keys[0].user_id;
    role = request->api_keys[0].role;
  } else if (command == ULS_CREATE_COOKIE || command == ULS_PRIV_CREATE_COOKIE) {
    struct userlist_pk_cookie_login *request = copy;
    if (size != sizeof(*request)) { xfree(copy); CONN_BAD("invalid authorized cookie packet"); return; }
    user_id = request->user_id;
    /* Role elevation uses the existing privilege/contest exchange commands,
     * which perform the corresponding capability checks. */
    if (request->recovery || request->is_ws
        || (command == ULS_PRIV_CREATE_COOKIE && (request->priv_level || request->role))) {
      xfree(copy); send_reply(p, -ULS_ERR_NO_PERMS); return;
    }
  } else {
    xfree(copy); CONN_BAD("invalid TOTP authorized command"); return;
  }
  const struct userlist_cookie *cookie = NULL;
  if (default_get_cookie(data->cookie, data->client_key, &cookie) < 0 || !cookie
      || cookie->expire <= time(NULL) || cookie->is_job || cookie->is_ws
      || cookie->user_id != user_id || ipv6cmp(&cookie->ip, &data->origin_ip)
      || cookie->ssl != data->ssl || role < 0 || role > cookie->role) {
    xfree(copy); send_reply(p, -ULS_ERR_NO_PERMS); return;
  }
  if (command == ULS_CREATE_API_KEY) cmd_create_api_key(p, size, copy);
  else if (command == ULS_CREATE_COOKIE) cmd_create_cookie(p, size, copy);
  else cmd_priv_create_cookie(p, size, copy);
  memset(copy, 0, size);
  xfree(copy);
}

/* Voluntary first enrollment requires a current full session and the
 * registration password, even if the contest has a separate team password. */
static void
cmd_totp_enroll(struct client_state *p, int pkt_len, void *vdata)
{
  struct userlist_pk_totp_enroll *data = vdata;
  if (pkt_len < sizeof(*data) || data->password_length < 1 || data->password_length > 254
      || pkt_len != sizeof(*data) + data->password_length
      || strnlen((const char *) data->data, data->password_length + 1) != data->password_length) {
    CONN_BAD("invalid TOTP enrollment packet"); return;
  }
  const struct userlist_cookie *cookie = NULL;
  if (default_get_cookie(data->cookie, data->client_key, &cookie) < 0 || !cookie
      || cookie->expire <= time(NULL) || cookie->is_ws || cookie->is_job
      || cookie->ssl != data->ssl || ipv6cmp(&cookie->ip, &data->origin_ip)) {
    memset(data->data, 0, data->password_length);
    send_reply(p, -ULS_ERR_NO_PERMS); return;
  }
  struct totp_cookie_context context = {
    .user_id = cookie->user_id, .ip = cookie->ip, .ssl = cookie->ssl,
    .client_key = cookie->client_key, .expire = cookie->expire,
    .contest_id = cookie->contest_id, .auth_contest_id = cookie->contest_id,
    .locale_id = cookie->locale_id, .priv_level = cookie->priv_level,
    .role = cookie->role, .team_login = cookie->team_login, .command = ULS_TOTP_ENROLL,
  };
  const struct contest_desc *cnts = NULL;
  if (context.contest_id > 0
      && full_get_contest(p, "TOTP_ENROLL", &context.auth_contest_id, &cnts) < 0) {
    memset(data->data, 0, data->password_length); return;
  }
  const struct userlist_user *u = NULL;
  struct passwd_internal password;
  int result = passwd_convert_to_internal(data->data, &password);
  memset(data->data, 0, data->password_length);
  if (result < 0 || default_get_user_info_1(context.user_id, &u) < 0 || !u
      || u->is_banned || u->is_locked || !u->passwd
      || passwd_check(&password, u->passwd, u->passwd_method) < 0) {
    memset(&password, 0, sizeof(password));
    send_reply(p, -ULS_ERR_INVALID_PASSWORD); return;
  }
  memset(&password, 0, sizeof(password));
  struct totp_primary_request primary = { p, ULS_TOTP_ENROLL, 1 };
  totp_primary_request = &primary;
  totp_start_primary(p, &context);
  totp_primary_request = NULL;
}
