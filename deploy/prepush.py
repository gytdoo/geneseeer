#!/usr/bin/env python3
"""What a push would publish, looked through before it goes: every commit pushed is public for good, its message,
its author, its date and every file it holds with it.

    ln -s ../../deploy/prepush.py .git/hooks/pre-push      once, in the repository: git runs it before every push
    python3 deploy/prepush.py                               by hand: what this branch has that no remote has yet
    python3 deploy/prepush.py --seal FOLDER                 once, for a repository that is never to be published:
                                                            it can push nowhere after (deploy/RELEASING.md)

A push is refused, and nothing is sent, if what it would publish holds:
  * a name its publisher has listed as one never to publish, found as deploy/release.py finds them (own_names:
    the list kept in a folder named private above the repository, and the people and buildings of an installation
    kept in a folder named live there). It is looked for in each commit's message, author and committer; in each
    file a commit adds or changes, its path and all it holds (what git takes for binary as well, where a name of
    five letters or more is looked for inside longer words too, and what a zip, a gzip or a PDF keeps compressed);
    in each tag's message and tagger, and in the tags a tag wraps; and in the name of every branch and tag pushed;
  * the home folder of an account on this machine, written as a path, or with dashes for its slashes as a folder
    named after a path is;
  * a date that is not in UTC: a commit's date carries the offset of the clock it was made by. Commit with TZ=UTC
    (deploy/RELEASING.md says how to set again the dates of commits not pushed yet).
With no list of names above the repository, there is nothing to hold a push to, and nothing is pushed. And
`git push --no-verify` skips all of this: it is never used for this repository.
"""
import contextlib
import io
import os
import pwd
import re
import subprocess
import sys
import zipfile
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import release          # noqa: E402  (beside this file: what is published is held to the same names)

NOTHING = '0' * 40                  # what git calls the commit on one side of a push where there is none
UTC = ('+0000', '-0000')
MOST = 64 * 1024 * 1024             # bytes read out of anything compressed inside a file (more is not looked for)
NOWHERE = 'history-before-the-first-public-release-is-never-pushed'          # where a sealed repository's pushes go


def git(where, *args, given=None):
    return subprocess.run(['git', '-C', str(where), *args], input=given, capture_output=True, check=True).stdout


def said(where, *args):
    return git(where, *args).decode('utf-8', 'replace')


def homes():
    """The home folders of this machine's accounts, as paths a text could hold."""
    found = {pwd.getpwuid(os.getuid()).pw_dir}
    found.update(account.pw_dir for account in pwd.getpwall() if account.pw_uid >= 1000)
    return sorted(home.rstrip('/') for home in found if re.match(r'/(home|Users|var/home)/[^/]+/?$', home))


def homes_looked_for(places):
    """What finds a home folder written as a path (/home/someone) or with dashes for its slashes (-home-someone-...)."""
    forms = [re.escape(place) + r'(?![\w.-])' for place in places] + [re.escape(place.replace('/', '-')) + r'(?![\w.])' for place in places]
    return re.compile('|'.join(forms)) if forms else None


def found_in(text, names, places, listed=None):
    """What of the names and the home folders (each a compiled pattern, or None) the text holds. listed: the names
    as listed, by their letters alone, to say a name found run together as it is listed."""
    hits = sorted({(listed or {}).get(''.join(hit.lower().split()), ' '.join(hit.lower().split())) for hit in names.findall(text)}) if names else []
    held = sorted({hit.group(0) for hit in places.finditer(text)}) if places else []
    return [f'a name of the place: {hit}' for hit in hits] + [f'a home folder: {hit}' for hit in held]


def run_together(names):
    """What finds the names of five letters or more inside longer words too: in what git takes for binary, words
    run into one another (a database keeps a first and a last name side by side, with nothing between)."""
    long = sorted((name for name in names if sum(c.isalpha() for c in name) >= 5), key=len, reverse=True)
    return re.compile('|'.join(r'\s*'.join(re.escape(word) for word in name.split()) for name in long), re.I) if long else None


def the_list(where):
    """The list of names kept above the repository (private/own-names.txt, looked for as deploy/release.py looks), or None."""
    return next((above / 'private' / 'own-names.txt' for above in [where, *where.parents][:5] if (above / 'private' / 'own-names.txt').is_file()), None)


