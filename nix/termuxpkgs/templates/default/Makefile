CC ?= cc
CFLAGS ?= -O2
PREFIX ?= /data/data/com.termux/files/usr

all: libtpmsg.so tp-c

libtpmsg.so: libmsg.c
	$(CC) $(CFLAGS) -fPIC -shared -o $@ libmsg.c $(LDFLAGS)

tp-c: hello.c libtpmsg.so
	$(CC) $(CFLAGS) -o $@ hello.c -L. -ltpmsg -Wl,-rpath,'$$ORIGIN/../lib' $(LDFLAGS)

install: libtpmsg.so tp-c
	mkdir -p $(PREFIX)/bin $(PREFIX)/lib
	install -m 0755 tp-c $(PREFIX)/bin/tp-c
	install -m 0644 libtpmsg.so $(PREFIX)/lib/libtpmsg.so

clean:
	rm -f tp-c libtpmsg.so

.PHONY: all install clean
