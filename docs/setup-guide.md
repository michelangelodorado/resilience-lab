# Setup guide: Resilience Lab (v1.0, verified on BIG-IP 21.1.0.4)

How to take the package from a git clone to a ready lab. `check-lab --full` passes all five scenarios on real BIG-IP **21.1.0.4** VEs in UDF (53 checks passed, 0 failed). A first run on 17.5.1.3 taught us the points marked **Learned**: read them before you start. The BIG-IP version matters for scenario 3, see section 1.

## 1. What you need

| Item | Detail |
|------|--------|
| UDF blueprint | 6 VMs per participant: 4 BIG-IP VEs, 1 app-host (Ubuntu 24.04 Server), 1 client (Ubuntu 20.04 Desktop). One environment per participant. |
| BIG-IP version | **21.0 or later for the LTMs.** Hybrid post-quantum key exchange (`X25519MLKEM768`) needs 17.5.1 or later, but on 17.5.1.x bug 2064505 makes TLS 1.2 handshakes fail (`wrong curve`) whenever a hybrid group is listed first, so scenario 3 cannot reach a fully healthy state on 17.5.1.x. The other four scenarios work on 17.5.1.3 (verified). `check-lab` warns on LTMs older than 21.0.0. |
| BIG-IP licences | LTM on the two `-ltm` VEs, DNS (GTM) on the two `-dns` VEs. |
| Network | Management 10.1.1.0/24, external 10.1.10.0/24 and internal 10.1.20.0/24 per environment (section 2). The client must reach the scoreboard host. |
| Scoreboard host | Any host every client can reach (can be the client itself for a single-environment test), with Python 3. |
| Outbound access | The client setup builds OpenSSL 3.5 from GitHub source and downloads Chrome (131 or later) from dl.google.com. Bake both into the image so nothing downloads at boot. |
| This repo | `git clone` on each VM that needs it. If the repo is private, use a read-only token or make it public. |

## 2. Addresses

Three networks per environment: **management** 10.1.1.0/24 (REST and SSH), **external** 10.1.10.0/24 (client-facing: VIPs and DNS listeners) and **internal** 10.1.20.0/24 (BIG-IP to the app host).

| Host | Management | External | Internal |
|------|-----------|----------|----------|
| dc1-dns | 10.1.1.4 | 10.1.10.4 | 10.1.20.4 |
| dc2-dns | 10.1.1.5 | 10.1.10.5 | 10.1.20.5 |
| dc1-ltm | 10.1.1.6 | 10.1.10.6 | 10.1.20.6 |
| dc2-ltm | 10.1.1.7 | 10.1.10.7 | 10.1.20.7 |
| app-host | 10.1.1.8 | | 10.1.20.8 |
| client | 10.1.1.9 | 10.1.10.9 | |

| VIP (external network) | Address |
|-----|---------|
| DC1 login (HTTPS) | 10.1.10.111:443 |
| DC1 transfer (HTTPS after `bigip/transfer-https.sh`; HTTP :80 before) | 10.1.10.112:443 |
| DC2 login (HTTPS) | 10.1.10.121:443 |
| DC2 transfer (HTTPS after `bigip/transfer-https.sh`; HTTP :80 before) | 10.1.10.122:443 |

Names: wide IPs `login.f9f.com` and `transfer.f9f.com`. Backend ports on the app-host: DC1 login 8101 to 8103, DC1 transfer 8111 to 8113, DC2 login 8201 to 8203, DC2 transfer 8211 to 8213, control API on 9000.

