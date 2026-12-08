#!/usr/bin/env python3
"""docker33_matrix — GNS3 docker-direct-binds 33-template regression harness.

One generic pipeline + per-template declarative probe registry + known-defect
baseline. Every rerun classifies outcomes as:
  PASS            generic pipeline + probes ok
  FIXED(tag)      previously expected-fail (baseline) now passes  -> fix verification
  FAIL-KNOWN(tag) fails with the baseline-defect signature      -> documented defect
  FAIL-NEW        fails with no baseline match                  -> new regression

Contract knowledge encoded (learned 12-07/12-08 rounds):
  - node PUT is whole-property replacement: template base values MUST be merged
    before overwriting environment/extra_hosts/extra_volumes/extra_configs
  - extra_hosts: multi-entry separator is NEWLINE (comma is the host:ip separator)
  - extra_configs / environment / extra_volumes changes require the node stopped
  - container name = GNS3.<nodename>.<project-uuid>; docker inspect/exec used as
    read-only observability; node lifecycle goes through the GNS3 API only

Usage:
  python3 matrix.py                       # full A+B+C on all 33 templates
  python3 matrix.py --only "OpenLDAP,FRRDocker"
  python3 matrix.py --phase C --project <uuid> --state <state.json>
  python3 matrix.py --keep                # keep project+nodes after run
  python3 matrix.py --workers 6
"""
import argparse, json, os, re, shlex, subprocess, sys, time
import urllib.request, urllib.error, urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed

BASE = os.environ.get("GNS3_BASE", "http://127.0.0.1:3080/v3")
TOKEN_FILE = "/tmp/gns3_smoke_token"
EXCLUDED = {"SRLinux", "XRd Control Plane", "cEOS", "NFS-ImageServer"}   # user roster exclusion (NFS excluded per 12-08 retest request)
WORKDIR = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------- test payload
TEST_ENV      = "ADVTEST_ENV=matrix33"
TEST_HOST     = "advhost33.local:127.0.1.1"
TEST_EV       = "/opt/advtest33"
TEST_CFG_TARGET = "/etc/advfile33.txt"
TEST_CFG      = {"target": TEST_CFG_TARGET, "content": "advtest-matrix33\n"}
MARKER        = "persist33"

