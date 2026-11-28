#!/bin/bash
# What distros.py has done inside each virtual machine, one step at a time:  bash distros.sh STEP
# It runs as an ordinary account that may use sudo, in a machine that is thrown away afterward. In ~/kit it
# finds: old/geneseeer (the release before), site/ (a folder of releases: an update address), source.zip
# (the newest release's source) and this file. Each step prints lines of name=value, which distros.py gathers.
set -u
KIT="$HOME/kit"
HERE="$(cat "$HOME/where" 2>/dev/null || echo "$HOME/geneseeer")"         # where the copy is installed (it may be moved)
PY="$(command -v python3 || command -v /usr/libexec/platform-python || true)"

http() {      # the status the login page answers with on a port of this machine (000: nothing answers)
  if command -v curl >/dev/null; then curl -s -o /dev/null -m 5 -w '%{http_code}' "http://127.0.0.1:$1/accounts/login/"
  else "$PY" -c "
import sys, urllib.request
try: print(urllib.request.urlopen('http://127.0.0.1:%s/accounts/login/' % sys.argv[1], timeout=5).status, end='')
except Exception: print('000', end='')" "$1"; fi
}
until_answers() { for _ in $(seq "${2:-60}"); do [ "$(http "$1")" = 200 ] && return 0; sleep 1; done; return 1; }
https() {     # the status the login page answers with over https on port 443 (000: nothing answers), the certificate not checked (it is made here)
  if command -v curl >/dev/null; then curl -sk -o /dev/null -m 5 -w '%{http_code}' "https://127.0.0.1/accounts/login/"
  else "$PY" -c "
import ssl, urllib.request
try: print(urllib.request.urlopen('https://127.0.0.1/accounts/login/', timeout=5, context=ssl._create_unverified_context()).status, end='')
except Exception: print('000', end='')"; fi
}
redirect() {  # what plain http on port 80 answers the login page with: its status and where it sends it
  if command -v curl >/dev/null; then curl -s -o /dev/null -m 5 -w '%{http_code} %{redirect_url}' "http://127.0.0.1/accounts/login/"
  else "$PY" -c "
import http.client
try:
    asked = http.client.HTTPConnection('127.0.0.1', 80, timeout=5); asked.request('GET', '/accounts/login/'); answer = asked.getresponse()
    print(answer.status, answer.getheader('Location') or '', end='')
except Exception: print('000', end='')"; fi
}
until_https() { for _ in $(seq "${1:-60}"); do [ "$(https)" = 200 ] && return 0; sleep 1; done; return 1; }
now() { date +%s.%N; }
since() { "$PY" -c "import sys, time; print('%.1f' % (time.time() - float(sys.argv[1])))" "$1"; }
served_on() {   # the copy's port and certificate, as the Server page saves them (they apply at its next start)
  "$PY" - "$@" <<'EOF'
import json, os, sys
file = os.path.join(os.getcwd(), 'geneseeer-data', 'hosting.json')
said = json.load(open(file)) if os.path.exists(file) else {}
said.update(port=int(sys.argv[1]), certificate=sys.argv[2], certificate_key=sys.argv[3])
json.dump(said, open(file, 'w'), indent=1)
EOF
}
one_line() { tr '\n' ' ' | sed 's/  */ /g' | cut -c1-"${1:-300}"; }
kit_address() {   # whether the copy looks for updates in the kit (distros.py's page checks set it): else nothing is asked, a new copy's own address being GitHub's
  grep -q "\"update_source\": \"$KIT/site\"" geneseeer-data/hosting.json 2>/dev/null && return 0
  echo "not_run=the update address is not the kit's ($(grep -o '"update_source": "[^"]*"' geneseeer-data/hosting.json 2>/dev/null | sed 's/.*: //' | tr -d '\n' | cut -c1-160))"; return 1
}

case "$1" in
facts)
  . /etc/os-release
  echo "os=$PRETTY_NAME"
  echo "glibc=$(ldd --version 2>&1 | head -1 | awk '{print $NF}')"
  echo "systemd=$(systemctl --version | head -1 | awk '{print $2}')"
  echo "python=$( (python3 --version 2>&1 || echo none) | awk '{print $NF}')"
  echo "selinux=$(getenforce 2>/dev/null || echo none)"
  echo "tmp_noexec=$(findmnt -no OPTIONS /tmp 2>/dev/null | tr ',' '\n' | grep -cx noexec)"
  echo "openssl=$(command -v openssl >/dev/null && echo yes || echo no)"
  echo "firewall=$( (systemctl is-active firewalld 2>/dev/null | grep -qx active && echo firewalld) || (systemctl is-active ufw 2>/dev/null | grep -qx active && echo ufw) || echo none)"
  ;;

