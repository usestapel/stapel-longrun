#!/bin/sh
# Install the agent commands into ~/.stapel/bin (or $1). Safe while they are running: each file is replaced whole.
set -eu
src=$(cd "$(dirname "$0")" && pwd); dst=${1:-$HOME/.stapel/bin}
for c in python3 perl ps; do command -v $c >/dev/null || { echo "missing: $c" >&2; exit 1; }; done
[ -x /usr/bin/lockf ] || command -v flock >/dev/null || { echo "missing: lockf or flock" >&2; exit 1; }
mkdir -p "$dst"
for f in longrun heavy gradle-slot; do
  if [ "$f" = longrun ]; then from=$src/src/stapel_longrun/cli.py; else from=$src/bin/$f; fi
  if cmp -s "$from" "$dst/$f"; then echo "same      $f"; continue; fi
  cp "$from" "$dst/.$f.new"; chmod 755 "$dst/.$f.new"; mv -f "$dst/.$f.new" "$dst/$f"; echo "installed $f"
done
