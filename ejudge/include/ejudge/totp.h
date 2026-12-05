/* -*- mode: c -*- */

/* Copyright (C) 2026 Ejudge fork contributors */
/* Modified by Artem Mirijanyan. */

/*
 * This program is free software; you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation; either version 2 of the License, or
 * (at your option) any later version.
 */

#ifndef __TOTP_H__
#define __TOTP_H__

#include <stdint.h>

enum
{
  TOTP_SECRET_SIZE = 20,
  TOTP_KEY_SIZE = 32,
  TOTP_NONCE_SIZE = 12,
  TOTP_TAG_SIZE = 16,
  TOTP_PERIOD = 30,
};

struct totp_secret
{
  unsigned char nonce[TOTP_NONCE_SIZE];
  unsigned char data[TOTP_SECRET_SIZE];
  unsigned char tag[TOTP_TAG_SIZE];
};

int totp_generate_secret(unsigned char secret[TOTP_SECRET_SIZE]);
void totp_encode_secret(const unsigned char secret[TOTP_SECRET_SIZE], char text[33]);
int totp_get_code(const unsigned char secret[TOTP_SECRET_SIZE], uint64_t step, char code[7]);

/* Returns 1 for an unused valid code, 0 for rejection, -1 for an internal error.
 * The caller must atomically persist accepted_step before granting access. */
int totp_verify(const unsigned char secret[TOTP_SECRET_SIZE], const char *code,
                int64_t now, int64_t last_step, int64_t *accepted_step);

/* Returns 0 on success, -1 on failure. Identity and key id are authenticated. */
int totp_seal_secret(const unsigned char key[TOTP_KEY_SIZE], uint32_t user_id,
                     uint32_t key_id, const unsigned char secret[TOTP_SECRET_SIZE],
                     struct totp_secret *sealed);
int totp_open_secret(const unsigned char key[TOTP_KEY_SIZE], uint32_t user_id,
                     uint32_t key_id, const struct totp_secret *sealed,
                     unsigned char secret[TOTP_SECRET_SIZE]);

/* Available when CONF_ENABLE_TOTP_QR is enabled. The caller frees the SVG. */
unsigned char *totp_make_qr(const unsigned char *uri);

#endif /* __TOTP_H__ */
