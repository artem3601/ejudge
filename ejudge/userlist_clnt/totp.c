/* -*- mode: c -*- */
/* Copyright (C) 2026 Ejudge fork contributors.
 * Modified by Artem Mirijanyan.
 * This program is distributed under the GNU GPL, version 2
 * or (at your option) any later version. */

#include "userlist_clnt/private.h"

static void
clear_packet(void *data, size_t size)
{
  volatile unsigned char *p = data;
  while (size--) *p++ = 0;
}

static int
read_totp_result(struct userlist_clnt *clnt,
                 struct userlist_pk_totp_challenge *challenge,
                 struct UserlistGetCookieResult *login)
{
  size_t size = 0;
  void *packet = NULL;
  int result = userlist_clnt_read_and_notify(clnt, &size, &packet);
  if (result < 0) return result;
  result = -ULS_ERR_PROTOCOL;
  if (size < sizeof(struct userlist_packet)) goto done;
  short reply = ((struct userlist_packet *) packet)->id;
  if (reply < 0 && size == sizeof(struct userlist_packet)) { result = reply; goto done; }
  if (reply == ULS_TOTP_CHALLENGE) {
    struct userlist_pk_totp_challenge *data = packet;
    if (!challenge || size != sizeof(*data) || data->user_id <= 0 || !data->client_key
        || (data->enroll != 0 && data->enroll != 1)
        || strnlen(data->login, sizeof(data->login)) >= sizeof(data->login)
        || !data->login[0] || data->secret[32]) goto done;
    if (data->enroll) {
      if (strspn(data->secret, "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567") != 32) goto done;
    } else if (data->secret[0]) goto done;
    *challenge = *data;
    result = reply;
  } else if (reply == ULS_LOGIN_COOKIE || reply == ULS_LOGIN_OK) {
    struct userlist_pk_login_ok *data = packet;
    if (!login || size < sizeof(*data)
        || size != sizeof(*data) + data->login_len + data->name_len) goto done;
    char *name = data->data + data->login_len + 1;
    if (strnlen(data->data, data->login_len + 1) != data->login_len
        || strnlen(name, data->name_len + 1) != data->name_len) goto done;
    login->data = data;
    login->login = (unsigned char *) data->data;
    login->name = (unsigned char *) name;
    packet = NULL;
    result = reply;
  }

done:
  if (packet) { clear_packet(packet, size); xfree(packet); }
  return result;
}

int
userlist_clnt_totp_begin(struct userlist_clnt *clnt, int enroll,
                        size_t primary_size, const void *primary,
                        struct userlist_pk_totp_challenge *challenge,
                        struct UserlistGetCookieResult *login)
{
  if (challenge) memset(challenge, 0, sizeof(*challenge));
  if (login) memset(login, 0, sizeof(*login));
  if (!clnt) return -ULS_ERR_NO_CONNECT;
  if (!primary || primary_size < sizeof(short) || primary_size > 1024
      || (enroll != 0 && enroll != 1)) return -ULS_ERR_PROTOCOL;
  size_t size = sizeof(struct userlist_pk_totp_begin) + primary_size;
  struct userlist_pk_totp_begin *data = xcalloc(1, size);
  data->request_id = ULS_TOTP_BEGIN;
  data->enroll = enroll;
  data->packet_size = primary_size;
  memcpy(data->data, primary, primary_size);
  int result = userlist_clnt_send_packet(clnt, size, data);
  clear_packet(data, size);
  xfree(data);
  if (result < 0) return result;
  return read_totp_result(clnt, challenge, login);
}

int
userlist_clnt_totp_login(struct userlist_clnt *clnt, int enroll,
                        const struct userlist_pk_do_login *context,
                        const unsigned char *login_name, const unsigned char *password,
                        struct userlist_pk_totp_challenge *challenge,
                        struct UserlistGetCookieResult *login)
{
  if (!context || !login_name || !password) return -ULS_ERR_PROTOCOL;
  size_t login_len = strlen((const char *) login_name), password_len = strlen((const char *) password);
  if (login_len > 254) return -ULS_ERR_INVALID_LOGIN;
  if (password_len > 254) return -ULS_ERR_INVALID_PASSWORD;
  size_t size = sizeof(*context) + login_len + password_len;
  struct userlist_pk_do_login *data = xcalloc(1, size);
  memcpy(data, context, sizeof(*context));
  data->login_length = login_len;
  data->password_length = password_len;
  memcpy(data->data, login_name, login_len + 1);
  memcpy(data->data + login_len + 1, password, password_len + 1);
  int result = userlist_clnt_totp_begin(clnt, enroll, size, data, challenge, login);
  clear_packet(data, size);
  xfree(data);
  return result;
}

