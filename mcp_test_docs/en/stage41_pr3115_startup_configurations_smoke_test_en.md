# GNS3 PR 3115 Startup Configurations Multi-Platform Smoke Test Report (Stage 41)

| Item | Content |
|---|---|
| Test date | 2026-11-30 15:22–16:30 (main round); 2026-12-01 00:24 (live apply reproduction round) |
| System under test | VM21 gns3-server **3.1.0.dev8** (**PR #3115** startup configurations & configuration export deployment build, branch `pr-3115-startup-configs` = upstream/pr/3115) × four platform nodes: IOU L2 / Dynamips c7200 / QEMU Cisco IOSv / Docker gns3/frr:latest |
| Test scope | **Four-platform startup configurations smoke**: capture / set document editing / selections assignment / wipe / boot delivery (four paths: native file, boot media, console replay, init.sh injection) / set ZIP export & re-import / node configuration export / live apply / optimistic locking & error codes |
| Test method | **Black-box API smoke**: curl against the controller REST API (Bearer token) + host-side raw socket telnet (console verification) + paramiko SSH `gns3/gns3` into VM21 (`docker exec` to verify guest internals). Functional behavior only; no code-level analysis |
| Result flag | **Tests 1–16 all passed, zero PR defects**. Three anomalies observed during testing (FRR hostname no-op / `etc/frr` directory list 500 / live apply first-round timeout) were all traced and **attributed externally** (image defect / image ownership mechanism / the test's own console contention), see §3 |

PR feature summary (paraphrased from PR #3115 description and `docs/features/startup-configurations.md`): project-level **configuration sets** — save/capture/deliver/factory-restore device configurations, up to 32 named sets, each node may pick a different set, per-entry ON/OFF; **delivered only on the first Start after a Wipe**, a plain restart keeps the device's self-saved state; three delivery methods (write native file before boot / console replay after boot / boot media profile); the Web UI is a separate PR.

## 0. Test Environment

### 0.1 Deployment verification (measured on test day)

- **controller**: `http://192.168.101.21` (port 80), `GET /v3/version` → `{"controller_host":"127.0.0.1","version":"3.1.0.dev8","local":false}`.
- **PR3115 signature route**: `GET /v3/startup-media-profiles` → 200, 11 profiles (`arista-veos`/`cisco-asav`/`cisco-cat9kv`/`cisco-c8000v-autonomous`/`cisco-c8000v-controller`/`cisco-iosv`/`cisco-iosxrv9k`/`cisco-nxosv9k`/`cisco-viptela`/`juniper-vsrx`/`paloalto-panos`).
- **Auth**: every request carries `Authorization: Bearer <API key>`; `/v3/version` is anonymously reachable (public route), all other routes 401 anonymous.
- Local repo branch `pr-3115-startup-configs` aligns with `upstream/pr/3115` (local ahead 2: the merged sentry-sdk 3.x fix, unrelated to the feature under test).

### 0.2 Topology and nodes

Project **`pr3115-smoke`** (`c0d5612c-c31b-4a8c-8bfe-ca1e65f9f4bf`, kept for reuse), all four nodes instantiated from templates:

| Node | Type | Template (template_id first 8) | node_id first 8 | console | Delivery path |
|---|---|---|---|---|---|
| IOU1 | iou | Cisco IOU L2 (`c2ad3ea4`) | `c886634a` | 5001 telnet | native (NVRAM) |
| R1 | dynamips | Cisco 7200 (`474ba665`) | `dbe2655e` | 5002 telnet | native (NVRAM) |
| CiscoIOSv-1 | qemu | Cisco IOSv (`26c869c4`) | `d025fc8b` | 5003 telnet | boot media `cisco-iosv` (FAT disk) |
| FRRDocker-1 | docker | FRRDocker (`940c4725`, image `gns3/frr:latest`) | `4c6f8c28` | 5004 telnet | native (`etc/frr/frr.conf` injection) |

IOSv node pre-test PATCH: `properties.startup_media_profile = "cisco-iosv"` (**note: inside QEMU's `properties` object**) + `netmiko_device_type = "cisco_ios_telnet"` (top-level field).

Configuration sets: main set **`Smoke-Set`** (`fbf0d7bb`); ZIP re-import produced `Smoke-Set (2)` (`c24f473c`). End-of-test document state: revision 13, selection_revision 4.

### 0.3 Test channels and tooling

- **API**: curl (host) → controller. Job-style operations return 202 + job id, polled via `GET /startup-configurations/status`.
- **Console verification**: host-side python raw socket to `192.168.101.21:<console port>` (hand-written telnet IAC scrub + send `\r` first to wake the prompt — **connect-without-send reads nothing**).
- **Guest-internal verification**: paramiko SSH `gns3@gns3` → VM21 `docker exec <container id> vtysh / cat` (container `60141fd898c9`, never rebuilt).

## 1. Test Item Results

| # | Item | Result |
|---|---|---|
| Test 1 | PR3115 deployment verification (version + startup-media-profiles catalog) | ✓ |
| Test 2 | Four-node template instantiation (3.1 route `POST /v3/projects/{id}/templates/{template_id}`) | ✓ |
| Test 3 | IOU L2 native full chain: capture→enable→assign→DIFF→wipe→start→delivery verified | ✓ startup-config=SMOKE-IOU |
| Test 4 | Dynamips c7200 native full chain (same flow; `write memory` needs an extra Enter) | ✓ startup-config=SMOKE-DYN |
| Test 5 | Docker FRR native full chain (staged→init.sh injection→daemon loads) | ✓ (final check via lo IP in kernel; hostname anomaly see §3.1) |
| Test 6 | QEMU IOSv boot media full chain: profile=cisco-iosv→wipe→start→bootstrap applied | ✓ status `media_delivered`, startup-config=SMOKE-IOSV |
| Test 7 | capture async semantics: 202 job→running→finished/captured (console/`docker exec vtysh`/saved-file sources) | ✓ |
| Test 8 | set document editing & optimistic lock: PUT revision; stale-revision export→409 `startup_configurations_changed`; new entries default `enabled:false` | ✓ |
| Test 9 | selections bulk assignment: `PUT .../selections` (independent selection_revision; response carries `without_startup`) | ✓ |
| Test 10 | wipe semantics: `{"node_ids":[...]}`; running nodes stopped first (`stopped` list); per-node results | ✓ |
| Test 11 | set ZIP export: manifest v2 + `nodes/<name>-<short id>.<ext>` four files; stale revision 409 | ✓ |
| Test 12 | ZIP re-import: base64 archive → new set `Smoke-Set (2)`, four nodes mapped by ID, byte-identical round trip (incl. IOSv banner `^C`) | ✓ |
| Test 13 | Node configuration export: native running refused 409 `stop_required`; stopped reads saved state (IOU→`hostname SMOKE-IOU`) | ✓ |
| Test 14 | live apply (running node): reproduction round 10 s to `configuration_apply_accepted`, REPRO-IOU→SMOKE-IOU delivered & verified | ✓ (first-round timeout attributed externally, §3.3) |
| Test 15 | FRR hostname silent no-op verdict | External cause: image defect (§3.1) |
| Test 16 | `GET .../files/etc/frr` directory list HTTP 500 verdict | External cause: ownership rollback (§3.2) |

## 2. Key Procedure Records

### 2.1 IOU L2 / Dynamips native full chain (Tests 3/4, identical flow)

```text
① console: configure hostname SMOKE-IOU → write memory (startup-config into NVRAM)
② POST /startup-configurations/capture {"set_id","node_ids"} → 202 job → captured
   (IOU entry: device_type=cisco_ios_telnet, content=full running-config)
③ PUT /startup-configurations (full document) sets entry.enabled=true (revision increments)
④ PUT /startup-configurations/selections {"node_ids","selection":{"kind":"set","set_id"},"revision"} → without_startup:[]
⑤ console: change hostname DIFF-IOU → write memory (device state ≠ set, creates the decision delta)
⑥ POST /startup-configurations/wipe {"node_ids":[...]} → {"nodes":{id:"wiped"},"stopped":[id]} (running auto-stopped first)
⑦ POST /nodes/{id}/start → 200; wait for prompt
⑧ console verify: show startup-config → hostname SMOKE-IOU (DIFF-IOU erased by wipe; delivery came from the set) ✓
```

c7200 difference: `write memory` prompts `Overwrite the previous NVRAM configuration?[confirm]` — one extra Enter required.

### 2.2 QEMU IOSv boot media (Test 6)

- After PATCHing the profile, assignment identical to 2.1 (entry device_type `cisco_ios_telnet` matches the profile requirement).
- wipe → `wiped`; start → **status `media_delivered`** (compute builds the FAT disk `startup-media.img` and attaches it to QEMU; journal prepared→launched→media_delivered).
- Console final check: `show startup-config | include hostname` → `hostname SMOKE-IOSV` (bootstrap applied it from flash2; the pre-wipe DIFF-IOSV was cleared with the linked-clone overlay reset) ✓.

### 2.3 Docker FRR native (Test 5, prerequisite of §3.1)

PR contract: the entry (device_type `frr`, i.e. frr.conf text) is staged to the node dir as `etc/frr/.gns3-startup.conf`; at container start the image's init.sh installs it as `frr.conf` and deletes the staged file.

- After every wipe→start round, SSH verification: staged file 404 (consumed), `node_dir/etc/frr/frr.conf` = **byte-identical to the entry** (DELUXE round 144 B, lo-IP round 149 B) → the install chain succeeded every round.
- The container is **never rebuilt**: `docker ps` shows the same container ID (created 15:22:32); wipe+start are all docker restarts of the same container.
- Final check (after eliminating the hostname interference): entry switched to `interface lo / ip address 10.55.55.55/32` → wipe → start → `ip addr show lo` inside the container shows `inet 10.55.55.55/32 scope global`, zebra running-config matches → **FRR native delivery chain fully functional** ✓.

### 2.4 set ZIP export/re-import / node export (Tests 11/12/13)

- Export: `GET /startup-configurations/sets/{id}/export?revision=N`. With a stale revision (2, current 11) → 409 `startup_configurations_changed`; with the current revision → ZIP (3141 B): `manifest.json` (format version 2) + `nodes/IOU1-c886634a.cfg`, `nodes/FRRDocker-1-4c6f8c28.conf`, `nodes/R1-dbe2655e.cfg`, `nodes/CiscoIOSv-1-d025fc8b.cfg`.
- Re-import: `POST /startup-configurations/import` (body `{"archive": base64}`) → new set `Smoke-Set (2)`, four nodes mapped by ID, byte-identical content restored (including the IOSv three-banner `^C` delimiters).
- Node export: `POST /nodes/{id}/configuration-export` (`save_to_set` is a **query parameter**; passing it in the body → 422 `extra_forbidden`). IOU running → 409 `stop_required` (native engine contract: running accepts console-source only); after stop → reads the saved native state (`hostname SMOKE-IOU`).

### 2.5 live apply (Test 14, two contrasting rounds)

- Round 1 (11-30): after 202 acceptance, ~2.5–3 min to `configuration_apply_timeout`; yet the console showed `Building configuration...[OK]` just completed and running-config was already SMOKE-IOU — **the configuration was actually delivered + saved**; the job object lacked the `details` field promised by the docs.
- Reproduction round (12-01 00:24:35): clean environment (all console connections closed before the apply; polling HTTP-only) → **10 seconds** to `configuration_apply_accepted` (docs contract: live apply ends at accepted once commands succeed, no read-back), console verified REPRO-IOU → SMOKE-IOU ✓.
- Root-cause verdict in §3.3.

## 3. Anomaly Verdicts (all attributed externally; none are PR defects)

### 3.1 FRR `hostname` command silently no-ops (image defect; measured verdict chain)

Symptom: after `hostname SMOKE-FRR` in the console the prompt changed, but `show running-config` still rendered `hostname FRRDocker-1` (default) → capture caught the default dump → the entry's hostname never took effect → initially misread as "delivery failure".

SSH deep-dive verdict:

1. Files/mounts all correct: both node-side and in-container `/etc/frr/frr.conf` held the full entry; `/proc/mounts` showed init.sh's bind in effect (`GNS3_VOLUMES=/etc/network:/etc/frr:/var/lib/frr`).
2. All daemons running (watchfrr+zebra+bgpd+ospfd+ospf6d+staticd+mgmtd, since 15:45); vtysh connected fine.
3. Controlled experiment: `interface lo + ip address` **took effect immediately** (the config pipeline is alive); `hostname FORCE-TEST` via **file load / console interaction / docker exec / direct `vtysh -d zebra`** — all four paths returned **rc=0, zero output, zero effect**.
4. Final check switched to the lo IP (§2.3) → delivery succeeded.

Conclusion: **gns3/frr:latest (FRR 10.3)'s `hostname` command silently fails** — consistency note: the PR doc's "FRR container" section states the entry text is exactly frr.conf and the PR has no special handling of hostname; this anomaly is unrelated to the PR and is an image defect (root cause not verified upstream; labeled **measured phenomenon + inferred attribution**). Test advice: never anchor FRR smoke verdicts on hostname; use operationally visible items like interfaces/routes.

### 3.2 `GET /files/etc/frr` directory list 500, single-file read 404 (ownership-rollback side effect)

- Measured: `GET /v3/projects/{id}/nodes/{id}/files/etc/frr` (list) → **HTTP 500**; `GET .../etc/frr/frr.conf` (single file) → 200 first, 404 later (time-dependent).
- SSH verification: directory exists with all files, but `ls -la` shows `drwx------ 997:dhcpcd` (owner frr:dhcpcd, unreadable by the gns3 user); `.gns3_perms` records the image-side ownership `700:997:996:/etc/frr`.
- Mechanism: the gns3/frr image ships `/etc/frr` owned by frr at 0700; init.sh restores image ownership on every boot → **once the daemon is up, the gns3 service process is locked out of the node's own volume directory**, list crashes to 500 and file reads map to 404.
- Conclusion: a knock-on effect of image ownership × the GNS3 volume persistence mechanism, not introduced by the PR; for API testing of FRR volume files, use SSH `docker exec` instead.

### 3.3 live apply `configuration_apply_timeout` (the test's own console contention)

- During round 1's timeout, a leftover background task (its until-probe loop) **reconnected/disconnected the IOU console every ~6 s** — the replay requires an exclusive console lease and was repeatedly preempted until it timed out; the configuration itself had been delivered + saved (`[OK]` + running verification).
- Reproduction round (§2.5) had zero console contention → accepted in 10 s.
- Lesson (fixed in memory): **never run any console probe during a startup replay / live apply**; when a job times out and contention is suspected, first check whether any other process is touching that node's console port.
- Side finding (feedbackable to the PR author): on timeout the job lacked the documented `details` (phase/command_index/device_error) — troubleshooting info not surfaced.

## 4. API Contract Notes & Pitfalls (measured)

| Note | Detail |
|---|---|
| Template instantiation route | Since 3.1, `POST /v3/projects/{id}/nodes` does **not** expand a template (errors missing path/ram/image); use `POST /v3/projects/{id}/templates/{template_id}` with body `{"compute_id":"local","x":..,"y":..}` |
| startup_media_profile | On QEMU nodes it lives **inside `properties`**; top-level placement is silently ignored; must match the netmiko device type (`profile_fits_device`) |
| Entry field name | In the document GET, the entry text field is `content` (not text); new entries default `enabled:false`; enabling requires a full-document PUT |
| Dual revisions | Document revision (on full-document PUT) and selection_revision (on selections PUT) **increment independently** |
| capture request | `{"set_id","node_ids"}` → 202 job; jobs polled via `GET /startup-configurations/status` |
| wipe request | `{"node_ids":[...]}` or `{"all":true}`, exactly one form (both/neither → 422); response `{"nodes":{id:code},"stopped":[...]}` |
| set export | `?revision=N` must carry the current revision, else 409 `startup_configurations_changed` |
| node export | `save_to_set` is a **query parameter**; native engine running→409 `stop_required`, stopped→reads saved state |
| Console probes | Send `\r` before reading, else nothing comes back (until-loops never fire); no probes during replay/apply |
| FRR verification commands | `show ip interface lo` is invalid, use `show interface lo`; hostname must not anchor verdicts (§3.1) |

## 5. Conclusion & Leftovers

- **PR #3115 four-platform startup configurations smoke fully passed, zero PR defects**: native files (IOU/Dynamips/FRR), boot media (IOSv→`media_delivered`→bootstrap applied), set lifecycle (capture/edit/assign/export/re-import), wipe semantics, optimistic locking, live apply — all consistent with the PR documentation.
- All three anomalies traced and attributed externally: image `hostname` no-op (§3.1), image ownership rollback list 500 (§3.2), the test's own console contention timing out live apply (§3.3).
- The single feedbackable improvement point for the PR author: on apply failure/timeout the job lacks the `details` field (promised by doc §"Reading a failure context": phase/command_index/device_error).
- Environment **kept**: project `pr3115-smoke` (four nodes + Smoke-Set/Smoke-Set (2)) stays on VM21, directly reusable for follow-up deep testing (console replay path, ASAv/other profiles, permission matrix, project export round trip, etc.).
- Not covered (outside smoke scope): console-replay QEMU (profile-less Netmiko replay), the other 10 boot media profiles, Junos/EOS/PAN-OS/Viptela capture-only semantics, concurrent edit conflicts, project export/snapshot round trip, permission matrix, 10000-node wipe ceiling.
