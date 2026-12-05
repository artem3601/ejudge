/* -*- mode: c -*- */
/* Copyright (C) 2026 Ejudge fork contributors.
 * Modified by Artem Mirijanyan.
 * Distributed under the GNU GPL, version 2 or any later version. */
#include "ejudge/config.h"
#include "ejudge/totp_html.h"
#include "ejudge/totp.h"
#include "ejudge/userlist_proto.h"
#include "ejudge/misctext.h"
#include "ejudge/base64.h"
#include "ejudge/xalloc.h"
#include <ctype.h>
#include <stdlib.h>
#include <string.h>
#if CONF_HAS_LIBINTL - 0 == 1
#include <libintl.h>
#define _(x) gettext(x)
#else
#define _(x) x
#endif
#define ARMOR(s) html_armor_buf(&ab, (const unsigned char *) (s))

int
totp_parse_challenge(const unsigned char *text, unsigned char output[32])
{
  memset(output, 0, 32);
  if (!text || strlen((const char *) text) != 64) return -1;
  for (int i = 0; i < 64; ++i) {
    int value = text[i] >= '0' && text[i] <= '9' ? text[i] - '0'
      : text[i] >= 'a' && text[i] <= 'f' ? text[i] - 'a' + 10 : -1;
    if (value < 0) { memset(output, 0, 32); return -1; }
    output[i / 2] |= value << (i % 2 ? 0 : 4);
  }
  return 0;
}

int
totp_check_origin(int ssl, const unsigned char *method, const unsigned char *host,
                   const unsigned char *origin, const unsigned char *site)
{
  if (!method || strcmp((const char *) method, "POST") || !host || !*host) return 0;
  for (const unsigned char *p = host; *p; ++p) {
    if (!isalnum(*p) && !strchr(".-:[]", *p)) return 0;
  }
  if (origin) {
    char expected[512];
    int size = snprintf(expected, sizeof(expected), "%s://%s", ssl ? "https" : "http", host);
    return size > 0 && size < sizeof(expected) && !strcasecmp((const char *) origin, expected);
  }
  return site && !strcmp((const char *) site, "same-origin");
}

void
totp_write_headers_with_logo(FILE *out, int ssl, ej_cookie_t client_key,
                             const unsigned char *logo_url)
{
  char logo_origin[512] = {};
  const unsigned char *host = NULL;
  const char *scheme = NULL;
  if (logo_url && !strncmp((const char *) logo_url, "https://", 8)) {
    scheme = "https://"; host = logo_url + 8;
  } else if (logo_url && !strncmp((const char *) logo_url, "http://", 7)) {
    scheme = "http://"; host = logo_url + 7;
  } else if (logo_url && !strncmp((const char *) logo_url, "//", 2)) {
    scheme = ssl ? "https://" : "http://"; host = logo_url + 2;
  }
  if (host) {
    size_t length = strcspn((const char *) host, "/?#");
    size_t valid = strspn((const char *) host,
      "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789.-:[]");
    if (length > 0 && length <= valid && strlen(scheme) + length < sizeof(logo_origin))
      snprintf(logo_origin, sizeof(logo_origin), "%s%.*s", scheme, (int) length, host);
  }
  /* no-referrer makes browsers serialize the Origin of this navigation as
   * null. Preserve same-origin form verification without leaking referrers
   * to other origins. Secrets and codes are never placed in the URL. */
  fprintf(out, "Cache-Control: no-store\nReferrer-Policy: same-origin\nX-Frame-Options: DENY\n"
          "Content-Security-Policy: default-src 'none'; style-src 'self'; img-src 'self' data:%s%s; "
          "form-action 'self'; base-uri 'none'; frame-ancestors 'none'\n"
          "Set-Cookie: EJSID=%016llx; Path=/; HttpOnly; SameSite=Strict%s\n",
          logo_origin[0] ? " " : "", logo_origin, client_key, ssl ? "; Secure" : "");
}

void
totp_write_headers(FILE *out, int ssl, ej_cookie_t client_key)
{
  totp_write_headers_with_logo(out, ssl, client_key, NULL);
}

void
totp_write_form(FILE *out, const struct userlist_pk_totp_challenge *challenge,
                const unsigned char *action, int error,
                void (*write_fields)(FILE *, void *), void *data)
{
  struct html_armor_buffer ab = HTML_ARMOR_INITIALIZER;
  unsigned char token[65];
  static const unsigned char hex[] = "0123456789abcdef";
  for (int i = 0; i < sizeof(challenge->challenge); ++i) {
    token[i * 2] = hex[challenge->challenge[i] >> 4];
    token[i * 2 + 1] = hex[challenge->challenge[i] & 15];
  }
  token[64] = 0;
  if (error) fprintf(out, "<p class=\"error\">%s</p>\n", ARMOR(userlist_strerror(error)));
  if (challenge->enroll) {
    fprintf(out, "<p>%s</p>\n", _("Add this account to Google Authenticator, then enter its six-digit code."));
#if CONF_ENABLE_TOTP_QR - 0 == 1
    unsigned char label[1024], uri[1280];
    url_armor_string(label, sizeof(label), (const unsigned char *) challenge->login);
    snprintf(uri, sizeof(uri), "otpauth://totp/Ejudge%%3A%s?secret=%s&issuer=Ejudge&algorithm=SHA1&digits=6&period=30",
             label, challenge->secret);
    unsigned char *svg = totp_make_qr(uri);
    if (svg) {
      size_t size = strlen((const char *) svg);
      char *encoded = xmalloc(size * 2 + 64);
      int length = base64_encode((const char *) svg, size, encoded);
      encoded[length] = 0;
      fprintf(out, "<p><img class=\"totp-qr\" src=\"data:image/svg+xml;base64,%s\" "
              "width=\"256\" height=\"256\" alt=\"QR code\"/></p>\n", encoded);
      memset(encoded, 0, size * 2 + 64);
      xfree(encoded);
      free(svg);
    }
    memset(uri, 0, sizeof(uri));
#endif
    fprintf(out, "<p>%s: <code>%s</code></p>\n", _("Manual setup key"), ARMOR(challenge->secret));
  }
  fprintf(out, "<form method=\"post\" action=\"%s\">\n", ARMOR(action));
  fprintf(out, "<input type=\"hidden\" name=\"totp_challenge\" value=\"%s\"/>\n", token);
  if (write_fields) write_fields(out, data);
  fprintf(out, "<table class=\"b0\"><tr><td class=\"b0\"><label for=\"totp-code\">%s:</label></td>"
          "<td class=\"b0\"><input id=\"totp-code\" name=\"totp_code\" inputmode=\"numeric\" pattern=\"[0-9]{6}\" "
          "minlength=\"6\" maxlength=\"6\" size=\"8\" autocomplete=\"one-time-code\" required=\"required\" autofocus=\"autofocus\"/>"
          "</td></tr><tr><td class=\"b0\" colspan=\"2\"><input type=\"submit\" value=\"%s\"/>"
          "</td></tr></table></form>\n",
          _("Authenticator code"), _("Continue"));
  fprintf(out, "<p>%s</p>\n", _("This step expires after three minutes. Contact an administrator if you lose your authenticator."));
  html_armor_free(&ab);
}
