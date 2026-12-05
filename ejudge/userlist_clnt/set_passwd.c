/* -*- mode: c -*- */

/* Copyright (C) 2002-2026 Alexander Chernov <cher@ejudge.ru> */
/* Modified by Artem Mirijanyan. */

/*
 * This program is free software; you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation; either version 2 of the License, or
 * (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 */

#include "userlist_clnt/private.h"

static int
set_passwd(
        struct userlist_clnt *clnt,
        int cmd,
        int user_id,
        int contest_id,
        int admin_user_id,
        const unsigned char *old_pwd,
        const unsigned char *new_pwd,
        const unsigned char *admin_pwd,
        const struct userlist_pk_totp_set_password *proof)
{
  struct userlist_pk_set_password *out;
  struct userlist_packet *in;
  int old_len, new_len, admin_len, r;
  size_t out_size = 0, in_size = 0;
  unsigned char *pkt_old_ptr;
  unsigned char *pkt_new_ptr;
  unsigned char *pkt_admin_ptr;

#if !defined PYTHON
  ASSERT(clnt);
  ASSERT(old_pwd);
  ASSERT(new_pwd);
#endif

  if (!admin_pwd) admin_pwd = "";

  old_len = strlen(old_pwd);
  new_len = strlen(new_pwd);
  admin_len = strlen(admin_pwd);
  if (old_len > 255) return -ULS_ERR_INVALID_SIZE;
  if (new_len > 255) return -ULS_ERR_INVALID_SIZE;
  if (admin_len > 255) return -ULS_ERR_INVALID_SIZE;
  out_size = sizeof(*out) + old_len + new_len + admin_len;
  out = (struct userlist_pk_set_password *) alloca(out_size);
  if (!out) return -ULS_ERR_OUT_OF_MEM;
  memset(out, 0, out_size);
  out->request_id = cmd;
  out->user_id = user_id;
  out->contest_id = contest_id;
  out->admin_user_id = admin_user_id;
  out->old_len = old_len;
  out->new_len = new_len;
  out->admin_len = admin_len;
  pkt_old_ptr = out->data;
  pkt_new_ptr = pkt_old_ptr + old_len + 1;
  pkt_admin_ptr = pkt_new_ptr + new_len + 1;
  memcpy(pkt_old_ptr, old_pwd, old_len + 1);
  memcpy(pkt_new_ptr, new_pwd, new_len + 1);
  memcpy(pkt_admin_ptr, admin_pwd, admin_len + 1);
  if (proof) {
    size_t size = sizeof(*proof) + out_size;
    struct userlist_pk_totp_set_password *wrapped = xcalloc(1, size);
    *wrapped = *proof;
    wrapped->request_id = ULS_TOTP_SET_PASSWD;
    wrapped->packet_size = out_size;
    memcpy(wrapped->data, out, out_size);
    r = userlist_clnt_send_packet(clnt, size, wrapped);
    volatile unsigned char *p = (unsigned char *) wrapped;
    for (size_t i = 0; i < size; ++i) p[i] = 0;
    xfree(wrapped);
  } else {
    r = userlist_clnt_send_packet(clnt, out_size, out);
  }
  volatile unsigned char *p = (unsigned char *) out;
  for (size_t i = 0; i < out_size; ++i) p[i] = 0;
  if (r < 0) return r;
  if ((r = userlist_clnt_read_and_notify(clnt, &in_size, (void*) &in)) < 0)
    return r;
  if (in_size != sizeof(*in)) {
    xfree(in);
    return -ULS_ERR_PROTOCOL;
  }
  r = in->id;
  xfree(in);
  return r;
}

int
userlist_clnt_set_passwd(struct userlist_clnt *clnt, int cmd, int user_id,
                         int contest_id, int admin_user_id, const unsigned char *old_pwd,
                         const unsigned char *new_pwd, const unsigned char *admin_pwd)
{
  return set_passwd(clnt, cmd, user_id, contest_id, admin_user_id,
                    old_pwd, new_pwd, admin_pwd, NULL);
}

int
userlist_clnt_set_passwd_authenticated(struct userlist_clnt *clnt, int cmd, int user_id,
                                       int contest_id, int admin_user_id, const unsigned char *old_pwd,
                                       const unsigned char *new_pwd, const unsigned char *admin_pwd,
                                       const ej_ip_t *ip, int ssl, ej_cookie_t cookie,
                                       ej_cookie_t client_key, const unsigned char *code)
{
  if (!clnt) return -ULS_ERR_NO_CONNECT;
  if (!ip || !cookie || !old_pwd || !new_pwd || (code && strlen(code) > 6))
    return -ULS_ERR_PROTOCOL;
  struct userlist_pk_totp_set_password proof = {
    .origin_ip = *ip, .ssl = ssl, .cookie = cookie, .client_key = client_key,
  };
  if (code) memcpy(proof.code, code, strlen(code));
  int result = set_passwd(clnt, cmd, user_id, contest_id, admin_user_id,
                          old_pwd, new_pwd, admin_pwd, &proof);
  volatile unsigned char *p = (unsigned char *) &proof;
  for (size_t i = 0; i < sizeof(proof); ++i) p[i] = 0;
  return result;
}
