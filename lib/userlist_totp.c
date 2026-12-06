/* -*- mode: c -*- */

/* Copyright (C) 2026 Ejudge fork contributors */
/* Modified by Artem Mirijanyan. */

/*
 * This program is free software; you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation; either version 2 of the License, or
 * (at your option) any later version.
 */

#include "ejudge/userlist.h"

#include <ctype.h>
#include <errno.h>
#include <limits.h>
#include <stdlib.h>
#include <string.h>

static int
parse_totp_number(const unsigned char **text, long long min, long long max, long long *result)
{
  const unsigned char *p = *text;
  while (*p && isspace(*p)) ++p;
  if (*p != '-' && (*p < '0' || *p > '9')) return -1;
  char *end = NULL;
  errno = 0;
  long long value = strtoll((const char *) p, &end, 10);
  if (errno || end == (const char *) p || !isspace((unsigned char) *end)
      || value < min || value > max) return -1;
  *text = (const unsigned char *) end;
  *result = value;
  return 0;
}

int
userlist_parse_totp(const unsigned char *text, struct userlist_totp *p)
{
  if (!text || !p) return -1;
  struct userlist_totp value = {};
  long long n;
  if (parse_totp_number(&text, 1, 1, &n) < 0) return -1;
  if (parse_totp_number(&text, 1, LLONG_MAX, &value.revision) < 0) return -1;
  if (parse_totp_number(&text, 0, 1, &n) < 0) return -1;
  value.required = n;
  if (parse_totp_number(&text, 0, 1, &n) < 0) return -1;
  value.enabled = n;
  if (parse_totp_number(&text, 0, UINT_MAX, &n) < 0) return -1;
  value.key_id = n;
  if (parse_totp_number(&text, -1, LLONG_MAX, &value.last_step) < 0) return -1;
  if (parse_totp_number(&text, 0, INT_MAX, &n) < 0) return -1;
  value.failed_attempts = n;
  if (parse_totp_number(&text, 0, LLONG_MAX, &value.locked_until) < 0) return -1;
  while (*text && isspace(*text)) ++text;
  for (size_t i = 0; i < sizeof(value.secret); ++i) {
    int byte = 0;
    for (int j = 0; j < 2; ++j) {
      unsigned char ch = *text++;
      if (ch >= '0' && ch <= '9') byte = byte * 16 + ch - '0';
      else if (ch >= 'a' && ch <= 'f') byte = byte * 16 + ch - 'a' + 10;
      else if (ch >= 'A' && ch <= 'F') byte = byte * 16 + ch - 'A' + 10;
      else return -1;
    }
    value.secret[i] = byte;
  }
  while (*text && isspace(*text)) ++text;
  if (*text || (value.enabled && !value.key_id)) return -1;
  *p = value;
  return 0;
}

int
userlist_unparse_totp(const struct userlist_totp *p, unsigned char *text, size_t size)
{
  if (!p || !text || p->revision <= 0 || p->required < 0 || p->required > 1
      || p->enabled < 0 || p->enabled > 1 || (p->enabled && !p->key_id)
      || p->last_step < -1 || p->failed_attempts < 0 || p->locked_until < 0) return -1;
  int length = snprintf((char *) text, size, "1 %lld %d %d %u %lld %d %lld ",
                        p->revision, p->required, p->enabled, p->key_id,
                        p->last_step, p->failed_attempts, p->locked_until);
  if (length < 0 || (size_t) length >= size
      || size - length < sizeof(p->secret) * 2 + 1) return -1;
  static const char hex[] = "0123456789abcdef";
  for (size_t i = 0; i < sizeof(p->secret); ++i) {
    text[length++] = hex[p->secret[i] >> 4];
    text[length++] = hex[p->secret[i] & 15];
  }
  text[length] = 0;
  return length;
}
