# GNS3 PR 3115 Startup Configurations Deep Test Report (Stage 42)

| Item | Content |
|---|---|
| Test date | 2026-12-01 00:40–01:10 |
| System under test | Same deployment as Stage 41: VM21 gns3-server **3.1.0.dev8** (PR #3115, branch `pr-3115-startup-configs`) × two new nodes this stage: VPCS PC1 / QEMU CiscoIOSv-2 (**no profile**) |
| Test scope | Completing the two paths left uncovered by the Stage 41 smoke: ① VPCS native delivery full chain + native-engine plain-restart retention semantics; ② QEMU **console-replay** delivery (no boot media profile, Netmiko replay) — the boot-triggered path and the live-apply-triggered path verified separately |
| Test method | Black-box API smoke (same as Stage 41): curl against controller REST + raw socket telnet console verification + paramiko SSH (gns3/gns3) into VM21 for process/kernel-level environment verification; root-cause analyses cite source lines as corroborating evidence |
| Result flag | **Tests 1–4, 7, 8 passed; Tests 5, 6 are environmental timeouts (every mechanism step worked; verdict: external attribution)**. One new PR feedback point (replay deadline model) and one refinement of a Stage 41 feedback point (details exists at the node-status layer), see §3 |

Relation to Stage 41: the smoke covered one delivery path per platform (IOU/Dynamips/FRR = native file, IOSv = boot media). This stage completes: **VPCS** (the fifth engine's native path) and **IOSv console replay** (the only delivery method never exercised).

## 0. Test Environment (delta)

### 0.1 Reused environment

Project `pr3115-smoke` (`c0d5612c`) and Smoke-Set (`fbf0d7bb`) carried over. Document state at stage start: revision 15 / selection_revision 6, with IOU1/R1/CiscoIOSv-1/FRRDocker-1 explicitly assigned to Smoke-Set in selections; end-of-test state **revision 18 / selection_revision 7**.

### 0.2 New nodes

| Node | Type | Template | node_id first 8 | console | Delivery path |
|---|---|---|---|---|---|
| PC1 | vpcs | VPCS (`52136454`) | `48b9f41e` | 5000 telnet | native (`startup.vpc`) |
| CiscoIOSv-2 | qemu | Cisco IOSv (`26c869c4`, same template as IOSv-1) | `472c2a20` | 5005 telnet | **console replay** (`netmiko_device_type=cisco_ios_telnet`, no `startup_media_profile`) |

Delivery-method decision (source corroboration `gns3server/controller/configurations.py:192`): `method = "media" if profile_id else "native" if native_engine or driver in FILE_TYPES else "console"` — IOSv-2: qemu without profile + netmiko driver ⇒ console.

### 0.3 Environment verification (key finding of this stage, measured over SSH)

- **VM21 has no `/dev/kvm`** (`ls /dev/kvm` → No such file or directory) ⇒ all QEMU nodes run under **TCG pure emulation** (qemu command line `-machine q35`, no accel flag, measured via `/proc/<pid>/cmdline`).
- IOSv **TCG cold boot measured at ~13 minutes** to reach the `Router#` prompt (`show version` uptime=13 minutes as evidence; IOS internal clock passed `SIGNATURE_VERIFIED` at +80 s — TCG decompression/initialization dominates the rest).
- Stage 41's IOSv-1 (same template, same TCG) passed the smoke because it used the **boot media path** (compute attaches the FAT disk and does not intervene — no wait deadline); the console replay path exposes this environmental constraint for the first time, see §3.1.

## 1. Test Item Results

| # | Item | Result |
|---|---|---|
| Test 1 | VPCS PC1 native full chain: console configure+`save`→capture→enable→DIFF→wipe→start→guest runtime verification | ✓ guest `10.99.99.1/24 GW 10.99.99.254` = entry content, DIFF value absent |
| Test 2 | No-selection node default-follows the project `selected` set path (PC1 never explicitly assigned) | ✓ delivered; complements the explicit-selections path |
| Test 3 | Native plain-restart retention semantics (DIFF→stop→start, no wipe) | ✓ self-saved state retained; `saved_state_kept` recorded only on the media path, see §3.3 |
| Test 4 | IOSv-2 console replay prerequisites: entry injection (doc revision 17→18) + explicit selection (6→7, `without_startup=[]`) | ✓ |
| Test 5 | Boot-triggered startup console replay: wipe→start→`waiting_for_console`→`configuration_apply_timeout` after ~11.5 min | △ Every mechanism step (wipe/assignment/exclusive lease/readiness monitoring/timeout reporting) worked; the timeout is TCG boot exceeding the deadline, see §3.1 |
| Test 6 | Timeout root-cause verdict: deadline model vs TCG boot duration | △ Verdict: `restore_deadline` hard-capped at 600 s (source corroboration) **includes** the boot wait; TCG ~13 min always exceeds it |
| Test 7 | Live-apply trigger path as fallback: guest factory `Router#` baseline→apply→triple console verification | ✓ **15 seconds** to `configuration_apply_accepted`; prompt/running/banners/`wr` all correct |
| Test 8 | Failure context & status namespaces: node-status layer vs job layer | ✓ the timeout's `phase`+`device_error` landed at the node-status layer (refines the Stage 41 feedback point), see §3.4 |

## 2. Procedure Records

### 2.1 VPCS PC1 native full chain (Tests 1–3)

**Configure & capture** (PC1 started, console 5000):

1. Console: `ip 10.99.99.1/24 10.99.99.254` → `save` → `Saving startup configuration to startup.vpc`; `show ip` confirmed `10.99.99.1/24 GATEWAY 10.99.99.254`.
2. Files API `GET .../nodes/PC1/files` lists `startup.vpc` (45 B); `GET .../files/startup.vpc` content `set pcname PC1\nip 10.99.99.1 10.99.99.254 24` ✓.
3. `POST /startup-configurations/capture {set_id: Smoke-Set, node_ids:[PC1]}` → 202 job (`8b7a7245`) → terminal `captured`; doc revision 15→16.
4. **The captured new entry defaults to `enabled:false`** (re-confirming the default recorded in Stage 41 Test 8); enabled via a full-document `PUT /startup-configurations` → revision 17.

**DIFF & wipe**:

5. DIFF: console `ip 10.1.1.1/24` + `save` (the gateway field is cleared too — differs from the entry in two fields) → `startup.vpc` measured as `ip 10.1.1.1 24`. A first attempt failed: the `ip` command's duplicate-address check takes 4–6 s, and an immediate `save` races ahead and stores the old value (§4 pitfall 7).
6. `POST .../wipe {node_ids:[PC1]}` → `{"nodes":{...:"wiped"}, "stopped":[PC1]}` — **wiping a running node auto-stops it** ✓; `startup.vpc` → 404 ✓.

**Delivery verification** (first start after the wipe):

7. start → `startup.vpc` immediately restored to the entry content (`ip 10.99.99.1 10.99.99.254 24`, not the DIFF value); journal `.startup-runtime.json` = `{"generation":1,"state":"initialized"}`; status endpoint `{"status":"applied","set_id":"fbf0d7bb…"}`.
8. Console `show ip` → **`IP/MASK 10.99.99.1/24 GATEWAY 10.99.99.254`** — guest runtime = entry delivery; the DIFF value is absent ✓.

**Default-follow path (Test 2)**: PC1 never received any selection assignment; delivery took the entry keyed by its node_id from the project's `selected` set (Smoke-Set) — the no-assignment default-follow semantics (source corroboration: `effective_entry`) verified black-box ✓. Complements Stage 41's four nodes (explicit selections); both assignment styles now covered.

**Plain-restart retention semantics (Test 3)**:

9. DIFF again: `ip 10.77.77.1/24` + `save` (double-confirmed on file + `show ip`) → stop → start (**no wipe**) → `startup.vpc` still holds the self-saved `ip 10.77.77.1 24`, guest runtime `10.77.77.1/24` ✓ — the device's self-saved state is retained; the entry was not re-delivered.
10. The status endpoint still shows `applied` (did not flip to `saved_state_kept`) — semantics verdict in §3.3.

### 2.2 IOSv-2 console replay (Tests 4–8)

**Prerequisites (Test 4)**:

1. Full-document PUT: duplicated IOSv-1's `SMOKE-IOSV` entry (`device_type=cisco_ios_telnet`) into Smoke-Set under **IOSv-2's node_id key**, `enabled:true` → revision 17→18.
2. Explicit assignment: `PUT .../selections {"revision":6,"node_ids":[IOSv-2],"selection":{"kind":"set","set_id":…}}` → `{"revision":7,…,"without_startup":[]}` — an empty `without_startup` is the "entry valid, will deliver" signal ✓.

**Boot trigger (Test 5, △)**:

3. wipe (`wiped`, no stopped — node was already stopped) → start (00:47:18).
4. Status polling (**zero console contact throughout**, 15 s interval): `waiting_for_console` for ~11.5 min → flipped near 00:58:30 to:

```json
{"status":"configuration_apply_timeout","set_id":"fbf0d7bb…","phase":"ready",
 "device_error":"*Nov 30 16:48:48.322: %PNP-6-PNP_DISCOVERY_STOPPED: PnP Discovery stopped (Startup Config Present) | *Nov 30 16:48:58.216: %PLATFORM-5-SIGNATURE_VERIFIED: Image <masked> passed code signing verification"}
```

5. Console probe after the timeout (~01:00): the guest had reached `Router#` (`uptime is 13 minutes`) with its factory state intact — the replay genuinely did not run; the timeout verdict was correct.
6. Verdict: §3.1.

**Live apply fallback (Test 7, ✓)**:

7. The guest's factory `Router#` state conveniently forms a natural DIFF baseline. `POST /nodes/IOSv-2/configuration-apply {set_id, revision:18}` → 202 job → **15 seconds** (01:01:37→01:01:52) to terminal `finished` / `configuration_apply_accepted`.
8. Triple console verification (after the apply): prompt `Router#`→**`SMOKE-IOSV#`**; `show running-config | include hostname|^banner` → `hostname SMOKE-IOSV` + **all three banners (exec/incoming/login) in running-config** — the entry's multi-line `^C` banners were replayed correctly by Netmiko; `show startup-config | include hostname` → `hostname SMOKE-IOSV` — live apply **also completed write memory** (both running and startup persisted) ✓.
9. Read-back ownership (source corroboration, `controller/configurations.py:567` comment): **only the startup replay performs read-back; live apply never does** — IOSv's read-back verification could not run due to the §3.1 environmental constraint; honestly flagged as not covered by this stage.

## 3. Anomaly Verdicts

### 3.1 Boot-triggered replay `configuration_apply_timeout` (Tests 5/6) — environmental

- **Symptom**: wipe+start → `waiting_for_console` for ~11.5 min, timeout; the guest actually reached `Router#` at ~13 min.
- **Root-cause chain (each link has measured evidence)**:
  1. VM21 has **no `/dev/kvm`** (SSH `ls` proof) ⇒ pure TCG (no accel flag on the qemu process command line);
  2. IOSv TCG cold boot ≈ 13 min (IOS internal clock passed signature verification at +80 s; TCG decompression/initialization takes the remaining ~11 min; guest uptime proof);
  3. The startup replay's wait deadline `restore_deadline = min(600, max(120, restore_seconds+10))` is **hard-capped at 600 s and includes the boot wait** (source corroboration `gns3server/compute/configurations.py:78-80`; the measured timeout landed ~11.5 min after launch, consistent with 600 s + polling interval) ⇒ a TCG boot on this host always exceeds it.
- **The mechanism side is entirely healthy**: wipe / entry / selection (`without_startup=[]`) / exclusive console lease / waiting_for_console→timeout transition / timeout context reporting — every step observed correct; after the timeout the guest's factory state was intact, no half-applied state.
- **Contrast with Stage 41**: IOSv-1, same template and same TCG, passed the smoke via the boot media path (compute attaches the disk and does not intervene — no deadline), so the constraint never surfaced.
- **Feedbackable to the PR author (new)**: the startup console replay deadline model estimates purely from configuration lines (4 s/line, capped 600 s) with no separate allowance for guest boot — slow-booting platforms (missing KVM / heavy images) **structurally always time out** on the boot-triggered path. Suggest timing boot-wait and replay execution separately, or making the deadline configurable.

### 3.2 (No PR defects)

This stage found no functional PR defects; Test 5's timeout is a robustness issue of the deadline model under an environmental constraint (§3.1), not a functional error.

### 3.3 `saved_state_kept` status attribution (Test 3)

Native plain restart: the self-saved state is genuinely retained (double proof on file + guest runtime), but the status **still shows the previous delivery's `applied`** and never flips to `saved_state_kept`. Source corroboration (`controller/configurations.py:523`): `saved_state_kept` is recorded only on the **media delivery path** (`stage_media`, when the guest already ran and the entry digest changed); the native path silently `return None`s when the journal is not pending (file untouched, status not updated). Semantically correct — a status-recording contract difference, not a defect. But tests expecting "`saved_state_kept` after a native restart" would misjudge; recorded here for reference.

### 3.4 Failure-context namespaces (Test 8) — refining the Stage 41 feedback point

- **Node-status layer** (`GET /startup-configurations/status`, `nodes[id]`): a startup replay timeout carries the full context `{"status","set_id","phase":"ready","device_error":"…"(masked)}` — **the documented details promise is fulfilled at this layer**.
- **Job layer**: `jobs[]`'s `nodes[id]` remains a bare string (`configuration_apply_timeout`/`configuration_apply_accepted`), no context object.
- Stage 41's feedback point (§"apply failure/timeout job lacks details") is accordingly refined: **the job layer lacks context; the node-status layer already has it**. A live apply's result also lands only in the job layer (`configuration_apply_accepted`) and does not overwrite the node-status layer's older value (IOSv-2's node layer still showed the previous timeout while the job layer showed accepted) — the two namespaces are independent; when troubleshooting, read both layers.

## 4. API/Operational Pitfalls (this stage's delta)

| # | Pitfall | Detail |
|---|---|---|
| 1 | Captured new entries default to `enabled:false` | Consistent with Stage 41; must be enabled via a full-document PUT before delivery |
| 2 | Adding/editing entries only via `PUT /startup-configurations` full-document replacement | Entries live inside `ConfigurationSet.nodes` (a dict keyed by node_id); no single-entry endpoint; gated by the document revision optimistic lock |
| 3 | `selections`/`selection_revision` may be omitted on the document PUT | Both None is fine; the server keeps existing assignments (default_selection_changes path) and will not clear them |
| 4 | Delivery-method three-way decision | `media` (qemu with profile) > `native` (native engine or file-type driver) > `console` (everything else, per `netmiko_device_type`); when a qemu node's profile cannot be removed, the only way to change delivery method is a new node (mechanism behind the Stage 41 pitfall) |
| 5 | Live apply has code-level preconditions | `entry.device_type ∈ CONSOLE_DEVICE_TYPES` and the platform restorable, else 409 `configuration_apply_unsupported`; qemu additionally checks the netmiko driver matches the entry device_type |
| 6 | Where timeouts/results land | See §3.4: troubleshoot at the node-status layer, judge acceptance at the job layer |
| 7 | VPCS `ip` command races `save` | The duplicate-address check takes 4–6 s; an immediate `save` stores the old value; wait 6 s before saving (the cause of this stage's first DIFF failure) |
| 8 | Probe scripts hurting themselves | Adding `settimeout` to a non-blocking socket makes drain throw `TimeoutError` instead of `BlockingIOError`; VPCS output sometimes lags and needs a second drain |
| 9 | python urllib against the controller gets 401 | Same token: curl 200, urllib 401 — not investigated; poll via curl + python parsing |
| 10 | Nodes without a selection follow the `selected` set | Assignment semantics have two branches: explicit selections (selection_revision gate) or default-follow; the former response's `without_startup` is the pre-check signal for "will deliver" |

## 5. Conclusion & Not Covered

- **Tests 1–4, 7, 8 passed; Tests 5/6 environmental timeouts with external attribution — zero PR functional defects**. Smoke (Stage 41) + this stage combined: **four of the five engines' delivery paths fully passed** (IOU/Dynamips/VPCS/FRR = native, IOSv media + live apply console replay); only "boot-triggered console replay" could not reach its terminal state on this TCG-constrained host.
- New PR feedback point: the replay deadline model leaves no separate boot-wait allowance (§3.1); one existing feedback point refined: details exists at the node-status layer, missing at the job layer (§3.4).
- Not covered (outside this stage's scope): IOSv startup replay read-back verification (blocked by §3.1's environment), other console replay platforms (NX-OS/ASA/XR/Junos…), the P1 list (saved_state_kept media-path measurement, OFF+wipe factory boot, project export/import round trip, ZIP boundaries, error-contract matrix), the P2 list (Dynamips console proxy regression, serialization 409, RBAC matrix, concurrent revision conflicts).
- Scene kept: PC1 running (self-saved `10.77.77.1/24`); CiscoIOSv-2 running (post-live-apply `SMOKE-IOSV`, both running and startup persisted); Smoke-Set contains the IOSv-2 entry (reusable); document revision 18 / selection_revision 7.
