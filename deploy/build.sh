#!/bin/sh
# Build the single-file binary: dist/geneseeer. Python, the libraries and the app are all inside it.
#
#     deploy/build.sh             build from the libraries pinned in deploy/requirements.lock
#     deploy/build.sh --relock    first pin the newest releases requirements.txt allows (to take in fixes), then build
#
# It is built with a portable Python made to run on old and new Linux alike, not with this machine's own, so a
# binary built on a new system still starts on an older one (glibc 2.27 and up, which is what the libraries
# inside need). That Python is downloaded once into .build/ and checked against its published checksum. The
# libraries are installed fresh for every build, each checked against the fingerprint recorded for it.
#
# Nothing is called built that has not passed the tests, run with the very Python and libraries that go inside,
# and then been walked through as the finished binary: its pages, exports, uploads and backups (testing/walk.py).
# The binary leaves out what the app never loads (deploy/geneseeer.spec); the walk is what says nothing is missed.
set -e
cd "$(dirname "$0")/.."

PY_VERSION=3.13.18 PY_RELEASE=20261110
PY_SHA256=f2d2199eb25880e07863b391cf7124e7ffa1338b0d65600dfcec117c4223a7fb
PY_FILE="cpython-$PY_VERSION+$PY_RELEASE-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz"
B=.build

if [ ! -x "$B/python/bin/python3" ]; then
  mkdir -p "$B"
  echo "Downloading the portable Python ($PY_VERSION)..."
  curl -fsSL -o "$B/python.tar.gz" "https://github.com/astral-sh/python-build-standalone/releases/download/$PY_RELEASE/$(echo "$PY_FILE" | sed 's/+/%2B/')"
  echo "$PY_SHA256  $B/python.tar.gz" | sha256sum -c - >/dev/null
  tar -xzf "$B/python.tar.gz" -C "$B"
  rm "$B/python.tar.gz"
fi
if [ "$1" = "--relock" ]; then "$B/python/bin/python3" deploy/lock.py; fi

rm -rf "$B/venv"
"$B/python/bin/python3" -m venv "$B/venv"
"$B/venv/bin/pip" install --quiet --disable-pip-version-check --no-deps --require-hashes --only-binary :all: -r deploy/requirements.lock
"$B/venv/bin/pip" check --disable-pip-version-check >/dev/null || { "$B/venv/bin/pip" check --disable-pip-version-check; echo "The pinned libraries do not fit together: nothing was built."; exit 1; }

echo "Running the tests with the libraries that go into the binary..."
T="$(mktemp -d)"
GENESEEER_DATA="$T" PYTHONPATH="$PWD" "$B/venv/bin/python" -c "from config.cli import main; main(['test'])" > "$B/test.log" 2>&1 \
  || { tail -40 "$B/test.log"; rm -rf "$T"; echo "The tests failed: nothing was built."; exit 1; }
rm -rf "$T"
grep "^Ran " "$B/test.log" || true

# Which commit this is built from, for `geneseeer version` and the Server page ("+changes": the folder held work not yet committed).
BUILD="$(git rev-parse --short HEAD 2>/dev/null || echo unknown)"
[ -z "$(git status --porcelain 2>/dev/null)" ] || BUILD="$BUILD+changes"
echo "$BUILD" > "$B/BUILD"

# The licenses of everything that goes inside, gathered from the libraries just installed: the binary carries them.
PYTHONPATH="$PWD" "$B/venv/bin/python" -c "from config import notices; open('$B/NOTICES.txt', 'w', encoding='utf-8').write(notices.gather(binary=True))"

# (What the packaging tool has to say is kept in .build/pack.log. Most of it is that pieces left out on purpose
# were not found, once for each: only the rest is shown.)
PYTHONPATH="$PWD" "$B/venv/bin/pyinstaller" --noconfirm --clean --log-level WARN \
  --distpath dist --workpath "$B/work" deploy/geneseeer.spec > "$B/pack.log" 2>&1 || { cat "$B/pack.log"; echo "The binary could not be put together."; exit 1; }
grep -v -e 'Hidden import ".*" not found' -e 'No django root directory' "$B/pack.log" || true


# The tray icon cannot be walked through here (it needs a desktop), nor the command line's password prompt, nor an
# update fetched over https (the walk's comes from a folder): what they load is looked for in the binary instead.
"$B/venv/bin/python" deploy/inside.py dist/geneseeer config.tray jeepney.io.blocking jeepney.bus_messages webbrowser getpass \
  inventory.appearance PIL.ImageFilter PIL.ImageOps PIL.PngImagePlugin \
  config.update config.signing urllib.request http.client ssl \
  || { echo "The binary lacks something the tray icon, the command line or an update over https needs: do not use it."; exit 1; }