start)        # the release before, as someone who has just downloaded it: made executable, and run
  mkdir -p "$HOME/geneseeer" && cp "$KIT/old/geneseeer" "$HOME/geneseeer/geneseeer" && chmod +x "$HOME/geneseeer/geneseeer"
  cd "$HOME/geneseeer" || exit 1
  began=$(date +%s.%N)
  said="$(./geneseeer version 2>&1)" || { echo "runs=no: $(echo "$said" | one_line)"; exit 0; }
  echo "runs=yes"; echo "version=$said"
  echo "first_start_seconds=$(echo "$(date +%s.%N) - $began" | bc 2>/dev/null || echo '?')"
  ( setsid nohup ./geneseeer serve > "$HOME/serve.log" 2>&1 < /dev/null & )
  if until_answers 8000 90; then echo "serves=yes"; echo "setup=$(cat geneseeer-data/setup 2>/dev/null)"
  else echo "serves=no: $(tail -5 "$HOME/serve.log" | one_line)"; fi
  ;;

stop)
  cd "$HERE" && ./geneseeer stop >/dev/null 2>&1
  echo "errors_log_bytes=$(wc -c < geneseeer-data/errors.log 2>/dev/null || echo '?')"
  ;;

service)      # the unit `geneseeer service` writes, installed for real ("service newest": by the newest release, where the one before could not)
  if [ "${2:-}" = newest ]; then
    for copy in "$HOME/geneseeer" /opt/geneseeer; do [ -d "$copy" ] && cp "$KIT/site/releases/latest/download/geneseeer" "$copy/geneseeer.new" && mv "$copy/geneseeer.new" "$copy/geneseeer"; done
    echo "version=$("$HOME/geneseeer/geneseeer" version 2>&1)"
  fi
  try() {     # install the copy in the folder $1 as the service, and say how that went
    cd "$1" || return 1
    ./geneseeer service > /tmp/unit 2> /tmp/unit.err || { echo "not written: $(one_line 420 < /tmp/unit.err)"; return 1; }
    sudo cp /tmp/unit /etc/systemd/system/geneseeer.service
    sudo restorecon /etc/systemd/system/geneseeer.service 2>/dev/null
    sudo systemctl daemon-reload
    sudo systemctl enable geneseeer >/dev/null 2>&1
    sudo systemctl reset-failed geneseeer 2>/dev/null       # (a try that failed before must not count against this one)
    sudo systemctl restart geneseeer 2>/dev/null
    until_answers 8000 45 && [ "$(systemctl is-active geneseeer)" = active ] && { echo ok; return 0; }
    echo "failed ($(systemctl show -p Result --value geneseeer), status $(systemctl show -p ExecMainStatus --value geneseeer)): $(sudo journalctl -u geneseeer -n 4 --no-pager -o cat 2>/dev/null | one_line 260)"
    sudo systemctl stop geneseeer 2>/dev/null; sudo systemctl reset-failed geneseeer 2>/dev/null; return 1
  }
  denied() {  # what the system's own guard (SELinux) refused the service, if it keeps such a guard
    { sudo grep -h 'denied' /var/log/audit/audit.log 2>/dev/null; sudo journalctl -b --no-pager -o cat 2>/dev/null | grep -i 'avc:.*denied'; } \
      | grep -i geneseeer | sed 's/.*avc:  *//; s/ pid=[0-9]*//; s/ ino=[0-9]*//; s/ dev="[^"]*"//' | sort -u | tail -"${1:-3}" | one_line 500
  }
  where="$HOME/geneseeer"
  home="$(try "$where")"; echo "service_in_home=$home"
  if [ "$home" != ok ]; then
    echo "selinux_denials=$(denied)"
    where=/opt/geneseeer                        # somewhere that is not a home folder, with the labels the system gives such a place
    # (As the program itself says to, where it sees why: made, given to this account, moved into, and marked as the system marks such a place.)
    sudo mkdir -p "$where" && sudo chown "$(id -un)": "$where" && cp -a "$HOME/geneseeer/." "$where/" && sudo restorecon -R "$where" 2>/dev/null
    opt="$(try "$where")"; echo "service_in_opt=$opt"
    if [ "$opt" != ok ]; then
      echo "selinux_denials_opt=$(denied)"
      sudo chcon -t bin_t "$where/geneseeer" 2>/dev/null     # marked as a program, the way the system's own are
      echo "service_in_opt_marked_as_program=$(try "$where")"
    fi
  fi
  echo "$where" > "$HOME/where"
  echo "active=$(systemctl is-active geneseeer)"
  echo "enabled=$(systemctl is-enabled geneseeer 2>/dev/null)"
  pid="$(systemctl show -p MainPID --value geneseeer)"
  echo "runs_as=$(ps -o user= -p "$pid" 2>/dev/null | one_line)"
  echo "unit_complaints=$(sudo journalctl -b --no-pager -o cat 2>/dev/null | grep -i 'geneseeer.service' | grep -i -E 'unknown|failed to parse|not supported|ignoring|invalid' | sed 's/.*geneseeer.service:[0-9]*: //' | sort -u | head -12 | one_line 900)"
  echo "label=$(ls -Z "$where/geneseeer" 2>/dev/null | awk '{print $1}')"
  echo "unit_left_out=$(grep -c 'does not know these lines' /etc/systemd/system/geneseeer.service 2>/dev/null)"
  ;;