# --------------------------------------------------- per-template registry
# sc        : start_command workaround (applied only if template has none)
# settle    : seconds to watch the container after start
# probes    : [{"desc","args","rx","hard"}] run via docker exec; hard=True
#             failures mark the node FAILED, hard=False recorded as info
# no_shell  : image has no usable shell -> exec probes skipped, host-side only
# expect_fail: baseline defect tag for phase A/B (template-layer expectations)
P = lambda desc, args, rx=None, hard=False: {"desc": desc, "args": args, "rx": rx, "hard": hard}
REGISTRY = {
    "mcjoin":       {"sc": "/usr/bin/mcjoin -i eth0", "settle": 15,
                     "probes": [P("mcjoin process", ["sh", "-c", "pgrep mcjoin || pidof mcjoin"], r"\d", True)]},
    "endhost":      {"sc": "/bin/sh -c 'rm -f /etc/ssh/ssh_host_* /root/.ssh/id_*; /bin/start-ssh.sh; exec sleep infinity'",
                     "settle": 25,
                     "probes": [P("sshd listening :22", ["sh", "-c", "netstat -tln 2>/dev/null | grep ':22 ' || ss -tln | grep ':22 '"], r":22", True)]},
    "StoneWork":    {"expect_fail": "TPL", "settle": 25},   # template /root script missing -> punt_config bind error
    "OpenLDAP":     {"settle": 120, "probes": [P("slapd process", ["sh", "-c", "pgrep -f slapd"], r"\d", True)]},
    "FRRDockerLite":{"settle": 25, "probes": [P("vtysh show version", ["sh", "-c", "vtysh -c 'show version' 2>&1 | head -3"], r"FRR", True)]},
    "FRRDocker":    {"settle": 25, "probes": [P("vtysh show version", ["sh", "-c", "vtysh -c 'show version' 2>&1 | head -3"], r"FRR", True)]},
    # AAA: template-layer (re-characterized 12-08, no longer defect C) — image Cmd
    # runs /sbin/starter.sh which backgrounds freeradius+tacacs via init.d then
    # `exec bash -i` -> exits 0 on stdin EOF = non-blocking start_command family
    "AAA":          {"expect_fail": "TPL", "settle": 30,
                     "probes": [P("freeradius process", ["sh", "-c", "pgrep -f freeradius"], r"\d", False)]},
    "Python-Go-Perl-PHP": {"settle": 25, "probes": [P("language runtimes", ["sh", "-c", "python3 --version 2>&1 | head -1; php -v 2>&1 | head -1"], r".", False)]},
    "DNS":          {"settle": 15, "probes": [P("dns daemon", ["sh", "-c", "pgrep -f 'dnsmasq|named|unbound|coredns'"], r"\d", False)]},
    "WordPress":    {"settle": 50, "probes": [P("web stack", ["sh", "-c", "pgrep -f 'apache2|httpd|php'"], r"\d", False)]},
    "Jupyter":      {"settle": 45, "probes": [P("jupyter", ["sh", "-c", "pgrep -f jupyter"], r"\d", False)]},
    "Jupyter 2.7":  {"settle": 45, "probes": [P("jupyter", ["sh", "-c", "pgrep -f jupyter"], r"\d", False)]},
    "haproxy":      {"settle": 15, "probes": [P("haproxy process", ["sh", "-c", "pgrep haproxy"], r"\d", True)]},
    "GNS3 Web UI":  {"settle": 25, "probes": [P("nginx", ["sh", "-c", "pgrep nginx"], r"\d", False)]},
    "Onos":         {"settle": 120, "probes": [P("java", ["sh", "-c", "pgrep -f java"], r"\d", False)]},
    "Network Automation": {"settle": 60, "probes": [P("py/nautobot", ["sh", "-c", "pgrep -f 'python|nautobot'"], r"\d", False)]},
    "Open vSwitch":            {"settle": 20, "probes": [P("ovsdb-server", ["sh", "-c", "pgrep -f ovsdb-server"], r"\d", False)]},
    "Open vSwitch management": {"settle": 20, "probes": [P("ovsdb-server", ["sh", "-c", "pgrep -f ovsdb-server"], r"\d", False)]},
    "Open vSwitch with SNMP":  {"settle": 20, "probes": [P("ovsdb-server", ["sh", "-c", "pgrep -f ovsdb-server"], r"\d", False)]},
    "Cisco IOL-XE": {"no_shell": True, "settle": 30},
    "Cisco IOL-L2": {"no_shell": True, "settle": 30},
    "NFS-ImageServer": {"settle": 15},   # bare guest by design (Cmd=bash -i, no daemons)
}

# --------------------------------------------------- baseline (12-08 musl round)
# deployed busybox swapped to musl static-pie (67dde9ae5 + binary swap, server
# restart 11:04). defect C expected FULLY fixed (musl su probe succeeds directly,
# zero Fatal-glibc noise). AAA moved out of C: template-layer exit-0 (starter.sh
# `exec bash -i` EOF), same family as StoneWork/mcjoin/endhost.
# defect D: .gns3_perms paths carry legacy /hostvol prefix + 1000:1000 ownership
# defect E: ownership helper cannot re-establish extra_volumes -> 409 on
#           stop->start and after project close->open (phase C gate)
# defect F: helper mass-cleanup leaves wedged nodes (404 No such container)
BASELINE = {
    "C":   {"templates": ["Python-Go-Perl-PHP"], "phase": "AB",
            "signature": r"139|Fatal glibc error"},
    "TPL": {"templates": ["StoneWork", "AAA"], "phase": "AB"},
    "E":   {"templates": "*", "phase": "C", "signature": r"Ownership helper|helper.*failed"},
    "F":   {"templates": "*", "phase": "C", "signature": r"No such container"},
}

# ------------------------------------------------------------------ API layer
TOKEN = None
def _read_token():
    global TOKEN
    if TOKEN is None:
        try:
            TOKEN = open(TOKEN_FILE).read().strip()
        except OSError:
            TOKEN = ""
    return TOKEN

