# Answer key: Resilience Lab (facilitators only)

Do not share this with participants. For each ticket: what is really wrong, how a participant finds it, the fix, what else passes, what does not, and what to say afterwards. Everything here was verified with `check-lab --full` on BIG-IP 21.1.0.4 (the reference fix for each scenario is applied by `scenarios/sN/fix.sh`). The tmsh forms below are the ones to give a stuck participant; the GUI path is in brackets.

Scoring reminder: 100 points per ticket, minus 10, 20 and 30 for hints one to three. Time is not scored.

| Ticket | Participant sees | Root cause | Fix in one line |
|--------|------------------|------------|-----------------|
| S1 Login fails or hangs every third time I try | Every third login hangs; pool all green | Pool monitor is TCP only; one member's application is hung but its port is open | Assign an HTTP monitor for `/health` (expects 200) to `dc1_login_pool` |
| S2 My payment only worked on the third try | Transfers fail when two servers are down; the third is healthy | Standby member `10.1.20.8:8113` is disabled | Enable that member |
| S3 I cannot reach online banking at all, is the bank closed? | DNS keeps answering with the DC1 address after DC1 fails | Wide IP `login.f9f.com` has only the DC1 pool | Add `dc2_login_gpool` after `dc1_login_gpool` |
| S4 The bank was down for ages before it came back | DNS switches, but customers keep going to the dead DC1 | GSLB login pools have a 3600 second TTL | Set TTL to 30 or less on both login GSLB pools |
| S5 Login works on my phone app but not on my laptop | Phone app logs in; browsers and old clients fail | Both cipher rules offer only the hybrid post-quantum group | TLS 1.3 rule `X25519MLKEM768:X25519:P256:P384`, TLS 1.2 rule `X25519:P256:P384` |

---

## S1: Login fails or hangs every third time I try

**Root cause.** `dc1_login_pool` uses a plain TCP monitor. Member `dc1-login-b` (`10.1.20.8:8102`) has a hung application: the port accepts connections, so the monitor stays green, but `/health` never answers properly. One request in three goes to it.

**How to find it.**
1. On dc1-ltm: `tmsh show ltm pool dc1_login_pool members` (all members green) and `tmsh list ltm pool dc1_login_pool monitor` (shows `tcp`). [Local Traffic, Pools, `dc1_login_pool`, Properties]
2. From dc1-ltm, test each member: `curl -s -m 3 -o /dev/null -w '%{http_code}\n' http://10.1.20.8:8101/health` and the same for ports 8102 and 8103. Member b hangs or returns an error; a and c return 200.
3. Conclusion: the monitor checks the port, not the application.

**Fix.**
- `tmsh modify ltm pool dc1_login_pool monitor bank_http_health` (the lab already defines this monitor: `GET /health`, expects `200 OK`, interval 5, timeout 16). [Pool, Properties, Health Monitors, move `bank_http_health` to Active]
- `tmsh save sys config` if they want it kept.

**Also passes.** Creating their own HTTP monitor with a correct send string for `/health` and a receive string of `200 OK`, then assigning it. Any equivalent that makes member b go red while a and c stay green.

**Does not pass.**
- Disabling or deleting member b: the check hangs member c mid-stream instead, and the pool still serves it.
- An HTTP monitor with the wrong receive string: every member goes red and logins fail completely.
- Leaving the TCP monitor and adding more members.

**Expect.** After the fix, `bank_http_health` marks member b down within about 16 seconds, and the check passes. Takes about one minute.

**Debrief.** A health check must test the application, not the port. Mention advanced monitors and application-level health design.

---

## S2: My payment only worked on the third try

**Root cause.** `dc1_transfer_pool` has priority groups: members a and b at priority 10, standby member c (`10.1.20.8:8113`) as the fallback, with `min-active-members 1`. Member c is disabled (`session user-disabled`). When a and b go down there is nothing left to serve.

**Why the bank page looks fine.** DNS already sends customers to DC2 while the DC1 transfer virtual server is down, so Transfer money on the account page still works. The ticket tells players to test DC1 directly at `https://10.1.10.112/transfer`, which fails until the standby is enabled.

