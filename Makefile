# make install     put the command `accounts` in the PATH, linked to this clone
# make uninstall   remove it
# make hooks       check every commit of this clone (secrets, private names, a registry)
# make test        run the tests
# make check       what the hook checks, on every file

PREFIX ?= $(HOME)/.local
TARGET := $(PREFIX)/bin/accounts

.PHONY: install uninstall hooks test check

install:
	@mkdir -p "$(PREFIX)/bin"
	@if [ -e "$(TARGET)" ] && [ ! -L "$(TARGET)" ]; then echo "✗ $(TARGET) exists and is not a link: nothing changed" >&2; exit 1; fi
	@ln -sfn "$(CURDIR)/bin/accounts" "$(TARGET)"
	@echo "✓ $(TARGET) -> $(CURDIR)/bin/accounts"
	@case ":$$PATH:" in *":$(PREFIX)/bin:"*) ;; *) echo "⚠ $(PREFIX)/bin is not in the PATH: add it to the shell profile" >&2;; esac

uninstall:
	@if [ -L "$(TARGET)" ]; then rm "$(TARGET)" && echo "✓ $(TARGET) removed"; else echo "nothing to remove: $(TARGET) is not a link"; fi

hooks:
	@git config core.hooksPath hooks
	@echo "✓ commit hook enabled"

test:
	python3 -m unittest discover -s tests -t .

check:
	python3 tools/check_public.py
