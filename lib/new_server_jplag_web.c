/* -*- mode: c -*- */
/* Copyright (C) 2026 Ejudge fork contributors. */
/* Modified by Artem Mirijanyan. */
/* Distributed under the GNU GPL, version 2 or any later version. */

#include "ejudge/config.h"
#include "ejudge/jplag.h"
#include "ejudge/new-server.h"
#include "ejudge/new_server_proto.h"
#include "ejudge/http_request.h"
#include "ejudge/serve_state.h"
#include "ejudge/prepare.h"
#include "ejudge/contests.h"
#include "ejudge/ejudge_cfg.h"
#include "ejudge/runlog.h"
#include "ejudge/userlist.h"
#include "ejudge/opcaps.h"
#include "ejudge/mischtml.h"
#include "ejudge/misctext.h"
#include "ejudge/fileutl.h"
#include "ejudge/totp_html.h"
#include "ejudge/cJSON.h"
#include "ejudge/xalloc.h"
#include "ejudge/teamdb.h"

#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <signal.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#if CONF_HAS_LIBINTL - 0 == 1
#include <libintl.h>
#define _(s) gettext(s)
#else
#define _(s) (s)
#endif

#define U(s) ((const unsigned char *) (s))
#define ARMOR(s) html_armor_buf(&ab, (const unsigned char *) (s))

static const unsigned char *
jplag_display_text(struct html_armor_buffer *ab, const unsigned char *text)
{
  if (!text) text = U("");
  size_t count = 0;
  const char *p = (const char *) text, *match;
  while ((match = strcasestr(p, "jplag"))) { ++count; p = match + 5; }
  if (!count) return html_armor_buf(ab, text);
  unsigned char *display = xmalloc(strlen((const char *) text) + count * 6 + 1);
  unsigned char *out = display;
  p = (const char *) text;
  while ((match = strcasestr(p, "jplag"))) {
    memcpy(out, p, match - p); out += match - p;
    memcpy(out, "Antiplagiat", 11); out += 11;
    p = match + 5;
  }
  strcpy((char *) out, p);
  const unsigned char *result = html_armor_buf(ab, display);
  xfree(display);
  return result;
}

static int
jplag_json_int(cJSON *object, const char *name)
{
  cJSON *value = cJSON_GetObjectItem(object, name);
  return value && value->type == cJSON_Number && value->valueint >= 0
    && value->valuedouble == value->valueint ? value->valueint : -1;
}

static const unsigned char *
jplag_json_string(cJSON *object, const char *name)
{
  cJSON *value = cJSON_GetObjectItem(object, name);
  return value && value->type == cJSON_String && value->valuestring ? U(value->valuestring) : U("");
}

static const char *
jplag_state_label(cJSON *state)
{
  const char *status = (const char *) jplag_json_string(state, "state");
  if (!strcmp(status, "preparing")) return _("Preparing analysis");
  if (!strcmp(status, "queued")) return _("Analysis queued");
  if (!strcmp(status, "running")) return _("Analysis running");
  if (!strcmp(status, "finished")) return _("Analysis finished");
  if (!strcmp(status, "partial")) return _("Completed with group errors");
  if (!strcmp(status, "failed")) return _("Analysis failed");
  if (!strcmp(status, "interrupted")) return _("Analysis interrupted");
  return status;
}

static cJSON *
jplag_recover_state(int fd, cJSON *state)
{
  const unsigned char *status = jplag_json_string(state, "state");
  if ((strcmp((const char *) status, "preparing") && strcmp((const char *) status, "queued")
       && strcmp((const char *) status, "running")) || ns_jplag_owner_alive(state)) return state;
  int lock = jplag_lock_job(fd);
  if (lock < 0) return state;
  cJSON *current = jplag_read_json(fd, U("state.json"));
  if (current) {
    cJSON_Delete(state);
    state = current;
    status = jplag_json_string(state, "state");
    if ((!strcmp((const char *) status, "preparing") || !strcmp((const char *) status, "queued")
         || !strcmp((const char *) status, "running")) && !ns_jplag_owner_alive(state)) {
      cJSON_ReplaceItemInObject(state, "state", cJSON_CreateString("interrupted"));
      cJSON_ReplaceItemInObject(state, "message", cJSON_CreateString("The analysis process stopped before completion"));
      jplag_write_json(fd, U("state.json"), state);
    }
  }
  close(lock);
  return state;
}

static int
jplag_open_request_job(struct http_request_info *phr, serve_state_t cs, const unsigned char **id, cJSON **state)
{
  *state = NULL;
  if (hr_cgi_param(phr, U("job_id"), id) <= 0) return -1;
  int store = jplag_open_store(cs->global->var_dir);
  if (store < 0) return -1;
  int fd = jplag_open_job(store, *id, 0);
  close(store);
  if (fd < 0) return -1;
  *state = jplag_read_json(fd, U("state.json"));
  if (!*state || jplag_json_int(*state, "contest_id") != phr->contest_id
      || strcmp((const char *) jplag_json_string(*state, "job_id"), (const char *) *id)) {
    cJSON_Delete(*state);
    *state = NULL;
    close(fd);
    return -1;
  }
  *state = jplag_recover_state(fd, *state);
  return fd;
}

static void
jplag_form_start(FILE *out, struct http_request_info *phr, int action, const unsigned char *id)
{
  struct html_armor_buffer ab = HTML_ARMOR_INITIALIZER;
  fprintf(out, "<form method=\"post\" enctype=\"multipart/form-data\" action=\"%s\">", ARMOR(phr->self_url));
  fprintf(out, "<input type=\"hidden\" name=\"SID\" value=\"%016llx\"/>"
          "<input type=\"hidden\" name=\"action\" value=\"%d\"/>", phr->session_id, action);
  if (id) fprintf(out, "<input type=\"hidden\" name=\"job_id\" value=\"%s\"/>", ARMOR(id));
  html_armor_free(&ab);
}

