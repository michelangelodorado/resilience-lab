# Facilitator guide: Resilience Lab (v1.0, verified on BIG-IP 21.1.0.4)

For the F5 / NTT facilitators of the 90-minute banking resilience workshop.
**Status:** `check-lab --full` passes all five scenarios on real BIG-IP 21.1.0.4 devices (each fails while broken and passes after the reference fix). It is the dry run: repeat it on each new environment (about 20 minutes, run it in `tmux`), then play each ticket by hand once with a stopwatch. S5 needs BIG-IP 21.0 or later (F5 bug 2064505 on 17.5.1.x). Items marked [VERIFY] are the ones most likely to differ.

## 1. Before the day

| When | Do |
|------|----|
| 1 week | Dry run: `check-lab --full` on a real environment (BIG-IP 21.0 or later), then play each ticket by hand with a stopwatch. Fix [VERIFY] items, adjust hints and timings. |
| 1 week | Confirm UDF capacity for the participant count (1 environment of 6 VMs each) and that clients can reach the scoreboard host. |
| 1 day | Start the scoreboard: `SCOREBOARD_TOKEN=<token> python3 game/scoreboard.py 8088`. Put the same token and the URL in the client image (`client/setup-client.sh`). Open `http://<scoreboard>:8088/` on the room screen. |
| 1 day | Deploy one spare environment and run `game start N`, `game check` for each scenario, then `game reset`. Keep it for demos and as a replacement if a participant's environment breaks. |
| Morning | Deploy all environments. On each client, run a healthy-lab check (see section 4). Replace any environment that fails. |

Roles: one presenter, one or two floor helpers (about 1 per 8 participants), one person on the leaderboard screen.

## 2. Run of show (90 minutes)

| Time | Segment | Notes |
|------|---------|-------|
| 0 to 10 | Welcome and story | You are the platform team of a bank. The business wants customers never to notice an outage. Show the architecture: two data centres, an LTM and a DNS BIG-IP in each. Explain scoring and hints. |
| 10 to 20 | Warm-up | Participants open the **Service Desk** page on the client (it opens at login; or run `game web`), enter their name, and open the bank page and the BIG-IP web interface in other tabs. Make sure everyone has a unique name. |
| 20 to 70 | S1 to S5 | About 10 minutes each (the game does not time anyone, so the facilitator keeps the pace). Floor helpers walk the room. Suggest `game skip` after about 20 minutes on one scenario. Most people will finish four. |
| 70 to 90 | Leaderboard and debrief | Announce the winners. Walk through the fixes (section 3). Map each to what F5 and NTT offer. Q&A. |

**Briefing:** the first time a participant signs in, the Service Desk shows a one-screen, vendor-neutral briefing: the story (on-call engineer and BIG-IP expert at Five Nines Financial), the mission, how a ticket reads, scoring, the workstation, and tips. It does not name the ticket topics, so they stay discoveries, and it tells players they never need to create new objects: every object they need already exists and only needs modifying. It is shown once: the flag is stored in the player's game state, so a browser refresh or a different browser does not bring it back, and **End game** does. It can be reopened from the **Briefing** link in the header, and has a **Download as PDF** link. A printable copy is in `docs/player-briefing.pdf` (source `docs/player-briefing.html`) for handing out or putting on a slide. Say the same story out loud before the lab starts.

**Network diagram:** tell participants about the **Attachments** panel (and the Network diagram link in the header) on the game page during the lab tour (10 to 20 minutes). It shows the client, both data centres, the networks and the backend members, with the network zones, BIG-IP devices and backend members.

**Workshop countdown:** the room screen shows a countdown. Open the board as `https://leaderboard.f5-hackathon.com/admin` on your own laptop (not the projector: the room screen at `/` shows no controls). The browser asks for a login: any user name, and the admin password as the password (the token unless you set `SCOREBOARD_ADMIN_PASS`). Nothing secret appears in the address bar to get the Start, Pause, Resume, +5, -5 and Reset buttons, set the minutes (for example 90, or the time left for the scenarios) and press Start. The clock is stored on the scoreboard server, so a page reload or a second screen shows the same time. It turns amber at 10 minutes and red at 2 minutes. It is only a clock for the room and never changes scores. The board also shows the current leader (names, if tied). The same admin page has a **Clear scores** button (it asks to confirm) that wipes all scores, the progress feed and player names, for example after a test run; it leaves the timer alone. From a terminal: `curl -X POST -u admin:<password> https://leaderboard.f5-hackathon.com/admin/reset`.

