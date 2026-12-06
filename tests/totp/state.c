/* Serialization tests use synthetic encrypted bytes, never deployment data. */

#include "ejudge/userlist.h"

#include <assert.h>
#include <stdio.h>
#include <string.h>

int
main(void)
{
  struct userlist_totp value = {};
  value.revision = 12;
  value.required = 1;
  value.enabled = 1;
  value.key_id = 8;
  value.last_step = 123456;
  value.failed_attempts = 3;
  value.locked_until = 2000000000LL;
  for (size_t i = 0; i < sizeof(value.secret); ++i) value.secret[i] = i;
  unsigned char text[256];
  int length = userlist_unparse_totp(&value, text, sizeof(text));
  assert(length > 0);
  struct userlist_totp parsed = {};
  assert(userlist_parse_totp(text, &parsed) == 0);
  assert(parsed.revision == value.revision && parsed.required == value.required
         && parsed.enabled == value.enabled && parsed.key_id == value.key_id
         && parsed.last_step == value.last_step
         && parsed.failed_attempts == value.failed_attempts
         && parsed.locked_until == value.locked_until);
  assert(!memcmp(parsed.secret, value.secret, sizeof(value.secret)));
  for (int i = 0; i < length; ++i) {
    unsigned char copy[256];
    memcpy(copy, text, length + 1);
    copy[i] = 0;
    assert(userlist_parse_totp(copy, &parsed) == -1);
  }
  unsigned char bad[256];
  memcpy(bad, text, length + 1);
  bad[0] = '2';
  assert(userlist_parse_totp(bad, &parsed) == -1);
  memcpy(bad, text, length + 1);
  bad[length - 1] = 'z';
  assert(userlist_parse_totp(bad, &parsed) == -1);
  assert(userlist_parse_totp((const unsigned char *) "1 999999999999999999999999999999999 0", &parsed) == -1);
  assert(userlist_unparse_totp(&value, bad, 8) == -1);
  value.enabled = 0;
  value.key_id = 0;
  value.last_step = -1;
  assert(userlist_unparse_totp(&value, text, sizeof(text)) > 0);
  assert(userlist_parse_totp(text, &parsed) == 0);
  assert(parsed.required == 1 && parsed.enabled == 0 && parsed.last_step == -1);
  puts("PASS: TOTP storage roundtrip, malformed/truncated data and mandatory enrollment state");
  return 0;
}
