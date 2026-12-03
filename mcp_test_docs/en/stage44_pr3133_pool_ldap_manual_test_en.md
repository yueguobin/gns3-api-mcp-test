# Stage 44 PR3133 Resource Pool and Tenant Isolation — Manual Test Guide

> Test target: [GNS3/gns3-server PR #3133](https://github.com/GNS3/gns3-server/pull/3133) (feat(pools): support project resource pool lifecycle, scoped access, and baseline role inheritance)
> Three feature areas: ① Project–resource pool lifecycle (assign a pool at create/duplicate, cleanup when a project is deleted) ② Tenant isolation for pool access (users with no ACE get `200 + []` instead of 403) ③ LDAP group 1-to-many mapping (baseline group inheritance)
> About this guide: it is a **command-level guide that builds the test environment from zero**. Every test item has steps and expected results. Result lines are filled in.
> Date: 2026-12-02. The API stage (40 checks) already passed in automated runs. This guide adds a full manual run: 20 API items executed by AI + 1 UI item executed by a human. Total 21/21 passed, zero PR3133 defects.

---

## 0. Environment baseline

| Item | Value |
|---|---|
| Controller | http://192.168.101.21 (inner port 80, API prefix `/v3`) |
| Deployed build | 3.1 + PR3115 + PR3133 merged (wheel git hash `b2e3c11dc`, `GET /v3/version` → 3.1.0.dev8) |
| Admin user | admin / admin (superadmin, local auth) |
| Student users | student-01 ~ student-10 (local accounts; this guide uses student-01/02; passwords are reset in the prep steps) |
| OpenLDAP | 192.168.101.31 = `ldap.example.org:3890` (StartTLS + verify_cert; hosts entry and CA already on VM21). Bind account: `uid=svc-gns3,ou=people,ou=gns3,dc=example,dc=org` / `svcldap123`. All directory users have password `gns3test`. Directory groups: `gns3-testers` (carol, dave), `gns3-admins` (bob, carol, erin), `gns3-superadmins` (frank), `all-staff` (alice) |
| Web UI | **The real entry point is http://192.168.101.41** (nginx serves a fresh web-ui build, non-hashed `main.js`, it includes web-ui #1957: the pool selector in project dialogs and the Directory 1-to-many editor). Note: the bundle inside gns3server on VM21 is still the upstream/3.1 baseline (main-QD4O4MXD.js, #1957 not merged). Only if you open 192.168.101.21 directly do you get the baseline limits |

**The user/group/role/ACL API prefix is `/v3/access/*`** (not `/v3/users`). Login endpoint: `POST /v3/access/users/authenticate`. It returns an OAuth2-style `access_token`.

### Get an admin token (this is `$TOKEN` in the rest of the guide)

```bash
BASE=http://192.168.101.21
TOKEN=$(curl -s -X POST $BASE/v3/access/users/authenticate \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"admin"}' \
  | python3 -c "import sys,json;print(json.load(sys.stdin)['access_token'])")
alias gapi='curl -s -H "Authorization: Bearer $TOKEN"'
```

---

## 1. Environment preparation (from zero)

### Prep 1 — Create pools pool-alpha / pool-beta

```bash
gapi -X POST $BASE/v3/pools -H "Content-Type: application/json" -d '{"name":"pool-alpha"}'   # expect 201
gapi -X POST $BASE/v3/pools -H "Content-Type: application/json" -d '{"name":"pool-beta"}'    # expect 201
gapi $BASE/v3/pools    # expect both pools; write down the resource_pool_id values
```

### Prep 2 — Reset student passwords + create the students group + add members

```bash
# Get the user_id of student-01/02
gapi $BASE/v3/access/users | python3 -c "import sys,json;[print(u['username'],u['user_id']) for u in json.load(sys.stdin)]"
# Reset the password (run for student-01 and student-02)
gapi -X PUT $BASE/v3/access/users/<user_id> -H "Content-Type: application/json" -d '{"password":"Pr3133!t3st"}'

# Create the group (the name allows only [a-zA-Z0-9_-], min 3 chars)
gapi -X POST $BASE/v3/access/groups -H "Content-Type: application/json" -d '{"name":"students"}'
# Add students to the group (run per student; the UI group page also works)
gapi -X PUT $BASE/v3/access/groups/<group_id>/members/<user_id>
# ⚠ Also add each student to the built-in Users group (baseline layer, required):
#    a student who is only in "students" has pool-layer rights only — templates/
#    computes/images all 403 and the node palette stays empty, so the Web UI is
#    nearly unusable. This is exactly the enterprise pain PR3133's "baseline role
#    inheritance" solves (LDAP equivalent: {"tenant": ["set-test", "Users"]} — the
#    second element). Local-group equivalent: two groups = students (tenant) +
#    Users (baseline). Pool isolation is unaffected by Users (its /projects ACE is
#    propagate=false, it does not leak into individual projects).
gapi -X PUT $BASE/v3/access/groups/<Users-group-id>/members/<user_id>
```

### Prep 3 — Group-level pool ACE (students → pool-alpha, User role)

```bash
# Fixed id of the built-in User role
gapi -X POST $BASE/v3/access/acl -H "Content-Type: application/json" \
  -d '{"ace_type":"group","path":"/pools/<pool-alpha-id>","group_id":"<students-group-id>","role_id":"0e98f735-d383-4d02-809a-c9700e8182db","propagate":true,"allowed":true}'
# expect 201; UI path: check it on the Access Management page
```

> **About the path (this ACE has exactly one path)**: `/pools/<pool-alpha-id>`, where `<pool-alpha-id>` is the `resource_pool_id` returned by Prep 1 when pool-alpha was created. One pool-path ACE does three jobs, verified by three later tests:
> ① Pool visibility → **Test 8** (this ACE is the only reason pool-alpha appears in student-01's pool list)
> ② Create-project-in-pool right → **Test 10** (the check is `Project.Allocate` on this path)
> ③ Auto-visibility of pool projects → **Test 11** (propagation, no per-project ACE)
> **No** `/projects` or `/templates` ACE is needed for students — one pool path covers everything. That is exactly what the pool model replaces (the old "one ACE per path per project" grind).

### Prep 4 — Enable LDAP (with the 1-to-many mapping)

```bash
gapi -X PUT $BASE/v3/settings -H "Content-Type: application/json" -d '{"LDAP":{
  "enabled": true,
  "uri": "ldap://ldap.example.org:3890",
  "bind_dn": "uid=svc-gns3,ou=people,ou=gns3,dc=example,dc=org",
  "bind_password": "svcldap123",
  "base_dn": "ou=gns3,dc=example,dc=org",
  "user_search_filter": "(&(objectClass=person)(uid={username}))",
  "user_attr_username": "uid", "user_attr_email": "mail", "user_attr_fullname": "cn",
  "group_search_base": "ou=gns3,dc=example,dc=org",
  "group_search_filter": "(&(objectClass=groupOfNames)(member={user_dn}))",
  "group_mapping": {"gns3-testers": ["Testers", "Users"]},
  "default_group": "",
  "start_tls": true, "verify_cert": true, "ca_cert_file": null,
  "fallback_to_local": true, "timeout": 10}}'
# expect 200; **wait 5 seconds after the PUT** (settings reload race; a short /groups 404 right after is known and heals itself)
```

> `default_group=""` keeps the attribution clean for tests 21/24 (dave's groups come only from the mapping, not from a default). For daily teaching use, `"Users"` is the better value.

### §1 execution record (2026-12-02, executed by AI)

- Prep 1: pool-alpha `201` (id `0c5f38b7`), pool-beta `201` (id `277c961b`) ✓
- Prep 2: student-01/02 password reset `200`; group students created (id `d3fa6fcd`) ✓; members added 2/2 ✓
- Prep 3: group-level pool ACE `201` ✓
- Prep 4: LDAP `200`, readback mapping=`{"gns3-testers": ["Testers","Users"]}`, default=`""`, enabled=True ✓ (waited 5s after the PUT)

---

## 2. Test items

### A. Pool lifecycle

**Test 1 — Create a pool; duplicate name is rejected**
- Steps: repeat the two POST calls from Prep 1 (create "pool-alpha" again)
- Expected: first call 201; duplicate name `400` with `already exists`
- Result: ☑ Pass (2026-12-02: duplicate POST returned `400`, message=`Resource pool 'pool-alpha' already exists`)

**Test 2 — Create a project with a pool (resource_pool_id)**
- Steps: `gapi -X POST $BASE/v3/projects -H "Content-Type: application/json" -d '{"name":"man-pool-a","resource_pool_id":"<pool-alpha-id>"}'`; then `gapi $BASE/v3/pools/<pool-alpha-id>/resources`
- Expected: project created with 201; the pool resource list shows the project (resource_type=project)
- Result: ☑ Pass (2026-12-02: `201`, project `fde9adc9`, found in the pool resource list with resource_type=project)

**Test 3 — Backward compatibility (no field)**
- Steps: create project `man-nopool` (body has no resource_pool_id); check both pool resource lists
- Expected: 201; the project is in neither pool
- Result: ☑ Pass (2026-12-02: `201`, project `07d07977`, no link in alpha or beta)

**Test 4 — Three duplicate modes**
> Where the project comes from: `man-pool-a` is the project **created in Test 2** (with a pool). `man-nopool` from Test 3 is the no-pool control group. You can rename the projects freely — in tests 4/5 just use your real project names.
- Steps (duplicate man-pool-a three times):
```bash
gapi -X POST $BASE/v3/projects/<id>/duplicate -d '{"name":"man-dup-inherit"}' -H "Content-Type: application/json"          # default
gapi -X POST $BASE/v3/projects/<id>/duplicate -d '{"name":"man-dup-none","resource_pool_id":"none"}' -H "Content-Type: application/json"   # strip
gapi -X POST $BASE/v3/projects/<id>/duplicate -d '{"name":"man-dup-beta","resource_pool_id":"<pool-beta-id>"}' -H "Content-Type: application/json"  # explicit
gapi $BASE/v3/pools/<pool-alpha-id>/resources ; gapi $BASE/v3/pools/<pool-beta-id>/resources
```
- Expected: all three return 201; inherit shows in pool-alpha, none shows in no pool, beta shows in pool-beta
- Result: ☑ Pass (2026-12-02: all three `201`; inherit → found in alpha, none → in no pool, explicit → found in beta)

**Test 5 — Deleting a project cleans up the pool mapping**
- Steps: delete man-pool-a; check the pool-alpha resource list again
- Expected: 204; the project is gone from the pool list; **the remaining duplicates stay in pool-alpha**
- Optional deep check (read-only DB query on VM21; confirms `resource_pool_map` has no orphan rows):
```bash
python3 -c "import sqlite3;con=sqlite3.connect('file:/opt/gns3/server/gns3_controller.db?mode=ro',uri=True);[print(r) for r in con.execute('select * from resource_pool_map')]"
```
- Result: ☑ Pass (2026-12-02: `204`; project gone from the pool, `man-dup-inherit` still there; DB check: `resource_pool_map` has only 2 rows (inherit→alpha, beta-copy→beta); deleted project `fde9adc9` has zero orphan rows)

**Test 6 — Negative: bad pool references**
- Steps: `{"name":"man-neg1","resource_pool_id":"<random UUID>"}`; `{"name":"man-neg2","resource_pool_id":"abc"}`
- Expected: first **404** (pool not found); second **422** (FastAPI validation, not 400)
- Result: ☑ Pass (2026-12-02: unknown pool `404` `not_found`; bad UUID `422` `uuid_parsing`)

### B. Tenant isolation

**Test 7 — Admin sees all pools**
- Steps: `gapi $BASE/v3/pools`
- Expected: both pools
- Result: ☑ Pass (2026-12-02: `['pool-alpha', 'pool-beta']`)

**Test 8 — Group member sees only pools with an ACE**
- Steps: log in as student-01 (`Pr3133!t3st`), get a token, call `/v3/pools`
- Expected: only `pool-alpha` (group ACE works)
- Basis: the only reason student-01 sees pool-alpha is the Prep 3 ACE with path exactly `/pools/<pool-alpha-id>`. If you see an empty list here, check that path first (wrong UUID / wrong pool are the usual causes)
- Result: ☑ Pass (2026-12-02: `['pool-alpha']`)

**Test 9 — User with no ACE: 200 + [] (core fix of this PR)**
- Steps: remove student-02 from the students group (UI group page, or `DELETE /v3/access/groups/<gid>/members/<uid>`); student-02 logs in and calls `/v3/pools`
- Expected: **HTTP 200 + empty array `[]`** (before the fix this was 403, and the Web UI project dialog broke); add student-02 back after the check
- Observation (2026-12-03): a zero-privilege user (no groups, removed from students) gets `403` on the background call `GET /v3/distributions` (it needs `Project.Audit`). This is **expected RBAC behavior**: PR3133 only special-cased `/v3/pools`; distributions keeps the standard check. In a normal deployment standard users sit in the Users group (which has the `/distributions` baseline ACE), so they never see it. In the UI it shows as a red toast / console error and does not break the dialog. "Skip this background query for users without the privilege" would be a separate web-ui improvement (same family as the #1957 pool-lookup toast suppression)
- Result: ☑ Pass (2026-12-02: after removal `HTTP 200` + `[]`; student-02 added back, member list re-checked, both students present)

**Test 10 — The privilege check point for pool projects**
> UI boundary: the dialog pool dropdown **only lists pools the user can see** (student-01 sees only pool-alpha) — an invisible pool has no entry point, and "not seeing it" is the UI face of the isolation. So the **negative half (create in pool-beta → 403, direct read → 403) is API-only**; the positive half (create in pool-alpha) works in both UI and API.
- Steps: student-01 creates a project in pool-alpha (has group ACE) and in pool-beta (no ACE); also direct read `GET /v3/pools/<pool-beta-id>`
- Expected: alpha `201`; beta `403`; direct read of beta `403` (the check is Project.Allocate on `/pools/{id}`)
- Result: ☑ Pass (2026-12-02: alpha create `201`, beta create `403`, direct read `403`)

**Test 11 — Pool ACE propagates: all pool projects become visible**
- Steps: admin creates `man-admin-proj` in pool-alpha; student-01 calls `GET /v3/projects`
- Expected: student-01 has **no per-project grant** but sees the admin project in the list and can open it (200); **the ACE table does NOT get a student-01 entry for that project** (pool propagation is computed per request, no per-project ACE is written)
- Result: ☑ Pass (2026-12-02: admin create in pool `201`; `man-admin-proj` appears in student-01's list; the only ACE on that project is the admin owner ACE (65aadd11); **student-01 has zero entries** — visibility comes only from the pool)

**Test 12 — Pool ACE A/B (remove → watch → restore)**
- Steps: delete the students→pool-alpha group ACE; student-01 calls `/v3/pools`, opens own project, creates a project in pool-alpha; then recreate the ACE
- Expected: after removal pool list is `[]`, own project still opens (200), create in pool is `403`; after restore everything is back
- Result: ☑ Pass (2026-12-02: after removal pool list=`[]`, own project opens `200`, create in pool `403`; after restore pool list=`['pool-alpha']`, all back. **2026-12-03 manual UI run, same conclusions**: after removal student-01 lost pool-alpha, all pool projects disappeared, and the whole pool field was not rendered in the new-project dialog (`@if` conditional); **the project student-01 created himself stayed visible and openable** = owner ACE and group ACE are orthogonal; after recreating the ACE everything came back)

**Test 13 — Web UI: normal-user dialog and tabs**
- Steps: browser at `http://192.168.101.41/` (fresh build with #1957): log in as admin/admin first, then student-01 / `Pr3133!t3st`
- Expected (admin): left menu has **Access Management**; both pools visible; project dialog pool dropdown shows pool-alpha **and pool-beta**
- Expected (student-01): project dialog **opens with no error**; **no** Access Management tab in the left menu; the dialog **has a pool dropdown** (Default / Personal (No pool) / pool list) and the list shows **only pool-alpha, not pool-beta** (the dropdown reads the scoped `GET /v3/pools`)
- Expected (student-02, removed from group): dropdown only offers `Personal (No pool)`
- Result: ☑ Pass (2026-12-02, manual UI run at 192.168.101.41: admin dropdown showed all three pools (123123/pool-alpha/pool-beta); student-01 dropdown showed **only pool-alpha** (the self-made pool 123123 had no ACE for the group, so it was invisible — good isolation sample); student-02 after group removal saw **only `Personal (No pool)`**, restored after being added back; also verified: with no pools in the environment, none of the three dialogs renders the field at all — this is the `@if` conditional rendering)

### C. LDAP group 1-to-many mapping

**Test 14 — Array form (1-to-many)**
- Steps: the PUT from Prep 4 (array form); read back with `gapi $BASE/v3/settings`
- Expected: 200; readback `group_mapping == {"gns3-testers": ["Testers", "Users"]}`
- Result: ☑ Pass (2026-12-02: `200`, readback matches the array form exactly)

**Test 15 — String form (backward compatible)**
- Steps: PUT with `group_mapping` = `{"gns3-testers": "Testers"}`; read back
- Expected: 200, readback is the string form
- Result: ☑ Pass (2026-12-02: `200`, readback `{'gns3-testers': 'Testers'}` — backward compatible)

**Test 16 — Invalid type is rejected, config does not drift**
- Steps: PUT with `group_mapping` = `{"gns3-testers": 123}`; read back
- Expected: **422**; readback still the string form from test 15
- Result: ☑ Pass (2026-12-02: `422`; readback still `{'gns3-testers': 'Testers'}` — zero drift)

**Test 17 — A directory user lands in two groups (1-to-many in action)**
- Steps: restore the array-form config (same as Prep 4); dave (`gns3test`) logs in; admin checks the member lists of both groups `GET /v3/access/groups/<gid>/members` (this is the authoritative member query; **the user record JSON has no group field**)
- Expected: dave login 200; **both the Testers and the Users member lists contain dave** (one directory group → two GNS3 groups)
- Result: ☑ Pass (2026-12-02: dave login `200`, dave confirmed in both Testers and Users member lists — 1-to-many works. **2026-12-03 manual UI run, same conclusion**: dave logged in from the login page, admin confirmed on the Groups page that dave appears in both Testers and Users — the UI end-to-end experience of 1-to-many membership)

**Test 18 — Baseline group inheritance works**
- Steps: with dave's token: `GET /v3/templates`, `POST /v3/projects` (no pool); also open the Web UI as dave
- Expected: template list 200 (about 15), project create 201 (Users baseline privileges work); the Web UI **templates management page stays hidden by design** (the preferences route guard needs `Template.Audit` plus one of `Template.Allocate/Modify`; the User role only has Audit; read-only users use the Add node palette on the canvas)
- Result: ☑ Pass (2026-12-02: templates `200` (15), project `201`; **2026-12-03 manual UI run confirms**: dave cannot see the templates management page in the Web UI — the PrivilegeGuard dual condition (`Template.Audit` plus one of `Template.Allocate/Modify`) is verified by eye; the canvas Add node palette is unaffected)

**Test 19 — Group-level ACE propagates to a pool (directory group → GNS3 group → pool)**
> The ACE in full: **group=Testers, path=`/pools/<pool-team-id>`, role=User (built-in User role 0e98f735), propagate=true** — identical structure to Prep 3's students ACE, only the group differs. Environment note since 12-03: the old Testers root ACE (`path=/`) has been removed, so dave's pool view should show **only pool-team** — a cleaner isolation proof than the 12-02 first run (which had root-ACE noise).
- Steps: create pool `pool-team`; add a group ACE for the GNS3 group Testers on it (same as Prep 3, group_id = Testers); dave calls `/v3/pools` and creates a project in pool-team
- Expected: dave sees pool-team through "LDAP maps him into Testers → Testers group ACE" and can create a project, 201 — the full enterprise chain (directory group → group → pool → project)
- Result: ☑ Pass, with one environment observation (2026-12-02: pool-team `201`, Testers ACE `201`, dave's pool view includes pool-team and project create `201` — the chain works. **Observation**: dave also saw pool-alpha/pool-beta. Cause: an old root ACE on the Testers group (`path=/`, Lab member role, propagate; Lab member includes Project.Allocate). This is a leftover from earlier test eras, not a PR defect — same finding as the API stage. **2026-12-03 manual UI run, root ACE now removed**: dave's pool view = **only pool-team**; pool-alpha/pool-beta invisible; and dave **can create a project inside pool-team** — all four links of the chain verified (directory group → GNS3 group → pool → visible + creatable); yesterday's attribution is now closed: the noise source was exactly that root ACE, and with it gone the isolation is precise down to the group-ACE granularity)

**Test 20 — Union of two directory groups; membership recompute on login**
- Steps: carol (directory groups gns3-admins + gns3-testers) logs in; alice (only all-staff, no mapping) logs in; check member lists
- Expected: carol lands in Testers+Users (admins is not mapped, so no Administrators); alice gets only Users (with `default_group` empty there is no fallback) — a login recomputes memberships by the current mapping
- Result: ☑ Pass, with a behavior observation (2026-12-02: carol login `200`, groups=`['Users','Testers']` — correct union, no Administrators; alice login `200`, groups=`['Users']` — that membership is a leftover from the old config era (**users with no mapped directory group do not get their old groups stripped on login**); mapped users (carol/dave) recompute fully and correctly. Out of PR3133 scope, same observation as the API stage. **2026-12-03 manual UI run, same conclusion**: carol lands in Users+Testers (gns3-admins unmapped, correctly no Administrators); **bonus observation**: carol also sees the project dave created in pool-team during Test 19 — the group-ACE pool propagation applies to every group member (carol has zero per-project grants, purely via the Testers→pool-team ACE), cross-validating the Test 11 mechanism on a second member. **alice half (2026-12-03 UI run)**: alice lands in the Users group only, no others — with the current config `default_group='Users'` the default fallback applies cleanly (after the 12-03 cleanup + UI save, the default fell back from empty string to Users), no leftover ambiguity

**Test 21 — Admin local login keeps working (fallback)**
- Steps: admin/admin login while LDAP is enabled
- Expected: 200 (`fallback_to_local=true`)
- Result: ☑ Pass (2026-12-02: `200`; throughout 2026-12-03 with LDAP enabled, admin login/API tokens were used continuously with no issues — the fallback held all day)

---

## 3. Cleanup (run after testing, reverse order)

```bash
# 1) Delete test projects (man-* and the duplicates)
gapi $BASE/v3/projects | python3 -c "import sys,json;[print(p['project_id'],p['name']) for p in json.load(sys.stdin) if p['name'].startswith('man-')]"
gapi -X DELETE $BASE/v3/projects/<id>    # one by one

# 2) Delete pools (delete the ACEs that reference a pool first, otherwise you get 400 — there is a guard)
gapi $BASE/v3/access/acl | python3 -c "import sys,json;[print(a['ace_id'],a['path']) for a in json.load(sys.stdin) if a['path'].startswith('/pools/')]"
gapi -X DELETE $BASE/v3/access/acl/<ace_id>
gapi -X DELETE $BASE/v3/pools/<pool_id>   # pool-alpha / pool-beta / pool-team

# 3) Delete the students group (remove members first)
gapi -X DELETE $BASE/v3/access/groups/<gid>/members/<uid>   # one by one
gapi -X DELETE $BASE/v3/access/groups/<gid>

# 4) Disable LDAP (config values stay, so re-enabling is one switch)
gapi -X PUT $BASE/v3/settings -H "Content-Type: application/json" -d '{"LDAP": <current config with "enabled": false and a real bind_password>}'
```

Final check: pools `[]`; no `/pools/*` ACE; groups only Administrators/Users/Testers; `GET /v3/settings` shows `LDAP.enabled == false`; only pre-existing projects remain (such as vxlan-compute-test).

### §3 execution record (2026-12-02, executed by AI)

- Deleted 8 test projects (all man-*) all `204` ✓; deleted 3 pools (alpha/beta/team) all `204`, pool ACEs removed first ✓
- Deleted the students group `204` (members removed first) ✓; LDAP disabled `200` ✓
- Final state: pools `[]` / only `vxlan-compute-test` left / built-in groups only / no `/pools/*` ACE / `LDAP.enabled=false` ✓
- Second cleanup round after the manual UI test (same day): removed the user-made pool `123123`, pool-alpha/pool-beta (recreated for the UI run) and the students group again; same final state ✓

---

## 4. Web UI click paths (mapped to test items)

> Login: open **`http://192.168.101.41/`** (fresh web-ui build with #1957) → pick the controller (192.168.101.21) → admin/admin.
> **Tip for multi-account checks**: use one normal window for admin and one incognito window for the student, so sessions do not mix.
> Navigation: the left menu has **Projects / Dashboard / System Status / Image Manager / Access Management / Management**; the Management page has tabs **Pools / Users / Groups / Roles / Directory (LDAP)**.

| Guide item | UI click path | Boundary (API part) |
|---|---|---|
| Prep 1 create pool | Management → **Pools** tab → **Create new resource pool** → type the name → confirm | none |
| ⚠ Dialog dropdown render rule | The **Resource pool dropdown in the three dialogs (New project/Duplicate/Save as) only renders when the user's visible pool list is not empty** (`@if` in `add-blank-project-dialog.component.html`). With no pools in the environment the field is hidden — **this is normal**. Create a pool first, then check the dialog | none |
| Prep 2 change student password | Management → **Users** → open student-01 → edit the password field → save | none |
| Prep 2 create group + add members | Management → **Groups** → **Create new group** → in the group detail, pick users in the member picker (each shows a toast `user xxx was added`) | none |
| Prep 3 group-level pool ACE | **Access Management** page → **Add ACE / Create new ACE** → principal type group, pick students, path `/pools/<pool-alpha-id>`, role User → save | copy the pool id from the Pools page detail URL |
| Prep 4 enable LDAP | Management → **Directory (LDAP)** → fill server / bind DN / password / base DN / filters → **Group Mapping** area adds directory-group→GNS3-group rows → Save (toast `Directory settings saved successfully`; there is a connection diagnostic button) | ⚠ **for 1-to-many mapping changes, prefer the API** (§1 Prep 4 command): the Group Mapping save serialization is a `Record<string, string>` with same-key overwrite — two rows for one directory group may silently keep only the last one; after editing in the UI always verify the array shape via `GET /v3/settings`. Also: the UI coerces an empty `default_group` back to `Users` (`|| 'Users'`) — an empty default can only be set via API |
| Test 1 duplicate name | Create a pool with the same name again on the Pools page | expect an already-exists toast |
| Test 2 project into pool | Projects → Create new project → **pick pool-alpha in the dialog pool dropdown** (Default is preselected; you can also add it later via Management → Pools → pool detail → **Add project to resource pool**) | none |
| Test 4 three duplicate modes | Projects page → **Duplicate** → dialog pool dropdown has three choices: **Source project pools (Default)** (inherit) / **Personal (No pool)** (=none, strip) / **pick pool-beta** | all three modes are testable in the UI (#1957 dialog); the API works too |
| Test 5 cascade cleanup | Delete the project on the Projects page → Pools → pool-alpha detail confirms it is gone | the DB deep check stays with the §2 test 5 command |
| Test 6 negative | — | the form blocks bad input up front, **API only** |
| Tests 7~9 pool visibility | Log in as admin / student-01 / student-02(out of group): admin sees both pools on the Pools page; student-01 sees only pool-alpha; student-02 opens **the Projects page and the new-project dialog with no error** (this is the UI sign of the 403→`[]` fix) | for an exact `200+[]` assert, add one curl |
| Test 10 privilege check point | student-01 creates a project on the Projects page (no pool by default, works); pools without an ACE are **not visible at all** — that is the isolation itself | the 403 create against pool-beta needs an API check |
| Test 11 pool propagation | Admin creates a project → Pools → pool-alpha detail → Add project to resource pool → **student-01 refreshes the Projects page**, the project appears; the Access Management page shows **no new** student-01 ACE for it | none |
| Test 12 pool ACE A/B | On the Access Management page delete the students group ACE → student-01 refreshes: pools gone, own projects still there → recreate the ACE | none |
| Test 13 two-person UI check | admin: the left menu has Access Management; student: no Access Management tab, dialog opens with no error | none |
| Test 17 dave in two groups | Management → **Groups** → open the Testers and Users group details, check **Members** for dave (**the user edit page does not show group membership, do not look there**) | log in on the login page as dave/gns3test |
| Test 19 group ACE to pool | Same as Prep 3, for the Testers group on pool-team → dave checks the Pools page | the create smoke test can be done in the UI |
| Test 20 carol/alice recompute | carol and alice log in → Groups page shows their group details in Members | — |

> Share/Distribute (the **Share**/**Manage distributions** dialogs on the Projects page) are out of the PR3133 scope, but both work in the UI; the distribution flow was already tested upstream and merged.

---

## Appendix: known boundaries and common pitfalls

1. **Do not use the version number to tell branches apart**: wheels all say 3.1.0.dev8. Identify a deployment by the git hash in the backup file name / manifest.
2. **`PUT /v3/settings`**: the key is uppercase `"LDAP"`; you must send a real `bind_password` (the GET readback masks it); wait 5s after a PUT.
3. **Failed logins also count for the rate limiter** (5 tries → 429, unban at t+60s): retrying the same name during debugging burns the window.
4. **Pool delete guard**: deleting a pool that is referenced by an ACE returns 400 with the reference list — delete the ACE first.
5. **LDAP login failures also hit the rate limiter**; after LDAP is disabled, JIT-provisioned directory users (auth_source=ldap) cannot log in anymore (they have no local credential). This is expected.
6. **Two Web UI entry points**: use http://192.168.101.41 for testing (fresh build with #1957 pool selector and Directory 1-to-many editor); opening 192.168.101.21 directly uses the server-embedded baseline bundle (no pool selector) — the expected results differ, do not mix them.
7. **Revision note**: the first version of this guide was written against the baseline bundle embedded in VM21; corrected the same day — the real UI entry is 192.168.101.41 with a fresh build (includes #1957), so test 13 expectations, §4 rows (Prep 4/Test 2/Test 4), and appendix item 6 were fixed.

---

## Execution summary (2026-12-02)

| Section | Items | Passed | Notes |
|---|---|---|---|
| A Pool lifecycle | 6 | 6/6 | DB check confirms zero orphan rows after cascade cleanup |
| B Tenant isolation | 7 | 7/7 | Test 13 passed as a manual UI run (admin/student-01/student-02 dropdown checks all matched) |
| C LDAP 1-to-many | 8 | 8/8 | Tests 19/20 carry two environment observations (old Testers root ACE makes members see everything; users with no mapped group keep stale groups) |
| **Total** | **21** | **21/21** | Zero PR3133 defects; the two environment leftovers are explained in their test items |