A player appears on the board (with no points yet) and in the progress feed as "joined" the moment they set their name in the Service Desk, so you can watch the room fill up before the first ticket. If they change their name before doing anything else, the old name disappears. The list of signed-in names is kept across scoreboard restarts and is cleared by **Clear scores**.

Scoring in one line for the room: 100 points per scenario, minus 10 / 20 / 30 for hints one to three. Time is not scored. Ties are broken by fewer hints, then fewer failed checks.

## 3. Scenario notes

The tickets are written in the customer's voice, so participants see symptoms, not product terms. The headings below are the facilitator's names for them; the ticket titles are: S1 "Login fails or hangs every third time I try", S2 "My payment only worked on the third try", S3 "I cannot reach online banking at all, is the bank closed?", S4 "The bank was down for ages before it came back", S5 "Login works on my phone app but not on my laptop" (the post-quantum ticket, last on purpose: it is the hardest).

Each entry gives the story to tell, the expected fix, other fixes that also pass, and common mistakes.

### S1: Login grey failure
- **Story:** "About a third of logins are failing, yet the pool is green."
- **What is broken:** the DC1 login pool uses a TCP-only monitor; one member's application is hung but its port is open.
- **Expected fix:** assign an HTTP monitor that requests `/health` and expects 200 to `dc1_login_pool` (the lab already defines `bank_http_health`, so assigning it passes, as does creating an equivalent monitor).
  - tmsh: `modify ltm pool dc1_login_pool monitor bank_http_health`
- **Why it is checked this way:** the proof test hangs a *different* member (login-c) mid-stream, so disabling member b by hand does not pass.
- **Common mistakes:** disabling or removing member b (fails the check); an HTTP monitor with the wrong receive string, so every member goes red and logins fail completely.
- **Hints:** (1) what exactly does the pool check, (2) compare the monitor with `curl` of each member's `/health`, (3) use an HTTP monitor on `/health`.
- **Debrief hook:** monitors must test the application, not the port. Tie to NTT's application-level health design and F5's advanced monitors.

### S2: Transfer backup never activates
- **Story:** "Two transfer servers are down. The third is healthy and idle." DNS is already sending customers to DC2, so the Transfer money button on the bank page still works: that is why the ticket tells players to test DC1 directly at `https://10.1.10.112/transfer`. Use it in the debrief: a working failover can hide a failed data centre.
- **What is broken:** the warm standby member (`10.1.20.8:8113`) in `dc1_transfer_pool` is disabled (session user-disabled), so when the two primaries (priority 10) go down there is nothing left to serve. The pool keeps `min-active-members 1`, which is correct.
- **Expected fix:** enable the standby member.
  - tmsh: `modify ltm pool dc1_transfer_pool members modify { 10.1.20.8:8113 { session user-enabled } }`
- **Other passes:** none needed. Changing priorities or `min-active-members` does not help while the member is disabled. A participant who sets `min-active-members` to 0 will see the standby join normal load balancing once it is enabled, because on BIG-IP a value of 0 turns priority groups off (found on a real VE).
- **Common mistakes:** changing priority groups or activation first; checking only the green health status and not the enabled or disabled state.
- **Debrief hook:** warm standby capacity and what "available" means; how it maps to DR design.

### S3: Wide IP has no DC2 pool
- **Story:** "DC1 login is in planned maintenance, so it is down on purpose. DC2 is fine and should take over, but DNS keeps pointing customers at DC1." The ticket says so in plain words, so players do not spend time asking why DC1 is down or trying to bring it back (they cannot fix the app from the BIG-IPs anyway: the fault is in DNS).
- **What is broken:** wide IP `login.f9f.com` has only the DC1 pool.
- **Expected fix:** add `dc2_login_gpool` to the wide IP after `dc1_login_gpool`.
  - tmsh: `modify gtm wideip a login.f9f.com pools replace-all-with { dc1_login_gpool { order 0 } dc2_login_gpool { order 1 } }` [VERIFY]
- **Hint to give on the floor:** compare with `transfer.f9f.com`, which is correct.
- **Common mistakes:** adding DC2 with the wrong order so DC2 is preferred (the check only needs the answer to become the DC2 VIP when DC1 is down, so it still passes, but ask what it would mean in production); changing the load-balancing mode away from global availability.
- **Timing:** the check takes about 1.5 to 2.5 minutes. It first brings DC1 login back and waits until DNS answers with the DC1 VIP again (GTM needs up to about a minute to see a pool return), then takes DC1 down mid-stream and gives GTM 40 to 55 seconds to notice. Do not stack checks: rapid retries each pay that wait.
- **Lab detail:** the GTM pools use `fallback-mode none`. With the default (`return-to-dns`) an offline first pool hands the query to BIND instead of moving on to the DC2 pool, which looks like a failed fix (two A records, TTL 0). If you rebuild the DNS devices, keep that setting.
- **Debrief hook:** GSLB topology and ordering; active/active versus active/standby.

