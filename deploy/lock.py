"""Pin what the binary is built from: every library at an exact version, known by the fingerprint of its file.

    deploy/build.sh --relock

requirements.txt says which libraries the app needs and how new each may be. This works out exactly which
releases that means today and writes them to deploy/requirements.lock, each with the SHA-256 of its file. The
build installs from that list and nothing else: two builds of the same code hold the same libraries, and a
release that was altered or swapped after the list was made is refused. Run it to take in security fixes, read
what changed (git diff deploy/requirements.lock), then build. It is run with the Python the binary is built
with, since some libraries have a different file for each kind of Python.
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FOR_THE_BUILD = ['pyinstaller>=6.9,<7']             # needed to make the binary, not by the app

resolved = subprocess.run(
    [sys.executable, '-m', 'pip', 'install', '--quiet', '--disable-pip-version-check', '--dry-run', '--ignore-installed',
     '--only-binary', ':all:', '--report', '-', '-r', str(ROOT / 'requirements.txt'), *FOR_THE_BUILD],
    check=True, capture_output=True, text=True).stdout
pins = sorted(f'{item["metadata"]["name"]}=={item["metadata"]["version"]} --hash=sha256:{item["download_info"]["archive_info"]["hashes"]["sha256"]}'
              for item in json.loads(resolved)['install'])
(ROOT / 'deploy' / 'requirements.lock').write_text(
    '# What the binary is built from. Made by deploy/lock.py (deploy/build.sh --relock): do not edit by hand.\n' + '\n'.join(pins) + '\n')
print(f'Pinned {len(pins)} libraries in deploy/requirements.lock')
