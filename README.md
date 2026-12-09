# Resilience lab: keep Five Nines Financial online (v1.7)

A hands-on, ~90-minute workshop game for the NTT / F5 banking resilience workshop. Each participant gets an isolated lab (4 BIG-IP VEs, 1 app host, 1 client), diagnoses a failing banking service for the fictional **Five Nines Financial**, and fixes the BIG-IP configuration so failover is automatic. A proof check verifies real behaviour and the score goes to a live leaderboard. Five scenarios: login grey failure, transfer backup, post-quantum TLS, wide IP missing DC2, high TTL.

**Status:** `check-lab --full` passes all five scenarios on real BIG-IP **21.1.0.4** VEs in UDF (each fails while broken and passes after the reference fix). The local tests (`tests/`) run against a mock BIG-IP, so they prove the script and scoring logic, not BIG-IP behaviour. Still to do: play every ticket by hand with a stopwatch, and the snapshot dry run. The newest additions (HTTPS on the transfer VIPs, the certificate fixes, the old-browser icons) were checked on the lab by hand; the BIG-IP scripts for them are described in `docs/setup-guide.md`. See "Things to verify" and `docs/`.

## Screenshots

These come from the local test setup (mock BIG-IP), so they show what participants see, not a real lab run.

**The game page** is a Service Desk ticket UI (runs on the client, `game web`). Each scenario is an incident ticket (INC-0101 to INC-0105) with priority, business impact, a customer description, an L1 support analysis and an activity log. Hints are work notes from a "senior engineer" (with their point cost), and the buttons are Verify fix, Ask a senior engineer, Roll back my changes and Put on hold. The network diagram is an attachment, and so are the packet captures on the S5 ticket. **End game** in the page header heals the whole lab and clears everything on the client, keeping the final score on the leaderboard (`game restart` in a terminal also removes the leaderboard entry; there is no button for it).

![Ticket in progress](docs/images/game-page.png)

![Ticket resolved](docs/images/game-page-resolved.png)

The **Network diagram** is an attachment on the game page (the "Attachments" panel and the header link). It shows the lab: external users, both data centres with their firewalls, DMZ and internal zone, the BIG-IP devices and the backend members, so participants can trace the path from customer to server while they investigate. The source is `game/web/architecture.svg`.

![Network diagram](docs/images/network-architecture.png)

**The leaderboard ("Hall of Uptime")**: a workshop countdown (facilitator controls at `/admin`, behind a browser login), the current leader, a column per scenario, a "live" pill for "working on it", `skipped`, and a live progress feed for the room screen.

![Leaderboard](docs/images/leaderboard.png)

**The Five Nines Financial bank pages** that customers (and participants) see, served by the app host through the BIG-IP. After signing in, the account page has quick actions (Transfer money links to the transfer service) and a Sign out link:

| Healthy sign-in | Account summary |
|---|---|
| ![Sign in](docs/images/bank-signin.png) | ![Accounts](docs/images/bank-accounts.png) |
| **Login failing (scenario S1)** | **Transfer failing (scenario S2)** |
| ![Login failing](docs/images/bank-login-failing.png) | ![Transfer failing](docs/images/bank-transfer-failing.png) |

## Guides

- [`docs/setup-guide.md`](docs/setup-guide.md): build the lab, step by step.
- [`docs/facilitator-guide.md`](docs/facilitator-guide.md): run the workshop.

## Contents