restarts)
  echo "active=$(systemctl is-active geneseeer)"; echo "restarted_by_systemd=$(systemctl show -p NRestarts --value geneseeer)"
  ;;

port80)       # the standard web port, which an ordinary account may not use: the unit gives the service leave
  cd "$HERE" || exit 1
  "$PY" - <<'EOF'
import json, os
file = os.path.join(os.getcwd(), 'geneseeer-data', 'hosting.json')
said = json.load(open(file)) if os.path.exists(file) else {}
said['port'] = 80
json.dump(said, open(file, 'w'), indent=1)
EOF
  sudo systemctl restart geneseeer
  if until_answers 80 45; then echo "port_80=answers"; else echo "port_80=no: $(sudo journalctl -u geneseeer -n 3 --no-pager -o cat | one_line)"; fi
  "$PY" - <<'EOF'
import json, os
file = os.path.join(os.getcwd(), 'geneseeer-data', 'hosting.json')
said = json.load(open(file)); said['port'] = 8000
json.dump(said, open(file, 'w'), indent=1)
EOF
  sudo systemctl restart geneseeer; until_answers 8000 45 && echo "back_on_8000=yes" || echo "back_on_8000=no"
  ;;

update)       # the newest release, installed with the command while the service runs
  cd "$HERE" || exit 1
  kit_address || exit 0
  echo "check=$(./geneseeer update --check 2>&1 | head -1 | one_line)"
  echo "install=$(./geneseeer update --yes 2>&1 | tail -2 | one_line)"
  for _ in $(seq 60); do sleep 1; [ "$(systemctl is-active geneseeer)" = active ] && [ "$(http 8000)" = 200 ] && break; done
  echo "version_after=$(./geneseeer version 2>&1)"
  echo "running_after=$(./geneseeer status 2>&1 | sed -n 1p)"
  echo "active=$(systemctl is-active geneseeer)"
  echo "previous_kept=$([ -x geneseeer.previous ] && ./geneseeer.previous version 2>&1 || echo no)"
  ;;

https)        # HTTPS of its own, as the service: a certificate made here, on port 443 with the redirect on 80; restarted, and stopped, each timed
  cd "$HERE" || exit 1
  echo "https_version=$(./geneseeer version 2>&1)"
  command -v openssl >/dev/null || { echo "https=not tried: this system has no openssl command to make a certificate with"; exit 0; }
  mkdir -p https
  if ! openssl req -x509 -newkey rsa:2048 -nodes -days 30 -subj /CN=localhost -addext 'subjectAltName=DNS:localhost,IP:127.0.0.1' \
       -keyout https/key.pem -out https/certificate.pem >/dev/null 2>&1; then
    echo "https=not tried: openssl did not make a certificate ($(openssl version 2>&1 | one_line 60))"; exit 0
  fi
  # An update replaces the program, not its unit: the unit in place is still the one the release before wrote, with its
  # limits (one of rc.3's gave up after five starts in five minutes, restarts asked for among them). The newest release's
  # is put in its place, as whoever updates is to do where it changed.
  if ./geneseeer service > "$HOME/unit.new" 2> "$HOME/unit.err"; then
    if cmp -s "$HOME/unit.new" /etc/systemd/system/geneseeer.service; then echo "https_unit=the newest release's, as installed"
    else
      sudo cp "$HOME/unit.new" /etc/systemd/system/geneseeer.service && sudo restorecon /etc/systemd/system/geneseeer.service 2>/dev/null
      sudo systemctl daemon-reload
      echo "https_unit=written again by the newest release (the update kept the release before's)"
    fi
  else echo "https_unit=not written: $(one_line 200 < "$HOME/unit.err")"; fi
  served_on 443 "$PWD/https/certificate.pem" "$PWD/https/key.pem"
  sudo systemctl restart geneseeer
  if until_https 60; then answers=yes; else answers="no: $(sudo journalctl -u geneseeer -n 3 --no-pager -o cat | one_line 200)"; fi
  echo "https_answers=$answers"
  redirected="$(redirect)"; echo "https_redirect=$redirected"
  # A restart asked of the server itself: it ends, and systemd starts it again (a restart that never ends never comes back).
  before="$(systemctl show -p NRestarts --value geneseeer)"; began=$(now)
  ./geneseeer restart >/dev/null 2>&1
  for _ in $(seq 120); do [ "$(systemctl show -p NRestarts --value geneseeer)" != "$before" ] && [ "$(https)" = 200 ] && break; sleep 0.5; done
  if [ "$(systemctl show -p NRestarts --value geneseeer)" != "$before" ] && [ "$(https)" = 200 ]; then restarted="$(since "$began") s"
  else restarted="not back after $(since "$began") s"; echo "https_restart_left=port 443: $(https), port 80: $(redirect)"; fi
  echo "https_restart=$restarted"
  began=$(now); sudo systemctl stop geneseeer
  stopped="$(since "$began") s ($(systemctl show -p Result --value geneseeer))"; echo "https_stop=$stopped"
  served_on 8000 '' ''
  sudo systemctl start geneseeer          # (never reset-failed first: a unit that has given up on the service must show)
  until_answers 8000 60 && echo "https_back_on_8000=yes" || echo "https_back_on_8000=no: $(systemctl show -p Result --value geneseeer)"
  echo "https=443 answers: ${answers%%:*}; 80: ${redirected%% *}; restart: $restarted; stop: $stopped"
  ;;

