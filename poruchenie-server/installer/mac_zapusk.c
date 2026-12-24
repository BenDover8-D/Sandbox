/* Значок программы на Mac: запускает её отдельно от себя и сразу завершается, чтобы повторное нажатие снова открывало страницу. */
#include <libgen.h>
#include <limits.h>
#include <mach-o/dyld.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

extern char **environ;

int main(int argc, char **argv) {
    char raw[PATH_MAX], real[PATH_MAX], python[PATH_MAX + 64], script[PATH_MAX + 64];
    uint32_t size = sizeof raw;
    if (_NSGetExecutablePath(raw, &size) || !realpath(raw, real)) return 1;
    char *contents = dirname(dirname(real));
    snprintf(python, sizeof python, "%s/Resources/python/bin/python3.12", contents);
    snprintf(script, sizeof script, "%s/Resources/app/main.py", contents);
    char *args[] = {python, "-s", "-B", script, argc > 1 && !strcmp(argv[1], "--no-browser") ? argv[1] : NULL, NULL};
    unsetenv("PYTHONPATH");
    unsetenv("PYTHONHOME");
    posix_spawnattr_t attr;
    posix_spawnattr_init(&attr);
    posix_spawnattr_setflags(&attr, POSIX_SPAWN_SETSID);
    pid_t pid;
    return posix_spawn(&pid, python, NULL, &attr, args, environ);
}
