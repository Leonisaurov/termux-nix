#include <stdio.h>
#include <string.h>
#include <zlib.h>

int main(void) {
    const char *msg = "M22 declarative zlib roundtrip payload";
    unsigned char comp[512];
    unsigned char out[512];
    uLongf clen = sizeof(comp);
    uLongf olen = sizeof(out);
    if (compress(comp, &clen, (const Bytef *)msg, (uLong)strlen(msg) + 1) != Z_OK)
        return 2;
    if (uncompress(out, &olen, comp, clen) != Z_OK)
        return 3;
    if (olen != strlen(msg) + 1 || memcmp(out, msg, olen) != 0)
        return 4;
    printf("zlibVersion=%s roundtrip=ok bytes=%lu\n", zlibVersion(),
           (unsigned long)clen);
    return 0;
}
