# Security

## Reporting a problem

Report a security problem privately, through GitHub's private vulnerability reporting: open this repository's
**Security** tab and select **Report a vulnerability**. Only you and the maintainers see the report.

Please do not open an issue, a pull request or a discussion for it: those are public.

What helps in a report:

- The version: what `./geneseeer version` prints. Say whether it runs as the binary or from the source, and
  whether it runs behind a reverse proxy.
- Who can do it: someone not logged in, the guest, an email login, a local account, an admin.
- What they reach that they should not: a page, a file, a setting, data of another login.
- The steps that show it, as few as will do, and what happened.
- A fix, if you have one in mind.

Leave out real names, addresses, passwords and other private data, yours and anyone else's. A copy restored
from the sample data (`geneseeer-demopolis.zip`, see [Try it with sample data](README.md#try-it-with-sample-data))
is a good place to show a problem.

## Supported versions

Only the latest release is supported. A fix comes as a new release.

| Version | Supported |
|---|---|
| The latest release | Yes |
| Any earlier release | No: update to the latest |

To update the binary, select **Check for updates** in Settings → Server, or run `./geneseeer update` on the
server (see [Updates](docs/updates.md)). From the source, see [Maintenance](docs/maintenance.md#updating).

## How releases are signed

Every release is signed by its publisher. Its `latest.json` names the binary and the source zip with their sizes
and SHA-256 checksums, and `latest.json.sig` holds the publisher's Ed25519 signature of that file. An
installation installs an update only if the signature is from a key the program was built knowing
(`config/signing.py`), wherever the release was downloaded from.

To check a release by hand, follow [Signatures](docs/updates.md#signatures) in the documentation: it gives
the public key and the two commands, `openssl pkeyutl -verify` and `sha256sum -c SHA256SUMS`.

## How Geneseeer is kept safe

The documentation's [Security model](docs/security-model.md) says what the program does to protect a copy: logins
and their limits, permissions checked on the server, files and their links, and request limits; and
[Running it on a server](docs/server.md#https) sets out HTTPS.