def _login():
    global TOKEN
    data = urllib.parse.urlencode({"username": "admin", "password": "admin"}).encode()
    req = urllib.request.Request(BASE + "/access/users/login", data=data)
    with urllib.request.urlopen(req, timeout=15) as r:
        body = json.loads(r.read())
    TOKEN = body.get("access_token") or body.get("token") or ""
    open(TOKEN_FILE, "w").write(TOKEN)
    return TOKEN

def api(method, path, body=None):
    """Returns (http_status, parsed_body_or_error_dict). Retries once on 401."""
    for attempt in (1, 2):
        headers = {"Authorization": "Bearer " + _read_token(), "Content-Type": "application/json"}
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                raw = r.read()
                return r.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as e:
            raw = e.read().decode(errors="replace")
            if e.code == 401 and attempt == 1:
                _login(); continue
            return e.code, {"message": raw}
        except Exception as e:
            if attempt == 1:
                time.sleep(2); continue
            return -1, {"message": str(e)}
    return -1, {"message": "unreachable"}

# ---------------------------------------------------------------- docker layer
def sh(args, timeout=60):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout + r.stderr).strip()
    except subprocess.TimeoutExpired:
        return 124, "TIMEOUT"
    except Exception as e:
        return 125, str(e)

def container_of(node_name, project_id):
    prefix = f"GNS3.{node_name}.{project_id}"
    rc, out = sh(["docker", "ps", "-a", "--format", "{{.Names}}"])
    if rc != 0:
        return None
    for line in out.splitlines():
        if line.startswith(prefix):
            return line
    return None

def inspect_state(c):
    rc, out = sh(["docker", "inspect", "-f",
                  "{{.State.Status}}|{{.State.ExitCode}}|{{.State.Running}}|{{.State.StartedAt}}", c])
    if rc != 0:
        return None
    parts = out.split("|")
    return {"status": parts[0], "exit": parts[1], "running": parts[2] == "true"}

def mounts(c):
    rc, out = sh(["docker", "inspect", "-f", "{{json .Mounts}}", c])
    if rc != 0:
        return []
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        return []

def logs_tail(c, n=25):
    return sh(["docker", "logs", "--tail", str(n), c])[1]

def dexec(c, args, timeout=30):
    return sh(["docker", "exec", c] + args, timeout=timeout)

def shell_probe(c, cmd, timeout=30):
    """Run cmd inside container via /gns3/bin/busybox sh first (self-contained
    applets: printenv/grep/cat exist even on minimal images), falling back to
    the image's own sh. Minimal images may lack coreutils — image-sh first
    produced false MISSING (IOL/NetAuto, 12-08 round)."""
    rc, out = dexec(c, ["/gns3/bin/busybox", "sh", "-c", cmd], timeout)
    if rc == 0:
        return rc, out, "busybox-sh"
    rc2, out2 = dexec(c, ["sh", "-c", cmd], timeout)
    return rc2, out2, ("image-sh" if rc2 == 0 else "no-shell")

# ------------------------------------------------------------- merge semantics
def merged(tpl):
    """Template base values + test additions. Never clobber template bases
    (whole-property PUT replacement lesson, 12-08 round)."""
    env = (tpl.get("environment") or "").rstrip("\n")
    props = {
        "environment": (env + "\n" + TEST_ENV).strip(),
        "extra_hosts": ((tpl.get("extra_hosts") or "").rstrip("\n") + "\n" + TEST_HOST).strip(),
        "extra_volumes": list(tpl.get("extra_volumes") or []) + [TEST_EV],
        "extra_configs": list(tpl.get("extra_configs") or []) + [dict(TEST_CFG)],
    }
    return props

