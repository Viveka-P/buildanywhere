CC ?= cc
CFLAGS ?= -O2 -Wall
VERSION ?= 1.0

hello: hello.c
	$(CC) $(CFLAGS) -DVERSION='"$(VERSION)"' $(LDFLAGS) -o $@ $<

clean:
	rm -f hello

.PHONY: clean
