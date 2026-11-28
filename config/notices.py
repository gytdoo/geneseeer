"""Geneseeer's own license, the software it is built on, and the terms each piece of that is shared under.
`geneseeer licenses` prints it, and Settings → Server links to it.

Run from the code, it is gathered from the libraries as they are installed. The single-file binary has every one
of them inside it, so it carries this text as well, gathered when the binary was built (deploy/build.sh).
"""
import re
import sys
import sysconfig
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KEPT = Path(__file__).with_name('NOTICES.txt')          # in the binary: the text as gathered at the build
VENDORED = ROOT / 'inventory' / 'static' / 'inventory' / 'vendor'
# What is kept in the project itself rather than installed: (name, what it is, the file with its terms).
IN_THE_PROJECT = [
    ('Leaflet 1.9.4', 'the map', 'LICENSE-leaflet.txt'),
    ('Leaflet-Geoman 2.18.3', 'drawing and reshaping rooms on the map', 'LICENSE-leaflet-geoman.txt'),
    ('The libraries inside Leaflet-Geoman', 'compiled into its file by its authors', 'LICENSE-leaflet-geoman-bundled.txt'),
    ('EB Garamond', 'the typeface of the name in the header', 'fonts/EBGaramond-OFL.txt'),
    ('DejaVu Sans 2.37', 'the typeface of the PDF exports', 'fonts/DejaVu-LICENSE.txt'),
]
TERMS = re.compile(r'(^|/)(LICEN[CS]E|COPYING|NOTICE)[^/]*$', re.I)
# What the Python inside the binary is itself built with, and so carries inside it: (name, what it is for, the
# file in deploy/licenses with its terms). The list is of the Python that deploy/build.sh downloads.
IN_PYTHON = [
    ('OpenSSL', 'encryption: HTTPS, and the scrambling of passwords', 'openssl.txt'), ('SQLite', 'the database', 'sqlite.txt'),
    ('zlib', 'compression', 'zlib.txt'), ('bzip2', 'compression', 'bzip2.txt'), ('XZ Utils (liblzma)', 'compression', 'xz.txt'),
    ('Expat', 'reading XML', 'expat.txt'), ('mpdecimal', 'decimal arithmetic', 'mpdecimal.txt'),
    ('libffi', "calling the system's own libraries", 'libffi.txt'), ('libuuid (util-linux)', 'making identifiers', 'libuuid.txt'),
    ('libedit', 'line editing at a prompt', 'libedit.txt'), ('ncurses', 'terminal handling', 'ncurses.txt'),
]


def needed(names):
    """These libraries and every library they need in turn, as installed here: {name: distribution}."""
    found, todo = {}, list(names)
    while todo:
        name = re.split(r'[^A-Za-z0-9._-]', todo.pop().strip(), maxsplit=1)[0]
        key = re.sub(r'[-_.]+', '-', name).lower()
        if not key or key in found:
            continue
        try:
            found[key] = metadata.distribution(name)
        except metadata.PackageNotFoundError:           # (needed only on another system, or for a part that is not used)
            continue
        todo += [line for line in found[key].requires or [] if 'extra ==' not in line]
    return found


def terms(dist):
    """The text of a library's license files, as it ships them."""
    files = [f for f in dist.files or [] if '.dist-info' in str(f) and TERMS.search(str(f))]
    return '\n\n'.join(Path(f.locate()).read_text(encoding='utf-8', errors='replace').strip() for f in sorted(files, key=str))


def called(dist):
    """What a library says its license is, in a few words."""
    said = dist.metadata.get('License-Expression') or (dist.metadata.get('License') or '').strip().splitlines()[:1]
    said = said[0] if isinstance(said, list) and said else said
    kinds = [c.rpartition(' :: ')[2] for c in dist.metadata.get_all('Classifier') or [] if c.startswith('License ::')]
    return (said if said and len(said) < 60 else ', '.join(kinds)) or 'see below'


def gather(binary=False):
    """The whole text. binary: for the single-file binary, which also has Python itself and its loader inside."""
    asked_for = [line.split('#')[0] for line in (ROOT / 'requirements.txt').read_text().splitlines() if line.split('#')[0].strip()]
    part = lambda title, text: f'{"=" * 78}\n{title}\n{"=" * 78}\n\n{text.strip()}\n'
    own = ROOT / 'LICENSE'          # (run from the code. The binary carries this whole text as it was gathered: see text)
    out = [part('Geneseeer', own.read_text(encoding='utf-8') if own.is_file() else 'MIT License'),
           'Geneseeer is built on the software listed below. Each piece is shared by its authors under its own terms,\n'
           'which are reproduced as they came with it.\n']
    out += [part(f'{name}: {what}', (VENDORED / file).read_text(encoding='utf-8')) for name, what, file in IN_THE_PROJECT]
    for _, dist in sorted(needed(asked_for).items()):
        out.append(part(f'{dist.metadata["Name"]} {dist.version} ({called(dist)})', terms(dist) or f'See {dist.metadata.get("Home-page") or "its project page"}.'))
    if binary:
        loader = needed(['pyinstaller']).get('pyinstaller')
        if loader:
            out.append(part(f'PyInstaller {loader.version}: the loader that starts the binary ({called(loader)})', terms(loader)))
        python = Path(sysconfig.get_path('stdlib')) / 'LICENSE.txt'
        out.append(part(f'Python {sys.version.split()[0]}',
                        python.read_text(encoding='utf-8', errors='replace') if python.is_file() else 'See https://docs.python.org/3/license.html'))
        out += [part(f'{name}, inside Python: {what}', (ROOT / 'deploy' / 'licenses' / file).read_text(encoding='utf-8', errors='replace'))
                for name, what, file in IN_PYTHON]
    return '\n'.join(out)


def text():
    return KEPT.read_text(encoding='utf-8') if KEPT.is_file() else gather()
