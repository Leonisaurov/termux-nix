#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>

static void report(const char *name, int rc) {
    printf("%s=%s", name, rc == 0 ? "OK" : "FAIL");
    if (rc != 0)
        printf(" errno=%d(%s)", errno, strerror(errno));
    printf("\n");
    fflush(stdout);
}

static void copy_file(const char *from, const char *to, mode_t mode) {
    int in = open(from, O_RDONLY);
    int out = open(to, O_WRONLY | O_CREAT | O_TRUNC, mode);
    if (in < 0 || out < 0) {
        if (in >= 0) close(in);
        if (out >= 0) close(out);
        return;
    }
    char buf[8192];
    ssize_t n;
    while ((n = read(in, buf, sizeof buf)) > 0)
        if (write(out, buf, (size_t) n) != n) break;
    close(in);
    close(out);
}

int main(int argc, char **argv) {
    printf("UID=%d EUID=%d GID=%d\n", (int) getuid(), (int) geteuid(), (int) getgid());

    char ctx[256] = {0};
    int fd = open("/proc/self/attr/current", O_RDONLY);
    if (fd >= 0) {
        ssize_t n = read(fd, ctx, sizeof(ctx) - 1);
        (void) n;
        close(fd);
    }
    printf("SELINUX=%s\n", ctx);

    const char *dir = argc > 1 ? argv[1] : "/data/local/tmp";
    printf("DIR=%s\n", dir);

    int st;
    pid_t p = fork();
    if (p == 0) {
        int r = unshare(CLONE_NEWUSER | CLONE_NEWNS);
        report("UNSHARE_USERNS_MNT", r);
        _exit(r == 0 ? 0 : 1);
    }
    waitpid(p, &st, 0);

    p = fork();
    if (p == 0) {
        int r = unshare(CLONE_NEWUSER);
        if (r != 0) {
            report("UNSHARE_USER", r);
            _exit(1);
        }
        int f = open("/proc/self/setgroups", O_WRONLY);
        if (f >= 0) { if (write(f, "deny", 4) < 0) {} close(f); }
        char buf[64];
        f = open("/proc/self/uid_map", O_WRONLY);
        if (f >= 0) { int n = snprintf(buf, sizeof buf, "0 %d 1\n", (int) getuid()); if (write(f, buf, (size_t) n) < 0) {} close(f); }
        f = open("/proc/self/gid_map", O_WRONLY);
        if (f >= 0) { int n = snprintf(buf, sizeof buf, "0 %d 1\n", (int) getgid()); if (write(f, buf, (size_t) n) < 0) {} close(f); }
        r = unshare(CLONE_NEWNS);
        report("UNSHARE_MOUNT_AFTER_USER", r);
        _exit(0);
    }
    waitpid(p, &st, 0);

    char a[PATH_MAX], b[PATH_MAX], sh[PATH_MAX];
    snprintf(a, sizeof a, "%s/probe-a", dir);
    snprintf(b, sizeof b, "%s/probe-b", dir);
    snprintf(sh, sizeof sh, "%s/probe-sh", dir);
    unlink(a); unlink(b); unlink(sh);
    int fa = open(a, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fa >= 0) { if (write(fa, "x", 1) < 0) {} close(fa); }
    report("HARDLINK", link(a, b));

    copy_file("/system/bin/sh", sh, 0755);
    p = fork();
    if (p == 0) {
        execl(sh, sh, "-c", "echo child-ok", (char *) NULL);
        _exit(127);
    }
    waitpid(p, &st, 0);
    printf("EXEC_FROM_FILES=%s\n", WIFEXITED(st) && WEXITSTATUS(st) == 0 ? "OK" : "FAIL");

    printf("PATH_MAX=%ld\n", pathconf(dir, _PC_PATH_MAX));
    return 0;
}