def readings(data, depth=0):
    """A file's contents as text to look through: its bytes as they are (as UTF-8, and as UTF-16, which some binary
    formats keep their words in), then what it keeps compressed: a zip's files, a gzip's contents, a PDF's streams."""
    yield data.decode('utf-8', 'replace')
    if b'\0' in data:
        yield data.decode('utf-16-le', 'replace')
        yield data[1:].decode('utf-16-le', 'replace')
    if depth >= 3:
        return
    inside = []
    with contextlib.suppress(Exception):            # (what cannot be opened is looked through as its bytes are, above)
        if data[:4] == b'PK\x03\x04':
            with zipfile.ZipFile(io.BytesIO(data)) as packed:
                for member in packed.infolist():
                    with packed.open(member) as one:
                        inside.append(one.read(MOST))
        elif data[:2] == b'\x1f\x8b':
            inside.append(zlib.decompressobj(16 + zlib.MAX_WBITS).decompress(data, MOST))
        elif data[:5] == b'%PDF-':
            whole = memoryview(data)
            for stream in re.finditer(rb'stream\r?\n', data):
                with contextlib.suppress(zlib.error):
                    inside.append(zlib.decompressobj().decompress(whole[stream.end():], MOST))
    for each in inside:
        yield from readings(each, depth + 1)


def files(where, commit):
    """(path, blob) for every file the commit adds or changes, against each of its parents (all of them, for the first)."""
    out = git(where, 'diff-tree', '-r', '--root', '-m', '--no-renames', '--no-commit-id', '-z', '--diff-filter=d', commit).split(b'\0')
    return [(path.decode('utf-8', 'replace'), meta.split()[3].decode()) for meta, path in zip(out[0::2], out[1::2])
            if len(meta.split()) >= 5 and meta.split()[1] != b'160000']             # (a submodule's is a commit elsewhere)


def blobs(where, wanted):
    """{blob: its bytes}, read in one go."""
    wanted = list(dict.fromkeys(wanted))
    out, got, at = git(where, 'cat-file', '--batch', given=''.join(f'{blob}\n' for blob in wanted).encode()) if wanted else b'', {}, 0
    for blob in wanted:
        end = out.index(b'\n', at)
        head, at = out[at:end].split(), end + 1
        if len(head) == 3 and head[1] == b'blob':
            got[blob], at = out[at:at + int(head[2])], at + int(head[2]) + 1
    return got


def sent(where, lines, remote='origin'):
    """What a push sends, from the lines git gives its pre-push hook (local ref, local object, remote ref, remote
    object): (the commits that are new to the remote, the annotated tags, the names of the refs)."""
    commits, tags, refs = [], [], []
    for line in lines:
        parts = line.split()
        if len(parts) != 4 or parts[1] == NOTHING:              # (a ref deleted on the remote sends nothing)
            continue
        local, theirs = parts[1], parts[3]
        refs += [parts[0], parts[2]]
        at, kind = local, said(where, 'cat-file', '-t', local).strip()
        while kind == 'tag':                                    # (a tag may wrap another: each one is published)
            tags.append(at)
            told = said(where, 'cat-file', 'tag', at).splitlines()
            at, kind = told[0].split()[1], told[1].split()[1]
        try:            # what the remote has already is public already; what it has that is not here, nothing here follows from
            known = theirs != NOTHING and said(where, 'cat-file', '-t', theirs).strip() == 'commit'
        except subprocess.CalledProcessError:
            known = False
        new = [f'{theirs}..{local}'] if known else [local, '--not', f'--remotes={remote}']
        commits += [commit for commit in said(where, 'rev-list', '--topo-order', '--reverse', *new).split() if commit not in commits]
    return commits, list(dict.fromkeys(tags)), list(dict.fromkeys(refs))