**How to find it.**
1. `tmsh show ltm pool dc1_transfer_pool members` shows c as "disabled" even though its monitor is green.
2. `tmsh list ltm pool dc1_transfer_pool members` shows `session user-disabled` on `10.1.20.8:8113`. [Pool, Members: look at the enabled column, not only the status circle]

**Fix.**
- `tmsh modify ltm pool dc1_transfer_pool members modify { 10.1.20.8:8113 { session user-enabled } }` [Members, tick the member, Enable]

**Also passes.** Nothing else is needed. Priority group activation already brings c in when no priority 10 member is up.

**Does not pass.** Changing priorities or `min-active-members` while c stays disabled. If a participant sets `min-active-members 0`, that turns priority groups off: once c is enabled it then takes normal load, which should not stop the check passing but is worth a question ("why is the standby now taking traffic all the time?").

**Expect.** The check takes a and b down mid-stream and passes only if every successful request comes from member c. About one minute.

**Debrief.** "Available" means enabled and healthy. Standby capacity that never activates is not capacity. Tie to DR sizing and pool design.

---

## S3: I cannot reach online banking at all, is the bank closed?

**Root cause.** Wide IP `login.f9f.com` contains only `dc1_login_gpool`. When DC1 login fails, there is no second pool for DNS to use.

**Context given to the player.** DC1 login is down on purpose (planned maintenance) and the ticket says not to bring it back. The only fault they should chase is why DNS does not send customers to DC2.

**How to find it.**
1. On dc1-dns: `tmsh list gtm wideip a login.f9f.com` shows one pool. Compare with `tmsh list gtm wideip a transfer.f9f.com`, which has both. [DNS, GSLB, Wide IPs, `login.f9f.com`, Pools]
2. From the client: `dig +short @10.1.10.4 login.f9f.com` keeps returning `10.1.10.111` after DC1 login is down.

**Fix.**
- `tmsh modify gtm wideip a login.f9f.com pools replace-all-with { dc1_login_gpool { order 0 } dc2_login_gpool { order 1 } }` [Wide IP, Pools, add `dc2_login_gpool` after DC1]. The REST form of this change is what the reference fix uses and it passes. Work on dc1-dns; the change syncs to dc2-dns.

**Also passes.** Any order that returns the DC2 address (`10.1.10.121`) when DC1 is down. If DC2 is put first the check still passes, but ask what that means in production (all traffic goes to DC2 in normal running).

**Does not pass.** Changing the load balancing mode away from global availability. Only changing TTLs.

**Expect.** About 1.5 to 2.5 minutes. The check first brings DC1 back and waits for DNS to answer with the DC1 address again, then fails DC1 login mid-stream and allows GTM 40 to 55 seconds to notice. Tell participants not to press Verify repeatedly: each attempt pays that wait.

**Lab detail.** The GTM pools use `fallback-mode none`. With the default `return-to-dns`, an offline first pool hands the query to BIND (which has an old static record, TTL 0) instead of the next pool, so `dig` shows two A records and the fix looks broken. If a participant sees that, the setting is missing on the lab, not their fix.

**Debrief.** Failover between data centres is configuration, not magic. Topology and order decide active/active versus active/standby.

---

## S4: The bank was down for ages before it came back

**Root cause.** Both login GSLB pools (`dc1_login_gpool`, `dc2_login_gpool`) have a 3600 second TTL. DNS does switch to DC2, but resolvers hold the old DC1 answer for up to an hour.

**How to find it.**
1. `dig @10.1.10.4 login.f9f.com` shows a TTL of 3600 in the answer.
2. `tmsh list gtm pool a dc1_login_gpool ttl` shows where it is set. [DNS, GSLB, Pools, `dc1_login_gpool`, TTL]

**Fix.**
- `tmsh modify gtm pool a dc1_login_gpool ttl 30` and `tmsh modify gtm pool a dc2_login_gpool ttl 30`

**Also passes.** Any TTL of 30 seconds or less, including 0 (discuss the DNS query load).

