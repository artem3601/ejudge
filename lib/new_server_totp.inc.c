/* -*- mode: c -*- */
/* Copyright (C) 2026 Ejudge fork contributors.
 * Modified by Artem Mirijanyan.
 * Distributed under the GNU GPL, version 2 or any later version. */

#include "ejudge/totp.h"
#include "ejudge/totp_html.h"

int
ns_totp_set_passwd(struct http_request_info *phr, int command,
                    const unsigned char *old_password, const unsigned char *new_password)
{
  if (phr->config->totp_key_dir || phr->config->require_admin_totp) {
    const unsigned char *code = NULL;
    if (phr->token_mode
        || !totp_check_origin(phr->ssl_flag, hr_getenv(phr, "REQUEST_METHOD"),
                              hr_getenv(phr, "HTTP_HOST"), hr_getenv(phr, "HTTP_ORIGIN"),
                              hr_getenv(phr, "HTTP_SEC_FETCH_SITE"))
        || hr_cgi_param(phr, "totp_code", &code) < 0) return -ULS_ERR_NO_PERMS;
    return userlist_clnt_set_passwd_authenticated(ul_conn, command, phr->user_id,
      phr->contest_id, 0, old_password, new_password, NULL, &phr->ip, phr->ssl_flag,
      phr->session_id, phr->client_key, code);
  }
  return userlist_clnt_set_passwd(ul_conn, command, phr->user_id, phr->contest_id,
                                  0, old_password, new_password, NULL);
}

static int
ns_totp_same_origin_post(struct http_request_info *phr)
{
  return totp_check_origin(phr->ssl_flag, hr_getenv(phr, "REQUEST_METHOD"),
    hr_getenv(phr, "HTTP_HOST"), hr_getenv(phr, "HTTP_ORIGIN"), hr_getenv(phr, "HTTP_SEC_FETCH_SITE"));
}

static void
ns_totp_form_fields(FILE *out, void *data)
{
  struct http_request_info *phr = data;
  struct html_armor_buffer ab = HTML_ARMOR_INITIALIZER;
  fprintf(out, "<input type=\"hidden\" name=\"contest_id\" value=\"%d\"/>"
          "<input type=\"hidden\" name=\"locale_id\" value=\"%d\"/>"
          "<input type=\"hidden\" name=\"role\" value=\"%d\"/>"
          "<input type=\"hidden\" name=\"action\" value=\"%d\"/>\n",
          phr->contest_id, phr->locale_id, phr->role, NEW_SRV_ACTION_MAIN_PAGE);
  const unsigned char *prob_name = NULL;
  hr_cgi_param(phr, "prob_name", &prob_name);
  if (prob_name && strlen((const char *) prob_name) < 1024)
    fprintf(out, "<input type=\"hidden\" name=\"prob_name\" value=\"%s\"/>\n", ARMOR(prob_name));
  html_armor_free(&ab);
}