int
userlist_clnt_totp_finish(struct userlist_clnt *clnt,
                         const struct userlist_pk_totp_finish *request,
                         struct UserlistGetCookieResult *login)
{
  if (login) memset(login, 0, sizeof(*login));
  if (!clnt) return -ULS_ERR_NO_CONNECT;
  if (!request || !login) return -ULS_ERR_PROTOCOL;
  struct userlist_pk_totp_finish data = *request;
  data.request_id = ULS_TOTP_FINISH;
  int result = userlist_clnt_send_packet(clnt, sizeof(data), &data);
  clear_packet(&data, sizeof(data));
  if (result < 0) return result;
  return read_totp_result(clnt, NULL, login);
}

int
userlist_clnt_totp_watch(struct userlist_clnt *clnt)
{
  if (!clnt) return -ULS_ERR_NO_CONNECT;
  struct userlist_packet request = { .id = ULS_TOTP_WATCH };
  int result = userlist_clnt_send_packet(clnt, sizeof(request), &request);
  if (result < 0) return result;
  void *packet = NULL;
  size_t size = 0;
  result = userlist_clnt_read_and_notify(clnt, &size, &packet);
  if (result < 0) return result;
  result = size == sizeof(struct userlist_packet) ? ((struct userlist_packet *) packet)->id : -ULS_ERR_PROTOCOL;
  xfree(packet);
  return result;
}

int
userlist_clnt_totp_control(struct userlist_clnt *clnt,
                          const struct userlist_pk_totp_control *request,
                          struct userlist_pk_totp_status *status)
{
  if (!clnt) return -ULS_ERR_NO_CONNECT;
  if (!request || (request->request_id != ULS_TOTP_STATUS
                   && request->request_id != ULS_TOTP_REQUIRE
                   && request->request_id != ULS_TOTP_RESET)) return -ULS_ERR_PROTOCOL;
  int result = userlist_clnt_send_packet(clnt, sizeof(*request), request);
  if (result < 0) return result;
  void *packet = NULL;
  size_t size = 0;
  result = userlist_clnt_read_and_notify(clnt, &size, &packet);
  if (result < 0) return result;
  result = -ULS_ERR_PROTOCOL;
  if (size == sizeof(struct userlist_packet)) {
    int reply = ((struct userlist_packet *) packet)->id;
    if (reply < 0 || (reply == ULS_OK && request->request_id != ULS_TOTP_STATUS)) result = reply;
  } else if (size == sizeof(struct userlist_pk_totp_status) && status && request->request_id == ULS_TOTP_STATUS) {
    const struct userlist_pk_totp_status *reply = packet;
    if (reply->reply_id == ULS_TOTP_STATUS_DATA && reply->user_id == request->user_id
        && (reply->required == 0 || reply->required == 1) && (reply->enabled == 0 || reply->enabled == 1)) {
      *status = *reply;
      result = ULS_TOTP_STATUS_DATA;
    }
  }
  xfree(packet);
  return result;
}

int
userlist_clnt_totp_enroll(struct userlist_clnt *clnt, const ej_ip_t *ip, int ssl,
                         ej_cookie_t cookie, ej_cookie_t client_key,
                         const unsigned char *password,
                         struct userlist_pk_totp_challenge *challenge)
{
  if (!clnt) return -ULS_ERR_NO_CONNECT;
  if (!ip || !password || !challenge) return -ULS_ERR_PROTOCOL;
  memset(challenge, 0, sizeof(*challenge));
  size_t length = strlen((const char *) password);
  if (!length || length > 254) return -ULS_ERR_INVALID_PASSWORD;
  size_t size = sizeof(struct userlist_pk_totp_enroll) + length;
  struct userlist_pk_totp_enroll *request = xcalloc(1, size);
  request->request_id = ULS_TOTP_ENROLL;
  request->origin_ip = *ip;
  request->ssl = ssl;
  request->cookie = cookie;
  request->client_key = client_key;
  request->password_length = length;
  memcpy(request->data, password, length + 1);
  int result = userlist_clnt_send_packet(clnt, size, request);
  clear_packet(request, size);
  xfree(request);
  if (result < 0) return result;
  return read_totp_result(clnt, challenge, NULL);
}