How the addresses are used: scenario scripts call the BIG-IP REST APIs on the management addresses and the backend control API at `http://10.1.1.8:9000`. Customers (the client's traffic) use the external network. LTM pool members are the app-host's internal address 10.1.20.8, with SNAT automap on the LTM's internal self IP. iQuery and GTM server addresses use the external self IPs. In the generated tmsh files external is interface `1.1` and internal is `1.2`.

To change anything, edit the PLAN block at the top of `gen-configs.py`, re-run `python3 gen-configs.py`, and set the matching environment variables on the client (`scenarios/lib.sh` lists them).

**Learned: the extra network interfaces come up with no address.** Neither the app-host nor the client configures its second interface by itself, and the BIG-IPs cannot reach the pool members until it does. Do this before anything else (step 2 and step 5).

## 3. Build steps (in this order)

### Step 1. Scoreboard (optional for a first test)
On a server every client can reach (for example a cloud VM), with Docker:
```
cd game
SCOREBOARD_TOKEN=<choose-a-token> SCOREBOARD_ADMIN_PASS=<admin-password> docker compose up -d --build
```
`SCOREBOARD_TOKEN` is what the clients post scores with (it is on every client). `SCOREBOARD_ADMIN_PASS` is the facilitator's password for `/admin`; keep it off the clients. If you leave it out, the token is the admin password.
Scores, the progress feed and the countdown live in a Docker volume, so a restart keeps them. Our scoreboard runs at `https://leaderboard.f5aseanlab.com/` (the client setup uses it by default; override with `SCORE_URL=...`). Open it on the room screen and `/admin` on the facilitator's own laptop (the browser asks for a login: any user name, password = the admin password) for the countdown buttons and **Clear scores** (use it after your test runs, instead of recreating the volume). Without Docker: `SCOREBOARD_TOKEN=<token> nohup python3 game/scoreboard.py 8088 &`. Keep the token for step 5.

Exposure: the board page is public by design and the token travels with every score post, so put the scoreboard behind a TLS reverse proxy (ours is `https://leaderboard.f5aseanlab.com`) and close port 8088 to everything except the proxy (publish it as `127.0.0.1:8088:8088` in `docker-compose.yml` when the proxy runs on the same host). The proxy must pass the `X-Game-Token` header and the POST bodies through unchanged and must not cache `/leaderboard.json`, `/events.json` or `/timer.json`. Check from the client VM: `curl -s https://leaderboard.f5aseanlab.com/leaderboard.json`.

### Step 2. App host (Ubuntu 24.04)
1. **Network first:** `sudo ./app-host/setup-network.sh` gives the unconfigured interface (normally `ens6`) the address 10.1.20.8/24 through netplan and prints the result. Check: `ping -c2 10.1.20.6` once the BIG-IPs are up.
2. Install Docker (`apt install docker.io`), copy `app-host/` over and run `./run-container.sh` (builds the image and starts it with host networking). Fallback without Docker: copy to `/opt/bankapp/`, install `bankapp.service`, `systemctl enable --now bankapp`.
3. Check: `curl localhost:9000/status` lists 12 members, all `ok`. Facilitator status board: `http://<app-host>:9000/ui`.

### Step 3. BIG-IP VEs (all four)
There are two ways, depending on what the VEs already contain.

**A. Fresh VEs.** For each role (`dc1-ltm`, `dc2-ltm`, `dc1-dns`, `dc2-dns`) copy `bigip/<role>.tmsh` and `bigip/apply.sh` to `/var/tmp/` and run `./apply.sh <role>` as root. It sets the hostname and device name, creates the certificate (LTMs), loads the config and saves it.

**B. VEs that already have a build** (our case: devices named `*.f9f.internal`, GTM servers `DC1-DNS` and so on, virtual servers `vs_onlinebanking_login` and `vs_onlinebanking_transfer`). Do not run `apply.sh`: it renames devices. Use the adopt overlay, which keeps your names:
1. Copy `bigip/adopt/<role>.tmsh` and `bigip/apply-adopt.sh` to `/var/tmp/`.
2. As root: `./apply-adopt.sh dc1-ltm` and `./apply-adopt.sh dc2-ltm` first, then `./apply-adopt.sh dc1-dns` (the GTM config syncs to dc2-dns).
3. For an LTM it creates the key and a certificate with a subject alternative name for `login.f9f.com`, the health monitor, the `dcN_*_pool` pools, the cipher rules and group, the client SSL profile and the virtual servers (or points existing ones at the new pools). For the DNS device it re-adds discovered virtual servers to the GTM servers if missing, then loads the GTM pools and wide IPs and enables the sync group.
4. Override names with `LOGIN_VS`, `TRANSFER_VS`, `OLD_POOLS` if yours differ.

Things the first run taught us:
- **Learned:** `tmsh create sys crypto cert` prompts interactively when no SAN is given, so the scripts create the key and the certificate separately, with `subject-alternative-name`.
- **Learned:** GTM pool members must be named `/Common/<gtm-server>:/Common/<virtual-server>`. GTM stores discovered virtual servers under `/Common/`.
- **Learned (GTM fallback):** a GTM pool's default fallback method is `return-to-dns`. When the first pool in a Global Availability wide IP goes offline, GTM then counts that as a successful answer and hands the query to BIND (the old zone file answers with its own static record, TTL 0, flag `aa`) instead of trying the next pool. The generated GTM pools therefore set `fallback-mode none`. Symptom if it is missing: during failover `dig` shows two A records with TTL 0, and `tmsh show gtm pool a <pool>` shows Fallback and Returned to DNS counters rising.
- **Learned:** GTM needs about 40 to 55 seconds to notice that a pool is down or back up. All scenario windows are sized for that.
- **Learned (cipher group):** edit a cipher rule's `dh-groups` freely (it is live), but do not edit a cipher group's membership in place: a group got stuck on a stale cipher list and only a brand-new group recovered it. If that happens, create a fresh group with both rules and point the client SSL profile at it. `cipher-group none` is rejected while TLS 1.3 is enabled.
- Healthy-lab checks on an LTM: `tmsh show ltm pool` (members up) and `tmsh list ltm virtual`.

**Lab hostnames (`f9f.internal`).** Run `bigip/f9f-internal.sh` as root on **both** DNS devices (copy it to `/var/tmp/` first). It creates the zone in ZoneRunner next to the existing `f9f.com` zone (same view, file naming and ownership; it copies the `f9f.com` clause from `named.conf`, with a backup in `/var/tmp`) and creates a DNS Express zone (a nameserver object `local_bind` for 127.0.0.1:53, and an `ltm dns zone` that uses it as its DNS Express server) that pulls the zone from the local BIND, because the lab listener profile has `use-local-bind` off and answers from DNS Express. Records: `dc1-dns`, `dc2-dns`, `dc1-ltm`, `dc2-ltm` (management addresses 10.1.1.4 to .7) and `servicedesk.f9f.internal` -> 127.0.0.1, which on each client is the Service Desk page itself: `https://servicedesk.f9f.internal/` (see the HTTPS section at the end). Check from the client (the BIG-IP cannot query its own listener address): `dig +short dc1-ltm.f9f.internal @10.1.10.4` and `@10.1.10.5`, then `resolvectl query dc1-ltm.f9f.internal`. It is safe to re-run (new serial each time). It was written against the real layout of dc2-dns (`zone "f9f.com."` with a trailing dot, relative file names, profile `dns_lab_fwd`) and tested on a mock of it.

### Step 4. Trust between the BIG-IPs (manual)
Needs admin credentials, so it is not scripted.
- On `dc1-dns`: `bigip_add 10.1.10.6` and `bigip_add 10.1.10.7`.
- On `dc2-dns`: `bigip_add 10.1.10.6`, `bigip_add 10.1.10.7`, then `gtm_add 10.1.10.4`.
- Check on a DNS device: `tmsh show gtm iquery` and `tmsh show gtm server` (all available).
- Check the answer: `dig +short @10.1.10.4 login.f9f.com` returns 10.1.10.111.

Do the trust steps once on a golden environment and capture it as the UDF blueprint.

### Step 5. Client VM (Ubuntu 20.04)
1. **Network and DNS are set by the setup script (step 2 below).** It gives the external interface (`ens6`) the address 10.1.10.9/24 and sends only `f9f.com` and `f9f.internal` lookups to the F5 DNS listeners (10.1.10.4 and 10.1.10.5) through a networkd netplan file, `/etc/netplan/60-external.yaml` (NetworkManager leaves the interface unmanaged on this image). All other names keep using the normal resolver, so downloads and GitHub still work. Override with `EXT_IF`, `EXT_IP` or `DNS_LISTENERS`, or skip it with `SKIP_DNS=1`. Check afterwards:
   ```
   ip -br a; ping -c2 10.1.10.111
   resolvectl status ens6        # DNS Servers 10.1.10.4 10.1.10.5, DNS Domain ~f9f.com ~f9f.internal
   resolvectl query login.f9f.com   # 10.1.10.111 (needs the BIG-IPs up)
   ```
   If `netplan apply` says "File exists", `networkctl` shows the interface state and `ip addr flush dev ens6` before re-applying clears it. If your interface is not called `ens6`, set `EXT_IF` (see `ip -br a`).
2. Run the setup with the scoreboard settings:
   ```
   sudo client/setup-client.sh
   ```
   The scoreboard token defaults to the lab token (`f5@dmin123`) or the one saved by an earlier run in `/etc/profile.d/resilience-lab.sh`; pass `SCORE_TOKEN=<token>` only if the scoreboard uses a different one. A rerun keeps the saved `BIGIP_PASS` too.
   It builds OpenSSL 3.5 into `/opt/ossl35` (a few minutes) with an ML-KEM self-test, installs the `game` and `check-lab` commands from a copy in `/opt/resilience-lab`, and sets the external address and split DNS (above), and writes `/etc/profile.d/resilience-lab.sh`. It also sets `BIGIP_PASS` to the lab password (`f5@dmin123`); edit that file if yours differs, or for any non-default addresses. The setup also puts a **Service Desk** icon on every user's Desktop (and in `/etc/skel`, so new users get it), already marked executable so XFCE does not show the "Untrusted application launcher" prompt. The Service Desk launcher starts the game through a login shell, so the page sees every variable in that file, including `GAME_SCORE_URL` and `GAME_SCORE_TOKEN` (how scores reach the scoreboard). If you run the scripts with `sudo`, use `sudo -E` so the password variable survives.
3. **Learned: `git pull` does not update the installed copy.** After any pull, run `sudo ./client/update-client.sh`, or run `./client/check-lab.sh` and `./scenarios/...` straight from the clone. Otherwise `game` and `check-lab` run old scripts.
4. **Chrome 131 or later** is installed by the setup script (it downloads Google's .deb, so the build needs internet access) and set as the default browser. Check with `google-chrome --version`. Participants use it in scenario 3: open `https://login.f9f.com/` (the certificate is trusted, see the end of this guide; by IP address Chrome would warn), then DevTools (F12), Security, Connection, which must say `X25519MLKEM768`. On an already-built client, re-running `setup-client.sh` only adds what is missing (OpenSSL is skipped).
5. Install `dig` (`apt install dnsutils`) if participants should query by hand: `@10.1.10.4`.

### Step 6. Snapshot the golden environment
`setup-client.sh` and the other build steps run **once**, on the golden environment. Participant environments are copies of its snapshot, so nothing is built per participant.

Before the snapshot, on the client: `export BIGIP_PASS='f5@dmin123'; sudo -E ./client/prepare-snapshot.sh`. It resets the backend and all five scenarios to their healthy state and deletes `~/.game` (the game stores a player id there; clones that share it would be one player to the scoreboard) and shell history. Then run `check-lab` once (read-only), and snapshot without opening the game again. If you ever used `game` on the golden client, run the script first anyway. Capture the six VMs, with trust done and the scoreboard URL and token baked in, as the UDF blueprint. Deploy one environment from it and run the acceptance test below before cloning for the room.

## 4. Acceptance test (per environment)

Run it from the client, from the clone or after `update-client.sh`:
```
export BIGIP_PASS='f5@dmin123'
check-lab                 # read-only, about a minute
check-lab --full          # all five scenarios: break, check fails, fix, check passes (about 20 minutes)
check-lab --only 3        # one scenario
```
The report is saved to `/tmp/check-lab-report.txt` (paste it back if anything fails); detail is in `/tmp/check-lab.log`. A full run takes long enough to lose an SSH or console session, so run it in `tmux` (`tmux new -s lab`) or with `nohup`. If a run was cut off, put the lab back with `for n in 1 2 3 4 5; do ./scenarios/s$n/reset.sh; done`.

The read-only run checks: reachability, the 12 backend members, BIG-IP versions, LTM and GTM objects and sync, the four VIPs, DNS answers from both listeners, the four TLS client types, the game CLI, a browser, and the leaderboard.

**Verified:** `check-lab --full` on BIG-IP 21.1.0.4: S1 to S5 all fail while broken and pass after the reference fix, and the four TLS client types (mobile app, current browser, older TLS 1.3, TLS 1.2) all connect on the healthy config. On 17.5.1.3 the same run passed S1, S2 and S3's mechanics, but S3's healthy state fails there (bug 2064505) and S4 and S5 needed the two fixes described above: the checks wait for DNS to return to DC1, and the GTM pools use `fallback-mode none`. The only remaining warning is the leaderboard, which just needs the scoreboard running.

Also open the game page (`game web`), take one ticket and press Verify fix and resolve, and open a VIP URL in the browser to see the bank page.

## 5. Day-of tasks
- Start the scoreboard and open the board on the room screen.
- Deploy the participant environments and run `check-lab` on a few of them.
- Keep one spare environment untouched.
- Facilitator operations and recovery commands are in `docs/facilitator-guide.md`.

## 6. Things that can still differ on another build
- `net vlan` / `net self` syntax and the data interface name (we assume external `1.1`, internal `1.2`).
- Names of existing objects in a pre-built environment (devices, VLANs, GTM servers, virtual servers): use the adopt path and the `LOGIN_VS` / `TRANSFER_VS` overrides.
- Whether `bigip_add` and `gtm_add` are the right trust steps for the chosen version.
- Scenario timings assume monitor interval 5 / timeout 16, a 30 second TTL and GTM detection of 40 to 55 seconds.
- Other BIG-IP versions: 21.1.0.4 is the verified one. On 17.5.1.x scenario 3 cannot be fully healthy (bug 2064505). Run `check-lab --full` after any image change.


**Old browsers for S3.** `client/setup-client.sh` calls `client/setup-oldbrowser.sh`, which downloads Firefox from Mozilla into `/opt/firefox` (the client needs internet access) and adds two Desktop icons, *Old Browser (no PQC)* and *Old Client (TLS 1.2)*. Skip with `SKIP_FIREFOX=1`, rerun alone with `sudo ./client/setup-oldbrowser.sh`.

**Trusting the certificates (padlocks in Chrome and Firefox).** `client/trust-certs.sh` (called by `setup-client.sh`, skip with `SKIP_TRUST=1`) reads the self-signed certificates of the login VIPs (10.1.10.111 and .121), the transfer VIPs (10.1.10.112 and .122) and the Service Desk page's own certificate, and trusts them in the system store (curl, python), in Chrome (per-user NSS database `~/.pki/nssdb`, also in /etc/skel; it must be reopened afterwards: `pkill -x chrome`, then start it from the desktop) and in Firefox (`/opt/firefox/distribution/policies.json`). The lab must be up when it runs. It uses the lab OpenSSL (3.5, read from `/etc/profile.d/resilience-lab.sh`), because the system one cannot offer post-quantum and the DC1 login VIP refuses it while S3 is broken. Rerun it whenever a BIG-IP certificate is replaced. It ends with a check that prints `Verify return code: 0 (ok)` for each certificate. Run it in the golden environment before the snapshot, after the old-browser setup, so Firefox is covered.

**Learned: Chrome ignores the common name.** A certificate needs a Subject Alternative Name or Chrome shows `NET::ERR_CERT_COMMON_NAME_INVALID`, however it is trusted. The DC1 login certificate (made before the scripts, without SAN) had to be replaced: run `bigip/fix-login-cert.sh` in the BIG-IP shell on each LTM (`FORCE=1` skips the check). It creates `login.f9f.com-san.crt` with the same key and points `bank_clientssl` at it; the PQC cipher group, the VIP and the pool are untouched. It does nothing if the certificate already has the SAN. Also, the DC1 and DC2 certificates share the same subject name but have different keys, so OpenSSL's store cannot hold both: the check in `trust-certs.sh` verifies each certificate against its own VIP, and Chrome trusts each one exactly.

**HTTPS on the transfer service (padlock on transfer.f9f.com).** `bigip/transfer-https.sh` moves the existing transfer virtual server (for example `vs_onlinebanking_transfer`) from port 80 to 443 in place: same name, same pool (so scenario 2 is unchanged), plus a separate client-ssl profile `bank_transfer_clientssl` (default ciphers, certificate for `transfer.f9f.com`; S3's PQC profile is not involved). Run it as root in the BIG-IP shell, in this order: `./transfer-https.sh dc1` on dc1-ltm, `./transfer-https.sh dc2` on dc2-ltm, then `./transfer-https.sh dns` on dc1-dns (and on dc2-dns if the GTM config does not sync), because the GTM servers list the transfer virtual servers by address and port and must follow to :443. Copy it to `/var/tmp` or fetch it from GitHub pinned to a commit. Add `http` as a second argument to go back to port 80. The repo defaults now probe `https://10.1.10.112/transfer` (the game, the Service Desk tile, S2's check and `check-lab`; override with `DC1_TRANSFER_URL` / `DC2_TRANSFER_URL`). **Use the new client and app-host code only after the BIG-IPs are switched**, or the Transfer tile and S2 show the transfer service as down. Then `sudo ./client/trust-certs.sh` on the client (it trusts four certificates: login and transfer, DC1 and DC2). The account page's Transfer money button points to `https://transfer.f9f.com/transfer`; set `TRANSFER_LINK` for the bank app to change it.

**HTTPS for the Service Desk page.** `client/setup-https.sh` (called by `setup-client.sh`, skip with `SKIP_HTTPS=1`) creates a certificate for `servicedesk.f9f.internal` (also `localhost` and 127.0.0.1) in `/etc/resilience-lab/tls/` and keeps it on reruns, so clones of the golden environment share it. `trust-certs.sh` then trusts it in the system store, Chrome and Firefox. When the certificate files exist, `game web` serves **https://servicedesk.f9f.internal** (plain http on that port is then refused) and opens that address; without them it stays on http. To switch on an existing client: `git pull; sudo ./client/update-client.sh; sudo ./client/setup-https.sh; sudo ./client/trust-certs.sh; pkill -f "game web"`, then quit and reopen Chrome. To go back to http, delete the two files in `/etc/resilience-lab/tls/`.

**No port in the Service Desk address.** With the certificate in place, `game web` listens on the standard HTTPS port, so the address is just `https://servicedesk.f9f.internal/`. A non-root user may only bind ports above 1023, so `setup-https.sh` sets `net.ipv4.ip_unprivileged_port_start=443` (persisted in `/etc/sysctl.d/60-resilience-lab-ports.conf`). If that cannot be set, or there is no certificate, the game falls back to port 8080 by itself. Without a certificate it is `http://servicedesk.f9f.internal:8080`.

**Participant account (instead of admin).** `bigip/create-participant-user.sh` creates `user` / `bigip123` with the Resource Administrator role and a tmsh shell. From the client, once: `./bigip/create-participant-user.sh all` (uses the admin account over REST on all four BIG-IPs, then logs in as the new user to prove it works). Or run it with no argument in the shell of each BIG-IP. Users do not sync between devices, so every BIG-IP needs it. Override with `PARTICIPANT_USER`, `PARTICIPANT_PASS`, `PARTICIPANT_ROLE`. Check once on a clone that this role can do all five reference fixes (the DNS objects in S4 and S5 are the ones to confirm). If your password policy rejects `bigip123`, the script prints the BIG-IP error.