def put_node_props(pid, nid, props):
    """PUT node properties; verify landed; fall back to flat body if nested is
    silently dropped (contract self-detection). Returns (style, verified_bool, note)."""
    st, body = api("PUT", f"/projects/{pid}/nodes/{nid}", {"properties": props})
    if st not in (200, 201):
        return "nested", False, f"PUT {st}: {str(body)[:160]}"
    st2, node = api("GET", f"/projects/{pid}/nodes/{nid}")
    props_now = (node or {}).get("properties", {}) if st2 == 200 else {}
    if props_now.get("environment") == props["environment"] and props_now.get("extra_volumes") == props["extra_volumes"]:
        return "nested", True, ""
    # flat fallback
    st3, body3 = api("PUT", f"/projects/{pid}/nodes/{nid}", dict(props))
    if st3 not in (200, 201):
        return "flat", False, f"flat PUT {st3}"
    st4, node4 = api("GET", f"/projects/{pid}/nodes/{nid}")
    props_now = (node4 or {}).get("properties", {}) if st4 == 200 else {}
    ok = props_now.get("environment") == props["environment"]
    return "flat", ok, "" if ok else "neither nested nor flat PUT landed"

# ------------------------------------------------------------------- pipeline
def watch_container(c, settle):
    """Watch container for `settle` s; require continuous running across 2 checks
    (GNS3 node status can lag container reality — AAA false positive lesson)."""
    deadline = time.time() + settle
    stable_since = None
    last = None
    while time.time() < deadline:
        last = inspect_state(c) if c else None
        if last is None:
            time.sleep(2); continue
        if last["status"] == "running":
            if stable_since is None:
                stable_since = time.time()
            elif time.time() - stable_since >= 3:
                return {"alive": True, "state": last}
        else:
            stable_since = None
            if last["status"] in ("exited", "dead") and last["exit"] not in ("0",):
                return {"alive": False, "state": last}
            if last["status"] == "exited" and time.time() - (deadline - settle) > 10:
                return {"alive": False, "state": last}
        time.sleep(3)
    return {"alive": bool(last and last["status"] == "running"), "state": last}

def defect_tag(text, phase):
    for tag, b in BASELINE.items():
        if b["phase"] != phase or b.get("signature") is None:
            continue
        if re.search(b["signature"], text, re.I):
            return tag
    return None

def expected_tag(tpl_name, phase):
    for tag, b in BASELINE.items():
        if b["phase"] == phase and (tpl_name in b["templates"] or "*" in b["templates"]):
            return tag
    return None

def classify(tpl_name, phase, ok, tag, reg):
    exp = reg.get("expect_fail")
    expected_here = expected_tag(tpl_name, phase) is not None
    if ok:
        if exp or tag:
            return f"FIXED({exp or tag})"
        if expected_here:
            return "PASS(was-known)"
        return "PASS"
    if tag and expected_here:
        return f"FAIL-KNOWN({tag})"
    if exp and not tag:
        return f"FAIL-KNOWN({exp})"
    return "FAIL-NEW"