static int
jplag_start_request(struct http_request_info *phr, const struct contest_desc *cnts, struct contest_extra *extra)
{
  serve_state_t cs = extra->serve_state;
  unsigned char *problems = xcalloc(cs->max_prob + 1, 1), *languages = xcalloc(cs->max_lang + 1, 1);
  const unsigned char **modules = xcalloc(cs->max_lang + 1, sizeof(modules[0]));
  unsigned char *mask = NULL;
  struct jplag_selection selection = { .problems = problems, .languages = languages, .modules = modules };
  unsigned char expression[8192];
  int result = -NEW_SRV_ERR_INV_PARAM, prob_count = 0, lang_count = 0;
  for (int i = 1; i <= cs->max_prob; ++i) {
    unsigned char name[64];
    int value = 0;
    snprintf((char *) name, sizeof(name), "problem_%d", i);
    if (hr_cgi_param_int_opt(phr, name, &value, 0) < 0 || value < 0 || value > 1) goto cleanup;
    if (value && cs->probs[i]) { problems[i] = 1; ++prob_count; }
  }
  for (int i = 1; i <= cs->max_lang; ++i) {
    unsigned char name[64];
    int value = 0;
    snprintf((char *) name, sizeof(name), "language_%d", i);
    if (hr_cgi_param_int_opt(phr, name, &value, 0) < 0 || value < 0 || value > 1) goto cleanup;
    if (value) {
      if (!cs->langs[i] || cs->langs[i]->binary > 0 || !strcmp((const char *) cs->langs[i]->short_name, "make")
          || !strcmp((const char *) cs->langs[i]->short_name, "make-vg")) goto cleanup;
      modules[i] = jplag_language_name(cs->langs[i]->short_name);
      if (!modules[i]) modules[i] = U("text");
      if (!jplag_module_suffix(modules[i])) goto cleanup;
      languages[i] = 1;
      ++lang_count;
    }
  }
  if (!prob_count || !lang_count
      || hr_cgi_param_int_opt(phr, U("threshold"), &selection.threshold, 70) < 0
      || hr_cgi_param_int_opt(phr, U("best_only"), &selection.best_only, 0) < 0
      || selection.best_only < 0 || selection.best_only > 1
      || hr_cgi_param_int_opt(phr, U("include_hidden"), &selection.include_hidden, 0) < 0
      || selection.include_hidden < 0 || selection.include_hidden > 1) goto cleanup;
  int participant = 0, first = -1, last = -1, status = -1;
  const unsigned char *filter = NULL;
  if (hr_cgi_param_int_opt(phr, U("minimum_tokens"), &selection.minimum_tokens, 0) < 0
      || selection.minimum_tokens < 0 || selection.minimum_tokens > 1000
      || hr_cgi_param_int_opt(phr, U("participant_id"), &participant, 0) < 0 || participant < 0
      || hr_cgi_param_int_opt(phr, U("first_run"), &first, -1) < 0 || first < -1
      || hr_cgi_param_int_opt(phr, U("last_run"), &last, -1) < 0 || last < -1
      || (first >= 0 && last >= 0 && first > last)
      || hr_cgi_param_int_opt(phr, U("run_status"), &status, -1) < 0
      || (status != -1 && !run_is_normal_or_transient_status(status))
      || hr_cgi_param(phr, U("filter_expr"), &filter) < 0
      || (filter && strlen((const char *) filter) > 4096)) goto cleanup;
  if ((filter && *filter) || participant || first >= 0 || last >= 0 || status >= 0) {
    int used = snprintf((char *) expression, sizeof(expression), "(%s)", filter && *filter ? (const char *) filter : "true");
    if (participant) used += snprintf((char *) expression + used, sizeof(expression) - used, " && uid == %d", participant);
    if (first >= 0) used += snprintf((char *) expression + used, sizeof(expression) - used, " && id >= %d", first);
    if (last >= 0) used += snprintf((char *) expression + used, sizeof(expression) - used, " && id <= %d", last);
    if (status >= 0) snprintf((char *) expression + used, sizeof(expression) - used, " && status == %s", run_status_short_str(status));
    selection.filter_expr = expression;
  }
  const unsigned char *ids = NULL;
  if (hr_cgi_param(phr, U("run_ids"), &ids) < 0) goto cleanup;
  if (ids && *ids) {
    if (strlen((const char *) ids) > 65536) goto cleanup;
    int total = run_get_total(cs->runlog_state), count = 0;
    selection.run_mask_size = ((size_t) total + 7) / 8;
    selection.run_mask = mask = xcalloc(selection.run_mask_size, 1);
    const char *p = (const char *) ids;
    while (*p) {
      while (*p && (isspace((unsigned char) *p) || *p == ',')) ++p;
      if (!*p) break;
      if (!isdigit((unsigned char) *p)) goto cleanup;
      errno = 0;
      char *end = NULL;
      long value = strtol(p, &end, 10);
      if (errno || value < 0 || value >= total || (*end && !isspace((unsigned char) *end) && *end != ',')) goto cleanup;
      mask[value / 8] |= 1U << (value % 8);
      p = end;
      ++count;
    }
    if (!count) goto cleanup;
  }
  if (hr_cgi_param_bin(phr, U("base_code"), &selection.base_code, &selection.base_code_size) < 0) goto cleanup;
  unsigned char id[27];
  result = ns_jplag_enqueue(phr, cnts, extra, &selection, id);
  if (!result) {
    snprintf((char *) phr->next_extra, sizeof(phr->next_extra), "job_id=%s", id);
    result = NEW_SRV_ACTION_JPLAG_PAGE;
  }
cleanup:
  xfree(problems);
  xfree(languages);
  xfree(modules);
  xfree(mask);
  return result;
}

