# Releasing

How a version of Geneseeer is released and posted on GitHub, where installations find it. The commands are run in
the repository's folder.

## What a release is

`deploy/release.py` makes a release of the binary that `deploy/build.sh` built (`dist/geneseeer`). It writes it
into a folder named `releases`, beside the repository's own folder, laid out as GitHub serves a repository's
releases:

    releases/download/v1.2.3/geneseeer                       the program, for 64-bit x86 Linux
    releases/download/v1.2.3/geneseeer-1.2.3-source.zip      the source it was built from: its commit, as git has it
    releases/download/v1.2.3/SHA256SUMS                      the checksums of both, for `sha256sum -c`
    releases/download/v1.2.3/latest.json                     what the release is: its version, tag, date and notes,
                                                             and each file's name, size and SHA-256
    releases/download/v1.2.3/latest.json.sig                 the publisher's signature of latest.json (Ed25519, 64 bytes)
    releases/latest/download -> ../download/v1.2.3           the latest release

The folder that holds `releases` stands for the repository on GitHub. A copy whose update address is that folder
updates from it exactly as it would from GitHub, since `config/update.py` reads the same paths. That is how an
update is tried before anything is posted.

## Making one

1. Set the version in `config/__init__.py` (`VERSION`) and commit.
2. Build: `deploy/build.sh`. It runs the tests and walks through the finished binary first.
3. Release: `python3 deploy/release.py "What is new, in a sentence or two"`. It refuses a binary built from
   uncommitted work, a version already released with another binary, and a signing key that is missing or not
   one `TRUSTED` in `config/signing.py` lists. It also refuses any published file that holds a name its
   publisher has listed as one never to publish (`own_names` in `release.py`).
4. Try the update before posting, over https as from GitHub: `testing/README.md`, Before a release, steps 2
   and 3, with `testing/github_like.py` serving the `releases` folder.

## The public repository

Everything pushed to GitHub is public for good: every commit, with its message, its author and its date, and every
file any commit ever held. And GitHub serves a repository's releases only as it serves the repository: unless the
repository is public, every address an installation asks for answers 404.

**The first public release starts the public repository afresh**, as one commit holding exactly that release's
files. A history from before it is never pushed, whatever it holds.

1. In the folder that holds the repository's folder (`source/`) and `releases/`, move the repository worked in so
   far aside, to a folder of your own that is never published, such as the folder named `private` above it, and
   seal it there. Keep it; sealed, it can push nowhere again: its remotes are taken away, every push it would make
   is sent to an address no git can reach (which `--no-verify` does not get past), and a pre-push hook refuses,
   saying why.

       mv source /path/to/private/history-before-1.0
       python3 /path/to/private/history-before-1.0/deploy/prepush.py --seal /path/to/private/history-before-1.0

2. Make the public repository in its place, so that `release.py` goes on finding the signing key and the list of
   names in the folders above it: from the release commit's files, as one commit by the project's authors, dated
   in UTC.

       mkdir source && cd source
       git -C /path/to/private/history-before-1.0 archive main | tar -x
       git init -b main
       git config user.name 'The Geneseeer authors'
       git config user.email 'authors@geneseeer.invalid'
       git add -A
       TZ=UTC git commit -m 'Geneseeer 1.0.0'

   `git log --all` shows that one commit and nothing else, and `git rev-parse HEAD^{tree}` gives the same as
   `git -C /path/to/private/history-before-1.0 rev-parse main^{tree}`: the same files, to the byte. (What the
   build keeps in `.build/` and the libraries in `.venv/` are not in the archive: copy them over, or let the
   first build and the first run fetch them again.)
3. Install the check below. Then build, release and push from this repository.

From then on, every commit, build, tag and release is made in the public repository, so that `geneseeer version`
names a commit anyone can find. Nothing is pushed from the old one.

**Every commit pushed is public, its message included.** `deploy/prepush.py` looks through what a push would send
and refuses it, sending nothing, if a commit, a file it adds or changes (binary ones too), a tag or the name of a
branch or tag pushed holds a name from the list `release.py` holds releases to (`own_names`), the home folder of
an account on this machine, or a date that is not in UTC: a commit's date carries the offset of the clock it was
made by. Without the list above the repository, it refuses every push. Install it once, in the public repository,
as its pre-push hook:

    ln -s ../../deploy/prepush.py .git/hooks/pre-push

