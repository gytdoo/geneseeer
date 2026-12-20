[Geneseeer](../README.md) › [Documentation](README.md) › Updates and signing

# Updates and signing

The binary can update itself from wherever its releases are published. Nothing is contacted automatically: an
installation looks for a release only when an admin selects **Check for updates** in Settings → Server, or runs
`./geneseeer update` on the server.

**On this page**

- [How an update goes](#how-an-update-goes)
- [The update address](#the-update-address)
- [Checking and installing](#checking-and-installing)
- [As a system service](#as-a-system-service)
- [Rolling back](#rolling-back)
- [How releases are laid out](#how-releases-are-laid-out)
- [Publishing a release](#publishing-a-release)
- [Versions](#versions)
- [Signatures](#signatures)

## How an update goes

```mermaid
sequenceDiagram
    actor Admin
    participant Copy as Geneseeer
    participant Address as Update address
    Admin->>Copy: Check for updates
    Copy->>Address: latest.json and latest.json.sig
    Note over Copy: Refused unless signed by the publisher
    Copy-->>Admin: Its version, and when it is newer, its date and notes
    Admin->>Copy: Update, with the admin's password
    Copy->>Address: The binary
    Note over Copy: Checks its size and SHA-256,<br>and runs it once
    Note over Copy: Keeps the one in use as geneseeer.previous,<br>and puts the new one in its place
    Copy->>Copy: Restarts as the new version
```

## The update address

**Update address** (Settings → Server → Updates) is where releases are published: a GitHub repository, another HTTPS
address with the same layout, or the full path of a folder on the server. A new copy's is this project's own,
`https://github.com/gytdoo/geneseeer`. Because updates are installed from it, changing it requires the admin's
password, and the change is logged with the old and new address.

## Checking and installing

**Check for updates** reads the latest release's description, verifies the publisher's signature on it (see
[Signatures](#signatures), below), and shows its version and, when it is newer than the installed one, its date and
notes. A release that is not signed by the publisher is refused before anything it says is read.

**Update** downloads that release's binary beside the one in use, verifies its size and SHA-256 against the signed
release, runs it once to confirm that it works on this server and reports the version the release names, puts it in
place of the binary in use, keeps that one as `geneseeer.previous` and restarts the server. It requires the admin's
password and names the address it downloads from. If any check fails, nothing is changed. Only HTTPS is used, with
certificates verified, and a download is never followed to an address that is not HTTPS. One update is installed at a
time, and none on top of one that is waiting for its restart.

`./geneseeer update` does the same from the command line: it shows the release and the address and asks before
installing (`--yes` skips the question; `--check` only reports).

## As a system service

**As a system service,** Geneseeer cannot write to its own program: the unit from `./geneseeer service` makes the
binary's folder read-only to the service wherever it is installed. The Server page reports a new release and leaves
installing it to `./geneseeer update`, run on the server as the service's account. The unit says which two lines to
change for those who prefer to update from the page.

## Rolling back

**To roll back,** stop the server and rename `geneseeer.previous` to `geneseeer`. If the update changed the database
(a **Before update** backup was taken), restore that backup next, with the command:
`./geneseeer restore geneseeer-DATE-before-update` (the backups are in `geneseeer-data/backups/`). The older version
does not start on data the newer one has changed, so this cannot be done from Settings → Backups; started without it,
the older version refuses and names the command. Then start it.

```sh
./geneseeer stop
mv geneseeer.previous geneseeer
./geneseeer restore geneseeer-DATE-before-update     # only where a Before update backup was taken
```

A backup that only an older version restores (one made before 1.3, say) is restored the same way: roll back to that
version, then `./geneseeer restore NAME`. Read [Backups from an earlier version](backups.md#backups-from-an-earlier-version)
first: the older version thins out scheduled backups its own way.

## How releases are laid out

Releases are laid out the way GitHub serves a repository's releases, which is all the updater relies on:

```text
ADDRESS/releases/latest/download/latest.json     the latest release: version, date, notes and, for each
                                                 platform, the binary's file name, size and SHA-256
ADDRESS/releases/download/v1.2.3/geneseeer       the binary
ADDRESS/releases/download/v1.2.3/SHA256SUMS      its checksum, for sha256sum -c
```

## Publishing a release

`python3 deploy/release.py "What is new"` makes a release of `dist/geneseeer` in a folder named `releases` beside the
repository's own folder. The folder that holds the two then stands for the project's address on GitHub:

```text
geneseeer/
    source/                              the repository, whatever its folder is called
    releases/
        download/v1.2.3/
            geneseeer                    the binary
            geneseeer-1.2.3-source.zip   the source it was built from
            SHA256SUMS                   the checksums of both
            latest.json                  what the release is, for the updater
            latest.json.sig              the publisher's signature of that file
        latest/download                  a link to the latest release
```

That folder's path is itself a working update address for installations on the same machine, which is how an update is
tried before anything is published. To publish for real, follow [`deploy/RELEASING.md`](../deploy/RELEASING.md): the
commit is tagged `v1.2.3` and pushed, and the release is created from the five files in the release's folder, as an
ordinary release, not a pre-release (GitHub's "latest" address skips pre-releases), in a public repository (GitHub
answers 404 to every address of a private one's releases).

> [!CAUTION]
> Everything pushed is public, each commit's message, author and date with it: `deploy/prepush.py`, installed as the
> repository's pre-push hook, refuses a push that would publish a name its publisher has listed as one never to
> publish, a home folder or a date that is not in UTC.

(GitHub also attaches archives of the tag that it makes itself; the zip made here is the one `SHA256SUMS` vouches
for.)

## Versions

The version is written in one place, `config/__init__.py`. The binary reports it (`geneseeer version`), and
`release.py` asks the binary and names the release, its tag and its `latest.json` after the answer: nothing else is
typed. Which release is the latest is for the publishing side to say (GitHub's own "latest release", or the link in
the folder); an installation only compares that release's version with its own. The updater does not use GitHub's API,
so it works the same against GitHub, any web server holding the same files, or a folder.

## Signatures

A release is signed by whoever publishes the program, and an installation takes an update only if what the release
says of itself (`latest.json`, which names the binary and its SHA-256) carries the signature of a key the program was
built knowing. That key's public half is in `config/signing.py`; the signature is Ed25519, 64 bytes, in
`latest.json.sig`. So an update is the publisher's wherever it was fetched from: taking over the address is not enough
to have anything installed. To check a release by hand, with the files of a release in one folder and this saved as
`geneseeer.pub`:

```text
-----BEGIN PUBLIC KEY-----
MCowBQYDK2VwAyEAz32jTRiB462D8pTRwvOv3GQIkA+pSaJT7VYL15g19Bo=
-----END PUBLIC KEY-----
```

```sh
openssl pkeyutl -verify -pubin -inkey geneseeer.pub -rawin -in latest.json -sigfile latest.json.sig
sha256sum -c SHA256SUMS
```

The other half of the key is the publisher's alone and is never in the repository
(`python3 deploy/release.py --new-key` makes one, for whoever publishes builds of their own, and says where it is kept
and what to write in `config/signing.py`; such builds also name their own repository as the address a new copy starts
with, `update_source` in `config/hosting.py`). `release.py` also refuses a binary built from uncommitted changes,
never replaces a published release with a different binary, does not let an older release added later become the
latest, and refuses to release a source that holds a name its publisher has listed as one never to publish (see its
own notes).

---

**Previous:** [Backups and restore](backups.md) · **Next:** [Maintenance](maintenance.md)