static int
jplag_report_metadata(FILE *out, struct http_request_info *phr, serve_state_t cs, int job_fd, int group)
{
  cJSON *plan = jplag_read_json(job_fd, U("plan.json"));
  cJSON *groups = plan ? cJSON_GetObjectItem(plan, "groups") : NULL;
  cJSON *selected = groups ? cJSON_GetArrayItem(groups, group) : NULL;
  if (!selected) { cJSON_Delete(plan); return -NEW_SRV_ERR_OPERATION_FAILED; }
  int problem = jplag_json_int(selected, "problem_id");
  cJSON *metadata = cJSON_CreateObject(), *runs = cJSON_CreateArray();
  cJSON_AddNumberToObject(metadata, "contest_id", phr->contest_id);
  cJSON_AddNumberToObject(metadata, "locale_id", phr->locale_id);
  cJSON_AddNumberToObject(metadata, "problem_id", problem);
  cJSON_AddStringToObject(metadata, "problem", problem > 0 && problem <= cs->max_prob && cs->probs[problem]
                          ? (const char *) cs->probs[problem]->short_name : "");
  cJSON_AddItemToObject(metadata, "runs", runs);
  cJSON *sources = cJSON_GetObjectItem(selected, "runs");
  for (cJSON *source = sources ? sources->child : NULL; source; source = source->next) {
    int run_id = jplag_json_int(source, "run_id"), user_id = jplag_json_int(source, "user_id");
    int lang_id = jplag_json_int(source, "lang_id");
    if (run_id < 0 || user_id <= 0) continue;
    unsigned char name[32], link[4096];
    if (jplag_submission_name(name, sizeof(name), run_id) < 0) continue;
    cJSON *item = cJSON_CreateObject();
    cJSON_AddItemToArray(runs, item);
    cJSON_AddStringToObject(item, "submission_id", (const char *) name);
    cJSON_AddNumberToObject(item, "run_id", run_id);
    cJSON_AddNumberToObject(item, "user_id", user_id);
    const unsigned char *login = teamdb_get_login(cs->teamdb_state, user_id);
    const unsigned char *user_name = teamdb_get_name(cs->teamdb_state, user_id);
    cJSON_AddStringToObject(item, "login", login ? (const char *) login : "");
    cJSON_AddStringToObject(item, "user_name", user_name ? (const char *) user_name : "");
    cJSON_AddStringToObject(item, "language", lang_id > 0 && lang_id <= cs->max_lang && cs->langs[lang_id]
                            ? (const char *) (cs->langs[lang_id]->long_name ? cs->langs[lang_id]->long_name : cs->langs[lang_id]->short_name) : "");
    cJSON_AddStringToObject(item, "status", run_status_short_str(jplag_json_int(source, "status")));
    cJSON_AddNumberToObject(item, "score", jplag_json_int(source, "score"));
    ns_url_unescaped(link, sizeof(link), phr, NEW_SRV_ACTION_VIEW_SOURCE, "run_id=%d", run_id);
    cJSON_AddStringToObject(item, "source_url", (const char *) link);
  }
  unsigned char *text = (unsigned char *) cJSON_PrintUnformatted(metadata);
  cJSON_Delete(metadata);
  cJSON_Delete(plan);
  if (!text) return -NEW_SRV_ERR_OPERATION_FAILED;
  fprintf(out, "Content-Type: application/json; charset=utf-8\nCache-Control: no-store\n"
          "X-Content-Type-Options: nosniff\n\n%s", text);
  free(text);
  return -1;
}