**Does not pass.** Fixing only the DC1 pool (after failover the answer comes from the DC2 pool, still at 3600). Changing the wide IP only: the TTL on the wide IP does not override the pool TTL.

**Expect.** About 2.5 to 3 minutes. The check waits for DNS to return to DC1, fails DC1 login, and a modelled resolver then caches the answer for its TTL. The answer must be the DC2 address by 110 seconds.

**Debrief.** Your real failover time is detection time plus TTL. TTL is a business decision: failover speed against DNS load, and the resolver is not under the bank's control.

---

## S5: Login works on my phone app but not on my laptop

**Root cause.** The client SSL profile `bank_clientssl` uses cipher group `bank_pqc_group`, which holds two cipher rules, and both offer only `X25519MLKEM768`:
- `bank_pqc_tls13_rule`: classical TLS 1.3 clients (older browsers) have no common group.
- `bank_pqc_tls12_rule`: a hybrid group cannot be used with TLS 1.2, so TLS 1.2 clients fail with "wrong curve".

**How to find it.**
1. In Chrome on the client, open `https://login.f9f.com/` (the lab certificates are trusted, so there is no warning). The key exchange shows in DevTools, Security, Connection. A current Chrome still works in the broken state (it offers ML-KEM), which is why the fault is easy to miss: older browsers and TLS 1.2 clients are the ones that fail. Do not use the stock `curl`: it cannot do post-quantum exchange.
2. Then open the same address in the **Old Browser (no PQC)** and **Old Client (TLS 1.2)** icons on the desktop (Firefox without post-quantum, and capped at TLS 1.2). They fail to connect: that is the symptom, and the packet captures attached to the ticket show why (the Client Hello offers no hybrid group, the server answers with a handshake failure). After the fix both load the login page.
3. `tmsh list ltm profile client-ssl bank_clientssl cipher-group`, then `tmsh list ltm cipher group bank_pqc_group`, then `tmsh list ltm cipher rule bank_pqc_tls13_rule bank_pqc_tls12_rule` and read `dh-groups`.

**Fix (two edits).**
- `tmsh modify ltm cipher rule bank_pqc_tls13_rule dh-groups X25519MLKEM768:X25519:P256:P384`
- `tmsh modify ltm cipher rule bank_pqc_tls12_rule dh-groups X25519:P256:P384`

ML-KEM must stay first in the TLS 1.3 rule. The BIG-IP picks the group by its own list order, so putting `X25519` first would give browsers classical key exchange and fail the check.

**Also passes (should, not individually tested).** Different classical group orders after the hybrid group, for example `X25519MLKEM768:P256:X25519`. Anything where TLS 1.3 offers the hybrid group first plus a classical group, and TLS 1.2 offers only classical groups.

**Does not pass.**
- Removing post-quantum support (fixes old clients, fails the mobile app and current browser check). This is the point of the ticket.
- Classical group first in the TLS 1.3 rule.
- Putting `X25519MLKEM768` in the TLS 1.2 rule (the "wrong curve" failure).
- Editing the cipher group's membership in place while testing: unreliable on the lab. If the check misbehaves after that, create a fresh cipher group with both rules and point `bank_clientssl` at it.
- `P521`: not a valid DH group on BIG-IP.

**Expect.** The check connects as four clients: mobile app (hybrid only), a current browser (must also negotiate `X25519MLKEM768`), an older TLS 1.3 browser, and a TLS 1.2 client. All four must connect. Takes one to two minutes. Needs BIG-IP 21.0 or later (F5 bug 2064505 on 17.5.1.x).

**Debrief.** Hybrid post-quantum key exchange exists only in TLS 1.3; TLS 1.2 clients need their own rule. A cryptography change should be a phased rollout with crypto agility, not a flag day.

---

**Sample captures on the ticket:** the Attachments panel shows three captures (phone app works; laptop browser and TLS 1.2 client fail). The failing Client Hellos list only classical groups and the server replies with a `Handshake Failure` alert, which points at the key exchange groups on the BIG-IP. Reading them is free.

---

## Hints (what the game gives, and what each costs)

