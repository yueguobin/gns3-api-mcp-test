# GNS3 Netmiko Device Type Allowlist Branch Smoke Test Report (Stage 43)

| Item | Content |
|---|---|
| Test date | 2026-12-01 from 23:36 (single round, ~25 min) |
| Target | Local branch **`netmiko-device-type-allowlist`** (based on 3.1, 5 commits pushed to origin); the live server at `127.0.0.1:3080` running **3.1.0.dev8+a80230764** is this tree; proposal tracked upstream as issue **GNS3/gns3-server#3135** (base 3.1) |
| Scope | **Full smoke of the three gates**: gate 1 exposure (`GET /v3/netmiko/device_types` allowlist), gate 2 template write path (create/update rejects off-list values + clear semantics), gate 3 execution (per-device validation at the runner entry); plus console_type guard, builtin VPCS template field migration, node inheritance, and plain template CRUD regression — 11 items total |
| Method | **Black-box API smoke**: curl against the controller REST API (Bearer token, admin auth) + MCP device tool (`device_show_run`, the real execution-gate path). Functional behavior only, no code-level analysis |
| Result | **Tests 1–11 all passed, zero branch defects**. 6 unexpected findings, none defects (response shape / stale MCP tool description / legacy template dual-write residue etc.), see §3 |

## 0. Test environment

### 0.1 Deployment verification (measured on test day)

- **Controller**: `http://127.0.0.1:3080`, `GET /v3/version` → `{"controller_host":"127.0.0.1","version":"3.1.0.dev8+a80230764","local":false}` — matches branch tree a80230764.
- **Endpoint confirmation**: in `/openapi.json` (at the root, not under `/v3`), the only netmiko-related path is `/v3/netmiko/device_types`.
- **Auth**: `POST /v3/access/users/authenticate` `{"username":"admin","password":"admin"}` → `access_token` (`expires_in` 86400); all subsequent requests carry `Authorization: Bearer <token>`.

### 0.2 Smoke artifacts (all cleaned up afterwards, zero residue)

| Artifact | Identifier | Final state |
|---|---|---|
| Smoke project | `netmiko-allowlist-smoke` (`901f5844`) | closed + deleted at test end |
| Smoke node | PC1 (`0c8d1108`, instantiated from builtin VPCS template `52136454`, default name `PC{0}` honored) | deleted with project |
| Template-gate artifacts | `mcp-smoke-rej` (400, not persisted) / `mcp-smoke-ok` (`ce7e16f3`) / `mcp-smoke-plain` | all deleted; `/v3/templates` zero residue |
| MCP channel | my_gns3_server: node_create / node_start / node_stop / device_show_run / project_close / project_delete | — |

**Existing projects untouched throughout**: all writes landed only on the self-created artifacts above.

## 1. Test item results

| Test | Content (original checklist ID in parentheses) | Result |
|---|---|---|
| Test 1 | Exposure gate: GET /v3/netmiko/device_types → 200; exactly 5 items, sorted by name, every note non-empty, netmiko_version=4.8.0 (A1) | ✓ |
| Test 2 | Exclusion surface: fortinet / autodetect / `*_ssh` / `generic_*` / nokia_sros_telnet / bare cisco_ios all absent (A2) | ✓ |
| Test 3 | Template gate rejects illegal value: POST templates `netmiko_device_type:"fortinet"` → 400, message contains fortinet + full support list; not persisted (B1) | ✓ |
| Test 4 | Legal create + illegal update: 201 (cisco_ios_telnet) → PUT `generic_telnet` → 400 (B2) | ✓ |
| Test 5 | Clear semantics: PUT `{"netmiko_device_type":""}` → 200, value `""` (B3) | ✓ |
| Test 6 | Template deletion: DELETE → 204 (B4) | ✓ |
| Test 7 | Builtin VPCS template: field `gns3_vpcs_telnet`, no `device_type:` tag residue (C) | ✓ |
| Test 8 | Node inheritance: VPCS node created in the smoke project, node JSON field = `gns3_vpcs_telnet` (D1) | ✓ |
| Test 9 | No node-level gate + execution gate: PUT node `fortinet` → 200 (no node-level gate, by design); after start, MCP device_show_run → **per-device failed + full support list** (D2) | ✓ |
| Test 10 | console_type guard: field restored to a legal value + `console_type:"none"` → per-device failure explicitly requiring telnet (E) | ✓ |
| Test 11 | Regression: plain template CRUD without the field (201/200/204), GET /v3/templates normal, zero residue afterwards (F) | ✓ |

## 2. Key process records

### 2.1 Gate 1 exposure (Tests 1/2)

