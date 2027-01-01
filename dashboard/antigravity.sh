#!/bin/sh
# Sets up Argus for Antigravity in the project folder you are in.
# It installs uv if you don't have it, installs Argus, lets your
# terminal find the argus command, then runs: argus setup antigravity
set -e
uv=$(command -v uv || true)
if [ -z "$uv" ]; then
  curl -LsSf https://astral.sh/uv/install.sh | sh
  uv="$HOME/.local/bin/uv"
fi
"$uv" tool install --upgrade git+https://github.com/Puneet902/Argus
"$uv" tool update-shell || true
"$("$uv" tool dir --bin)/argus" setup antigravity