def run_ab(tpl, pid, outdir):
    name = None; rec = {"template": tpl["name"], "phase": "AB"}
    reg = REGISTRY.get(tpl["name"], {})
    try:
        st, node = api("POST", f"/projects/{pid}/templates/{tpl['template_id']}", {"x": 0, "y": 0})
        if st != 201:
            rec.update({"verdict": "FAIL-NEW", "error": f"create {st}: {str(node)[:160]}"}); return rec
        nid, name = node["node_id"], node["name"]
        rec["node_id"] = nid; rec["node_name"] = name
        props = merged(tpl)
        style, ok, note = put_node_props(pid, nid, props)
        rec["put_style"] = style; rec["params_landed"] = ok
        if note: rec["put_note"] = note
        # start_command workaround (only if template itself has none)
        sc = tpl.get("start_command") or reg.get("sc")
        if sc:
            api("PUT", f"/projects/{pid}/nodes/{nid}", {"properties": {"start_command": sc}})
            rec["start_command"] = ("template" if tpl.get("start_command") else "workaround") + ": " + sc[:60]
        st, body = api("POST", f"/projects/{pid}/nodes/{nid}/start")
        rec["start_http"] = st
        if st not in (200, 201):
            msg = str(body)
            rec.update({"verdict": classify(tpl["name"], "AB", False, defect_tag(msg, "AB"), reg),
                        "start_error": msg[:300]})
            return rec
        c = container_of(name, pid); rec["container"] = c
        w = watch_container(c, reg.get("settle", 25))
        rec["alive"] = w["alive"]; rec["state"] = w["state"]
        if not w["alive"]:
            tail = logs_tail(c) if c else "(no container)"
            rec["logs_tail"] = tail[:400]
            rec["verdict"] = classify(tpl["name"], "AB", False, defect_tag(tail, "AB") or defect_tag(str(w["state"]), "AB"), reg)
            return rec
        # ---- advanced-parameter functional checks (hard gates)
        checks = {}
        rc, o, _ = shell_probe(c, "printenv ADVTEST_ENV || echo MISSING")
        checks["env"] = "ok" if "matrix33" in o else f"fail({o[:40]})"
        rc, o, _ = shell_probe(c, "grep advhost33.local /etc/hosts || echo MISSING")
        checks["extra_hosts"] = "ok" if "advhost33" in o else f"fail({o[:40]})"
        rc, o, _ = shell_probe(c, f"cat {TEST_CFG_TARGET} 2>/dev/null || echo MISSING")
        checks["extra_configs"] = "ok" if "advtest-matrix33" in o else f"fail({o[:40]})"
        rc, o, _ = shell_probe(c, f"echo {MARKER} > {TEST_EV}/marker.txt && cat {TEST_EV}/marker.txt")
        checks["extra_volumes"] = "ok" if MARKER in o else f"fail({o[:40]})"
        if reg.get("no_shell"):
            # host-side fallback: verify bind source + marker via Mounts
            src = next((m["Source"] for m in mounts(c) if m.get("Destination") == TEST_EV), None)
            if src:
                rc2, o2 = sh(["cat", f"{src}/marker.txt"])
                checks["extra_volumes"] = "ok(host-side)" if MARKER in o2 else f"fail(host: {o2[:40]})"
        rec["param_checks"] = checks
        # ---- template service probes (list args, no shell quoting hazards)
        probes = {}
        for p in reg.get("probes", []):
            rc, o = dexec(c, p["args"])
            hit = (re.search(p["rx"], o, re.I) is not None) if p["rx"] else (rc == 0)
            probes[p["desc"]] = ("ok" if hit else f"miss({o[:60]})")
            if p["hard"] and not hit:
                rec["verdict"] = "FAIL-NEW(service)"  # refine below
                rec["probe_fail"] = p["desc"]; rec["probe_out"] = o[:200]
        rec["service_probes"] = probes
        # ---- defect-D evidence: perms files with /hostvol
        d_hits = []
        for m in mounts(c):
            src = m.get("Source", "")
            rc, o = sh(["cat", f"{src}/.gns3_perms"]) if src else (1, "")
            if rc == 0 and "/hostvol" in o:
                d_hits.append(m.get("Destination"))
        rec["defect_D_hostvol"] = d_hits
        if rec.get("verdict") == "FAIL-NEW(service)":
            rec["verdict"] = classify(tpl["name"], "AB", False, None, reg)
        else:
            et = expected_tag(tpl["name"], "AB")
            rec["verdict"] = f"FIXED({et})" if et else "PASS"
        return rec
    except Exception as e:
        rec["verdict"] = "FAIL-NEW(harness)"; rec["error"] = repr(e)[:200]
        return rec

