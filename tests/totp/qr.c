#include "ejudge/totp.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int
main(void)
{
  const unsigned char *uri = (const unsigned char *) "otpauth://totp/Ejudge:test?secret=GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ&issuer=Ejudge";
  unsigned char *svg = totp_make_qr(uri);
  assert(svg && strstr((char *) svg, "<svg ") && strstr((char *) svg, "</svg>"));
  assert(!strstr((char *) svg, "otpauth:") && !strstr((char *) svg, "secret="));
  free(svg);
  svg = totp_make_qr((const unsigned char *) "<script>alert(1)</script>");
  assert(svg && !strstr((char *) svg, "<script>"));
  free(svg);
  assert(!totp_make_qr(NULL) && !totp_make_qr((const unsigned char *) ""));
  unsigned char long_text[2050];
  memset(long_text, 'a', sizeof(long_text) - 1);
  long_text[sizeof(long_text) - 1] = 0;
  assert(!totp_make_qr(long_text));
  puts("PASS: local QR SVG, input bounds and no account text interpolation");
  return 0;
}