tamper)       # releases the updated program must refuse: said otherwise than was signed; not signed at all
  cd "$HERE" || exit 1
  kit_address || exit 0
  said="$KIT/site/releases/latest/download/latest.json"
  cp "$said" /tmp/said.keep; cp "$said.sig" /tmp/sig.keep
  sed -i 's/"released": "2/"released": "3/' "$said"
  echo "changed_description=$(./geneseeer update --check 2>&1 | one_line 160)"
  cp /tmp/said.keep "$said"; rm -f "$said.sig"
  echo "no_signature=$(./geneseeer update --check 2>&1 | one_line 160)"
  cp /tmp/sig.keep "$said.sig"
  echo "as_published=$(./geneseeer update --check 2>&1 | one_line 160)"
  ;;

after-reboot)
  until_answers 8000 90 && echo "started_at_boot=yes" || echo "started_at_boot=no: $(systemctl is-active geneseeer) $(sudo journalctl -u geneseeer -n 3 --no-pager -o cat | one_line)"
  ;;

stop-service)
  cd "$HERE" || exit 1
  sudo systemctl stop geneseeer; sudo systemctl disable geneseeer >/dev/null 2>&1
  echo "last_line=$(tail -1 geneseeer-data/geneseeer.log | cut -c21- | one_line 80)"
  echo "errors_log_bytes=$(wc -c < geneseeer-data/errors.log 2>/dev/null || echo '?')"
  ;;

source)       # the other way to run it: from the source, with the system's own Python
  [ -n "$(command -v python3)" ] || { echo "source=no python3 command on this system"; exit 0; }
  echo "source_python=$(python3 -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])')"
  rm -rf "$HOME/src" && mkdir "$HOME/src" && cd "$HOME/src" && python3 -m zipfile -e "$KIT/source.zip" . && cd geneseeer-* && chmod +x geneseeer || { echo "source=could not unpack"; exit 0; }
  said="$(timeout 900 ./geneseeer version 2>&1)"; ok=$?
  if [ $ok -ne 0 ] && echo "$said" | grep -q -i -E "ensurepip|python3-venv|No module named venv" && command -v apt-get >/dev/null; then
    echo "source_first_try=needs the python3-venv package: $(echo "$said" | grep -i -E 'ensurepip|apt install' | head -2 | one_line 200)"
    sudo apt-get update -qq >/dev/null 2>&1; sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3-venv >/dev/null 2>&1
    rm -rf .venv; said="$(timeout 900 ./geneseeer version 2>&1)"; ok=$?
  fi
  if [ $ok -ne 0 ]; then echo "source=no: $(echo "$said" | tail -3 | one_line 300)"; exit 0; fi
  echo "source=runs: $(echo "$said" | tail -1)"
  # (-v 2: each test is named as it runs, so what one prints stands beside its name; distros.py keeps all of it)
  GENESEEER_DATA="$HOME/src/testdata" timeout 1200 ./geneseeer test testing.automated -v 2 > "$HOME/tests.log" 2>&1
  echo "source_tests_exit=$?"
  echo "source_tests=$(grep -E '^Ran |^OK|^FAILED' "$HOME/tests.log" | one_line 120)"
  echo "source_tests_wrong=$(grep -E '^(FAIL|ERROR): |^[A-Za-z]*(Error|Exception): ' "$HOME/tests.log" | head -8 | one_line 900)"
  ;;
esac