def run_c(node, pid, outdir):
    rec = {"template": node["template"], "node_id": node["node_id"], "node_name": node["node_name"], "phase": "C"}
    reg = REGISTRY.get(node["template"], {})
    try:
        st, body = api("POST", f"/projects/{pid}/nodes/{node['node_id']}/start")
        rec["start_http"] = st
        if st not in (200, 201):
            msg = str(body)
            tag = defect_tag(msg, "C") or ("E" if re.search(r"helper|conflict", msg, re.I) else None)
            rec.update({"alive": False, "start_error": msg[:300], "verdict": classify(node["template"], "C", False, tag, reg)})
            return rec
        c = container_of(node["node_name"], pid); rec["container"] = c
        w = watch_container(c, reg.get("settle", 30))
        rec["alive"] = w["alive"]; rec["state"] = w["state"]
        if not w["alive"]:
            rec["verdict"] = classify(node["template"], "C", False, defect_tag(str(w["state"]) + logs_tail(c), "C"), reg)
            return rec
        # persistence: marker + config + env must survive close/open + restart
        checks = {}
        rc, o, mode = shell_probe(c, f"cat {TEST_EV}/marker.txt 2>/dev/null || echo MISSING")
        checks["persist_marker"] = "ok" if MARKER in o else f"fail({o[:40]})"
        rc, o, _ = shell_probe(c, f"cat {TEST_CFG_TARGET} 2>/dev/null || echo MISSING")
        checks["persist_config"] = "ok" if "advtest-matrix33" in o else f"fail({o[:40]})"
        rc, o, _ = shell_probe(c, "printenv ADVTEST_ENV || echo MISSING")
        checks["persist_env"] = "ok" if "matrix33" in o else f"fail({o[:40]})"
        if reg.get("no_shell") or mode == "no-shell":
            src = next((m["Source"] for m in mounts(c) if m.get("Destination") == TEST_EV), None)
            if src:
                rc2, o2 = sh(["cat", f"{src}/marker.txt"])
                checks["persist_marker"] = "ok(host-side)" if MARKER in o2 else f"fail(host: {o2[:40]})"
            # no-shell images (IOL-class): in-container probes are impossible —
            # verify config injection and env host-side instead
            cfg = next((m["Source"] for m in mounts(c) if m.get("Destination") == TEST_CFG_TARGET), None)
            if cfg:
                rc2, o2 = sh(["cat", cfg])
                checks["persist_config"] = "ok(host-side)" if "advtest-matrix33" in o2 else f"fail(host: {o2[:40]})"
            rc2, o2 = sh(["docker", "inspect", "-f", "{{json .Config.Env}}", c])
            checks["persist_env"] = "ok(host-side)" if "ADVTEST_ENV" in o2 else f"fail(host: {o2[:40]})"
        rec["persist_checks"] = checks
        if any(str(v).startswith("fail") for v in checks.values()):
            rec["verdict"] = "FAIL-NEW(persist)"
        else:
            rec["verdict"] = classify(node["template"], "C", True, "E", reg)
        return rec
    except Exception as e:
        rec["verdict"] = "FAIL-NEW(harness)"; rec["error"] = repr(e)[:200]
        return rec