static void
ns_totp_page(FILE *out, struct http_request_info *phr,
             const struct userlist_pk_totp_challenge *challenge, int error)
{
  phr->session_id = 0;
  phr->client_key = challenge->client_key;
  l10n_setlocale(phr->locale_id);
  const struct contest_desc *cnts = NULL;
  if (phr->contest_id > 0) contests_get(phr->contest_id, &cnts);
  const unsigned char *logo_url = ns_get_contest_logo_url(cnts);
  totp_write_headers_with_logo(out, phr->ssl_flag, challenge->client_key, logo_url);
  /* Use the same containers and styles as unpriv_simple_header.csp. No
   * authenticated navigation is rendered during the intermediate step. */
  static const unsigned char header[] =
    "<!DOCTYPE html><html><head><meta charset=\"%C\"/>\n"
    "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\"/>\n"
    "<link rel=\"stylesheet\" href=\"" CONF_STYLE_PREFIX "unpriv.css\"/>\n"
    "<link rel=\"stylesheet\" href=\"" CONF_STYLE_PREFIX "unpriv3.css\"/>\n"
    "<title>%H</title></head><body class=\"totp-page\">"
    "<div id=\"main-cont\"><div id=\"container\"><div id=\"l12-col\">"
    "\n";
  static const unsigned char footer[] =
    "</div><div id=\"footer\">%R</div></div></div></body></html>\n";
  ns_header(out, header, NULL, NULL, NULL, NULL, phr->locale_id, NULL, 0,
            "%s", _("Two-factor authentication"));
  struct html_armor_buffer ab = HTML_ARMOR_INITIALIZER;
  unsigned char main_url[2048];
  snprintf(main_url, sizeof(main_url), "%s?contest_id=%d&locale_id=%d&role=%d",
           phr->self_url, phr->contest_id, phr->locale_id, phr->role);
  fprintf(out, "<div class=\"totp-logo\"><img src=\"%s\" alt=\"logo\"/></div>", ARMOR(logo_url));
  fprintf(out, "<div id=\"l12\"><div class=\"main_phrase\">%s</div>"
          "<div class=\"user_actions totp-nav\">", _("Two-factor authentication"));
  fprintf(out, "<a class=\"menu\" href=\"%s\">", ARMOR(main_url));
  fprintf(out, "%s</a></div></div></div><div class=\"l14\">\n", _("Main"));
  html_armor_free(&ab);
  totp_write_form(out, challenge, phr->self_url, error, ns_totp_form_fields, phr);
  ns_footer(out, footer, NULL, phr->locale_id);
  l10n_resetlocale();
}

static void
ns_totp_copy_login(struct http_request_info *phr, const struct UserlistGetCookieResult *login)
{
  const struct userlist_pk_login_ok *data = login->data;
  xfree(phr->login);
  xfree(phr->name);
  phr->login = xstrdup(login->login);
  phr->name = xstrdup(login->name);
  phr->user_id = data->user_id;
  phr->session_id = data->cookie;
  phr->client_key = data->client_key;
  phr->contest_id = data->contest_id;
  phr->locale_id = data->locale_id;
  phr->priv_level = data->priv_level;
  phr->role = data->role;
  phr->reg_status = data->reg_status;
  phr->reg_flags = data->reg_flags;
}

/* Returns 1 when a challenge page has consumed this HTTP request. */
int
ns_totp_password_login(FILE *out, struct http_request_info *phr, int command,
                       const unsigned char *login_name, const unsigned char *password,
                       int *p_result)
{
  struct userlist_pk_do_login context = {
    .request_id = command, .origin_ip = phr->ip, .ssl = phr->ssl_flag,
    .client_key = phr->client_key, .contest_id = phr->contest_id,
    .locale_id = phr->locale_id, .role = phr->role,
  };
  struct userlist_pk_totp_challenge challenge;
  struct UserlistGetCookieResult login = {};
  int result = userlist_clnt_totp_login(ul_conn, 0, &context, login_name, password, &challenge, &login);
  *p_result = result;
  if (result == ULS_TOTP_CHALLENGE) {
    if (!ns_totp_same_origin_post(phr)) {
      error_page(out, phr, phr->role > 0, NEW_SRV_ERR_PERMISSION_DENIED);
    } else {
      ns_totp_page(out, phr, &challenge, 0);
    }
    volatile unsigned char *p = (unsigned char *) &challenge;
    for (size_t i = 0; i < sizeof(challenge); ++i) p[i] = 0;
    return 1;
  }
  if (result == ULS_LOGIN_COOKIE || result == ULS_LOGIN_OK) {
    ns_totp_copy_login(phr, &login);
    /* Legacy password replies do not include role and consistently do not
     * return locale; retain the values used by the existing HTTP handler. */
    phr->role = context.role;
    phr->locale_id = context.locale_id;
  }
  xfree(login.data);
  return 0;
}

/* A submitted challenge is consumed here before parsing password parameters.
 * All session context comes back from ej-users, never from hidden form fields. */