| Path | What |
|------|------|
| `gen-configs.py` | Generates the four tmsh merge files. All IPs and ports are in the PLAN block at the top. |
| `bigip/*.tmsh` | Generated configs: `dc1-ltm`, `dc2-ltm`, `dc1-dns`, `dc2-dns`. |
| `bigip/apply.sh` | Sets hostname/device name, creates the cert (LTMs), loads the config. |
| `bigip/apply-adopt.sh`, `bigip/adopt/*.tmsh` | The same for environments that already have a build (keeps device and object names). |
| `bigip/f9f-internal.sh` | Creates the `f9f.internal` lab hostnames on the DNS devices (ZoneRunner zone plus DNS Express). |
| `bigip/transfer-https.sh` | Moves the transfer virtual server from :80 to :443 in place (LTMs, then `dns` for the GTM servers). |
| `bigip/fix-login-cert.sh` | Replaces a login certificate that has no Subject Alternative Name (Chrome rejects those). |
| `app-host/bankapp.py` | Fake bank: 12 pool members on 12 ports, plus a chaos control API on :9000. Account page with quick actions and Sign out. |
| `app-host/Dockerfile`, `docker-compose.yml`, `run-container.sh`, `bankapp.service` | Run the app as a container (preferred; host networking), or as a systemd service. |
| `client/setup-client.sh` | Client VM (Ubuntu 20.04) setup: builds OpenSSL 3.5 into `/opt/ossl35` with an ML-KEM self-test, installs the `game` CLI and its environment, split DNS, the Desktop icon, and calls the three scripts below. |
| `client/setup-oldbrowser.sh` | Firefox with two Desktop icons for S5: *Old Browser (no PQC)* and *Old Client (TLS 1.2)*. |
| `client/setup-https.sh` | Certificate for the Service Desk page (`https://servicedesk.f9f.internal/`) and the sysctl that lets it use port 443. |
| `client/trust-certs.sh` | Trusts the login and transfer certificates (both data centres) and the Service Desk one in the system store, Chrome and Firefox. |
| `client/update-client.sh`, `client/prepare-snapshot.sh`, `client/check-lab.sh` | Refresh the installed copy; clean the golden environment before the snapshot; the acceptance check. |
| `game/webui.py`, `game/web/index.html` | Local web version of the game for the client browser (`game web`: https://servicedesk.f9f.internal/ once the client has its certificate, else http://127.0.0.1:8080). Same logic, state and leaderboard as the CLI. |
| `game/game.py`, `game/scoreboard.py` | The `game` CLI and the leaderboard server (Docker, `game/docker-compose.yml`). |
| `scenarios/`, `tests/` | The five scenarios (break, check, fix, reset) and the local tests. |

## IP plan (UDF networks)

Three networks per environment: **management** 10.1.1.0/24 (REST and SSH), **external** 10.1.10.0/24 (client-facing: VIPs and DNS listeners) and **internal** 10.1.20.0/24 (BIG-IP to the app host).

| Host | Management | External | Internal |
|------|-----------|----------|----------|
| dc1-dns | 10.1.1.4 | 10.1.10.4 | 10.1.20.4 |
| dc2-dns | 10.1.1.5 | 10.1.10.5 | 10.1.20.5 |
| dc1-ltm | 10.1.1.6 | 10.1.10.6 | 10.1.20.6 |
| dc2-ltm | 10.1.1.7 | 10.1.10.7 | 10.1.20.7 |
| app-host | 10.1.1.8 | | 10.1.20.8 |
| client | 10.1.1.9 | 10.1.10.9 | |

How each address is used:
- Scenario scripts on the client call the BIG-IP REST APIs on the **management** addresses (`DC1_LTM` 10.1.1.6, `DC1_DNS` 10.1.1.4) and the backend control API at `http://10.1.1.8:9000`.
- Customers (the client's traffic) use the **external** network: the VIPs below and the DNS listeners 10.1.10.4 and 10.1.10.5.
- LTM pool members are the app host's **internal** address 10.1.20.8, and SNAT automap uses the LTM's internal self IP.
- iQuery and GTM server addresses use the DNS and LTM **external** self IPs.
- In the tmsh files the external VLAN is interface `1.1` and the internal VLAN is `1.2` [VERIFY against the UDF image].

| VIP | Address |
|-----|---------|
| DC1 login (HTTPS) | 10.1.10.111:443 |
| DC1 transfer (HTTPS after `bigip/transfer-https.sh`; HTTP :80 before) | 10.1.10.112:443 |
| DC2 login (HTTPS) | 10.1.10.121:443 |
| DC2 transfer (HTTPS after `bigip/transfer-https.sh`; HTTP :80 before) | 10.1.10.122:443 |

Backend ports on app-host (one process, one port per member):

| | a | b | c |
|---|---|---|---|
| dc1 login | 8101 | 8102 | 8103 |
| dc1 transfer | 8111 | 8112 | 8113 |
| dc2 login | 8201 | 8202 | 8203 |
| dc2 transfer | 8211 | 8212 | 8213 |

The two "DCs" share the same networks to keep the UDF networking simple. They are separated logically by name and address, not by routing.

## What the healthy baseline does

- **LTM:** HTTP `/health` monitor on every pool. Login pool is three active members. Transfer pool has a, b as primary (priority 10) and c as warm standby (priority 5) with `min-active-members 1`. The login VIP is HTTPS with a client SSL profile using a PQC-ready cipher group (one cipher rule per TLS version: hybrid ML-KEM first for TLS 1.3, classical groups only for TLS 1.2).
- **DNS:** a sync group between the two DNS devices. Wide IPs `login.f9f.com` and `transfer.f9f.com` use Global Availability: DC1 pool first, DC2 pool as backup, TTL 30.
- **App host:** healthy members answer 200 on `/health` and on any other path.

## Build order

1. **App host (Ubuntu 24.04).** Install Docker, copy `app-host/` over and run `./run-container.sh` (bake the image into the UDF blueprint so no pull is needed at boot). Fallback without Docker: copy to `/opt/bankapp/`, install `bankapp.service`, `systemctl enable --now bankapp`. Check: `curl localhost:9000/status`. Facilitator status board: `http://<app-host>:9000/ui` (shows injected faults, so keep it away from players).
   Browsers that open a VIP URL get **Five Nines Financial**, a fictional bank page: a sign-in form and account summary on the login VIP, a transfer form and confirmation on the transfer VIP, with a small lab strip showing the DC and member that served the request. A hung member shows a customer-style error ("We can't sign you in right now", "We couldn't complete your transfer"). `curl` and the game scripts still get JSON.
2. **BIG-IP VEs** (21.0 or later for the LTMs: S5 cannot be fully healthy on 17.5.1.x, bug 2064505). For each role, copy `bigip/<role>.tmsh` and `bigip/apply.sh` to the device and run `./apply.sh <role>` as root. Adapt the VLAN/interface in the `.tmsh` first if the blueprint's data interface is not `1.1`. Then, for HTTPS on the transfer service, run `bigip/transfer-https.sh dc1` on dc1-ltm, `dc2` on dc2-ltm and `dns` on dc1-dns (loading the `.tmsh` files again puts transfer back on :80, so repeat it after any reload). Details in `docs/setup-guide.md`.
3. **Trust (manual, interactive).** This needs admin credentials, so it is not scripted.
   - On `dc1-dns`: `bigip_add 10.1.10.6` and `bigip_add 10.1.10.7` (iQuery to the two LTMs).
   - On `dc2-dns`: `bigip_add 10.1.10.6` and `bigip_add 10.1.10.7`, then `gtm_add 10.1.10.4` (joins the sync group and pulls the GTM config from dc1-dns).
   - Check on a DNS device: `tmsh show gtm iquery` and `tmsh show gtm server`.
4. **Client.** The S5 ticket carries sample packet captures (`game/captures/`, three real TLS handshakes shown in an in-page viewer and downloadable as `.pcap`; `make_captures.py` regenerates them). The setup points `f9f.com` at the F5 DNS listeners (split DNS); a caching resolver is not needed (the DNS checks use their own client). Install `dig` if participants should query by hand. See `docs/setup-guide.md` for the full sequence.
5. **Client VM (Ubuntu 20.04).** `sudo client/setup-client.sh` (the scoreboard token defaults to the lab token; set `SCORE_TOKEN=<token>` if yours differs) (the scoreboard defaults to `https://leaderboard.f5-hackathon.com`; override with `SCORE_URL=http://<host>:8088`) from the unpacked package. It builds a static OpenSSL 3.5.0 into `/opt/ossl35` (a few minutes, checksum pinned; the system OpenSSL is untouched), proves a real X25519MLKEM768 handshake on loopback, installs `game` into `/usr/local/bin` and sets the external address and split DNS (`f9f.com` and `f9f.internal` go to the F5 listeners 10.1.10.4 and 10.1.10.5, other names are untouched) and writes `/etc/profile.d/resilience-lab.sh` (`OPENSSL`, `GAME_SCORE_URL`, `GAME_SCORE_TOKEN`). `BIGIP_PASS` defaults to the lab password (`f5@dmin123`); change it there if yours differs. It also installs Firefox with the two old-browser icons, creates the Service Desk page's certificate and trusts all the lab certificates (`setup-oldbrowser.sh`, `setup-https.sh`, `trust-certs.sh`; skip them with `SKIP_FIREFOX=1`, `SKIP_HTTPS=1`, `SKIP_TRUST=1`). Run it while building the UDF image, not at boot.

## Quick health checks (healthy baseline)

```
# on the app host / client
curl -s http://10.1.1.8:9000/status | head
curl -sk https://10.1.10.111/login            # DC1 login via LTM
curl -sk https://10.1.10.112/transfer         # DC1 transfer via LTM
dig +short @10.1.10.4 login.f9f.com         # expect the DC1 login VIP
dig +short @10.1.10.5 login.f9f.com         # same answer from the second DNS

# chaos, from the client
curl -s http://10.1.1.8:9000/chaos/dc1-login-b/hung    # grey failure
curl -s http://10.1.1.8:9000/chaos/dc1-transfer/down   # whole DC1 transfer pool down
curl -s http://10.1.1.8:9000/reset                      # everything healthy
```

Expected after `chaos/dc1-login/down`: `dig` for `login.f9f.com` should return the DC2 VIP within about a monitor interval plus the TTL.

## Chaos API (app host, port 9000)

`/chaos/<target>/<mode>` where mode is `ok`, `hung` or `down`, and target is a port number or an id prefix: `dc1`, `dc1-login`, `dc1-login-a`.
`hung` leaves the port open but `/health` returns 500 and everything else 503, so a TCP-only monitor still sees the member as up. This is what scenario S1 uses. The API has no authentication, so keep the app host private to the lab network.

## Things to verify on the first real VE

These were the details least certain before the first real run. The lab has since passed `check-lab --full` on 21.1.0.4, so most are settled; check any that differ on another build, fix them once here and re-run the generator:

- `net vlan` / `net self` syntax and the data interface name for the UDF VE image.
- `tmsh create sys crypto key ... gen-certificate` flags, and the resulting `.crt` / `.key` file names used by the client SSL profile.
- `ltm cipher rule` properties (`cipher`, `dh-groups`, `signature-algorithms`) and the `X25519MLKEM768:X25519:P256:P384` string. The hybrid group needs 17.5.1+.
- `ltm cipher group ... allow { rule { } }` and the combination `cipher-group` with `ciphers none`.
- Pool `min-active-members` as the "priority group activation" setting.
- GTM: server/virtual-server syntax with `virtual-server-discovery disabled`, pool member naming `server:vs`, `pool-lb-mode global-availability` with `order`, and `ttl` on the pool.
- Whether GTM listeners sync across the sync group (the config assumes they do not, so each DNS device defines its own).
- Whether `bigip_add` / `gtm_add` are the right trust steps on the chosen version, or whether device trust alone is enough.
- Renaming the device (`tmsh mv cm device`) so the GTM `device-name` entries match.

## Scenario scripts (S1 and S2)

Run from the client VM. Each scenario folder (`scenarios/s1`, `scenarios/s2`) has four scripts:

| Script | Purpose |
|--------|---------|
| `break.sh` | Puts the lab into the broken state and starts the symptom. |
| `check.sh` | The proof test. Sends a steady request stream at the VIP, breaks a member mid-stream, and passes only if customers stop seeing failures. Exit 0 = pass, 1 = fail, with one JSON line (failures, revenue lost, reason). On failure it puts the symptom back. |
| `fix.sh` | Reference fix, for facilitators and for self-testing. Not given to participants. |
| `reset.sh` | Known-good config and all backend members healthy. |

- **S1 (login grey failure):** `break.sh` swaps the login pool's monitor to plain TCP and hangs `dc1-login-b`. `check.sh` hangs `dc1-login-c` mid-stream (so removing member b by hand does not pass) and requires zero failures after the monitor timeout plus 5 seconds.
- **S2 (transfer backup never activates):** `break.sh` disables the standby member c (session user-disabled) and takes down transfer members a and b. Fix: enable member c. (On a real BIG-IP, `min-active-members 0` turns priority groups off, so it is not a way to break the failover.) `check.sh` takes a and b down mid-stream and requires that, after detection, every successful request is served by standby member c.

- **S3 (wide IP has no DC2 pool):** `break.sh` removes the DC2 pool from the `login.f9f.com` wide IP and takes DC1 login down. `check.sh` takes DC1 login down mid-stream and requires DNS to answer with the DC2 login VIP after the detection window. The check queries DNS directly with no resolver cache, so it isolates "does DNS know about DC2" from the TTL scenario.
- **S4 (failover takes minutes):** `break.sh` sets a TTL of 3600 on the two login GSLB pools and takes DC1 login down. `check.sh` models a customer's resolver that caches the DC1 answer for its TTL, takes DC1 login down, and requires the answer to become the DC2 VIP within detection (about 21 s) plus a 30 s TTL plus margin (62 s after the event).

The DNS checks use a small built-in DNS client (`scenarios/dnsclient.py`), so the client VM does not need `dig` and the TTL caching is modelled in the harness, not by an installed resolver.

Configuration for the scripts is by environment variable (see `scenarios/lib.sh`): `APP_HOST`, `DC1_LTM`, `BIGIP_USER`, `BIGIP_PASS`, the VIP URLs, and the check timings (`SETTLE`, `EVENT_AT`, `DURATION`, `CLEAN_AFTER`). The defaults assume the baseline monitor of interval 5 and timeout 16. The default `BIGIP_PASS` is the lab password, `f5@dmin123`.

They change the LTM through iControl REST (`PATCH /mgmt/tm/ltm/pool/~Common~<pool>`), using the properties `monitor` and `minActiveMembers`.

### Tests

`tests/run_tests.sh` runs both scenarios end to end against the local backend app and a mock LTM (`tests/mock_ltm.py`): broken state must fail the check, the reference fix must pass it, and reset must restore health. All checks pass. **The mock is not BIG-IP.** This proves the script and check logic, not the BIG-IP behaviour. The same test should be repeated against a real VE (set `DC1_LTM`, `BIGIP_SCHEME`, and the VIP URLs, and drop the shortened timings).

Additional things to verify on a real VE:
- That `PATCH` with `monitor` and `minActiveMembers` is accepted by iControl REST for these pools.
- That the real monitor timing (interval 5, timeout 16) detects within the check window (27 seconds after the event for S1 and S2, 32 seconds for S3).
- For S3 and S4: that iControl REST accepts `PATCH /mgmt/tm/gtm/wideip/a/~Common~login.f9f.com` with a `pools` array (name, partition, order) and `PATCH /mgmt/tm/gtm/pool/a/~Common~<pool>` with `ttl`, and how long GTM takes to mark a pool unavailable after the LTM pool goes down (iQuery included). S4 allows 62 seconds after the event, which assumes about 21 s detection plus a 30 s TTL.

## The `game` CLI (participant experience)

Run on the client VM: `python3 game/game.py <command>` (alias it to `game`).

The participant interface is the **web page** (`game web`, opened automatically at login on the client): ticket queue, ticket details (customer description and L1 analysis), work notes (hints) and the buttons Verify fix, Ask a senior engineer, Roll back my changes and Put on hold. The CLI below does the same and the two share one state file, so they can be mixed. **End game** in the page header (or `game end`) heals the whole lab and clears the player's progress but keeps the final score on the leaderboard; `game restart` also removes the leaderboard entry.

| Command | What it does |
|---------|--------------|
| `game name "Alice"` | Sets the name shown on the leaderboard. |
| `game list` | Lists the scenarios and your status. |

| `game start N` | Resets the lab, puts scenario N into its broken state, shows the alert. |
| `game end` | End the game: heals the lab and clears everything on the client, but keeps the final score on the leaderboard. (`game restart` also removes the leaderboard entry.) |
| `game status` | The alert, your hints used and failed checks, and live DC1 login/transfer health (OK, DEGRADED, DOWN). |
| `game hint` | Next hint (three per scenario), costing 10, 20 and 30 points. |
| `game check` | Runs the proof test, then reports pass/fail and the revenue lost during the test. S1, S2 and S5 take about a minute; the DNS scenarios S3 and S4 take two to five minutes, because the check first waits for DNS to return to DC1. |
| `game reset` | Puts the lab back to how the scenario began. |
| `game skip` | Gives up on the scenario for 0 points and restores a healthy lab. |
| `game restart` | Starts over: heals the lab and the backend, clears your saved progress and removes you from the leaderboard. |
| `game score` | Your results table and total. |

**Scoring per scenario:** 100 points minus the cost of each hint taken (10, 20, 30). A passed scenario is worth at least 10 points. **Time is not tracked or scored.** Failed checks cost no points; the leaderboard ranks by total points, then fewer hints, then fewer failed checks.

Player progress is stored in `~/.game/state.json` (override with `GAME_STATE`).

### Leaderboard

`python3 game/scoreboard.py [port]` (default 8088) serves a big-screen page at `/` (refreshes every 3 seconds) with one column per scenario and a progress feed, plus `/leaderboard.json` and `/events.json`. Each scenario cell shows the points once passed, a blinking dot while the player is working on it, `skip` if skipped, or a dash. The feed lists the latest starts, skips and fixes (for example "Alice fixed S2 Transfer (+90)"), newest first. No times are shown or tracked: the feed is ordered by arrival. `game start` and `game skip` send the start and skip events; a pass sends the score, which also adds the "fixed" entry. Participants send scores to it automatically when `GAME_SCORE_URL` is set (for example `http://<scoreboard-host>:8088`) on their client VM. If the scoreboard cannot be reached, the CLI says so and keeps the score locally. Ranking is by total points, then fewer hints.

**Token and unique names.** Set `SCOREBOARD_TOKEN` on the scoreboard and `GAME_SCORE_TOKEN` (the same value) on every client, and posts without the token are refused. Each client also has a random player id, and the first player to use a name owns it: `game name` and score posts from a different player with the same name are refused with a clear message. Put `GAME_SCORE_URL` and `GAME_SCORE_TOKEN` in the client VM image so participants do not have to set them. Only passed scenarios are posted, so a player appears on the board after their first pass. Whether lab clients can reach a scoreboard host depends on UDF networking, which is still to be confirmed.

### Tests

- `tests/run_tests.sh`: scenario scripts S1, S2, S3 and S4 against the mock (LTM pools, GSLB wide IP and TTL, and a UDP DNS server). For each: the broken lab must fail the check, the reference fix must pass it, reset must restore health. About 4 minutes.
- `tests/test_web.sh`: the web page through its HTTP API (name, ticket, hint, failing and passing check, End game and restart, the captures, HTTPS with a certificate, plain http refused). All pass.
- `tests/test_game.sh`: the full participant flow through the CLI (name, start, status, hints, failing check, fix, passing check, scoring, duplicate-name and token refusal, a skipped GSLB scenario, leaderboard). All pass. As with the scenario tests, the mock is not BIG-IP.

## S5 (PQC) notes
- Break: both cipher rules in `bank_pqc_group` on dc1-ltm are set to `dh-groups X25519MLKEM768` only. Classical TLS 1.3 clients fail, and TLS 1.2 clients fail because a hybrid group cannot be used with TLS 1.2 (`wrong curve`). Fix: `X25519MLKEM768:X25519:P256:P384` in `bank_pqc_tls13_rule` and `X25519:P256:P384` in `bank_pqc_tls12_rule`. Only rule properties are edited. The hybrid group must be listed first in the TLS 1.3 rule: the BIG-IP picks by its own group order, so with `X25519` first even Chrome falls back to classical X25519 (measured on 17.5.1.3). **This design needs BIG-IP 21.0 or later (verified on 21.1.0.4: `check-lab --full` passes all five scenarios).** On 17.5.1.x, bug 2064505 makes TLS 1.2 handshakes fail with `wrong curve` whenever a hybrid group is listed first, so TLS 1.2 clients cannot connect and S5 cannot reach a fully healthy state. Changing a cipher group's membership in place was unreliable on a real BIG-IP.
- Check (`scenarios/pqc_probe.py`): four client types connect to the login VIP: `openssl s_client -groups X25519MLKEM768` (the mobile app, must negotiate ML-KEM), `-groups X25519MLKEM768:X25519` (a current browser, must also negotiate ML-KEM), Python TLS 1.3 (older browser) and Python TLS 1.2 (older client). The client VM needs **OpenSSL 3.5 or newer**; point `OPENSSL` at it.
- **Not verified against a real BIG-IP or real OpenSSL 3.5.** The tests use a mock TLS listener and a stand-in client (`tests/fake_openssl.py`), so they prove the script and scoring logic only. [VERIFY] the cipher rule property name over REST (`dhGroups`), that 17.5.1+ accepts the group string, and the `s_client` output line the probe parses.

## Checking a freshly built environment

On the client VM, `check-lab` verifies the build (read-only, about a minute): reachability, the 12 backend members, BIG-IP versions, LTM and DNS objects, the customer data path, DNS answers, and the TLS clients. `check-lab --full` also runs every scenario cycle (break, check fails, fix, check passes) and leaves the environment healthy (about 20 minutes). `check-lab --only 3` runs one scenario. The report is saved to `/tmp/check-lab-report.txt`; the full detail is in `/tmp/check-lab.log`.

After a `git pull` on the client, run `sudo ./client/update-client.sh` so the `game` and `check-lab` commands use the new scripts (they run from a copy in `/opt/resilience-lab`, which `git pull` does not change).
