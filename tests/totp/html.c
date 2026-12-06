#include "ejudge/totp_html.h"
#include "ejudge/userlist_proto.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define U(s) ((const unsigned char *) (s))

int
main(void)
{
  assert(totp_check_origin(0, U("POST"), U("localhost:1234"), U("http://localhost:1234"), NULL));
  assert(totp_check_origin(1, U("POST"), U("EXAMPLE.org"), U("https://example.org"), NULL));
  assert(totp_check_origin(0, U("POST"), U("[::1]:8080"), U("http://[::1]:8080"), NULL));
  assert(!totp_check_origin(0, U("GET"), U("localhost"), U("http://localhost"), NULL));
  assert(!totp_check_origin(1, U("POST"), U("localhost"), U("http://localhost"), NULL));
  assert(!totp_check_origin(0, U("POST"), U("localhost"), U("https://foreign.invalid"), U("same-origin")));
  assert(!totp_check_origin(0, U("POST"), U("localhost"), U("null"), U("same-origin")));
  assert(!totp_check_origin(0, U("POST"), U("localhost\n"), U("http://localhost\n"), NULL));
  assert(!totp_check_origin(0, U("POST"), U("localhost"), NULL, NULL));
  assert(totp_check_origin(0, U("POST"), U("localhost"), NULL, U("same-origin")));
  unsigned char value[32], zero[32] = {};
  assert(totp_parse_challenge(U("000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f"), value) == 0);
  for (int i = 0; i < 32; ++i) assert(value[i] == i);
  assert(totp_parse_challenge(U("short"), value) < 0 && !memcmp(value, zero, 32));
  assert(totp_parse_challenge(U("x00102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f"), value) < 0);
  assert(!memcmp(value, zero, 32));
  struct userlist_pk_totp_challenge challenge = { .enroll = 1, .client_key = 1 };
  strcpy(challenge.secret, "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ");
  strcpy(challenge.login, "test");
  char *text = NULL;
  size_t size = 0;
  FILE *out = open_memstream(&text, &size);
  assert(out);
  totp_write_headers(out, 1, 1);
  totp_write_form(out, &challenge, U("/client\"bad"), 0, NULL, NULL);
  assert(fclose(out) == 0);
  assert(strstr(text, "no-store") && strstr(text, "HttpOnly; SameSite=Strict; Secure"));
  assert(strstr(text, "action=\"/client&quot;bad\"") && !strstr(text, "action=\"/client\"bad\""));
  assert(strstr(text, "name=\"totp_challenge\"") && strstr(text, "name=\"totp_code\""));
  assert(!strstr(text, "name=\"secret\"") && !strstr(text, "name=\"password\""));
  free(text);
  text = NULL;
  out = open_memstream(&text, &size);
  assert(out);
  totp_write_headers_with_logo(out, 1, 1, U("https://images.example.org:8443/logo.png?private=value"));
  assert(fclose(out) == 0);
  assert(strstr(text, "img-src 'self' data: https://images.example.org:8443;"));
  assert(!strstr(text, "private=value"));
  free(text);
  text = NULL;
  out = open_memstream(&text, &size);
  assert(out);
  totp_write_headers_with_logo(out, 1, 1, U("https://images.example.org\r\nInjected: value/logo.png"));
  assert(fclose(out) == 0);
  assert(!strstr(text, "Injected") && !strstr(text, "images.example.org"));
  free(text);
  puts("PASS: POST/origin policy, challenge parser, protected headers and HTML escaping");
  return 0;
}
