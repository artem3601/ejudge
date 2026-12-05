/* -*- mode: c -*- */
/* Copyright (C) 2026 Ejudge fork contributors.
 * Modified by Artem Mirijanyan.
 * This program is distributed under the GNU GPL, version 2
 * or (at your option) any later version. */

#include "ejudge/config.h"
#include "ejudge/totp.h"

#include <qrencode.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

unsigned char *
totp_make_qr(const unsigned char *uri)
{
  if (!uri || !*uri || strnlen((const char *) uri, 2049) > 2048) return NULL;
  QRcode *code = QRcode_encodeString8bit((const char *) uri, 0, QR_ECLEVEL_M);
  if (!code) return NULL;
  char *text = NULL;
  size_t size = 0;
  FILE *out = open_memstream(&text, &size);
  if (!out) { QRcode_free(code); return NULL; }
  int width = code->width + 8;
  /* Only numbers from the encoded matrix are emitted. Neither the URI nor
   * any account-supplied text is interpolated into SVG markup. */
  fprintf(out, "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 %d %d\""
          " width=\"256\" height=\"256\" shape-rendering=\"crispEdges\">"
          "<rect width=\"%d\" height=\"%d\" fill=\"white\"/>"
          "<path fill=\"black\" d=\"", width, width, width, width);
  for (int y = 0; y < code->width; ++y) {
    for (int x = 0; x < code->width; ++x) {
      if (code->data[y * code->width + x] & 1) fprintf(out, "M%d %dh1v1h-1z", x + 4, y + 4);
    }
  }
  fputs("\"/></svg>", out);
  int failed = ferror(out);
  if (fclose(out)) failed = 1;
  QRcode_free(code);
  if (failed) { free(text); return NULL; }
  return (unsigned char *) text;
}
