/* Fixed public test vectors; these are not deployment keys or user secrets. */

#include "ejudge/totp.h"

#include <assert.h>
#include <stdio.h>
#include <string.h>

static void
check_zero(const unsigned char *value, size_t size)
{
  for (size_t i = 0; i < size; ++i) assert(value[i] == 0);
}

int
main(void)
{
  const unsigned char secret[TOTP_SECRET_SIZE] = "12345678901234567890";
  const int64_t times[] = { 59, 1111111109, 1111111111, 1234567890, 2000000000, 20000000000LL };
  const char *codes[] = { "287082", "081804", "050471", "005924", "279037", "353130" };
  char code[7];
  for (int i = 0; i < 6; ++i) {
    assert(totp_get_code(secret, times[i] / TOTP_PERIOD, code) == 0);
    assert(!strcmp(code, codes[i]));
    int64_t accepted = -99;
    assert(totp_verify(secret, codes[i], times[i], -1, &accepted) == 1);
    assert(accepted == times[i] / TOTP_PERIOD);
    assert(totp_verify(secret, codes[i], times[i], accepted, &accepted) == 0);
  }
  for (int64_t now = 30; now < 90; ++now) {
    int64_t accepted = -1;
    assert(totp_verify(secret, codes[0], now, -1, &accepted) == 1);
    assert(accepted == 1);
  }
  int64_t accepted = -99;
  assert(totp_verify(secret, codes[0], 90, -1, &accepted) == 0);
  assert(accepted == -99);
  const char *invalid[] = { "", "1", "12345", "1234567", "12345 ", "-12345", "１２３４５６", NULL };
  for (size_t i = 0; i < sizeof(invalid) / sizeof(invalid[0]); ++i) {
    assert(totp_verify(secret, invalid[i], 59, -1, &accepted) == 0);
    assert(accepted == -99);
  }
  assert(totp_verify(secret, "287082", -1, -1, &accepted) == -1);
  assert(totp_verify(secret, "287082", 59, -2, &accepted) == -1);
  assert(totp_verify(secret, "287082", 59, -1, NULL) == -1);
  char text[33];
  totp_encode_secret(secret, text);
  assert(!strcmp(text, "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"));

  unsigned char key[TOTP_KEY_SIZE];
  memset(key, 0x23, sizeof(key));
  struct totp_secret sealed, other;
  unsigned char result[TOTP_SECRET_SIZE];
  assert(totp_seal_secret(key, 42, 1, secret, &sealed) == 0);
  assert(totp_seal_secret(key, 42, 1, secret, &other) == 0);
  assert(memcmp(sealed.nonce, other.nonce, sizeof(sealed.nonce)));
  assert(totp_open_secret(key, 42, 1, &sealed, result) == 0);
  assert(!memcmp(result, secret, sizeof(result)));
  for (size_t i = 0; i < sizeof(sealed); ++i) {
    other = sealed;
    ((unsigned char *) &other)[i] ^= 1;
    memset(result, 0xff, sizeof(result));
    assert(totp_open_secret(key, 42, 1, &other, result) == -1);
    check_zero(result, sizeof(result));
  }
  assert(totp_open_secret(key, 43, 1, &sealed, result) == -1);
  check_zero(result, sizeof(result));
  assert(totp_open_secret(key, 42, 2, &sealed, result) == -1);
  check_zero(result, sizeof(result));
  key[0] ^= 1;
  assert(totp_open_secret(key, 42, 1, &sealed, result) == -1);
  check_zero(result, sizeof(result));
  assert(totp_open_secret(key, 0, 1, &sealed, result) == -1);
  check_zero(result, sizeof(result));
  assert(totp_generate_secret(result) == 0);
  puts("PASS: TOTP vectors, window, replay step, input validation, Base32, RNG and authenticated encryption");
  return 0;
}
