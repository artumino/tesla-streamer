.PHONY: all build build-frontend setup clean

ARCH := $(shell uname -m)
ifeq ($(ARCH),x86_64)
  CLI_URL := https://github.com/SteamDeckHomebrew/cli/releases/latest/download/decky-linux-x86_64
else ifeq ($(ARCH),aarch64)
  CLI_URL := https://github.com/SteamDeckHomebrew/cli/releases/latest/download/decky-linux-aarch64
else
  $(error Unsupported architecture: $(ARCH))
endif

CLI_BIN := $(PWD)/cli/decky

all: build

# Download CLI binary (idempotent)
$(CLI_BIN):
	mkdir -p $(dir $(CLI_BIN))
	curl -L -o $(CLI_BIN) $(CLI_URL)
	chmod +x $(CLI_BIN)

# Full build: CLI handles pnpm install + frontend build inside Docker
build: $(CLI_BIN)
	sudo -E $(CLI_BIN) plugin build $(PWD)

# Local dev targets: install deps and build frontend outside Docker (for IDE support / fast iteration)
setup: $(CLI_BIN)
	pnpm install

build-frontend: setup
	pnpm run build

clean:
	rm -rf dist/ out/
