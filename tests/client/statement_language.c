/* Copyright (C) 2026 Ejudge fork contributors. */
/* Modified by Artem Mirijanyan. */
/* Distributed under the GNU GPL, version 2 or any later version. */

#include "ejudge/l10n.h"
#include "ejudge/problem_xml.h"

#include <assert.h>
#include <stdio.h>
#include <string.h>

static void
check_language(problem_xml_t problem, int locale, const char *language)
{
  struct problem_stmt *statement = problem_xml_find_statement(problem, l10n_get_locale_language(locale));
  assert(statement);
  if (language) assert(statement->lang && !strcmp((const char *) statement->lang, language));
  else assert(!statement->lang);
}

int
main(void)
{
  problem_xml_t problem = problem_xml_parse_string(stderr, (const unsigned char *) "bilingual.xml", (const unsigned char *)
      "<problem><statement language=\"en_US\"><title>English</title></statement>"
      "<statement language=\"ru_RU\"><title>Russian</title></statement></problem>");
  assert(problem);
  check_language(problem, 0, "en_US");
  check_language(problem, 1, "ru_RU");
  check_language(problem, 2, "en_US");
  check_language(problem, 3, "en_US");
  problem_xml_free(problem);
  problem = problem_xml_parse_string(stderr, (const unsigned char *) "single.xml", (const unsigned char *)
      "<problem><statement language=\"ru\"><title>Russian</title></statement></problem>");
  assert(problem);
  check_language(problem, 0, "ru");
  check_language(problem, 1, "ru");
  problem_xml_free(problem);
  problem = problem_xml_parse_string(stderr, (const unsigned char *) "default.xml", (const unsigned char *)
      "<problem><statement language=\"ru_RU\"><title>Russian</title></statement>"
      "<statement><title>Default</title></statement></problem>");
  assert(problem);
  check_language(problem, 0, NULL);
  check_language(problem, 1, "ru_RU");
  check_language(problem, 2, NULL);
  check_language(problem, -1, NULL);
  problem_xml_free(problem);
  assert(!l10n_get_locale_language(-1));
  assert(!l10n_get_locale_language(100));
  puts("PASS: actual XML statement locale selection, short language aliases, single-language and default/first fallbacks");
  return 0;
}
