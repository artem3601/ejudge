/* -*- mode: c -*- */
/* Copyright (C) 2026 Ejudge fork contributors. */
/* Modified by Artem Mirijanyan. */
/* Distributed under the GNU GPL, version 2 or any later version. */

#include "ejudge/jplag.h"
#include "ejudge/xalloc.h"
#include "ejudge/fileutl.h"

#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include <zlib.h>

static const struct
{
  const unsigned char *short_name;
  const unsigned char *language;
} language_map[] =
{
  { (const unsigned char *) "gcc", (const unsigned char *) "c" },
  { (const unsigned char *) "clang", (const unsigned char *) "c" },
  { (const unsigned char *) "gcc-32", (const unsigned char *) "c" },
  { (const unsigned char *) "gcc-vg", (const unsigned char *) "c" },
  { (const unsigned char *) "clang-32", (const unsigned char *) "c" },
  { (const unsigned char *) "g++", (const unsigned char *) "cpp" },
  { (const unsigned char *) "clang++", (const unsigned char *) "cpp" },
  { (const unsigned char *) "g++-32", (const unsigned char *) "cpp" },
  { (const unsigned char *) "g++-vg", (const unsigned char *) "cpp" },
  { (const unsigned char *) "clang++-32", (const unsigned char *) "cpp" },
  { (const unsigned char *) "java", (const unsigned char *) "java" },
  { (const unsigned char *) "javac", (const unsigned char *) "java" },
  { (const unsigned char *) "javac7", (const unsigned char *) "java" },
  { (const unsigned char *) "gcj", (const unsigned char *) "java" },
  { (const unsigned char *) "python3", (const unsigned char *) "python3" },
  { (const unsigned char *) "pypy3", (const unsigned char *) "python3" },
  { (const unsigned char *) "node", (const unsigned char *) "javascript" },
  { (const unsigned char *) "nodejs", (const unsigned char *) "javascript" },
  { (const unsigned char *) "tsnode", (const unsigned char *) "typescript" },
  { (const unsigned char *) "mcs", (const unsigned char *) "csharp" },
  { (const unsigned char *) "dotnet-cs", (const unsigned char *) "csharp" },
  { (const unsigned char *) "gccgo", (const unsigned char *) "go" },
  { (const unsigned char *) "kotlin", (const unsigned char *) "kotlin" },
  { (const unsigned char *) "scala", (const unsigned char *) "scala" },
  { (const unsigned char *) "swift", (const unsigned char *) "swift" },
  { (const unsigned char *) "rust", (const unsigned char *) "rust" },
  { (const unsigned char *) "mzscheme", (const unsigned char *) "scheme" },
  /* These compilers have no parser in JPlag 6.3.0. The UI explicitly labels
   * the generic text module; different compiler IDs are never combined. */
  { (const unsigned char *) "perl", (const unsigned char *) "text" },
  { (const unsigned char *) "bash", (const unsigned char *) "text" },
  { (const unsigned char *) "ghc", (const unsigned char *) "text" },
  { (const unsigned char *) "fpc", (const unsigned char *) "text" },
  { (const unsigned char *) "fpc-32", (const unsigned char *) "text" },
  { (const unsigned char *) "gpc", (const unsigned char *) "text" },
  { (const unsigned char *) "gfortran", (const unsigned char *) "text" },
  { (const unsigned char *) "g77", (const unsigned char *) "text" },
  { (const unsigned char *) "ruby", (const unsigned char *) "text" },
  { (const unsigned char *) "php", (const unsigned char *) "text" },
  { (const unsigned char *) "gprolog", (const unsigned char *) "text" },
  { (const unsigned char *) "gas", (const unsigned char *) "text" },
  { (const unsigned char *) "gas-32", (const unsigned char *) "text" },
  { (const unsigned char *) "nasm-x86", (const unsigned char *) "text" },
  { (const unsigned char *) "zig", (const unsigned char *) "text" },
};

/* Modules shipped in the pinned JPlag 6.3.0 distribution. Multi-language
 * mode is handled by Ejudge's separate problem/language groups instead. */
static const char * const module_map[][2] = {
  { "c", ".c" }, { "cpp", ".cpp" }, { "csharp", ".cs" },
  { "go", ".go" }, { "java", ".java" }, { "javascript", ".js" },
  { "kotlin", ".kt" }, { "llvmir", ".ll" }, { "python3", ".py" },
  { "rlang", ".R" }, { "rust", ".rs" }, { "scala", ".scala" },
  { "scheme", ".scm" }, { "scxml", ".scxml" }, { "swift", ".swift" },
  { "typescript", ".ts" }, { "text", ".txt" },
};