`git push --no-verify` skips the hook, and with it the check: it is never used for this repository.
`python3 deploy/prepush.py` runs the same check by hand, on what the branch has that no remote has yet. Commit
with `TZ=UTC` set (`export TZ=UTC` in the terminal the repository is worked in). A commit not pushed yet whose
date the check refuses is dated again in UTC: `TZ=UTC git commit --amend --no-edit --date=now` for the last
one, `TZ=UTC git rebase --ignore-date origin/main` for several.

## Posting it on GitHub

An installation's update address is the repository's own address, `https://github.com/gytdoo/geneseeer`, with
nothing after it: the address a new copy starts with (`update_source` in `config/hosting.py`). From that address
the program asks for

    https://github.com/gytdoo/geneseeer/releases/latest/download/latest.json        and latest.json.sig
    https://github.com/gytdoo/geneseeer/releases/download/v1.2.3/geneseeer          the tag and file latest.json names

which are the paths `release.py` lays out under `releases/`. GitHub answers them with redirects, from the latest
release's address to that release's own and from there to the host the file is kept on, which the program
follows, over https only. So that those addresses lead to the release:

- **The tag** is the version with a `v` before it: `v1.2.3`, as `latest.json` says. A tag named otherwise
  leaves the program's download at a 404.
- **The files** are the five in the release's folder, under the names they have there: `geneseeer`,
  `geneseeer-1.2.3-source.zip`, `SHA256SUMS`, `latest.json` and `latest.json.sig`. (GitHub also offers its own
  "Source code" archives of the tag. They hold the same files under another folder name; the zip is the one
  `latest.json` and `SHA256SUMS` vouch for.)
- **It is published as the latest release**: not a draft and not a pre-release, since GitHub's latest release
  skips both, and installations look only at the latest. This applies to a beta or a release candidate as
  well, if installations are to find it.

The first time, make an empty, public repository on GitHub (no README, license or .gitignore: the repository
has them), and push the public repository to it, with the check above installed:

    git remote add origin https://github.com/gytdoo/geneseeer.git
    git push -u origin main

Then, for each release, push its commit and tag from the public repository, put the files up as a draft, look at
the draft on GitHub, and publish it:

    git tag v1.2.3
    git push origin main v1.2.3
    cd ../releases/download/v1.2.3
    gh release create v1.2.3 -R gytdoo/geneseeer --verify-tag --draft --title 1.2.3 --notes "What is new" \
        geneseeer geneseeer-1.2.3-source.zip SHA256SUMS latest.json latest.json.sig
    gh release edit v1.2.3 -R gytdoo/geneseeer --draft=false --latest

(`-R` names the repository: the release's folder is outside it, where `gh` could not tell which one is meant.)
Before publishing, add the sample data to the draft: `geneseeer-demopolis.zip`, made again with this release's own
binary from the publisher's copy of the sample, which is kept outside this repository with the tool that makes it
and searches it (the README and CHANGELOG point people to it with every release):

    gh release upload v1.2.3 -R gytdoo/geneseeer geneseeer-demopolis.zip

Until the draft is published, no installation sees the release, so none can meet it with a file still missing.
(An older version released after a newer one, which `release.py` does not make the latest, is published with
`--latest=false` in place of `--latest`: GitHub otherwise makes the newest published release the latest.)
Afterward, check it from any machine:

    curl -sIL https://github.com/gytdoo/geneseeer/releases/latest/download/latest.json | grep -i -e '^http' -e '^location'

shows two redirects, then `200`. Settings → Server → Check for updates, on a copy whose update address is the
repository, names the new version.

## The signing key

`release.py` signs `latest.json` with the publisher's key: a file named `signing.key`, in a folder named
`private` in one of the folders above the repository, or wherever `GENESEEER_SIGNING_KEY` names. Every
installation refuses a release whose signature is not from a key `TRUSTED` lists, so whoever has the file can
publish updates that installations will take, and whoever loses it can publish none they will. Keep a copy of
it somewhere safe and offline, and never in the repository. To move to a new key: make it in a file of its own
(`GENESEEER_SIGNING_KEY=/path/to/new.key python3 deploy/release.py --new-key`), add its public half to `TRUSTED`
beside the old one, release that version signed with the old key, and sign the releases after it with the new
one.

Whoever publishes their own builds makes a key of their own (`python3 deploy/release.py --new-key`), puts its
public half in `TRUSTED` in place of the one there, writes their own repository's address as the one a new copy
starts with (`update_source` in `config/hosting.py`), and names their repository in place of `gytdoo/geneseeer`
in the commands above.