def problems(where, commits, tags, refs, listed, places):
    """[(commit, tag or ref, where in it, what)]: everything the push must not publish."""
    names, inside, compact = release.looking_for(listed), run_together(listed), {''.join(name.split()): name for name in listed}
    found = [(ref, 'its name', hit) for ref in refs for hit in found_in(ref, names, places)]
    for commit in commits:
        short = commit[:7]
        author, committer, dates, message = said(where, 'show', '-s', '--date=raw', '--format=%an <%ae>%x00%cn <%ce>%x00%ad %cd%x00%B', commit).split('\0', 3)
        found += [(short, part, hit) for part, text in (('author', author), ('committer', committer), ('message', message)) for hit in found_in(text, names, places)]
        off = sorted({offset for offset in dates.split()[1::2] if offset not in UTC})          # (the author's date and the committer's)
        if off:
            found.append((short, 'date', f'its dates carry the offset {" and ".join(off)}, not UTC (+0000)'))
        changed = files(where, commit)
        held = blobs(where, [blob for _, blob in changed])
        for path, blob in changed:
            data = held.get(blob, b'')
            binary = b'\0' in data[:8000]                   # (as git judges it)
            found += [(short, f'the path {path}', hit) for hit in found_in(path, names, places)]
            for text in readings(data):
                found += [(short, path, hit) for hit in found_in(text, names, places) + (found_in(text, inside, None, compact) if binary else [])]
    for tag in tags:
        text = said(where, 'cat-file', 'tag', tag)
        found += [(tag[:7], 'tag', hit) for hit in found_in(text, names, places)]
        offset = next((line.split()[-1] for line in text.splitlines() if line.startswith('tagger ')), '+0000')
        if offset not in UTC:
            found.append((tag[:7], 'tag', f'its date carries the offset {offset}, not UTC (+0000)'))
    return list(dict.fromkeys(found))


def seal(folder):
    """A repository made to push nowhere, for good: its remotes taken away, every push it would make sent to an
    address no git can reach (url.*.pushInsteadOf, which --no-verify does not skip), and a pre-push hook that refuses,
    saying why, should a push get that far."""
    top = Path(said(folder, 'rev-parse', '--show-toplevel').strip())
    for remote in said(top, 'remote').split():
        git(top, 'remote', 'remove', remote)
    git(top, 'config', f'url.{NOWHERE}://.pushInsteadOf', '')
    # The repository's own hooks, wherever this account's git keeps its others (core.hooksPath, which this sets for
    # the repository alone, as a path from its top, so that the hook goes where the repository goes).
    hooks = Path(said(top, 'rev-parse', '--absolute-git-dir').strip()) / 'hooks'
    hooks.mkdir(parents=True, exist_ok=True)
    (hooks / 'pre-push').write_text('#!/bin/sh\necho "Not pushed: this repository holds history that is never published (deploy/RELEASING.md)." >&2\nexit 1\n')
    (hooks / 'pre-push').chmod(0o755)
    git(top, 'config', 'core.hooksPath', os.path.relpath(hooks, top))
    print(f'{top} now pushes nowhere: no remotes, every push sent to {NOWHERE}://, and a pre-push hook that refuses.')
    return 0


def main(args, lines):
    if args[:1] == ['--seal']:
        return seal(Path(args[1])) if len(args) == 2 else 'Say which repository: prepush.py --seal FOLDER'
    where = Path(said(Path.cwd(), 'rev-parse', '--show-toplevel').strip())
    listed = release.own_names(where)[0]
    if not the_list(where) or not listed:
        print('Not pushed: there is no list of names above this repository (own-names.txt in a folder named private, as '
              'deploy/release.py reads it), so what it would publish cannot be looked through. Push from where the list is.', file=sys.stderr)
        return 1
    if args:            # (as git's hook: the remote, its address, and on the input a line for each ref pushed)
        commits, tags, refs = sent(where, lines, args[0])
    else:
        branch = subprocess.run(['git', '-C', str(where), 'symbolic-ref', '-q', 'HEAD'], capture_output=True, text=True).stdout.strip() or 'HEAD'
        commits, tags, refs = sent(where, [f'{branch} {said(where, "rev-parse", "HEAD").strip()} {branch} {NOTHING}'])
    found = problems(where, commits, tags, refs, listed, homes_looked_for(homes()))
    if found:
        print(f'Not pushed: {len(found)} thing{"s" if len(found) != 1 else ""} in it must not be published (see deploy/prepush.py):', file=sys.stderr)
        for which, part, what in found[:60]:
            print(f'    {which} ({part}): {what}', file=sys.stderr)
        return 1
    print(f'prepush: {len(commits)} commit{"s" if len(commits) != 1 else ""} and {len(tags)} tag{"s" if len(tags) != 1 else ""} looked through; nothing found.', file=sys.stderr)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:], sys.stdin.read().splitlines() if len(sys.argv) > 1 and sys.argv[1] != '--seal' else []))