int
jplag_module_count(void)
{
  return sizeof(module_map) / sizeof(module_map[0]);
}

const unsigned char *
jplag_module_name(int index)
{
  return index >= 0 && index < jplag_module_count() ? (const unsigned char *) module_map[index][0] : NULL;
}

const unsigned char *
jplag_module_suffix(const unsigned char *name)
{
  if (!name) return NULL;
  for (int i = 0; i < jplag_module_count(); ++i)
    if (!strcmp((const char *) name, module_map[i][0])) return (const unsigned char *) module_map[i][1];
  return NULL;
}

const unsigned char *
jplag_language_name(const unsigned char *short_name)
{
  if (!short_name) return NULL;
  for (size_t i = 0; i < sizeof(language_map) / sizeof(language_map[0]); ++i) {
    if (!strcmp((const char *) short_name, (const char *) language_map[i].short_name))
      return language_map[i].language;
  }
  return NULL;
}

int
jplag_submission_name(unsigned char *buf, size_t size, int run_id)
{
  if (!buf || !size || run_id < 0) return -1;
  int length = snprintf((char *) buf, size, "run_%06d", run_id);
  if (length < 0 || (size_t) length >= size) { buf[0] = 0; return -1; }
  return 0;
}

int
jplag_parse_submission_name(const unsigned char *name, int *p_run_id)
{
  if (!name || !p_run_id || strncmp((const char *) name, "run_", 4)) return -1;
  size_t length = strnlen((const char *) name + 4, 11);
  if (length < 6 || length > 10) return -1;
  int value = 0;
  for (size_t i = 4; i < length + 4; ++i) {
    int digit = name[i] - '0';
    if (digit < 0 || digit > 9 || value > (INT_MAX - digit) / 10) return -1;
    value = value * 10 + digit;
  }
  unsigned char canonical[32];
  if (jplag_submission_name(canonical, sizeof(canonical), value) < 0
      || strcmp((const char *) canonical, (const char *) name)) return -1;
  *p_run_id = value;
  return 0;
}

static int
valid_path(const unsigned char *path)
{
  return path && path[0] == '/' && strnlen((const char *) path, 4097) <= 4096;
}

void
jplag_free_command(char **argv)
{
  if (!argv) return;
  for (int i = 0; argv[i]; ++i) xfree(argv[i]);
  xfree(argv);
}

int
jplag_build_command(const struct jplag_command_options *options, char ***p_argv)
{
  if (!p_argv) return -1;
  *p_argv = NULL;
  if (!options || !valid_path(options->java_path) || !valid_path(options->jar_path)
      || !valid_path(options->input_dir) || !valid_path(options->result_path)
      || (options->base_code_dir && !valid_path(options->base_code_dir))
      || strchr((const char *) options->input_dir, ',')
      || options->heap_megabytes < 64 || options->heap_megabytes > 16384
      || options->cpu_count < 1 || options->cpu_count > 64
      || options->similarity_threshold < 0 || options->similarity_threshold > 100
      || options->minimum_tokens < 0 || options->minimum_tokens > 1000
      || !options->language) return -1;
  if (!jplag_module_suffix(options->language)) return -1;
  unsigned char heap[64], cpus[64], threshold[16], tokens[32];
  snprintf((char *) heap, sizeof(heap), "-Xmx%dm", options->heap_megabytes);
  snprintf((char *) cpus, sizeof(cpus), "-XX:ActiveProcessorCount=%d", options->cpu_count);
  /* Locale-independent decimal syntax, including a threshold of 100%. */
  snprintf((char *) threshold, sizeof(threshold), "%d.%02d",
           options->similarity_threshold / 100, options->similarity_threshold % 100);
  const unsigned char *args[] = {
    options->java_path, heap, cpus, (const unsigned char *) "-Djava.awt.headless=true",
    (const unsigned char *) "-jar", options->jar_path,
    (const unsigned char *) "--skip-version-check", (const unsigned char *) "--mode", (const unsigned char *) "RUN",
    (const unsigned char *) "--language", options->language,
    (const unsigned char *) "--suffixes", jplag_module_suffix(options->language),
    (const unsigned char *) "--result-file", options->result_path,
    (const unsigned char *) "--similarity-threshold", threshold,
    (const unsigned char *) "--shown-comparisons", (const unsigned char *) "-1",
    (const unsigned char *) "--cluster-skip", (const unsigned char *) "--log-level", (const unsigned char *) "WARN",
  };
  char **argv = xcalloc(sizeof(args) / sizeof(args[0]) + 7, sizeof(*argv));
  int count = 0;
  for (size_t i = 0; i < sizeof(args) / sizeof(args[0]); ++i) argv[count++] = xstrdup((const char *) args[i]);
  if (options->minimum_tokens > 0) {
    snprintf((char *) tokens, sizeof(tokens), "%d", options->minimum_tokens);
    argv[count++] = xstrdup("--min-tokens");
    argv[count++] = xstrdup((const char *) tokens);
  }
  if (options->base_code_dir) {
    argv[count++] = xstrdup("--base-code");
    argv[count++] = xstrdup((const char *) options->base_code_dir);
  }
  argv[count++] = xstrdup("--");
  argv[count++] = xstrdup((const char *) options->input_dir);
  *p_argv = argv;
  return 0;
}