Hint costs are 10, 20 and 30 points, cumulative. The senior engineer answers with humour and a growing, good-natured weariness (hint 1 sighs, hint 3 is through its coffee), but every hint still carries the technical clue; hint 3 gives the fix.

| Ticket | Hint 1 | Hint 2 | Hint 3 |
|--------|--------|--------|--------|
| S1 | Aiyo, the pool says every member is up, but customers are still failing. Green only means the stall is open, not that the uncle is inside cooking. What exactly is this pool checking, leh? | Walao, must I spell everything out? Look at the monitor on the DC1 login pool, then curl each member's /health directly (app host, ports 8101 to 8103) and compare with what the monitor sees. One of them says "can, can" in every meeting, but never delivers. | Sian. Swap the TCP-only monitor for an HTTP monitor that requests /health and expects a 200, and assign it to the pool. The lab already has one ready, no need to create new. Stop checking whether the stall door is open, check whether the chicken rice is really served. |
| S2 | Aiyo, the standby member is healthy but never gets any traffic. Like the colleague who chope the seat with a tissue packet, then go on holiday. Is it healthy, or is it also allowed to work? | Open the DC1 transfer pool and read the state of each member, not only the health. A green circle means fit for work, not that he is on the roster. One member got "on leave" sign hanging already, how come nobody notice? | Enable the standby member (10.1.20.8:8113). Priority group activation will call him in by himself once no primary member is up. Just cancel his leave, can? Alamak, so simple also must use hint, hehe. |
| S3 | Wah, DC2 is healthy and waiting by the phone, but as far as this name is concerned, DNS has never heard of it. Nobody calls because nobody got its number. What does DNS know about DC2? | On the DNS device, open the wide IP login.f9f.com and look at which pools it contains and in what order. Then compare with transfer.f9f.com, the good child of the family. Why the sibling can, this one cannot? | Add the DC2 login pool to the wide IP, after the DC1 pool, so DC2 is used when DC1 is unavailable. Order matters ah: even the backup plan must queue properly, no cutting queue. |
| S4 | Walao, DNS already switch to DC2 just fine. So why customers still go to DC1? Somebody out there has very good memory and zero urgency. Who remembers the old answer, and for how long? | Query the wide IP and read the TTL in the answer. Then find where it is set (the GSLB pools). That number tells everybody how long they may keep the old answer before asking again. One hour! Longer than the queue at a new bubble tea shop opening. | Lower the TTL on the login GSLB pools to 30 seconds or less. Do both pools ah, otherwise one side still hoarding the old answer, like keeping every plastic bag "just in case". Teach the resolvers to forget faster. |
| S5 | Aiyo, look at who cannot connect: older browsers on TLS 1.3 and older clients on TLS 1.2, while the mobile app and current browsers are fine. This server very choosy, like the fussy customer at the buffet. Different TLS versions can need different settings. | Open the client SSL profile on the DC1 login VIP and follow it to its cipher group. Two cipher rules inside, one per TLS version. Look at the key exchange (DH) groups each rule offers: that is the guest list at the door, and this bouncer very strict, you know. | TLS 1.3 rule: keep X25519MLKEM768 first and add classical groups after it (X25519MLKEM768:X25519:P256:P384). TLS 1.2 rule: classical groups only (X25519:P256:P384), because a hybrid post-quantum group cannot be used with TLS 1.2. Let the quantum-ready in, and let the old uncles in also. Everybody must be able to enter, lah. |

## Putting things right if a participant gets stuck

- **Back to the starting broken state:** Roll back my changes on the ticket (`game reset`).
- **Give up and move on:** Put on hold (`game skip`): 0 points, healthy lab, reversible.
- **Show them the answer:** run the reference fix from the client, `/opt/resilience-lab/scenarios/sN/fix.sh` (needs `BIGIP_PASS`). Do not let them press Verify afterwards if they should not score: the check would pass and award points. Use Put on hold for that participant instead.
- **Healthy lab for everything:** `for n in 1 2 3 4 5; do ./scenarios/s$n/reset.sh; done`.
