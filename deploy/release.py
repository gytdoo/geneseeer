"""Make a release of a built binary, beside the repository.

    python3 deploy/release.py ["What is new in this version, in a sentence or two"]
    python3 deploy/release.py --new-key         make the key releases are signed with (once)

A release goes into a folder named releases, beside the repository's own folder, laid out as GitHub serves a
repository's releases. The folder that holds the two stands for https://github.com/gytdoo/geneseeer:

    geneseeer/
        source/                                 this repository, whatever its folder is called
        releases/                               what GitHub keeps as Releases
            download/v1.2.3/
                geneseeer                           the binary
                geneseeer-1.2.3-source.zip          the source it was built from
                SHA256SUMS                          the checksums of both, for `sha256sum -c`
                latest.json                         what the release is, for the program's own updater
                latest.json.sig                     the publisher's signature of that file
            latest/download -> ../download/v1.2.3   the latest release (GitHub answers this address itself)

A copy of the program whose update address is that folder, or the repository's address once it is on GitHub,
finds its updates there (config/update.py reads exactly this layout): an update can be tried from start to
finish before anything is published.

The source that goes with a release is the commit its binary was built from, as git has it: nothing that is
only in the working folder gets out. Before anything is written, that source, and what is said of the
release, are read through for the names its publisher has listed as ones never to publish (own_names): if one
is found, nothing is released.

A release is signed: the program takes an update only if what the release says of itself carries the
signature of a key it was built knowing (config/signing.py, where the half of the key that may be told is
written). The other half is the publisher's alone and is never in the repository: it is a file named
signing.key, in a folder named private in one of the folders above the repository, or wherever
GENESEEER_SIGNING_KEY says. Whoever has that file can publish updates that every installation will take;
whoever loses it can publish none that they will. Keep it out of anything that is shared, and keep a copy
somewhere safe.

The version is written once, in config/__init__.py. The binary says it (`geneseeer version`), and the release,
its tag and its latest.json are named after what the binary says.

To put a release on GitHub itself, follow deploy/RELEASING.md. In short: everything pushed is public, every
commit's message, author and date with it, so the repository on GitHub starts afresh at the first public release,
as one commit, and a history from before it is never pushed; deploy/prepush.py, the repository's pre-push hook,
refuses a push that would publish a name of the place, a home folder or a date that is not in UTC. The commit
and its tag are pushed, and from the release's folder (outside the repository: -R names it)

    gh release create v1.2.3 -R gytdoo/geneseeer --verify-tag --draft --title 1.2.3 --notes "..." \\
        geneseeer geneseeer-1.2.3-source.zip SHA256SUMS latest.json latest.json.sig
    gh release edit v1.2.3 -R gytdoo/geneseeer --draft=false --latest

publishes it as an ordinary release, a beta or a release candidate too: a release marked "pre-release" is never
the "latest" one there. The repository must be public: GitHub answers 404 to every address of a private one's
releases.
"""
import hashlib
import io
import json
import os
import platform
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from config import signing          # noqa: E402  (the program's own: how a signature is made and checked, and whose it takes)
MACHINE = f'{sys.platform}-{platform.machine()}'            # as config/update.py names the machine it runs on

TEXT = ('.py', '.md', '.txt', '.html', '.js', '.css', '.json', '.svg', '.sh', '.spec', '.lock', '.yml', '')


def order(version):
    """A version as something to compare, as config/update.py orders them (a test holds the two to the same answers)."""
    main, _, before = version.partition('-')
    numbers = tuple(int(n) for n in main.split('.'))
    return numbers + (0,) * (4 - len(numbers)), (1,) if not before else (0, *((0, int(part), '') if part.isdigit() else (1, 0, part) for part in before.split('.')))


def git(*args, root=ROOT, **more):
    return subprocess.run(['git', '-C', str(root), *args], capture_output=True, check=True, **more).stdout


# ---------- what is published ----------

def export(commit, to, root=ROOT):
    """The repository as that commit has it, written out under the folder `to`."""
    with tarfile.open(fileobj=io.BytesIO(git('archive', '--format=tar', commit, root=root))) as packed:
        packed.extractall(to, filter='data')


def own_names(root=ROOT, live=True):
    """The names of the place this copy of the project is kept in, which nothing published may contain:
    (names, allowed). They are kept outside the repository, in the folders above it: the lines of a file named
    own-names.txt in a folder named private (a line beginning with ! allows a word that is also somebody's
    name) and, where an installation is kept in a folder named live, every person and building on its map.
    Where there is neither, there is nothing to check against."""
    names, allowed = set(), set()
    for above in [Path(root).resolve(), *Path(root).resolve().parents][:5]:
        listed = above / 'private' / 'own-names.txt'
        if listed.is_file():
            for line in listed.read_text(encoding='utf-8').splitlines():
                line = line.strip().lower()
                if line and not line.startswith('#'):
                    (allowed if line.startswith('!') else names).add(line.lstrip('!').strip())
        kept = above / 'live' / 'geneseeer-data' / 'db.sqlite3'
        if live and kept.is_file():
            try:
                with sqlite3.connect(f'file:{kept}?mode=ro', uri=True) as db:
                    for first, last in db.execute('select first_name, last_name from inventory_person'):
                        names.update(name.lower() for name in (f'{first} {last}'.strip() if first and last else '', last if len(last) > 3 else '') if name)
                    names.update(name.lower() for (name,) in db.execute('select name from inventory_building') if len(name) > 3)
            except sqlite3.Error:
                pass
    return names - allowed, allowed