int
ns_totp_finish_login(FILE *out, struct http_request_info *phr, int priv_mode, int redirect)
{
  const unsigned char *token = NULL, *code = NULL;
  int present = hr_cgi_param(phr, "totp_challenge", &token);
  if (!present) return 0;
  if (present < 0 || !token || strlen((const char *) token) != 64
      || !ns_totp_same_origin_post(phr)
      || hr_cgi_param(phr, "totp_code", &code) <= 0 || !code || strlen((const char *) code) != 6) {
    error_page(out, phr, priv_mode, NEW_SRV_ERR_PERMISSION_DENIED);
    return 1;
  }
  struct userlist_pk_totp_finish request = {
    .request_id = ULS_TOTP_FINISH, .origin_ip = phr->ip, .ssl = phr->ssl_flag,
    .client_key = phr->client_key,
  };
  if (totp_parse_challenge(token, request.challenge) < 0) {
    error_page(out, phr, priv_mode, NEW_SRV_ERR_PERMISSION_DENIED);
    return 1;
  }
  memcpy(request.code, code, 6);
  if (ns_open_ul_connection(phr->fw_state) < 0) {
    error_page(out, phr, priv_mode, NEW_SRV_ERR_USERLIST_SERVER_DOWN);
    return 1;
  }
  struct UserlistGetCookieResult login = {};
  int result = userlist_clnt_totp_finish(ul_conn, &request, &login);
  memset(request.code, 0, sizeof(request.code));
  if (result == ULS_LOGIN_COOKIE || result == ULS_LOGIN_OK) {
    ns_totp_copy_login(phr, &login);
    if (!redirect) { xfree(login.data); return 2; }
    const unsigned char *prob_name = NULL;
    hr_cgi_param(phr, "prob_name", &prob_name);
    unsigned char encoded[4096], extra[4160];
    int action = NEW_SRV_ACTION_MAIN_PAGE;
    strcpy(extra, "lt=1");
    if (!priv_mode && prob_name && *prob_name && strlen((const char *) prob_name) < 1024) {
      url_armor_string(encoded, sizeof(encoded), prob_name);
      snprintf(extra, sizeof(extra), "lt=1&prob_name=%s", encoded);
      action = NEW_SRV_ACTION_VIEW_PROBLEM_SUBMIT;
    }
    ns_refresh_page(out, phr, action, extra);
  } else if (result == -ULS_ERR_TOTP_INVALID) {
    struct userlist_pk_totp_challenge retry = { .client_key = phr->client_key };
    memcpy(retry.challenge, request.challenge, sizeof(retry.challenge));
    ns_totp_page(out, phr, &retry, -result);
  } else {
    fprintf(phr->log_f, "%s", userlist_strerror(result < 0 ? -result : ULS_ERR_PROTOCOL));
    error_page(out, phr, priv_mode, NEW_SRV_ERR_PERMISSION_DENIED);
  }
  xfree(login.data);
  return 1;
}

static int
ns_totp_finish_page(FILE *out, struct http_request_info *phr, int priv_mode)
{
  return ns_totp_finish_login(out, phr, priv_mode, 1);
}

void
ns_totp_enroll_page(FILE *out, struct http_request_info *phr)
{
  const unsigned char *password = NULL;
  if (phr->token_mode || !ns_totp_same_origin_post(phr)
      || hr_cgi_param(phr, "totp_password", &password) <= 0 || !password
      || !ejudge_config->totp_key_dir) {
    error_page(out, phr, phr->role > 0, NEW_SRV_ERR_PERMISSION_DENIED);
    return;
  }
  if (ns_open_ul_connection(phr->fw_state) < 0) {
    error_page(out, phr, phr->role > 0, NEW_SRV_ERR_USERLIST_SERVER_DOWN);
    return;
  }
  struct userlist_pk_totp_challenge challenge;
  int result = userlist_clnt_totp_enroll(ul_conn, &phr->ip, phr->ssl_flag,
    phr->session_id, phr->client_key, password, &challenge);
  if (result == ULS_TOTP_CHALLENGE) {
    ns_totp_page(out, phr, &challenge, 0);
  } else {
    fprintf(phr->log_f, "%s", userlist_strerror(result < 0 ? -result : ULS_ERR_PROTOCOL));
    error_page(out, phr, phr->role > 0, NEW_SRV_ERR_PERMISSION_DENIED);
  }
  volatile unsigned char *p = (unsigned char *) &challenge;
  for (size_t i = 0; i < sizeof(challenge); ++i) p[i] = 0;
}
