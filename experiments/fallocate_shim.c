#define _GNU_SOURCE
#include <fcntl.h>
#include <errno.h>
#include <dlfcn.h>
#include <sys/types.h>

int fallocate(int fd, int mode, off_t offset, off_t length) {
    if (mode == FALLOC_FL_KEEP_SIZE || mode == 0) return 0;
    int (*real)(int,int,off_t,off_t) = dlsym(RTLD_NEXT, "fallocate");
    if (!real) { errno = EOPNOTSUPP; return -1; }
    return real(fd, mode, offset, length);
}
int fallocate64(int fd, int mode, off64_t offset, off64_t length) {
    return fallocate(fd, mode, (off_t)offset, (off_t)length);
}
int posix_fallocate(int fd, off_t offset, off_t len) {
    (void)fd; (void)offset; (void)len;
    return 0;
}
int posix_fallocate64(int fd, off64_t offset, off64_t len) {
    (void)fd; (void)offset; (void)len;
    return 0;
}