def looking_for(names):
    """What finds those names in a text as whole words, whatever their capitals and whatever space stands between
    the words of one (a name broken across two lines is found): a name that begins or ends with a letter or a
    number is not looked for inside a longer one."""
    whole = lambda name: (('(?<![a-z0-9])' if name[:1].isalnum() else '') + r'\s+'.join(re.escape(word) for word in name.split())
                          + ('(?![a-z0-9])' if name[-1:].isalnum() else ''))
    return re.compile('|'.join(whole(name) for name in sorted(names, key=len, reverse=True)) or r'(?!)', re.I)


def named(folder, paths, names):
    """Where the names turn up in those files of the folder: [(path, name)]."""
    looking, found = looking_for(names), []
    for path in paths:
        if Path(path).suffix.lower() in TEXT:
            text = (Path(folder) / path).read_text(encoding='utf-8', errors='replace')
            found += sorted({(path, ' '.join(hit.lower().split())) for hit in looking.findall(text)})
    return found


def source_zip(folder, to, top, when):
    """The folder as one zip under the folder name `top`, the same bytes each time it is made from the same commit."""
    stamp = datetime.fromtimestamp(when, timezone.utc).timetuple()[:6]
    with zipfile.ZipFile(to, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as out:
        for path in sorted(p for p in Path(folder).rglob('*') if p.is_file()):
            entry = zipfile.ZipInfo(f'{top}/{path.relative_to(folder).as_posix()}', stamp)
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = (0o100755 if os.access(path, os.X_OK) else 0o100644) << 16
            out.writestr(entry, path.read_bytes())


# ---------- a release ----------

def said_by(binary):
    """What a binary says of itself: (version, the commit it was built from or '')."""
    said = subprocess.run([str(binary), 'version'], capture_output=True, text=True, check=True).stdout
    told = re.fullmatch(r'Geneseeer (\S+)(?: \(build (\S+)\))?\s*', said)
    if not told:
        raise ValueError(f'{binary} does not say which version it is.')
    return told.group(1), told.group(2) or ''


def publish(binary, repository, notes='', version=None, machine=MACHINE, today=None, source=None, key=None):
    """Add the binary to the repository folder as the release of its version; it becomes the latest unless a later
    version is already there. source: the zip of the source it was built from, to go beside it. key: the
    signing key (32 bytes) what the release says of itself is signed with. Returns the release's folder. ValueError, with nothing written, if that version is already there with another binary (a
    release is not replaced: the next one is made), or if the binary was built from work that was not committed."""
    binary, repository = Path(binary), Path(repository)
    if version is None:                 # the binary says which version it is
        version, build = said_by(binary)
        if '+changes' in build:
            raise ValueError(f'{binary} was built from changes that were not committed. Commit them, build again, and release that.')
    name = 'geneseeer' if machine == 'linux-x86_64' else f'geneseeer-{machine}'
    digest = hashlib.sha256(binary.read_bytes()).hexdigest()
    release = repository / 'releases' / 'download' / f'v{version}'
    manifest = release / 'latest.json'
    said = json.loads(manifest.read_text()) if manifest.exists() else {'name': 'Geneseeer', 'version': version, 'tag': f'v{version}', 'files': {}}
    if said['files'].get(machine, {}).get('sha256', digest) != digest:
        raise ValueError(f'Version {version} is already released for {machine}, with another binary. Build the next version instead.')
    latest = repository / 'releases' / 'latest' / 'download'
    if latest.exists() and not latest.is_symlink():
        raise ValueError(f'{latest} should be a link to the latest release, and is a folder of its own. Remove it, and release again.')
    current = json.loads((latest / 'latest.json').read_text())['version'] if latest.exists() else None
    release.mkdir(parents=True, exist_ok=True)
    shutil.copy2(binary, release / name)
    (release / name).chmod(0o755)
    said['files'][machine] = {'file': name, 'size': binary.stat().st_size, 'sha256': digest}
    if source:
        kept = release / f'geneseeer-{version}-source.zip'
        shutil.copyfile(source, kept)
        said['source'] = {'file': kept.name, 'size': kept.stat().st_size, 'sha256': hashlib.sha256(kept.read_bytes()).hexdigest()}
    said.update(released=said.get('released') or str(today or date.today()), notes=' '.join(notes.split()) or said.get('notes', ''))
    manifest.write_text(json.dumps(said, indent=1) + '\n')
    signature = manifest.with_name(manifest.name + '.sig')
    if key:
        signature.write_bytes(signing.sign(key, manifest.read_bytes()))
    else:
        signature.unlink(missing_ok=True)           # (what it said has changed: a signature of what it said before is of nothing)
    listed = [entry for _, entry in sorted(said['files'].items())] + ([said['source']] if said.get('source') else [])
    (release / 'SHA256SUMS').write_text(''.join(f'{entry["sha256"]}  {entry["file"]}\n' for entry in listed))
    if current is None or order(version) >= order(current):          # (an older release, added or said again, does not become the latest)
        latest.parent.mkdir(parents=True, exist_ok=True)
        if latest.is_symlink():
            latest.unlink()
        latest.symlink_to(os.path.join('..', 'download', release.name))
    return release


# ---------- the key ----------

def key_file():
    """Where the signing key is kept: the file GENESEEER_SIGNING_KEY names, or signing.key in a folder named
    private in one of the folders above the repository (the nearest such folder, whether the key is there yet
    or not). None if there is no such place."""
    named_ = os.environ.get('GENESEEER_SIGNING_KEY')
    if named_:
        return Path(named_)
    return next((above / 'private' / 'signing.key' for above in ROOT.parents[:4] if (above / 'private').is_dir()), None)


def signing_key():
    """The key releases are signed with (32 bytes). ValueError, saying what to do, if there is none, if it is
    not a key, or if it is not one this source trusts."""
    file = key_file()
    if not file or not file.is_file():
        raise ValueError('There is no signing key' + (f' at {file}' if file else '') + '. Make one with:  python3 deploy/release.py --new-key\n'
                         '(or say where it is kept: GENESEEER_SIGNING_KEY=/path/to/signing.key)')
    try:
        key = bytes.fromhex(file.read_text().split()[0])
        if len(key) != 32:
            raise ValueError
    except (ValueError, IndexError, OSError):
        raise ValueError(f'{file} is not a signing key (64 hexadecimal digits).') from None
    if signing.public(key).hex() not in signing.TRUSTED:
        raise ValueError(f'The key at {file} is not one this source trusts: no installation would take a release signed with it.\n'
                         f'Its public half is {signing.public(key).hex()}; TRUSTED in config/signing.py lists {", ".join(signing.TRUSTED) or "none"}.')
    return key


def new_key():
    """Make the signing key, where it is kept, and say what to write into the source. Never over one that is there."""
    file = key_file()
    if not file:
        raise ValueError('There is nowhere to keep a signing key: make a folder named private beside or above the repository\'s folder '
                         '(never inside it), or set GENESEEER_SIGNING_KEY to the file to make.')
    if ROOT in file.resolve().parents:
        raise ValueError(f'{file} is inside the repository: a signing key is never kept there.')
    if file.exists():
        raise ValueError(f'There is a signing key at {file} already. It is not replaced: installations trust releases signed with it.')
    key = os.urandom(32)
    with open(os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w') as out:
        out.write(key.hex() + '\n')
    return file, signing.public(key).hex()


def checked(commit, scratch):
    """What that commit publishes, written out in a folder of its own under `scratch` and read through for the
    names that must not be in it. ValueError, naming the files, if any is."""
    folder = Path(scratch) / commit
    export(commit, folder)
    paths = [str(path.relative_to(folder)) for path in sorted(folder.rglob('*')) if path.is_file()]
    found = named(folder, paths, own_names()[0])
    if found:
        raise ValueError(f'Not released: commit {commit} names this place.\n'
                         + '\n'.join(f'    {path}: {name}' for path, name in found[:40]) + '\nGive each another name, commit, and try again.')
    return folder


if __name__ == '__main__':
    if sys.argv[1:] == ['--new-key']:
        try:
            where, told = new_key()
        except (ValueError, OSError) as e:
            sys.exit(str(e))
        print(f'The signing key is in {where}: readable by this account only, and never to be published or committed.')
        print('Keep a copy of that file somewhere safe: without it no release can be made that installations will take.')
        print(f'Its public half, to be listed in TRUSTED in config/signing.py:\n\n    \'{told}\',\n')
        sys.exit(0)
    built, beside = ROOT / 'dist' / 'geneseeer', ROOT.parent
    if not built.exists():
        sys.exit(f'No binary at {built}. Build it first: deploy/build.sh')
    try:
        version, build = said_by(built)
        if not build or '+changes' in build or build == 'unknown':
            raise ValueError(f'{built} was not built from a commit (it says: build {build or "?"}). Commit, build again, and release that.')
        key = signing_key()
        notes = ' '.join(sys.argv[1:])
        told = sorted({hit.lower() for hit in looking_for(own_names()[0]).findall(notes)})         # (what is said of a release is published with it)
        if told:
            raise ValueError(f'Not released: what is said of the release names this place ({", ".join(told)}).')
        with tempfile.TemporaryDirectory() as scratch:
            packed = Path(scratch) / 'source.zip'
            source_zip(checked(build, scratch), packed, f'geneseeer-{version}', int(git('show', '-s', '--format=%ct', build, text=True)))
            made = publish(built, beside, notes, source=packed, key=key)
    except subprocess.CalledProcessError as e:
        sys.exit((e.stderr.decode() if isinstance(e.stderr, bytes) else e.stderr or str(e)).strip())
    except (ValueError, OSError) as e:
        sys.exit(str(e))
    print(f'Released {version} in {made}, signed')
    print(f'Update address for a copy on this machine: {beside}')
