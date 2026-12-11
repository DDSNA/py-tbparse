# Dev image for py-tbparse. NEVER BUILT on the machine that wrote it (no Docker daemon there).
# Ubuntu 24.04 matches the CI runners (ubuntu-24.04), so Playwright's library names are the same.
FROM mcr.microsoft.com/devcontainers/base:ubuntu-24.04

ENV DEBIAN_FRONTEND=noninteractive

# System libraries and fonts headless Chromium needs. They replace the local .browser-libs
# workaround (scripts/setup-browser-libs.sh). xkb-data and fonts: without them Chromium ignores
# keyboard input and crashes on render. Names carry the t64 suffix on Ubuntu 24.04.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      libnss3 libnspr4 libatk1.0-0t64 libatk-bridge2.0-0t64 libatspi2.0-0t64 libcups2t64 libdrm2 \
      libxkbcommon0 libxcomposite1 libxdamage1 libxfixes3 libxrandr2 libgbm1 \
      libasound2t64 libpango-1.0-0 libcairo2 libx11-6 libxcb1 libxext6 \
      xkb-data fonts-dejavu-core fonts-liberation fonts-noto-color-emoji \
      ca-certificates curl git \
 && rm -rf /var/lib/apt/lists/*

# Python 3.13 (default) and 3.9 come from the devcontainer "python" feature, GitHub CLI from the
# "github-cli" feature (see devcontainer.json). pre-commit is installed by post-create.sh.
