/* -*- mode: c -*- */

/* Copyright (C) 2026 Ejudge fork contributors */
/* Modified by Artem Mirijanyan. */

/*
 * This program is free software; you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation; either version 2 of the License, or
 * (at your option) any later version.
 */

#include "ejudge/totp.h"

#include <openssl/crypto.h>
#include <openssl/evp.h>
#include <openssl/hmac.h>
#include <openssl/rand.h>

#include <stdio.h>
#include <string.h>

int
totp_generate_secret(unsigned char secret[TOTP_SECRET_SIZE])
{
  if (!secret) return -1;
  if (RAND_bytes(secret, TOTP_SECRET_SIZE) != 1) {
    OPENSSL_cleanse(secret, TOTP_SECRET_SIZE);
    return -1;
  }
  return 0;
}

void
totp_encode_secret(const unsigned char secret[TOTP_SECRET_SIZE], char text[33])
{
  /* base32_buf uses a different alphabet and bit order for internal identifiers. */
  static const char alphabet[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  unsigned value = 0;
  int bits = 0;
  int pos = 0;
  for (int i = 0; i < TOTP_SECRET_SIZE; ++i) {
    value = (value << 8) | secret[i];
    bits += 8;
    while (bits >= 5) {
      bits -= 5;
      text[pos++] = alphabet[(value >> bits) & 31];
    }
  }
  text[pos] = 0;
}

int
totp_get_code(const unsigned char secret[TOTP_SECRET_SIZE], uint64_t step, char code[7])
{
  if (!secret || !code) return -1;
  unsigned char counter[8];
  for (int i = 7; i >= 0; --i) {
    counter[i] = step & 255;
    step >>= 8;
  }
  unsigned char digest[EVP_MAX_MD_SIZE];
  unsigned length = 0;
  if (!HMAC(EVP_sha1(), secret, TOTP_SECRET_SIZE, counter, sizeof(counter), digest, &length)
      || length != 20) {
    OPENSSL_cleanse(digest, sizeof(digest));
    return -1;
  }
  int offset = digest[19] & 15;
  uint32_t value = ((uint32_t) (digest[offset] & 127) << 24)
    | ((uint32_t) digest[offset + 1] << 16)
    | ((uint32_t) digest[offset + 2] << 8)
    | digest[offset + 3];
  snprintf(code, 7, "%06u", value % 1000000);
  OPENSSL_cleanse(digest, sizeof(digest));
  return 0;
}

int
totp_verify(const unsigned char secret[TOTP_SECRET_SIZE], const char *code,
            int64_t now, int64_t last_step, int64_t *accepted_step)
{
  if (!secret || !accepted_step || now < 0 || last_step < -1) return -1;
  if (!code) return 0;
  for (int i = 0; i < 6; ++i) {
    if (code[i] < '0' || code[i] > '9') return 0;
  }
  if (code[6]) return 0;
  int64_t current_step = now / TOTP_PERIOD;
  int64_t matched_step = -1;
  for (int offset = -1; offset <= 1; ++offset) {
    int64_t step = current_step + offset;
    if (step < 0) continue;
    char expected[7];
    if (totp_get_code(secret, step, expected) < 0) return -1;
    int matches = !CRYPTO_memcmp(expected, code, 6);
    OPENSSL_cleanse(expected, sizeof(expected));
    if (matches && step > last_step) matched_step = step;
  }
  if (matched_step < 0) return 0;
  *accepted_step = matched_step;
  return 1;
}

static void
totp_make_aad(unsigned char aad[9], uint32_t user_id, uint32_t key_id)
{
  aad[0] = 1;
  for (int i = 0; i < 4; ++i) {
    aad[4 - i] = user_id & 255;
    aad[8 - i] = key_id & 255;
    user_id >>= 8;
    key_id >>= 8;
  }
}

int
totp_seal_secret(const unsigned char key[TOTP_KEY_SIZE], uint32_t user_id,
                 uint32_t key_id, const unsigned char secret[TOTP_SECRET_SIZE],
                 struct totp_secret *sealed)
{
  if (!key || !secret || !sealed || !user_id || !key_id) return -1;
  EVP_CIPHER_CTX *ctx = EVP_CIPHER_CTX_new();
  int result = -1;
  int length = 0;
  int final_length = 0;
  unsigned char aad[9];
  unsigned char data[TOTP_SECRET_SIZE + EVP_MAX_BLOCK_LENGTH];
  totp_make_aad(aad, user_id, key_id);
  if (!ctx || RAND_bytes(sealed->nonce, sizeof(sealed->nonce)) != 1) goto done;
  if (EVP_EncryptInit_ex(ctx, EVP_aes_256_gcm(), NULL, key, sealed->nonce) != 1) goto done;
  if (EVP_EncryptUpdate(ctx, NULL, &length, aad, sizeof(aad)) != 1) goto done;
  if (EVP_EncryptUpdate(ctx, data, &length, secret, TOTP_SECRET_SIZE) != 1) goto done;
  if (EVP_EncryptFinal_ex(ctx, data + length, &final_length) != 1) goto done;
  if (length + final_length != TOTP_SECRET_SIZE) goto done;
  if (EVP_CIPHER_CTX_ctrl(ctx, EVP_CTRL_GCM_GET_TAG, sizeof(sealed->tag), sealed->tag) != 1) goto done;
  memcpy(sealed->data, data, TOTP_SECRET_SIZE);
  result = 0;

done:
  if (result < 0) OPENSSL_cleanse(sealed, sizeof(*sealed));
  OPENSSL_cleanse(data, sizeof(data));
  EVP_CIPHER_CTX_free(ctx);
  return result;
}

int
totp_open_secret(const unsigned char key[TOTP_KEY_SIZE], uint32_t user_id,
                 uint32_t key_id, const struct totp_secret *sealed,
                 unsigned char secret[TOTP_SECRET_SIZE])
{
  if (!secret) return -1;
  if (!key || !sealed || !user_id || !key_id) {
    OPENSSL_cleanse(secret, TOTP_SECRET_SIZE);
    return -1;
  }
  EVP_CIPHER_CTX *ctx = EVP_CIPHER_CTX_new();
  int result = -1;
  int length = 0;
  int final_length = 0;
  unsigned char aad[9];
  unsigned char data[TOTP_SECRET_SIZE + EVP_MAX_BLOCK_LENGTH];
  totp_make_aad(aad, user_id, key_id);
  if (!ctx) goto done;
  if (EVP_DecryptInit_ex(ctx, EVP_aes_256_gcm(), NULL, key, sealed->nonce) != 1) goto done;
  if (EVP_DecryptUpdate(ctx, NULL, &length, aad, sizeof(aad)) != 1) goto done;
  if (EVP_DecryptUpdate(ctx, data, &length, sealed->data, sizeof(sealed->data)) != 1) goto done;
  if (EVP_CIPHER_CTX_ctrl(ctx, EVP_CTRL_GCM_SET_TAG, sizeof(sealed->tag), (void *) sealed->tag) != 1) goto done;
  if (EVP_DecryptFinal_ex(ctx, data + length, &final_length) != 1) goto done;
  if (length + final_length != TOTP_SECRET_SIZE) goto done;
  memcpy(secret, data, TOTP_SECRET_SIZE);
  result = 0;

done:
  if (result < 0) OPENSSL_cleanse(secret, TOTP_SECRET_SIZE);
  OPENSSL_cleanse(data, sizeof(data));
  EVP_CIPHER_CTX_free(ctx);
  return result;
}
