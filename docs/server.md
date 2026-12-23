[Geneseeer](../README.md) › [Documentation](README.md) › Running it on a server

# Running it on a server

Geneseeer runs on a server as it does anywhere. This chapter is what a server adds: a folder of its own, starting on
boot, the firewall, HTTPS and the names people use, and moving a copy to another server.

**On this page**

- [A folder of its own](#a-folder-of-its-own)
- [The system service](#the-system-service)
- [The firewall](#the-firewall)
- [Reaching it from the internet](#reaching-it-from-the-internet)
- [HTTPS](#https)
- [Behind nginx](#behind-nginx)
- [Behind Caddy](#behind-caddy)
- [Any other proxy](#any-other-proxy)
- [HTTPS only](#https-only)
- [Host names](#host-names)
- [Moving to another server](#moving-to-another-server)

## A folder of its own

**On a server,** put it in a folder of its own outside home folders, owned by the account that will run it, and start
it there:

```sh
sudo mkdir /opt/geneseeer && sudo chown $USER: /opt/geneseeer
mv geneseeer /opt/geneseeer/ && cd /opt/geneseeer && chmod +x geneseeer && ./geneseeer
```

## The system service

To start the server on boot (Linux), run `./geneseeer service`. It prints a systemd unit written for this
installation, with the steps that install it (said again below the unit when it is shown in a terminal). Settings →
Server shows whether the server is running as a system service.

The system service runs as whoever runs `./geneseeer service`: choose an account that will stay.

| To | Run, on the server |
|:---|:---|
| Print the unit for this installation, with the steps that install it | `./geneseeer service` |
| Restart or stop the server | `./geneseeer restart`, `./geneseeer stop` |
| Start it again after a stop | `sudo systemctl start geneseeer` |
| Start it again after systemd gave up on it | `sudo systemctl reset-failed geneseeer && sudo systemctl start geneseeer` |
| Install an update | `./geneseeer update`, as the service's account ([As a system service](updates.md#as-a-system-service)) |
| Restore a backup | `./geneseeer stop`, `./geneseeer restore FILE`, then `sudo systemctl start geneseeer` ([On the server](backups.md#on-the-server)) |

> [!IMPORTANT]
> systemd counts every start of the service, a restart's too (Settings → Server, `./geneseeer restart`, an update),
> and gives up on it once 30 have come within 15 minutes, so that a start that cannot work is not tried every few
> seconds for good. `./geneseeer status` then says so, and how to start it again:
>
> ```sh
> sudo systemctl reset-failed geneseeer && sudo systemctl start geneseeer
> ```

Plain `./geneseeer` starts nothing where the server runs as the system service, and says so. An old systemd and
SELinux each change what `./geneseeer service` writes: see the notes under [Where it runs](install.md#where-it-runs).

## The firewall

With a firewall (Ubuntu's ufw here), open the port people will use:

```sh
sudo ufw allow 8000/tcp                     # Geneseeer's own port, as it starts
sudo ufw allow 80/tcp && sudo ufw allow 443/tcp     # HTTPS served by Geneseeer itself (Option 1)
```

(HTTPS through nginx opens its own ports once nginx is installed: see [Behind nginx](#behind-nginx).)

> [!WARNING]
> Where `sudo ufw status` says `inactive`, keep your own way in before turning it on: `sudo ufw allow OpenSSH`, then
> `sudo ufw enable`.

## Reaching it from the internet

It is made for a school's or a company's own network. A copy that can be reached from the internet should sit behind a
reverse proxy: nginx, as [Behind nginx](#behind-nginx) sets it out. Geneseeer's own web server answers 128 connections
at a time and gives each request the time a slow line needs to send it: someone who keeps that many slow connections
open, opening each again as it is closed, can keep everyone else waiting. nginx takes thousands of slow connections in
its stride and, by default, passes each request on only once it has all arrived, with its length. It also gives the
copy HTTPS.

How a request reaches Geneseeer, with a reverse proxy and without one:

```mermaid
flowchart LR
    browser(["Browser"])
    proxy["nginx or Caddy<br>HTTPS on port 443"]
    app["Geneseeer<br>port 8000 as it starts"]
    data[("Data folder")]
    browser -->|"HTTPS"| proxy
    proxy -->|"HTTP to 127.0.0.1:8000<br>with Host,<br>X-Forwarded-For,<br>X-Forwarded-Proto"| app
    browser -.->|"or straight to it:<br>HTTP, or HTTPS<br>with its own certificate"| app
    app --> data
```

With the proxy on the same server, **Listen on** set to **This server only** leaves no way to Geneseeer but through it
([step 3](#3-keep-geneseeer-behind-nginx) below).

## HTTPS

By default the app serves plain HTTP. That is common on an internal network, but it means a password could be read by
someone able to capture traffic on that network. HTTPS requires a certificate for the name people use to reach the
app. There are two options, both configured in Settings → Server:

| | Its own certificate (Option 1) | Behind nginx (Option 2) | Behind Caddy (Option 2) |
|:---|:---|:---|:---|
| The certificate | Yours: its path and its key's, entered on Settings → Server | Yours, named in nginx's site | Caddy's own, where the name can be reached from the internet; otherwise yours (`tls`) |
| Slow senders | Reach Geneseeer, whose own time limits apply | Held by nginx, which passes each request on whole | Reach Geneseeer, whose own time limits still apply |
| A browser that stops taking a download | Has five minutes to take more | Has five minutes (`send_timeout 300s`) | Has about a minute |

### Option 1: a certificate on the server

Enter the paths of the certificate and its private key, and Geneseeer serves HTTPS itself with nothing else to
install. Keep the pair where the account that runs Geneseeer can read it, the key readable by that account alone
(typed as that account):

```sh
sudo install -d -o $USER -m 700 /etc/geneseeer
sudo install -o $USER -m 644 certificate.pem /etc/geneseeer/certificate.pem
sudo install -o $USER -m 600 key.pem /etc/geneseeer/key.pem
```

If the certificate cannot be used (a file is missing or unreadable, the key does not match), the server does not fall
back to plain HTTP on the network: it answers on the server itself only (`http://localhost:PORT/`; from another
computer, `ssh -L 8443:localhost:PORT SERVER`, then `http://localhost:8443/`), says why in the log, and an admin there
can put it right. The log warns when the certificate has less than two weeks left.

An address typed with `http://` is sent on to the same address over HTTPS: on port 443, by a redirect that answers on
port 80 beside it (where port 80 is free); on any other port, by that port itself, at once. A name the server does not
answer to gets a one-line answer saying to type `https://`.

### Option 2: a reverse proxy

Run nginx or Caddy in front of Geneseeer, as set out below. Nothing needs enabling: requests forwarded over HTTPS are
recognized, and their cookies are marked secure. Only the proxy is trusted to report a visitor's address: by default a
proxy on the same server, or the address entered as **Proxy address**. The proxy must pass on the `Host` header as the
browser sent it, with its port. It must leave the size of an upload to Geneseeer, which holds each login to its own
limits (an admin's largest file is 100 GB unless changed). It should receive each request whole and pass it on with
its length, so that slow senders tie up the proxy, not Geneseeer: a body passed on in pieces, without its length, is
refused. And it must pass each download on as the browser takes it, without reading ahead.

The page's **Help** (under HTTPS setup) covers both options, with the lines below filled in for the copy, and the page
shows whether HTTPS is in use.

## Behind nginx

On Debian and Ubuntu, if Geneseeer serves HTTPS itself (Option 1), move it off ports 443 and 80 first (Port back to
8000, the certificate files cleared, and a restart): nginx takes port 80 as it is installed, and 443 once its site is
enabled. Then put the two sites below in one file, in place of nginx's own:

```sh
sudo apt update && sudo apt install nginx
sudo nano /etc/nginx/sites-available/geneseeer
sudo ln -s /etc/nginx/sites-available/geneseeer /etc/nginx/sites-enabled/
sudo rm /etc/nginx/sites-enabled/default
sudo nginx -t && sudo systemctl reload nginx
sudo ufw allow 'Nginx Full'                 # with a firewall: ports 80 and 443 (the profile comes with nginx)
```

To go back to Option 1 later, free the ports first: `sudo systemctl disable --now nginx`.

### 1. Choose the name

Choose the name people will use, under your organization's own domain, so that a trusted certificate can be issued for
it. Add it to **Extra names** on Settings → Server, and make a DNS record that points it at the proxy.

> [!IMPORTANT]
> Until the name is in Extra names, every request for it is refused (**Request not accepted**). On a new installation,
> open the setup link at the server's own address first (`http://localhost:8000/welcome/…` on the server itself).

### 2. Give nginx a site

Give nginx a site for that name, with its certificate and key, that hands every request on to Geneseeer:

```nginx
server {
    listen 443 ssl;
    server_name maps.example.org;
    ssl_certificate     /path/to/certificate.pem;
    ssl_certificate_key /path/to/key.pem;
    client_max_body_size 0;
    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_read_timeout 600s;
        proxy_buffering off;
        send_timeout 300s;
        proxy_set_header Host $http_host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-For $remote_addr;
    }
}
```

What the lines are for:

| Line | What it is for |
|:---|:---|
| `client_max_body_size 0` | Leaves the size of an upload to Geneseeer. nginx's own limit is 1 MB. |
| `proxy_read_timeout 600s` | Waits for the answer to a large upload. |
| `proxy_buffering off` | Passes each download on as the browser takes it. By default, nginx reads up to 1 GB ahead and then stops reading, which can cut a larger file short. |
| `send_timeout 300s` | Gives a browser that stops taking a download (a laptop closed, Wi-Fi lost, Pause pressed) five minutes to take more, as Geneseeer does. A download that stalls longer is cut; it can be taken up again where it stopped. |
| `proxy_set_header Host $http_host` | Passes on the name with the port the browser used. |
| `X-Forwarded-Proto $scheme` | Says the request came over HTTPS. Without it, every login and form is refused (**Request not accepted**), and cookies are not marked secure. |
| `X-Forwarded-For $remote_addr` | Passes on the visitor's own address. Without it, every visitor shares one address and one limit on failed logins, and everyone counts as outside the network, so files kept inside the network and backup downloads are refused to all. |

> [!WARNING]
> Keep `Host $http_host`. `$host` drops the port, which works only on port 443: on any other port, every login and
> form is refused.

nginx keeps each upload in its temporary folder until all of it has arrived, whoever sends it, logged in or not. Give
that folder (`--http-client-body-temp-path` in `nginx -V`) room for the largest uploads at once. If the copy can be
reached from the internet, set `client_max_body_size` to the largest file anyone uploads (`20g`, say) instead of 0.

With nginx on another server, `proxy_pass` names this server's address instead, and that server's address goes in
**Proxy address** on Settings → Server. It applies after a restart; until then, logins through that proxy are refused.

To send `http://` addresses to HTTPS, add a second site. As port 80's default, it also answers the server's own
address, which would otherwise show "Welcome to nginx!":

```nginx
server {
    listen 80 default_server;
    server_name maps.example.org;
    return 301 https://maps.example.org$request_uri;
}
```

### 3. Keep Geneseeer behind nginx

Once it works, with nginx on this server, set **Listen on** to **This server only** and restart, so that nothing
reaches Geneseeer but through the proxy.

### 4. Check it

To check, open Settings → Server at the HTTPS address. The tag beside HTTPS reads **In use (through a reverse proxy)**,
and Settings → Users & permissions (**Active in the last 15 minutes**) shows your own address. If it shows the proxy's
address, the proxy is not passing on `X-Forwarded-For`, and every visitor shares one address and one limit on failed
logins. Then download a file larger than 1 GB to a laptop on Wi-Fi: it should arrive whole.

## Behind Caddy

Caddy needs only its simplest site (tested with Caddy 2.11):

```caddyfile
maps.example.org {
    reverse_proxy 127.0.0.1:8000
}
```

- Caddy gets a certificate for the name itself when the name can be reached from the internet. Otherwise, add the line
  `tls /path/to/certificate.pem /path/to/key.pem` inside the site.
- It passes on `Host` as the browser sent it, sets `X-Forwarded-For` and `X-Forwarded-Proto`, and passes each download
  on as the browser takes it. Logins, forms, uploads, downloads and visitors' addresses work as they do behind nginx.
- A browser that stops taking a download has about a minute before Caddy cuts it, not five (its own limit, over
  HTTP/1.1 and HTTP/2 alike).
- Unlike nginx, it passes each request on as it arrives, not whole. Slow senders reach Geneseeer, whose own time
  limits still apply, and a body sent without its length is refused (some scripts send one; browsers never do).
- With Caddy on another server, `reverse_proxy` names this server's address, and that server's address goes in **Proxy
  address**.

## Any other proxy

Any other proxy must do the same:

- pass on `Host` as the browser sent it;
- add `X-Forwarded-For` and `X-Forwarded-Proto`;
- pass each upload on with its length;
- pass each download on as the browser takes it.

## HTTPS only

**HTTPS only** on the same page tells browsers to use HTTPS for this host name from then on (the
`Strict-Transport-Security` header, for a year).

> [!CAUTION]
> It is off by default: it applies to every service under the same name and cannot be withdrawn quickly, so switch it
> on only once everything under the name is served over HTTPS.

## Host names

To reach the app by name (for example `maps.example.org`), add the name under **Extra names** in Settings → Server and
create a DNS record that points it at the server. The page shows whether each name resolves to this server, resolves
to another address, or is not in DNS.

**Address for links**, beside it, is what Copy link puts before a file's address (such as `https://maps.example.org`),
for links sent out of the network; empty, the address the page is open at. It is http:// or https://, a host name or
an IP address, and a port if it needs one, and nothing else; changing it asks for the admin's password. Its name
must be one this server answers to (its own, or one of **Extra names**), or every link copied would be refused: Save
says so. It changes nothing about where the server listens.

## Moving to another server

To move Geneseeer to another server, do one of these:

- **Copy the data folder:** stop the server and copy the whole folder to the new one before its first run, with a tool
  that keeps hard links (`cp -a`, `rsync -aH`, `tar`): backups share their unchanged pictures and files that way, and
  a plain copy (a file manager, `scp -r`, a network share) writes them again for every backup. Or leave `backups/`
  behind. Everything comes, the old server's own settings too.
- **Restore a backup on the setup page:** on the old server, select **Back up now** on Settings → Backups and download
  that backup (it holds what **Contents** there says: pictures and files, settings, and the activity log if selected).
  Start the new server, open its setup link and drop the backup on the page, up to 250 MB. Its data, accounts, the
  place's settings and its activity log come; the new server keeps its own server settings.
- **Restore a backup with the command:** copy the backup to the new server and, with the server stopped, run
  `./geneseeer restore FILE` there, for a backup of any size. The same comes as on the setup page, and with
  `--with-settings` the backup's server settings too. As the system service: `./geneseeer stop`,
  `./geneseeer restore FILE`, then `sudo systemctl start geneseeer`.

[Backups and restore](backups.md) says what a backup holds and what a restore brings.

---

**Previous:** [Installing and first run](install.md) · **Next:** [Using the app](using.md)