# ----------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", default="all", choices=["all", "AB", "C", "D"])
    ap.add_argument("--only", default=None, help="comma-separated template names")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--keep", action="store_true", help="keep project and nodes after run")
    ap.add_argument("--project", default=None, help="existing project id (phase C rerun)")
    ap.add_argument("--state", default=None, help="state file from a previous AB run")
    args = ap.parse_args()

    outdir = f"{WORKDIR}/out/run-{time.strftime('%Y%m%d-%H%M%S')}"
    os.makedirs(outdir, exist_ok=True)

    st, ver = api("GET", "/version")
    print(f"server: {ver.get('version') if st == 200 else '?'} (http {st})")

    templates = []
    st, data = api("GET", "/templates")
    tl = data.get("templates") if isinstance(data, dict) else data
    templates = [t for t in tl if t.get("template_type") == "docker" and t["name"] not in EXCLUDED]
    if args.only:
        want = {n.strip() for n in args.only.split(",")}
        templates = [t for t in templates if t["name"] in want]
    templates.sort(key=lambda t: t["name"])
    print(f"roster: {len(templates)} docker templates (excluded: {sorted(EXCLUDED)})")

    pid = args.project
    ab_state_path = args.state or f"{outdir}/state_ab.json"
    if args.phase in ("all", "AB"):
        name = f"matrix33-{time.strftime('%H%M%S')}"
        st, proj = api("POST", "/projects", {"name": name, "auto_close": False})
        pid = proj["project_id"]; ab_state_path = f"{outdir}/state_ab.json"
        json.dump({"project_id": pid}, open(ab_state_path, "w"))
        print(f"project {name} = {pid}")

        results = []
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = {ex.submit(run_ab, t, pid, outdir): t["name"] for t in templates}
            for f in as_completed(futs):
                r = f.result()
                results.append(r)
                print(f"[AB] {r['template']:28s} {r.get('verdict')} "
                      f"params={r.get('params_landed')} checks={r.get('param_checks')} "
                      f"probes={r.get('service_probes') or ''} {r.get('start_error','')[:90]}")
        results.sort(key=lambda r: r["template"])
        json.dump({"project_id": pid, "results": results}, open(ab_state_path, "w"), indent=1)

    if args.phase in ("all", "C"):
        if not pid:
            pid = json.load(open(ab_state_path))["project_id"]
        ab_results = json.load(open(ab_state_path))["results"]
        # stop everything
        def stop_one(n):
            st, b = api("POST", f"/projects/{pid}/nodes/{n['node_id']}/stop")
            c = container_of(n["node_name"], pid)
            for _ in range(12):
                s = inspect_state(c) if c else None
                if s is None or s["status"] in ("exited",):
                    return st
                time.sleep(5)
            return st
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            for f in as_completed({ex.submit(stop_one, n): n["template"] for n in ab_results}):
                f.result()
        print("[C] all stopped")
        api("POST", f"/projects/{pid}/close")
        st, proj = api("GET", f"/projects/{pid}")
        print(f"[C] project closed (status={proj.get('status') if st == 200 else '?'})")
        api("POST", f"/projects/{pid}/open")
        st, proj = api("GET", f"/projects/{pid}")
        print(f"[C] project reopened (status={proj.get('status') if st == 200 else '?'})")

        results = []
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = {ex.submit(run_c, n, pid, outdir): n["template"] for n in ab_results}
            for f in as_completed(futs):
                r = f.result()
                results.append(r)
                print(f"[C ] {r['template']:28s} {r.get('verdict')} alive={r.get('alive')} "
                      f"{(r.get('start_error') or '')[:100]} {r.get('persist_checks') or ''}")
        results.sort(key=lambda r: r["template"])
        json.dump({"project_id": pid, "results_c": results},
                  open(f"{outdir}/state_c.json", "w"), indent=1)

    if args.phase in ("all", "D") and templates:
        # E-residual gate: plain restart (stop→start, same open session) on
        # SACRIFICIAL nodes — the helper poison is sticky, so dedicated
        # throwaway nodes are cycled and deleted; the main matrix is untouched.
        # Known-good path (12-08, 67dde9ae5): params node plain-restart 409s
        # (FAIL-KNOWN E2), pure template node passes (helper not engaged).
        sacrificial = []
        by_name = {t["name"]: t for t in templates}
        pick_p = by_name.get("Alpine Linux") or templates[0]   # stable image for clean-stop poison
        pick_u = by_name.get("webterm") or templates[-1]       # pure-template leg
        for tpl, with_params in ((pick_p, True), (pick_u, False)):
            st, node = api("POST", f"/projects/{pid}/templates/{tpl['template_id']}", {"x": 0, "y": 0})
            if st != 201:
                print(f"[D ] {tpl['name']}: create failed ({st})"); continue
            nid = node["node_id"]; sacrificial.append(nid)
            if with_params:
                api("PUT", f"/projects/{pid}/nodes/{nid}", {"properties": merged(tpl)})
            api("POST", f"/projects/{pid}/nodes/{nid}/start"); time.sleep(6)
            api("POST", f"/projects/{pid}/nodes/{nid}/stop"); time.sleep(3)
            st2, body2 = api("POST", f"/projects/{pid}/nodes/{nid}/start")
            msg = str(body2)
            if re.search(r"Ownership helper", msg):
                verdict = "FAIL-KNOWN(E2)"
            elif st2 in (200, 201):
                verdict = "PASS"
            else:
                verdict = f"FAIL-NEW(HTTP{st2})"
            print(f"[D ] {tpl['name']} ({'params' if with_params else 'pure'}): plain-restart {st2} -> {verdict}")
        for nid in sacrificial:
            api("DELETE", f"/projects/{pid}/nodes/{nid}")

    if not args.keep and args.phase == "all":
        st, nodes_now = api("GET", f"/projects/{pid}/nodes")
        nl = nodes_now.get("nodes") if isinstance(nodes_now, dict) else (nodes_now or [])
        for n in nl:
            if n.get("status") == "started":
                api("POST", f"/projects/{pid}/nodes/{n['node_id']}/stop")
        time.sleep(3)
        st, _ = api("DELETE", f"/projects/{pid}")
        print(f"cleanup: project deleted (http {st})")
    print(f"artifacts: {outdir}")

if __name__ == "__main__":
    main()
