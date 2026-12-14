"""The service, tried without installing it: the unit `geneseeer service` writes, run by this account's own systemd.

    python3 testing/service.py /path/to/a/scratch/copy [NAME=VALUE ...]      start it (the folder holds the binary and
                                             its data folder), with what is named in its environment: SSL_CERT_FILE, for
                                             an update from github_like.py, whose certificate only a test is to trust
    python3 testing/service.py --stop                        stop it

Installing the service for real takes sudo and puts a file under /etc. This runs the same settings as a passing
unit of the user's own systemd (`systemd-run --user`, as geneseeer-try), so most of what the unit does can be
seen without either: the server starting inside its confinement, its program read-only to it, and a restart
asked for from the Server page, or by an update, carried out by systemd. testing/README.md says what to try
while it runs.

What it leaves out, because only the system's own systemd can give it: running as the account the unit names
(here it runs as whoever starts it), leave to listen on ports 80 and 443, and starting when the machine does.
Those are tried by installing it, which `geneseeer service` says how to do.

The copy must not be under /tmp: the service is given a temporary folder of its own, and would not see it.
"""
import shlex
import subprocess
import sys
from pathlib import Path

NAME = 'geneseeer-try'
ONLY_THE_SYSTEMS = ('User', 'AmbientCapabilities', 'CapabilityBoundingSet')


def main():
    if sys.argv[1:] == ['--stop']:
        subprocess.run(['systemctl', '--user', 'stop', NAME])
        subprocess.run(['systemctl', '--user', 'reset-failed', NAME], capture_output=True)
        return
    binary = Path(sys.argv[1]).resolve() / 'geneseeer'
    written = subprocess.run([str(binary), 'service'], capture_output=True, text=True, cwd=binary.parent)
    if written.returncode:
        sys.exit(written.stderr.strip() or f'{binary} did not write a unit.')
    lines = written.stdout.splitlines()
    settings, command = [], None
    for line in lines[lines.index('[Service]') + 1:lines.index('[Install]')]:
        key, _, value = line.strip().partition('=')
        if key == 'ExecStart':
            command = shlex.split(value)
        elif key and not key.startswith('#') and key not in ONLY_THE_SYSTEMS:
            settings += ['-p', line.strip()]
    named = [f'--setenv={one}' for one in sys.argv[2:]]
    started = subprocess.run(['systemd-run', '--user', f'--unit={NAME}', '--collect', *named, *settings, *command])
    if started.returncode:
        sys.exit(f'It did not start. See: journalctl --user -u {NAME}')
    print(f'Running as {NAME}, with the unit\'s own settings less {", ".join(ONLY_THE_SYSTEMS)}.')
    print(f'    systemctl --user status {NAME}          how it is, and how often systemd has restarted it')
    print(f'    journalctl --user -u {NAME}             what it has said')
    print('    python3 testing/service.py --stop        when done')


if __name__ == '__main__':
    main()
