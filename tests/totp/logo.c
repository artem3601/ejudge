/* Copyright (C) 2026 Ejudge fork contributors. */
/* Modified by Artem Mirijanyan. */
/* Distributed under the GNU GPL, version 2 or any later version. */

#include "ejudge/config.h"
#include "ejudge/contests.h"
#include "ejudge/new-server.h"

#include <assert.h>
#include <stdio.h>
#include <string.h>

int
main(void)
{
  struct contest_desc cnts = {};
  const unsigned char *expected = (const unsigned char *) CONF_STYLE_PREFIX "logo3.png";
  assert(!strcmp((const char *) ns_get_contest_logo_url(NULL), (const char *) expected));
  assert(!strcmp((const char *) ns_get_contest_logo_url(&cnts), (const char *) expected));
  cnts.logo_url = (unsigned char *) "";
  assert(!strcmp((const char *) ns_get_contest_logo_url(&cnts), (const char *) expected));
  cnts.logo_url = (unsigned char *) "/contest/custom-logo.png?revision=2";
  assert(ns_get_contest_logo_url(&cnts) == cnts.logo_url);
  puts("PASS: shared contest logo source, original logo3.png fallback and configured contest URL");
  return 0;
}