### S4: Failover works but takes minutes
- **Story:** "DNS fails over, but customers keep going to the dead data centre."
- **What is broken:** both login GSLB pools have a 3600 second TTL.
- **Expected fix:** lower the TTL to 30 seconds or less.
  - tmsh: `modify gtm pool a dc1_login_gpool ttl 30` and the same for `dc2_login_gpool`
- **Common mistakes:** fixing only the DC1 pool, or setting TTL to 0 (it works but discuss the query load). Changing only the wide IP does not help.
- **Timing:** about 2.5 to 3 minutes, for the same reason as S3 (the check waits for DNS to return to DC1, then DC1 goes down, then the 30 second TTL has to expire on top of GTM's detection time).
- **Debrief hook:** TTL is a business decision: failover speed versus DNS load; the resolver is not under the bank's control.

### S5: PQC rollout breaks some clients
- **Story:** "Security enabled quantum-safe TLS on login. The mobile app is happy, but browsers and older clients can no longer log in."
- **What is broken:** both cipher rules in `bank_pqc_group` offer only `X25519MLKEM768`: the TLS 1.3 rule `bank_pqc_tls13_rule` (classical TLS 1.3 clients cannot connect) and the TLS 1.2 rule `bank_pqc_tls12_rule` (a hybrid group cannot be used with TLS 1.2, so TLS 1.2 clients fail with `wrong curve`).
- **Expected fix (two edits):**
  - tmsh: `modify ltm cipher rule bank_pqc_tls13_rule dh-groups X25519MLKEM768:X25519:P256:P384` (ML-KEM stays first: the BIG-IP picks by its own group order, so a classical group first would give browsers X25519)
  - tmsh: `modify ltm cipher rule bank_pqc_tls12_rule dh-groups X25519:P256:P384`
- **Do not edit the group's membership while testing:** changing which rules a cipher group contains, in place, proved unreliable on BIG-IP 17.5.1.3 (a group got stuck serving a stale cipher list and only a brand-new group recovered it). The scenario only edits the rules' `dh-groups`, which applies live. If a participant removes or re-adds a rule in the group and the check misbehaves, create a fresh group with both rules and point the client SSL profile at it.
- **Check:** four client types, all must connect: the mobile app (ML-KEM only, must negotiate `X25519MLKEM768`), a current browser (offers ML-KEM and X25519, must also negotiate `X25519MLKEM768`), an older browser (TLS 1.3, classical) and an older client (TLS 1.2). Removing PQC fixes the old clients but fails the check, which is the point.
- **How participants test:** in the browser on the client VM, not with `curl`. The stock `curl` there cannot do post-quantum key exchange, so it would show a working login over classical TLS and mislead. They open the login page (`https://login.f9f.com/`) in a current Chrome (131 or later) and read the key exchange in DevTools, Security tab, Connection (it should say X25519MLKEM768). The ticket's Check does the full proof with OpenSSL 3.5.
- **Sample packet captures (Attachments, on the S5 ticket):** three captures of the DC1 login VIP, opened in a Wireshark-style viewer in the page, each also downloadable as a `.pcap`. *Phone app (works):* the Client Hello offers only `X25519MLKEM768` and the Server Hello selects it. *Laptop browser (fails):* the Client Hello offers only classical groups (`x25519`, `secp256r1`, `secp384r1`) and the server answers with a fatal `Handshake Failure` alert. *Older client, TLS 1.2 (fails):* same, over TLS 1.2. The highlighted fields (supported groups, key share, alert) point at where to look: the server only accepts the hybrid group, so a client that does not offer it is turned away. Participants can also capture their own: `sudo tcpdump -ni ens6 -s0 -w /tmp/login.pcap host 10.1.10.111 and tcp port 443`, then Wireshark or `tshark -r`. The captures are real handshakes (OpenSSL 3.5 against a server with the same group policy, recorded with the lab addresses), regenerated with `game/captures/make_captures.py`. They are free: reading them does not cost points. If you want S5 harder, remove the attachment line from the page.
- **Old browsers on the client desktop:** `setup-client.sh` also installs Firefox (Mozilla tarball in `/opt/firefox`) with two desktop icons. *Old Browser (no PQC)* has post-quantum key exchange switched off (`security.tls.enable_kyber=false`), so it offers classical groups only; *Old Client (TLS 1.2)* is capped at TLS 1.2. Each opens https://login.f9f.com/ with its own throw-away profile. While S5 is broken both show a connection error (accept the lab's self-signed certificate first if asked); after the fix both load the login page. Chrome, the normal browser, keeps working throughout because it offers post-quantum. Re-run on its own with `sudo ./client/setup-oldbrowser.sh`; skip with `SKIP_FIREFOX=1`. The login certificates are trusted on the client (`client/trust-certs.sh`), so no certificate warning appears (login and transfer, both data centres) and a failure in an old browser is the handshake itself, not the certificate.
- **Say in the room:** hybrid PQC key exchange only exists in TLS 1.3. TLS 1.2 clients can never use it, so they need a rule of their own. On BIG-IP 17.5.1.x, bug 2064505 (fixed in 21.0.0) makes TLS 1.2 handshakes fail with `wrong curve` whenever a cipher rule lists a hybrid group first, so this scenario's healthy state needs BIG-IP 21.0 or later. On 17.5.1.x the only way to keep TLS 1.2 working is to list `X25519` first, which gives browsers classical key exchange. Measured on 17.5.1.3: Chrome 158 negotiated `X25519`, `s_client` with key shares for both groups too. `DEFAULT` alone fixes old clients but loses PQC (it does not include ML-KEM).
- **Debrief hook:** PQC migration as a phased rollout; crypto agility; the F5 PQC story for FSI regulators.

## 4. Operating the lab on the day

**Healthy-lab check** (client VM): `curl -s http://10.1.1.8:9000/status`, open `https://login.f9f.com/` in the browser (expect the Five Nines Financial sign-in page with a padlock; press Sign in to see the account summary, with the Transfer money tile), and `curl -sk https://10.1.10.112/transfer`.

**Facilitator status board:** `http://10.1.1.8:9000/ui` in each environment shows the injected faults. Do not share it with players.

**Recovery commands:**

| Situation | Action |
|-----------|--------|
| Participant stuck or lab in a strange state | `game reset` (restores the scenario's start state) |
| Participant wants a clean slate with no score left (or you are re-testing) | `game restart` in a terminal (there is no button for it). It heals all five scenarios and the backend, clears the player's points and name, and removes only that player from the leaderboard. Takes about a minute |
| End of the workshop, tidy the client | **End game** button in the top right corner of the Service Desk header, red and away from the ticket buttons so it is hard to press by accident (or `game end`). It heals all five scenarios and the backend and clears the player's progress, name and briefing, but **keeps their final score on the leaderboard**. The player can sign in again under the same name; a replay then updates that same entry, scenario by scenario, so an old score for a ticket they do not replay stays until they do. Asks to confirm. Use it before handing machines back or re-using an environment |
| Participant wants to move on | **Put on hold** on the ticket (or `game skip`): 0 points, healthy lab. The scenario can be retried at any time (hints already used still count), and the page and the terminal both say so |
| Backend members misbehaving | On the app-host: `curl http://localhost:9000/reset` |
| Backend container died | `docker restart bankapp` (or `systemctl restart bankapp`) |
| Config on a BIG-IP is damaged | Run that scenario's `reset.sh` from the client: `/opt/resilience-lab/scenarios/sN/reset.sh`. If it is still wrong, reload the base config: `bigip/apply.sh` (or `bigip/apply-adopt.sh` on an environment that already had a build) |
| A `check-lab --full` run was cut off (SSH or console dropped) | Check `pgrep -af check-lab`. If nothing runs, reset everything: `for n in 1 2 3 4 5; do ./scenarios/s$n/reset.sh; done`, then `check-lab`. Run long checks in `tmux` or with `nohup`. |
| The lab scripts seem old after a `git pull` | The `game` and `check-lab` commands run a copy in `/opt/resilience-lab`: run `sudo ./client/update-client.sh` |
| Environment is beyond repair | Move the participant to the spare environment. Scores post by player name, so the name carries over only if the same player id is kept: the id is stored in `~/.game/state.json` on the client, so copy that file too if you want their earlier points kept. |
| Room screen shows the board | Per-scenario columns S1 to S5 (points, a blinking dot for "working on it", `skip`, or `-`) and a progress feed on the right. Use the dots to see who is stuck on which scenario, and read the feed aloud when someone fixes one. |
| Leaderboard shows nothing | Check `GAME_SCORE_URL` and `GAME_SCORE_TOKEN` on the client and that the scoreboard host is reachable. The CLI keeps scores locally and says when posting failed. |

**Leaderboard outages:** each client checks the board's `/health` every 10 seconds. While the board is unreachable the Service Desk shows an amber notice ("Leaderboard unreachable, your points are saved on this machine and are sent automatically when it is back"), the game carries on, and `game status` says so. When the board answers again, the client registers the name if that did not go through and sends every passed ticket that is still unsent, so nobody loses a score to a short outage. If the board refuses the client's token the page says so and the facilitator must fix `GAME_SCORE_TOKEN`. If the name was taken by someone else in the meantime, the page asks for a new name. Start and on-hold notices (the "working on it" dots) are not resent. Leaderboard health on the board host itself: `curl -s https://leaderboard.f5-hackathon.com/health`.

**Name clashes:** the first player to use a name owns it. A second player with the same name is refused with a message and must pick another.

## 5. Debrief map (last 20 minutes)

| What they fixed | What to say | F5 / NTT capability to mention |
|-----------------|-------------|--------------------------------|
| S1 monitors | Health must mean "the application works" | Advanced monitors, application health design (NTT) |
| S2 priority groups | Standby capacity only helps if it activates | Pool design, DR sizing |
| S3 wide IP | Failover between data centres is configuration, not magic | BIG-IP DNS / GSLB design |
| S4 TTL | Detection plus TTL is your real failover time | DNS performance and TTL policy |
| S5 PQC | Crypto change without an outage; TLS 1.3 only; phased rollout | PQC support on BIG-IP, TLS policy and crypto agility reviews |

Finish with the revenue-lost figures shown by `game check` to make the business point: every minute of slow failover has a cost.

## 6. Known gaps (as of this draft)
- Verified on BIG-IP 21.1.0.4 only. Other versions need a `check-lab --full` run first; 17.5.1.x cannot run S5 healthy.
- Nobody has played the tickets by hand yet: `check-lab` proves the break and the reference fix, not that the hints and wording work for a participant.
- The designed "red herrings" (an unrelated log warning, a connection limit on another member, and so on) are **not implemented** in the scripts. Add them after the dry run if the scenarios turn out too easy.
- Timing assumes monitor interval 5 / timeout 16 and a 30 second TTL. If a real BIG-IP behaves differently, retune each `check.sh`.
- The Ubuntu 20.04 client is past standard support; confirm it is acceptable.


### Cipher group notes (S5)

If a cipher group is ever recreated, add `bank_pqc_tls12_rule` before `bank_pqc_tls13_rule`: `tmsh create ltm cipher group bank_pqc_group allow add { bank_pqc_tls12_rule bank_pqc_tls13_rule }`. The rule order in the group does not matter (the lab creates it this way). The decisive setting is the order of groups inside the TLS 1.3 rule (hybrid first for browsers) and, on 17.5.1.x only, bug 2064505 for TLS 1.2.

## Test account for the bank pages

The tickets that involve signing in (S1 to S5) tell participants to use the test account if they want to try the bank: user `alex.tan`, password `demo-password`. The login form is pre-filled with both, so they only press Sign in. After signing in, Transfer money on the account page opens the transfer service (S2).

## Participant login for the BIG-IPs

Give participants `user` / `bigip123` (Resource Administrator, tmsh shell) instead of admin. Create it with `./bigip/create-participant-user.sh all` from the client before the snapshot. The game's own checks keep using the admin account.

## What participants see after a fix, and safeguards

- **What happened card.** When a ticket is resolved, the page shows what was wrong, what fixed it and why it matters (also when a resolved ticket is selected again). Use it as the debrief cue. The wording is in `game/game.py` (`debrief` for each scenario).
- **Hint confirmation.** Ask a senior engineer asks "This costs N points. Continue?" before it spends points.
- **Resets verify themselves.** Each `scenarios/sN/reset.sh` reads the setting back from the BIG-IP and exits non-zero with a message (for example `S5 reset: could not change the TLS 1.3 cipher rule`, or `verify: ... is 'X', expected 'Y'`) if a change was refused or did not take effect. Before, a wrong password could still print ok. `prepare-snapshot.sh` and Start over now report these failures.
- **Game complete.** When a player has resolved all five tickets, the page shows a congratulations screen with their final score (out of 500) and hints used, and the command-line game prints the same after the last passing check. A ticket on hold does not count: the player must resolve it. A "Game complete" banner stays on the page, and the screen can be reopened from it.