static int
jplag_report_request(FILE *out, struct http_request_info *phr, int job_fd, cJSON *state)
{
  int group;
  if (hr_cgi_param_int_opt(phr, U("group"), &group, -1) < 0 || group < 0) return -NEW_SRV_ERR_INV_PARAM;
  cJSON *reports = cJSON_GetObjectItem(state, "reports");
  int found = 0;
  for (cJSON *report = reports ? reports->child : NULL; report; report = report->next)
    if (jplag_json_int(report, "group") == group) found = 1;
  if (!found) return -NEW_SRV_ERR_INV_PARAM;
  int metadata = 0;
  if (hr_cgi_param_int_opt(phr, U("metadata"), &metadata, 0) < 0 || metadata < 0 || metadata > 1) return -NEW_SRV_ERR_INV_PARAM;
  if (metadata) return jplag_report_metadata(out, phr, phr->extra->serve_state, job_fd, group);
  unsigned char name[64];
  snprintf((char *) name, sizeof(name), "work_%d", group);
  int directory = openat(job_fd, (const char *) name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
  if (directory < 0) return -NEW_SRV_ERR_OPERATION_FAILED;
  int fd = openat(directory, "report.jplag", O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK);
  close(directory);
  if (fd < 0) return -NEW_SRV_ERR_OPERATION_FAILED;
  struct stat stb;
  struct jplag_limits limits;
  if (fstat(fd, &stb) < 0 || !S_ISREG(stb.st_mode) || stb.st_size <= 0
      || (jplag_get_limits(phr->config, &limits) == 0 && (unsigned long long) stb.st_size > limits.report_size)) {
    close(fd);
    return -NEW_SRV_ERR_OPERATION_FAILED;
  }
  fprintf(out, "Content-Type: application/zip\nCache-Control: no-store\n"
          "X-Content-Type-Options: nosniff\nContent-Disposition: inline; filename=\"report.jplag\"\n\n");
  unsigned char buf[16384];
  ssize_t count;
  while ((count = read(fd, buf, sizeof(buf))) != 0) {
    if (count < 0 && errno == EINTR) continue;
    if (count < 0 || fwrite(buf, 1, count, out) != (size_t) count) break;
  }
  close(fd);
  return -1;
}

static int
jplag_review_request(struct http_request_info *phr, int job_fd)
{
  int first, second, reviewed;
  if (hr_cgi_param_int_opt(phr, U("first_run"), &first, -1) < 0 || first < 0
      || hr_cgi_param_int_opt(phr, U("second_run"), &second, -1) < 0 || second < 0 || first == second
      || hr_cgi_param_int_opt(phr, U("reviewed"), &reviewed, 0) < 0 || reviewed < 0 || reviewed > 1) return -NEW_SRV_ERR_INV_PARAM;
  if (first > second) { int value = first; first = second; second = value; }
  const unsigned char *comment = NULL;
  if (hr_cgi_param(phr, U("comment"), &comment) < 0 || (comment && strlen((const char *) comment) > 4096)) return -NEW_SRV_ERR_INV_PARAM;
  cJSON *plan = jplag_read_json(job_fd, U("plan.json"));
  if (!plan) return -NEW_SRV_ERR_OPERATION_FAILED;
  cJSON *groups = cJSON_GetObjectItem(plan, "groups");
  int valid = 0;
  for (cJSON *group = groups ? groups->child : NULL; group; group = group->next) {
    cJSON *runs = cJSON_GetObjectItem(group, "runs");
    int first_user = 0, second_user = 0;
    for (cJSON *run = runs ? runs->child : NULL; run; run = run->next) {
      int id = jplag_json_int(run, "run_id");
      if (id == first) first_user = jplag_json_int(run, "user_id");
      if (id == second) second_user = jplag_json_int(run, "user_id");
    }
    if (first_user > 0 && second_user > 0 && first_user != second_user) valid = 1;
  }
  cJSON_Delete(plan);
  if (!valid) return -NEW_SRV_ERR_INV_PARAM;
  int lock = jplag_lock_job(job_fd);
  if (lock < 0) return -NEW_SRV_ERR_TRY_AGAIN;
  cJSON *reviews = jplag_read_json(job_fd, U("reviews.json"));
  if (!reviews && errno != ENOENT) { close(lock); return -NEW_SRV_ERR_OPERATION_FAILED; }
  if (!reviews) {
    reviews = cJSON_CreateObject();
    cJSON_AddItemToObject(reviews, "pairs", cJSON_CreateArray());
  }
  cJSON *pairs = cJSON_GetObjectItem(reviews, "pairs");
  if (!pairs || pairs->type != cJSON_Array) { cJSON_Delete(reviews); close(lock); return -NEW_SRV_ERR_OPERATION_FAILED; }
  int index = 0;
  for (cJSON *pair = pairs->child; pair; pair = pair->next, ++index) {
    if (jplag_json_int(pair, "first_run") == first && jplag_json_int(pair, "second_run") == second) break;
  }
  if (index < cJSON_GetArraySize(pairs)) cJSON_DeleteItemFromArray(pairs, index);
  if (reviewed) {
    cJSON *pair = cJSON_CreateObject();
    cJSON_AddNumberToObject(pair, "first_run", first);
    cJSON_AddNumberToObject(pair, "second_run", second);
    cJSON_AddNumberToObject(pair, "reviewer", phr->user_id);
    cJSON_AddNumberToObject(pair, "time", time(NULL));
    cJSON_AddStringToObject(pair, "comment", comment ? (const char *) comment : "");
    cJSON_AddItemToArray(pairs, pair);
  }
  int result = jplag_write_json(job_fd, U("reviews.json"), reviews);
  cJSON_Delete(reviews);
  close(lock);
  return result < 0 ? -NEW_SRV_ERR_OPERATION_FAILED : NEW_SRV_ACTION_JPLAG_PAGE;
}

int
ns_priv_jplag_operation(FILE *out, FILE *log_f, struct http_request_info *phr,
                        const struct contest_desc *cnts, struct contest_extra *extra)
{
  if (phr->role != USER_ROLE_ADMIN || opcaps_check(phr->caps, OPCAP_DUMP_RUNS) < 0) return -NEW_SRV_ERR_PERMISSION_DENIED;
  if (phr->action != NEW_SRV_ACTION_JPLAG_REPORT
      && !totp_check_origin(phr->ssl_flag, hr_getenv(phr, U("REQUEST_METHOD")),
                            hr_getenv(phr, U("HTTP_HOST")), hr_getenv(phr, U("HTTP_ORIGIN")),
                            hr_getenv(phr, U("HTTP_SEC_FETCH_SITE")))) return -NEW_SRV_ERR_PERMISSION_DENIED;
  if (phr->action == NEW_SRV_ACTION_JPLAG_START) return jplag_start_request(phr, cnts, extra);
  const unsigned char *id = NULL;
  cJSON *state = NULL;
  int fd = jplag_open_request_job(phr, extra->serve_state, &id, &state);
  if (fd < 0) return -NEW_SRV_ERR_INV_PARAM;
  int result = -NEW_SRV_ERR_INV_PARAM;
  if (phr->action == NEW_SRV_ACTION_JPLAG_REPORT) result = jplag_report_request(out, phr, fd, state);
  else if (phr->action == NEW_SRV_ACTION_JPLAG_REVIEW) {
    result = jplag_review_request(phr, fd);
    snprintf((char *) phr->next_extra, sizeof(phr->next_extra), "job_id=%s", id);
  } else if (phr->action == NEW_SRV_ACTION_JPLAG_DELETE) {
    const unsigned char *status = jplag_json_string(state, "state");
    if (!strcmp((const char *) status, "finished") || !strcmp((const char *) status, "partial") || !strcmp((const char *) status, "failed")
        || !strcmp((const char *) status, "interrupted")) {
      int lock = jplag_lock_job(fd);
      if (lock >= 0) {
        unsigned char path[PATH_MAX];
        int length = snprintf((char *) path, sizeof(path), "%s/jplag/%s", extra->serve_state->global->var_dir, id);
        if (length > 0 && length < sizeof(path) && remove_directory_recursively(path, 0) == 0) result = NEW_SRV_ACTION_JPLAG_PAGE;
        close(lock);
      }
    }
  }
  close(fd);
  cJSON_Delete(state);
  (void) log_f;
  return result;
}

static int
jplag_history_compare(const void *p1, const void *p2)
{
  return -strcmp(*(char * const *) p1, *(char * const *) p2);
}

static void
jplag_render_history(FILE *out, struct http_request_info *phr, serve_state_t cs)
{
  int store = jplag_open_store(cs->global->var_dir);
  if (store < 0) return;
  DIR *directory = fdopendir(dup(store));
  if (!directory) { close(store); return; }
  char **names = NULL;
  int count = 0, allocated = 0, offset = 0;
  hr_cgi_param_int_opt(phr, U("offset"), &offset, 0);
  if (offset < 0) offset = 0;
  struct dirent *entry;
  while ((entry = readdir(directory))) {
    if (strlen(entry->d_name) != 26) continue;
    if (count == allocated) { allocated = allocated ? allocated * 2 : 32; names = xrealloc(names, allocated * sizeof(names[0])); }
    names[count++] = xstrdup(entry->d_name);
  }
  closedir(directory);
  qsort(names, count, sizeof(names[0]), jplag_history_compare);
  fprintf(out, "<h2>%s</h2><div style=\"overflow-x:auto\"><table class=\"table\"><tr><th>ID</th><th>%s</th><th>%s</th><th>%s</th></tr>",
          _("Analysis history"), _("Date"), _("User"), _("Status"));
  struct html_armor_buffer ab = HTML_ARMOR_INITIALIZER;
  unsigned char link[2048];
  for (int i = offset; i < count && i - offset < 50; ++i) {
    int fd = jplag_open_job(store, U(names[i]), 0);
    if (fd < 0) continue;
    cJSON *state = jplag_read_json(fd, U("state.json"));
    if (state) state = jplag_recover_state(fd, state);
    close(fd);
    if (!state || jplag_json_int(state, "contest_id") != phr->contest_id) { cJSON_Delete(state); continue; }
    cJSON *created = cJSON_GetObjectItem(state, "created");
    time_t stamp = created && created->type == cJSON_Number ? created->valuedouble : 0;
    struct tm tm;
    char date[64] = "";
    if (localtime_r(&stamp, &tm)) strftime(date, sizeof(date), "%Y-%m-%d %H:%M:%S", &tm);
    fprintf(out, "<tr><td>%s%s</a></td><td>%s</td><td>%d</td><td>%s</td></tr>",
            ns_aref(link, sizeof(link), phr, NEW_SRV_ACTION_JPLAG_PAGE, "job_id=%s", names[i]),
            names[i], date, jplag_json_int(state, "user_id"), ARMOR(jplag_state_label(state)));
    cJSON_Delete(state);
  }
  fprintf(out, "</table></div>");
  if (offset > 0) fprintf(out, "%s%s</a> ", ns_aref(link, sizeof(link), phr, NEW_SRV_ACTION_JPLAG_PAGE, "offset=%d", offset > 50 ? offset - 50 : 0), _("Previous"));
  if (offset < count - 50) fprintf(out, "%s%s</a>", ns_aref(link, sizeof(link), phr, NEW_SRV_ACTION_JPLAG_PAGE, "offset=%d", offset + 50), _("Next"));
  for (int i = 0; i < count; ++i) xfree(names[i]);
  xfree(names);
  html_armor_free(&ab);
  close(store);
}


static void
jplag_render_diagnostics(FILE *out, int fd, int group, cJSON *state)
{
  const unsigned char *status = jplag_json_string(state, "state");
  if (strcmp((const char *) status, "failed") && strcmp((const char *) status, "partial")) return;
  cJSON *reports = cJSON_GetObjectItem(state, "reports");
  for (cJSON *report = reports ? reports->child : NULL; report; report = report->next)
    if (jplag_json_int(report, "group") == group) return;
  unsigned char diagnostic[8192];
  int have_log = jplag_read_log_tail(fd, group, 0, diagnostic, sizeof(diagnostic)) > 0;
  if (have_log && strstr((const char *) diagnostic, "below the minimum match length")) {
    fprintf(out, "<p class=\"jplag-warning\">%s</p>", _("The programs are shorter than the minimum token count. Try 5 tokens for short solutions, or narrow the selection. Lower values can produce more accidental matches."));
  } else {
    fprintf(out, "<p class=\"jplag-warning\">%s</p>", _("This group could not be analyzed. Other completed reports remain available."));
  }
  struct html_armor_buffer ab = HTML_ARMOR_INITIALIZER;
  if (have_log) fprintf(out, "<details><summary>%s</summary><pre class=\"jplag-diagnostic\">%s</pre></details>", _("Antiplagiat diagnostics"), jplag_display_text(&ab, diagnostic));
  if (jplag_read_log_tail(fd, group, 1, diagnostic, sizeof(diagnostic)) > 0)
    fprintf(out, "<details><summary>%s</summary><pre class=\"jplag-diagnostic\">%s</pre></details>", _("Worker diagnostics"), jplag_display_text(&ab, diagnostic));
  html_armor_free(&ab);
}

static cJSON *
jplag_find_run(cJSON *groups, int run_id)
{
  for (cJSON *group = groups ? groups->child : NULL; group; group = group->next) {
    cJSON *runs = cJSON_GetObjectItem(group, "runs");
    for (cJSON *run = runs ? runs->child : NULL; run; run = run->next)
      if (jplag_json_int(run, "run_id") == run_id) return run;
  }
  return NULL;
}

static void
jplag_render_run_label(FILE *out, serve_state_t cs, cJSON *run, int run_id)
{
  struct html_armor_buffer ab = HTML_ARMOR_INITIALIZER;
  fprintf(out, "#%d", run_id);
  if (run) {
    int user_id = jplag_json_int(run, "user_id");
    const unsigned char *login = teamdb_get_login(cs->teamdb_state, user_id);
    if (login) fprintf(out, " — %s", ARMOR(login));
    fprintf(out, " (UID %d)", user_id);
  }
  html_armor_free(&ab);
}

static void jplag_render_group_title(FILE *out, serve_state_t cs, cJSON *group);

static void
jplag_render_review_select(FILE *out, serve_state_t cs, cJSON *groups, const char *name, const char *title)
{
  struct html_armor_buffer ab = HTML_ARMOR_INITIALIZER;
  fprintf(out, "<p><label>%s <select name=\"%s\" required=\"required\"><option value=\"\"></option>", title, name);
  int index = 0;
  for (cJSON *group = groups ? groups->child : NULL; group; group = group->next, ++index) {
    cJSON *runs = cJSON_GetObjectItem(group, "runs");
    for (cJSON *run = runs ? runs->child : NULL; run; run = run->next) {
      int run_id = jplag_json_int(run, "run_id");
      fprintf(out, "<option value=\"%d\" data-group=\"%d\" data-user-id=\"%d\">", run_id, index, jplag_json_int(run, "user_id"));
      jplag_render_run_label(out, cs, run, run_id);
      fprintf(out, " — ");
      jplag_render_group_title(out, cs, group);
      fprintf(out, " — %s</option>", ARMOR(run_status_short_str(jplag_json_int(run, "status"))));
    }
  }
  fprintf(out, "</select></label></p>");
  html_armor_free(&ab);
}

static void
jplag_render_group_title(FILE *out, serve_state_t cs, cJSON *group)
{
  struct html_armor_buffer ab = HTML_ARMOR_INITIALIZER;
  int problem = jplag_json_int(group, "problem_id"), compiler = jplag_json_int(group, "source_lang_id");
  fprintf(out, "%s ", _("Problem"));
  if (problem > 0 && problem <= cs->max_prob && cs->probs[problem]) fprintf(out, "%s", ARMOR(cs->probs[problem]->short_name));
  else fprintf(out, "%d", problem);
  fprintf(out, " — %s", ARMOR(jplag_json_string(group, "language")));
  if (compiler > 0 && compiler <= cs->max_lang && cs->langs[compiler]) fprintf(out, " (%s)", ARMOR(cs->langs[compiler]->short_name));
  html_armor_free(&ab);
}

void
ns_jplag_render(FILE *out, struct http_request_info *phr, const struct contest_desc *cnts, struct contest_extra *extra)
{
  if (phr->role != USER_ROLE_ADMIN || opcaps_check(phr->caps, OPCAP_DUMP_RUNS) < 0) return;
  serve_state_t cs = extra->serve_state;
  struct html_armor_buffer ab = HTML_ARMOR_INITIALIZER;
  unsigned char link[4096];
  const unsigned char *id = NULL;
  cJSON *state = NULL;
  int fd = jplag_open_request_job(phr, cs, &id, &state);
  unsigned char *selected_problems = xcalloc(cs->max_prob + 1, 1), *selected_languages = xcalloc(cs->max_lang + 1, 1);
  unsigned char *selected_ids = xcalloc(65537, 1);
  int invalid_selection = 0;
  const unsigned char *mask_parameter = NULL;
  if (hr_cgi_param(phr, U("run_mask_size"), &mask_parameter) > 0) {
    size_t mask_size = 0;
    unsigned long *mask = NULL;
    if (ns_parse_run_mask(phr, NULL, NULL, &mask_size, &mask) < 0) {
      invalid_selection = 1;
      fprintf(out, "<p>%s</p>", _("Invalid selection from the Main page. Apply the filter again."));
    } else {
      size_t used = 0;
      for (int i = run_get_first(cs->runlog_state); i < run_get_total(cs->runlog_state); ++i) {
        int bits = sizeof(mask[0]) * CHAR_BIT;
        if ((size_t) i / bits >= mask_size || !(mask[i / bits] & (1UL << (i % bits)))) continue;
        if (used > 65520) { selected_ids[0] = 0; break; }
        used += snprintf((char *) selected_ids + used, 65537 - used, "%s%d", used ? " " : "", i);
        struct run_entry run;
        if (run_get_entry(cs->runlog_state, i, &run) < 0) continue;
        if (run.prob_id > 0 && run.prob_id <= cs->max_prob) selected_problems[run.prob_id] = 1;
        if (run.lang_id > 0 && run.lang_id <= cs->max_lang) selected_languages[run.lang_id] = 1;
      }
      if (!selected_ids[0]) {
        invalid_selection = 1;
        fprintf(out, "<p>%s</p>", _("The Main-page selection is empty or too large. Narrow the filter before starting analysis."));
      }
      xfree(mask);
    }
  }
  if (fd >= 0) fprintf(out, "<details><summary>%s</summary>", _("New analysis"));
  struct jplag_limits limits;
  if (jplag_get_limits(phr->config, &limits) == 0) {
    jplag_form_start(out, phr, NEW_SRV_ACTION_JPLAG_START, NULL);
    fprintf(out, "<fieldset><legend>%s</legend>", _("Problems"));
    for (int i = 1; i <= cs->max_prob; ++i) if (cs->probs[i]) {
      fprintf(out, "<label><input type=\"checkbox\" name=\"problem_%d\" value=\"1\"%s/>%s</label> ", i, selected_problems[i] ? " checked=\"checked\"" : "", ARMOR(cs->probs[i]->short_name));
    }
    fprintf(out, "</fieldset><fieldset><legend>%s</legend>", _("Programming languages"));
    for (int i = 1; i <= cs->max_lang; ++i) if (cs->langs[i] && cs->langs[i]->binary <= 0
        && strcmp((const char *) cs->langs[i]->short_name, "make") && strcmp((const char *) cs->langs[i]->short_name, "make-vg")) {
      fprintf(out, "<div class=\"jplag-language\"><label><input type=\"checkbox\" name=\"language_%d\" value=\"1\"%s/>%s</label></div>", i,
              selected_languages[i] ? " checked=\"checked\"" : "",
              ARMOR(cs->langs[i]->long_name ? cs->langs[i]->long_name : cs->langs[i]->short_name));
    }
    fprintf(out, "</fieldset><p><label>%s: <select name=\"best_only\"><option value=\"0\">%s</option><option value=\"1\">%s</option></select></label></p>",
            _("Submissions"), _("All submissions"), _("Best submissions"));
    fprintf(out, "<p><label>%s: <input name=\"run_ids\" size=\"40\" value=\"%s\"/></label> (%s)</p>", _("Run IDs"), ARMOR(selected_ids), _("optional, separated by spaces or commas"));
    fprintf(out, "<fieldset><legend>%s</legend><p><label>%s: <input type=\"number\" name=\"first_run\" min=\"0\"/></label> "
            "<label>%s: <input type=\"number\" name=\"last_run\" min=\"0\"/></label> "
            "<label>%s: <input type=\"number\" name=\"participant_id\" min=\"1\"/></label></p>", _("Submission filter"), _("First run"), _("Last run"), _("User ID"));
    fprintf(out, "<p><label>%s: <select name=\"run_status\"><option value=\"-1\">%s</option>", _("Status"), _("All"));
    for (int i = 0; i <= RUN_TRANSIENT_LAST; ++i) if (run_is_normal_or_transient_status(i))
      fprintf(out, "<option value=\"%d\">%s</option>", i, ARMOR(run_status_short_str(i)));
    struct user_filter_info *main_filter = user_filter_info_allocate(cs, phr->user_id, phr->session_id);
    fprintf(out, "</select></label></p><p><label>%s: <input name=\"filter_expr\" size=\"60\" maxlength=\"4096\"/></label> "
            "<button type=\"button\" id=\"jplag-main-filter\" data-filter=\"%s\">%s</button></p>", _("Filter expression"),
            ARMOR(main_filter->prev_filter_expr ? main_filter->prev_filter_expr : U("")), _("Copy the Main-page expression"));
    fprintf(out, "</fieldset>");
    fprintf(out, "<p><label><input type=\"checkbox\" name=\"include_hidden\" value=\"1\"/>%s</label></p>", _("Include hidden submissions"));
    fprintf(out, "<p><label>%s: <input type=\"number\" name=\"threshold\" value=\"70\" min=\"0\" max=\"100\"/> %%</label></p>", _("Similarity threshold"));
    fprintf(out, "<p><label>%s: <input type=\"number\" name=\"minimum_tokens\" value=\"0\" min=\"0\" max=\"1000\"/></label> "
            "<button type=\"button\" id=\"jplag-short-programs\">%s</button></p>", _("Minimum matching tokens"), _("Short programs: 5 tokens"));
    fprintf(out, "<p><label>%s: <input type=\"file\" name=\"base_code\"/></label></p>", _("Common template (optional source file)"));
    fprintf(out, "<p><button type=\"submit\"%s>%s</button></p></form>", invalid_selection ? " disabled=\"disabled\"" : "", _("Run analysis"));
  } else fprintf(out, "<p>%s</p>", _("Antiplagiat is not configured. Existing contest functionality remains available."));
  xfree(selected_problems);
  xfree(selected_languages);
  xfree(selected_ids);
  if (fd >= 0) fprintf(out, "</details>");
  if (fd >= 0) fprintf(out, "<p>%s%s</a></p>", ns_aref(link, sizeof(link), phr, NEW_SRV_ACTION_JPLAG_PAGE, "job_id=%s", id), _("Refresh"));
  else fprintf(out, "<p>%s%s</a></p>", ns_aref(link, sizeof(link), phr, NEW_SRV_ACTION_JPLAG_PAGE, NULL), _("Refresh"));
  if (fd >= 0) {
    fprintf(out, "<h2>%s: %s</h2>", _("Analysis"), id);
    fprintf(out, "<p>%s: %s</p>", _("Status"), ARMOR(jplag_state_label(state)));
    fprintf(out, "<p>%s</p>", jplag_display_text(&ab, jplag_json_string(state, "message")));
    if (*jplag_json_string(state, "filter_expr")) fprintf(out, "<p>%s: <code>%s</code></p>", _("Filter expression"), ARMOR(jplag_json_string(state, "filter_expr")));
    if (jplag_json_int(state, "minimum_tokens") > 0) fprintf(out, "<p>%s: %d</p>", _("Minimum matching tokens"), jplag_json_int(state, "minimum_tokens"));
    cJSON *reports = cJSON_GetObjectItem(state, "reports");
    if (reports && reports->child) {
      fprintf(out, "<details open=\"open\"><summary>%s</summary><ol><li>%s</li><li>%s</li><li>%s</li></ol></details>",
              _("How to read reports"), _("Open the report for the required problem and language. In the Viewer, select a pair to see the matching code side by side."),
              _("run_000123 in the Viewer means Ejudge submission #123. The table below shows its participant, language and verdict."),
              _("Inspect the highlighted fragments and the task template. A high percentage alone is not proof. Return here to mark the pair as reviewed and leave a jury comment."));
    }
    for (cJSON *report = reports ? reports->child : NULL; report; report = report->next) {
      int group = jplag_json_int(report, "group");
      ns_url_unescaped(link, sizeof(link), phr, NEW_SRV_ACTION_JPLAG_REPORT, "job_id=%s&group=%d", id, group);
      fprintf(out, "<p>");
      jplag_render_group_title(out, cs, report);
      fprintf(out, ": ");
      fprintf(out, "<a class=\"jplag-report\" href=\"%s\">%s</a></p>", ARMOR(link), _("Open report"));
    }
    cJSON *plan = jplag_read_json(fd, U("plan.json"));
    cJSON *groups = plan ? cJSON_GetObjectItem(plan, "groups") : NULL;
    int group_index = 0;
    for (cJSON *group = groups ? groups->child : NULL; group; group = group->next, ++group_index) {
      fprintf(out, "<h3>");
      jplag_render_group_title(out, cs, group);
      fprintf(out, "</h3>");
      if (jplag_json_int(group, "run_count") < 2) fprintf(out, "<p>%s</p>", _("Not analyzed: fewer than two submissions."));
      else jplag_render_diagnostics(out, fd, group_index, state);
      fprintf(out, "<div style=\"overflow-x:auto\"><table class=\"table\"><tr><th>ID</th><th>%s</th><th>%s</th><th>%s</th><th>%s</th></tr>", _("User"), _("Language"), _("Status"), _("Score"));
      cJSON *runs = cJSON_GetObjectItem(group, "runs");
      for (cJSON *run = runs ? runs->child : NULL; run; run = run->next) {
        int run_id = jplag_json_int(run, "run_id");
        int user_id = jplag_json_int(run, "user_id"), lang_id = jplag_json_int(run, "lang_id");
        const unsigned char *login = teamdb_get_login(cs->teamdb_state, user_id);
        fprintf(out, "<tr><td>%s%d</a></td><td>", ns_aref(link, sizeof(link), phr, NEW_SRV_ACTION_VIEW_SOURCE, "run_id=%d", run_id), run_id);
        if (login) fprintf(out, "%s (#%d)", ARMOR(login), user_id);
        else fprintf(out, "#%d", user_id);
        fprintf(out, "</td><td>");
        if (lang_id > 0 && lang_id <= cs->max_lang && cs->langs[lang_id]) fprintf(out, "%s", ARMOR(cs->langs[lang_id]->long_name ? cs->langs[lang_id]->long_name : cs->langs[lang_id]->short_name));
        else fprintf(out, "#%d", lang_id);
        fprintf(out, "</td><td>%s</td><td>", ARMOR(run_status_short_str(jplag_json_int(run, "status"))));
        int score = jplag_json_int(run, "score");
        if (score >= 0) fprintf(out, "%d", score);
        else fprintf(out, "&mdash;");
        fprintf(out, "</td></tr>");
      }
      fprintf(out, "</table></div>");
    }
    cJSON *reviews = jplag_read_json(fd, U("reviews.json"));
    cJSON *pairs = reviews ? cJSON_GetObjectItem(reviews, "pairs") : NULL;
    fprintf(out, "<h3>%s</h3>", _("Reviewed pairs"));
    fprintf(out, "<div style=\"overflow-x:auto\"><table class=\"table\"><tr><th>%s</th><th>%s</th><th>%s</th><th>%s</th></tr>",
            _("First run"), _("Second run"), _("User"), _("Comment"));
    for (cJSON *pair = pairs ? pairs->child : NULL; pair; pair = pair->next) {
      int first = jplag_json_int(pair, "first_run"), second = jplag_json_int(pair, "second_run");
      int reviewer = jplag_json_int(pair, "reviewer");
      const unsigned char *login = teamdb_get_login(cs->teamdb_state, reviewer);
      fprintf(out, "<tr><td>");
      jplag_render_run_label(out, cs, jplag_find_run(groups, first), first);
      fprintf(out, "</td><td>");
      jplag_render_run_label(out, cs, jplag_find_run(groups, second), second);
      fprintf(out, "</td><td>");
      if (login) fprintf(out, "%s ", ARMOR(login));
      fprintf(out, "(UID %d)</td><td>%s<br/>", reviewer, ARMOR(jplag_json_string(pair, "comment")));
      fprintf(out, "<button type=\"button\" class=\"jplag-edit-review\" hidden=\"hidden\" data-first=\"%d\" data-second=\"%d\" data-comment=\"%s\">%s</button></td></tr>",
              first, second, ARMOR(jplag_json_string(pair, "comment")), _("Edit"));
    }
    fprintf(out, "</table></div>");
    cJSON_Delete(reviews);
    fprintf(out, "<div id=\"jplag-review\">");
    jplag_form_start(out, phr, NEW_SRV_ACTION_JPLAG_REVIEW, id);
    jplag_render_review_select(out, cs, groups, "first_run", _("First run"));
    jplag_render_review_select(out, cs, groups, "second_run", _("Second run"));
    fprintf(out, "<p><label><input type=\"checkbox\" name=\"reviewed\" value=\"1\" checked=\"checked\"/>%s</label> "
            "<label>%s <input name=\"comment\" maxlength=\"4096\"/></label><button type=\"submit\">%s</button></p></form>", _("Reviewed"), _("Comment"), _("Save"));
    fprintf(out, "</div>");
    cJSON_Delete(plan);
    const unsigned char *status = jplag_json_string(state, "state");
    if (!strcmp((const char *) status, "finished") || !strcmp((const char *) status, "partial") || !strcmp((const char *) status, "failed") || !strcmp((const char *) status, "interrupted")) {
      jplag_form_start(out, phr, NEW_SRV_ACTION_JPLAG_DELETE, id);
      fprintf(out, "<p><button type=\"submit\">%s</button></p></form>", _("Delete this analysis and its files"));
    }
    close(fd);
    cJSON_Delete(state);
  }
  jplag_render_history(out, phr, cs);
  fprintf(out, "<p>%s</p>", _("Similarity alone does not establish plagiarism. Jury decisions remain manual."));
  fprintf(out, "<script src=\"" CONF_STYLE_PREFIX "jplag.js\"></script>");
  html_armor_free(&ab);
}
