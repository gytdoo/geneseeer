[Geneseeer](../README.md) › [Documentation](README.md) › Maintenance

# Maintenance

What a copy needs now and then, and what it does for itself.

| Task | How | How often |
|:---|:---|:---|
| Update the binary | **Check for updates**, then **Update**, in Settings → Server, or `./geneseeer update` (as the system service, only the command) | When there is a new release |
| Update the source | Replace the code (or `git pull`), then `./geneseeer setup` and `./geneseeer restart` | When there is a new release |
| Take in security fixes | From the source, `./geneseeer setup`; the released binary, by updating to the latest release; a binary you build yourself, `deploy/build.sh --relock` | Every month or two |
| Set a lost admin password | `./geneseeer login NAME`, on the server | When one is lost |
| Logs, expired sessions, pictures and files nothing uses | Nothing to do: they are kept in check on their own | Daily, and a log at about 2 MB |

**On this page**

- [Updating](#updating)
- [Security updates](#security-updates)
- [Logs](#logs)
- [Sessions](#sessions)
- [Pictures and files nothing uses](#pictures-and-files-nothing-uses)
- [A lost admin password](#a-lost-admin-password)

## Updating

For the binary, see [Updates](updates.md). From the source, replace the code (or `git pull`), then run
`./geneseeer setup` and `./geneseeer restart`. The database is brought up to date when the new version starts, after a
backup of it as it was.

## Security updates

From the source, `./geneseeer setup` installs the latest fixes within the supported series of each library (see
`requirements.txt`). For the binary, run `deploy/build.sh --relock` to take them in and build again. Python itself,
and the OpenSSL and SQLite inside it, are the version named at the top of `deploy/build.sh` (`PY_VERSION`,
`PY_RELEASE`, `PY_SHA256`): change those three to take in a newer one. Every month or two is sufficient.

## Logs

The activity log starts a new file at about 2 MB and keeps the previous two; `errors.log` beside it holds the
technical details of errors. Settings → Activity reads and downloads them.

## Sessions

Logins that have expired are cleared from the database daily.

## Pictures and files nothing uses

Once a day, a picture or a file to download that nothing in the database names any more (one a restore left behind,
say) is deleted once it has gone unused for a day, and the activity log says how many and how large. It waits for a
backup or a restore under way, and checks each file again just before deleting it. The logo is kept, and so are the
backups' own copies.

## A lost admin password

On the server, `./geneseeer login NAME` sets a new one.

```sh
./geneseeer login NAME
```

---

**Previous:** [Updates and signing](updates.md) · **Next:** [Security model](security-model.md)
