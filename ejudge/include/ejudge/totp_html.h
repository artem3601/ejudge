/* -*- mode: c -*- */
/* Copyright (C) 2026 Ejudge fork contributors.
 * Modified by Artem Mirijanyan.
 * Distributed under the GNU GPL, version 2 or any later version. */
#ifndef __TOTP_HTML_H__
#define __TOTP_HTML_H__

#include "ejudge/ej_types.h"
#include <stdio.h>

struct userlist_pk_totp_challenge;
int totp_parse_challenge(const unsigned char *, unsigned char output[32]);
int totp_check_origin(int ssl, const unsigned char *method, const unsigned char *host,
                      const unsigned char *origin, const unsigned char *fetch_site);
void totp_write_headers(FILE *, int ssl, ej_cookie_t client_key);
void totp_write_headers_with_logo(FILE *, int ssl, ej_cookie_t client_key,
                                  const unsigned char *logo_url);
void totp_write_form(FILE *, const struct userlist_pk_totp_challenge *,
                     const unsigned char *action, int error,
                     void (*write_fields)(FILE *, void *), void *data);

#endif /* __TOTP_HTML_H__ */