- Response shape: **object-wrapped** `{"netmiko_version":"4.8.0","device_types":[...]}`; item key is `name` (not device_type), plus `telnet:true` / `custom` / `note`.
- The 5 items: `cisco_ios_telnet`, `cisco_xr_telnet`, `gns3_huawei_telnet_ce`, `gns3_ruijie_telnet`, `gns3_vpcs_telnet`; the first two `custom:false` (the three GNS3 custom drivers are `custom:true`); every note carries a lab-validated remark (e.g. XRd's "Use a wide console geometry (e.g. 511x10000) to avoid pager prompts").

### 2.2 Gate 2 template write path (Tests 3–6)

The 400 message verbatim (same wording for B1/B2):

```text
Netmiko device type 'fortinet' is not supported for GNS3 console automation. The device
command runners connect to the node console endpoint, which is a Telnet serial console;
SSH-only Netmiko device types cannot connect to it. Supported device types: cisco_ios_telnet,
cisco_xr_telnet, gns3_huawei_telnet_ce, gns3_ruijie_telnet, gns3_vpcs_telnet.
See GET /v3/netmiko/device_types for the full list with notes.
```

- After the `mcp-smoke-rej` 400, `GET /v3/templates` recheck found 0 hits — **rejected values are never persisted**.
- Clear semantics (B3) returned 200 with value `""`; plain template CRUD without the field unaffected (Test 11).

### 2.3 Gate 3 execution + console guard (Tests 9/10)

- D2: PUT node `{"netmiko_device_type":"fortinet"}` → **200** (no node-level gate, matching the declared boundary); after node_start, MCP `device_show_run`:

```text
{"device_name": "PC1", "status": "failed", "error": "Device 'PC1': Netmiko device type
'fortinet' is not supported for GNS3 console automation. ... Supported device types: ...
See GET /v3/netmiko/device_types for the full list with notes."}
```

Per-device in-band failed + full support list — **no longer a raw `netmiko_multiline (failed)`**. The core deliverable of gate 3 confirmed.

- E: node field restored to `gns3_vpcs_telnet`, `console_type:"none"` (requires node_stop first; PUT while running → 409) → device_show_run:

```text
Device 'PC1': the Netmiko device tools require console_type 'telnet' (this node uses 'none').
The GNS3 'ssh' console type is not a real SSH endpoint, and console types without a CLI
(vnc, spice, http) cannot be automated.
```

The guard is a **configuration-level check** and fires on stopped nodes as well.

## 3. Observations and deviations (none are branch defects)

1. **Response shape differs from the handoff checklist wording**: `device_types` is object-wrapped, item key `name` — not a defect, recorded for reference.
2. **Fork raw API node creation requires explicit fields**: `POST /v3/projects/{id}/nodes` with template_id only → 422 (mandatory name/node_type/compute_id); node operations go through MCP node_create (backend fills the fields).
3. **MCP `device_show_run` tool description is stale**: still says "must have device_type: tag; without it, 'device_type tag not found'", inconsistent with the branch behavior "tags no longer read, only the `netmiko_device_type` field"; **measured behavior already follows the field** (Tests 9/10). The only actionable feedback item, owned by the MCP backend side.
4. **Legacy dual-write residue on 5 Cisco templates**: IOU L2 / IOU L3 / IOSv / 7200 / 3725 have `netmiko_device_type=cisco_ios_telnet` set while the `device_type:` tag remains — function follows the field, unaffected (the migration shim only covers the appliance install path, by design); cosmetic residue only.
5. **console_type=none also rejected**: the handoff listed ssh/vnc/spice/http, but none is rejected too — consistent with the stricter "telnet only" reading, and the error message correctly names the actual value.
6. **Changing console_type on a running node → 409**: a pre-existing GNS3 rule (stop → change → start), not introduced by this branch.

## 4. API contract notes and pitfall list (measured)

| Note | Detail |
|---|---|
| device_types response | Object-wrapped `{"netmiko_version","device_types":[...]}`; item keys `name`/`telnet`/`custom`/`note` |
| openapi location | `/openapi.json` (root path, not under `/v3`); the only netmiko route is `/v3/netmiko/device_types` |
| Template gate | Intercepts off-list values on both create/update; `""`/unset allowed; the 400 message carries the full support list |
| Node gate boundary | Node PUT has no template gate (by design); the execution gate is the backstop at runtime |
| Execution-gate error | Per-device in-band `failed` + support list, no longer a raw netmiko_multiline |
| Console guard | `telnet` only; none/ssh/vnc/spice/http all rejected; fires on stopped nodes too |
| console_type change | running → 409; must stop → PUT → start |
| Raw API node creation | Mandatory name/node_type/compute_id; template_id-only → 422; use MCP node_create |
| Auth | `/v3/access/users/authenticate` → Bearer token (86400s) |

## 5. Conclusions and leftovers

- **Branch `netmiko-device-type-allowlist`: three gates + console guard smoke 11/11 passed, zero branch defects**: exposure allowlist, template write-path interception + clear semantics, per-device execution-gate errors, builtin VPCS field migration, node inheritance, and plain CRUD regression all match the design.
- Only actionable feedback item: **the MCP device tool description still describes tag semantics** (§3.3), lagging behind the branch's field semantics; MCP backend should sync.
- Environment **fully cleaned** (unlike stage 41, which was kept): project/nodes/templates zero residue; existing projects untouched.
- Not covered (outside smoke scope): actual WebUI dropdown rendering and the notInList free-input path, the SSH-type admission axis (host/port override mechanism), a real appliance install (.gns3a) case through the template gate, the custom_netmiko registration endpoint, concurrent write paths.