# The time zones by name, older names too, for a system that lacks them (config/hosting.py): Python's own copy, read by
# name, which the walk cannot reach on a machine that has every zone of its own.
"$B/venv/bin/python" deploy/inside.py dist/geneseeer tzdata.zoneinfo.US tzdata/zoneinfo/US/Central tzdata/zoneinfo/America/Chicago tzdata/zoneinfo/tzdata.zi \
  || { echo "The binary lacks the time zones (tzdata): do not use it."; exit 1; }

# The binary is walked through, on an empty data folder and answering on this machine only, before it is called built.
echo "Walking through the binary..."
rm -f dist/geneseeer.new dist/geneseeer.previous dist/geneseeer.previous.new       # (what an update tried here before may have left)
T="$(mktemp -d)"
mkdir "$T/data"
echo '{"listen": "local"}' > "$T/data/hosting.json"
PORT="$("$B/python/bin/python3" -c "import socket; s = socket.socket(); s.bind(('127.0.0.1', 0)); print(s.getsockname()[1])")"
GENESEEER_DATA="$T/data" dist/geneseeer serve --port "$PORT" > "$T/out.log" 2>&1 &
STARTED="" WALKED=""
for try in $(seq 1 60); do
  # (A copy with no admin yet shows the setup notice in place of the login form: either is the login page answering.)
  if curl -fsS -m 2 "http://127.0.0.1:$PORT/accounts/login/" 2>/dev/null | grep -q -e 'id="loginform"' -e 'has not been set up yet'; then STARTED=yes; break; fi
  sleep 0.5
done
if [ -n "$STARTED" ]; then
  # The walk begins where a new copy's first user does: at its setup link, which makes the admin account the rest
  # is walked as (with a password nobody chose).
  PASS="walk-$("$B/python/bin/python3" -c "import secrets; print(secrets.token_urlsafe(12))")"
  # (And where updates come from: a release of this same binary, signed with a key that is nobody's, so that
  # the binary's own check of the signature runs, and refuses it. The command is asked too. A release the
  # binary would take can only be made with the publisher's key: that is tried when one is, testing/README.md.
  # The walk makes that folder the copy's update address before anything is checked, and the command is asked
  # only after the walk: a new copy's own address is GitHub's, which a build never asks.)
  if "$B/venv/bin/python" -c "import sys; sys.path.insert(0, 'deploy'); import release; release.publish('dist/geneseeer', sys.argv[1], version='999.0.0', key=bytes(range(32)))" "$T/releases" > "$T/walk.log" 2>&1 \
     && "$B/venv/bin/python" testing/walk.py "http://127.0.0.1:$PORT" walker "$PASS" --setup "$(cat "$T/data/setup")" --releases "$T/releases" > "$T/walk.log" 2>&1 \
     && GENESEEER_DATA="$T/data" dist/geneseeer update --check 2>&1 | tee -a "$T/walk.log" | grep -q "not signed by the publisher"; then WALKED=yes; fi
fi
GENESEEER_DATA="$T/data" dist/geneseeer stop >/dev/null 2>&1 || true
wait || true
if [ -z "$STARTED" ]; then cat "$T/out.log"; rm -rf "$T"; echo "The binary did not start and answer: do not use it."; exit 1; fi
if [ -z "$WALKED" ] || [ -s "$T/data/errors.log" ]; then
  cat "$T/walk.log"; tail -40 "$T/data/errors.log" 2>/dev/null; rm -rf "$T"
  echo "The binary did not get through the walk: do not use it."; exit 1
fi
if [ -e dist/geneseeer.previous ] || [ -e dist/geneseeer.new ]; then
  rm -rf "$T"; echo "The walk's update, which should have been refused, got as far as replacing the binary (dist/geneseeer.previous or .new is there): do not use it."; exit 1
fi
tail -1 "$T/walk.log"
rm -rf "$T"

# Fingerprints of what was built, to check a copy against after it has been carried somewhere: sha256sum -c SHA256SUMS
(cd dist && sha256sum geneseeer > SHA256SUMS)
ls -lh dist/geneseeer | awk -v build="$BUILD" '{print "Built dist/geneseeer, " $5 ", from " build}'