int
jplag_copy_source(
        const unsigned char *path,
        int flags,
        int dir_fd,
        const unsigned char *name,
        size_t max_size,
        size_t *p_size)
{
  int src_fd = -1, dst_fd = -1, saved_errno;
  gzFile compressed = NULL;
  struct stat stb;
  size_t total = 0;
  unsigned char buf[16384];

  if (p_size) *p_size = 0;
  if (!path || !name || !name[0] || !strcmp((const char *) name, ".")
      || !strcmp((const char *) name, "..") || strchr((const char *) name, '/')
      || (flags != 0 && flags != GZIP) || !max_size || max_size > 1073741824) {
    errno = EINVAL;
    return -1;
  }
  src_fd = open((const char *) path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
  if (src_fd < 0) goto fail;
  if (fstat(src_fd, &stb) < 0) goto fail;
  if (!S_ISREG(stb.st_mode)) { errno = EINVAL; goto fail; }
  if (!flags && (stb.st_size < 0 || (unsigned long long) stb.st_size > max_size)) {
    errno = EFBIG;
    goto fail;
  }
  if (flags == GZIP) {
    compressed = gzdopen(src_fd, "rb");
    if (!compressed) { errno = ENOMEM; goto fail; }
    src_fd = -1;
  }
  dst_fd = openat(dir_fd, (const char *) name, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0600);
  if (dst_fd < 0) goto fail;
  while (1) {
    /* Read one extra byte at the boundary to reject, never truncate. */
    size_t wanted = max_size - total + 1;
    if (wanted > sizeof(buf)) wanted = sizeof(buf);
    ssize_t count;
    if (compressed) {
      count = gzread(compressed, buf, wanted);
      if (count <= 0) {
        int code = Z_OK;
        gzerror(compressed, &code);
        if (count < 0 || (code != Z_OK && code != Z_STREAM_END)) {
          errno = EIO;
          goto fail;
        }
      }
    } else {
      do { count = read(src_fd, buf, wanted); } while (count < 0 && errno == EINTR);
    }
    if (count < 0) goto fail;
    if (!count) break;
    if ((size_t) count > max_size - total) { errno = EFBIG; goto fail; }
    size_t written = 0;
    while (written < (size_t) count) {
      ssize_t value = write(dst_fd, buf + written, count - written);
      if (value < 0 && errno == EINTR) continue;
      if (value <= 0) { if (!value) errno = EIO; goto fail; }
      written += value;
    }
    total += count;
  }
  if (compressed) {
    int code = gzclose(compressed);
    compressed = NULL;
    if (code != Z_OK) { errno = EIO; goto fail; }
  }
  if (src_fd >= 0) { close(src_fd); src_fd = -1; }
  int close_result = close(dst_fd);
  dst_fd = -1;
  if (close_result < 0) {
    saved_errno = errno;
    unlinkat(dir_fd, (const char *) name, 0);
    errno = saved_errno;
    return -1;
  }
  if (p_size) *p_size = total;
  return 0;

fail:
  saved_errno = errno;
  if (compressed) gzclose(compressed);
  if (src_fd >= 0) close(src_fd);
  if (dst_fd >= 0) {
    close(dst_fd);
    unlinkat(dir_fd, (const char *) name, 0);
  }
  errno = saved_errno;
  return -1;
}
