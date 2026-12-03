# Setup guide: Resilience Lab (draft v0.1)

How to take the package from a zip file to a ready lab. **Nothing here has been run on a real BIG-IP VE yet.** Treat the first run as the dry run, and note every step that differs. Items marked [VERIFY] are the most likely to need a change.

## 1. What you need

| Item | Detail |
|------|--------|
| UDF blueprint | 6 VMs per participant: 4 BIG-IP VEs (17.5.1 or later, needed for the PQC scenario), 1 app-host (Ubuntu 24.04 Server), 1 client (Ubuntu 20.04 Desktop). One environment per participant. |
| BIG-IP licences | LTM on the two `-ltm` VEs, DNS (GTM) on the two `-dns` VEs. Lab licences from UDF or F5. |
| Network | Management 10.1.1.0/24, external 10.1.10.0/24 and internal 10.1.20.0/24 per environment (section 2). The client must reach the scoreboard host. |
| Scoreboard host | Any host every client can reach: a spare UDF VM or a small shared VM, with Python 3. |
| Outbound access during image build | GitHub (OpenSSL source) and, for the container, Docker packages or registry. Bake everything into the images so nothing downloads at boot. |
| This package | `resilience-lab-vX.zip`, unpacked on each VM that needs it. |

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

How each address is used:
- Scenario scripts on the client call the BIG-IP REST APIs on the **management** addresses (`DC1_LTM` 10.1.1.6, `DC1_DNS` 10.1.1.4) and the backend control API at `http://10.1.1.8:9000`.
- Customers (the client's traffic) use the **external** network: the VIPs below and the DNS listeners 10.1.10.4 and 10.1.10.5.
- LTM pool members are the app host's **internal** address 10.1.20.8, and SNAT automap uses the LTM's internal self IP.
- iQuery and GTM server addresses use the DNS and LTM **external** self IPs.
- In the tmsh files the external VLAN is interface `1.1` and the internal VLAN is `1.2` [VERIFY against the UDF image].

| VIP (external network) | Address |
|-----|---------|
| DC1 login (HTTPS) | 10.1.10.111:443 |
| DC1 transfer (HTTP) | 10.1.10.112:80 |
| DC2 login (HTTPS) | 10.1.10.121:443 |
| DC2 transfer (HTTP) | 10.1.10.122:80 |

To change them, edit the PLAN block at the top of `gen-configs.py`, re-run `python3 gen-configs.py`, and set the matching environment variables on the client (`scenarios/lib.sh` lists them).

## 3. Build steps (in this order)

### Step 1. Scoreboard host
```
SCOREBOARD_TOKEN=<choose-a-token> python3 game/scoreboard.py 8088
```
Leave it running (a systemd unit or `tmux` is fine). Open `http://<scoreboard-host>:8088/` on the room screen. Keep the token for step 5.

### Step 2. App host (Ubuntu 24.04)
1. Install Docker (`apt install docker.io`).
2. Copy the `app-host/` folder to the VM and run `./run-container.sh`. It builds the image and starts the container with host networking.
3. Check: `curl localhost:9000/status` lists 12 members, all `ok`. Facilitator status board: `http://<app-host>:9000/ui`.
4. Bake the built image into the blueprint so nothing is pulled at boot.

No Docker? Copy `app-host/` to `/opt/bankapp/`, install `bankapp.service` into `/etc/systemd/system/`, then `systemctl enable --now bankapp`.

### Step 3. BIG-IP VEs (do all four)
For each role (`dc1-ltm`, `dc2-ltm`, `dc1-dns`, `dc2-dns`):
1. Copy `bigip/<role>.tmsh` and `bigip/apply.sh` to `/var/tmp/` on that VE.
2. Check the VLAN and self IP lines in the `.tmsh` file against the VE's interfaces (the file assumes external on `1.1` and internal on `1.2`; confirm which UDF network lands on which interface) [VERIFY].
3. As root, run `./apply.sh <role>`. It sets the hostname and device name, creates the certificate (LTMs), loads the config and saves it.
4. Fix any errors it reports, then re-run. The generator may need corrections after the first run; change `gen-configs.py`, regenerate, and record what you changed.

Healthy-lab checks on an LTM: `tmsh show ltm pool` (members up) and `tmsh list ltm virtual`.

### Step 4. Trust between the BIG-IPs (manual) [VERIFY]
This needs admin credentials, so it is not scripted.
- On `dc1-dns`: `bigip_add 10.1.10.6` and `bigip_add 10.1.10.7` (iQuery to both LTMs, using their external self IPs).
- On `dc2-dns`: `bigip_add 10.1.10.6`, `bigip_add 10.1.10.7`, then `gtm_add 10.1.10.4` (joins the sync group and pulls the GTM config).
- Check on a DNS device: `tmsh show gtm iquery` (connected) and `tmsh show gtm server` (available).
- Check the answer: `dig +short @10.1.10.4 login.bank.lab` returns the DC1 login VIP.

Because the trust steps are manual, plan to do them once on a golden environment and capture it as the UDF blueprint, not once per participant.

### Step 5. Client VM (Ubuntu 20.04)
From the unpacked package:
```
sudo SCORE_URL=http://<scoreboard-host>:8088 SCORE_TOKEN=<token> client/setup-client.sh
```
This builds OpenSSL 3.5 into `/opt/ossl35` (a few minutes), runs an ML-KEM self-test, installs the `game` CLI and writes `/etc/profile.d/resilience-lab.sh`. Then edit that file to set `BIGIP_PASS` (the lab password) and any non-default addresses. The web version of the game opens at login (`game web` starts it by hand, http://127.0.0.1:8080); the terminal version is `game list`.

A caching resolver on the client is **not** needed: the DNS checks use their own DNS client. Install `dig` (`apt install dnsutils`) if participants should be able to query by hand, and point them at `@10.1.10.4`.

### Step 6. Capture the blueprint
Capture the golden environment (all six VMs, trust done, scoreboard URL and token baked in) as the UDF blueprint. Deploy one environment from it and run the acceptance test below before cloning for the room.

## 4. Acceptance test (per environment, about 15 minutes)

On the client:
```
curl -s  http://10.1.1.8:9000/status | head      # 12 members ok
curl -sk https://10.1.10.111/login                  # DC1 login via LTM (JSON)
curl -s  http://10.1.10.112/transfer                # DC1 transfer via LTM
dig +short @10.1.10.4 login.bank.lab               # DC1 login VIP
game name "tester"
game start 1 ; game check ; game reset             # check should fail on the broken lab
/opt/resilience-lab/scenarios/s1/fix.sh ; game check   # passes
```
Also open the game page (`game web`), pick up a ticket and press Verify fix and resolve once, to confirm the page and the proof test work together. Repeat the start / check / fix / check cycle for S2 to S5 (`scenarios/sN/fix.sh` is the reference fix). Then `game skip` or reset, and confirm the score appears on the scoreboard page. Open the VIP URL in the browser and confirm the HTML bank page.

Any failure here is the dry run doing its job: the most likely causes are in the [VERIFY] list in section 6.

## 5. Day-of tasks
- Start the scoreboard and open the board on the room screen.
- Deploy the participant environments and run the four `curl` / `dig` lines above on a few of them.
- Keep one spare environment untouched.
- Facilitator operations and recovery commands are in `docs/facilitator-guide.md`.

## 6. Things most likely to need changes on the first run
- `net vlan` / `net self` syntax and the data interface name.
- `tmsh create sys crypto key ... gen-certificate` flags and the `.crt` / `.key` names the client SSL profile uses.
- `ltm cipher rule` properties (`cipher`, `dh-groups`, `signature-algorithms`) and the string `X25519MLKEM768:X25519KYBER768:DEFAULT`.
- `ltm cipher group` rule syntax and the `cipher-group` plus `ciphers none` combination.
- `min-active-members` as the priority group activation setting.
- GTM server / virtual server syntax, pool member naming `server:vs`, `pool-lb-mode global-availability` with `order`, and pool `ttl`.
- Whether GTM listeners sync across the sync group (the config assumes each DNS device defines its own).
- Whether `bigip_add` / `gtm_add` are the right trust steps for the chosen version.
- Whether the `s_client` output line the S3 probe parses matches OpenSSL 3.5.
- REST property names used by the scenario scripts (`monitor`, `minActiveMembers`, `ttl`, `pools`, `dhGroups`).
- Timing: scenario checks assume monitor interval 5 / timeout 16 and a 30 second TTL.
