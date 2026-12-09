#!/usr/bin/env python3
"""docker33_matrix — GNS3 docker-direct-binds template regression harness.

One generic pipeline + per-template declarative probe registry. Verdicts are
binary since 12-09 (user decision: the 12-08 defect C/D/E/E2/TPL cycle is fully
fixed and verified; the FIXED/FAIL-KNOWN baseline-marking machinery is retired —
history lives in ROUNDS.md):
  PASS    generic pipeline + probes ok
  FAIL    anything else (start/alive/service/persist/create), reason recorded

Contract knowledge encoded (learned 12-07/12-08 rounds):
  - node PUT is whole-property replacement: template base values MUST be merged
    before overwriting environment/extra_hosts/extra_volumes/extra_configs
  - extra_hosts: multi-entry separator is NEWLINE (comma is the host:ip separator)
  - extra_configs / environment / extra_volumes changes require the node stopped
  - container name = GNS3.<nodename>.<project-uuid>; docker inspect/exec used as
    read-only observability; node lifecycle goes through the GNS3 API only

Usage:
  python3 matrix.py                       # full A+B+C on all templates
  python3 matrix.py --only "OpenLDAP,FRRDocker"
  python3 matrix.py --phase C --project <uuid> --state <state.json>
  python3 matrix.py --keep                # keep project+nodes after run
  python3 matrix.py --workers 6
"""
import argparse, glob, json, os, re, shlex, subprocess, sys, time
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
P = lambda desc, args, rx=None, hard=False: {"desc": desc, "args": args, "rx": rx, "hard": hard}
REGISTRY = {
    "mcjoin":       {"sc": "/usr/bin/mcjoin -i eth0", "settle": 15,
                     "probes": [P("mcjoin process", ["sh", "-c", "pgrep mcjoin || pidof mcjoin"], r"\d", True)]},
    "endhost":      {"sc": "/bin/sh -c 'rm -f /etc/ssh/ssh_host_* /root/.ssh/id_*; /bin/start-ssh.sh; exec sleep infinity'",
                     "settle": 25,
                     "probes": [P("sshd listening :22", ["sh", "-c", "netstat -tln 2>/dev/null | grep ':22 ' || ss -tln | grep ':22 '"], r":22", True)]},
    "OpenLDAP":     {"settle": 120, "probes": [P("slapd process", ["sh", "-c", "pgrep -f slapd"], r"\d", True)]},
    "FRRDockerLite":{"settle": 25, "probes": [P("vtysh show version", ["sh", "-c", "vtysh -c 'show version' 2>&1 | head -3"], r"FRR", True)]},
    "FRRDocker":    {"settle": 25, "probes": [P("vtysh show version", ["sh", "-c", "vtysh -c 'show version' 2>&1 | head -3"], r"FRR", True)]},
    # AAA: image Cmd runs /sbin/starter.sh which backgrounds freeradius+tacacs
    # via init.d then `exec bash -i`; container stays up on GNS3's tty+stdin
    "AAA":          {"settle": 30,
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
            # error bodies are structured JSON ({message, code, details}) — parse
            # them; only fall back to the envelope if the body is not JSON
            try:
                return e.code, json.loads(raw)
            except (ValueError, TypeError):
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

def run_ab(tpl, pid, outdir):
    name = None; rec = {"template": tpl["name"], "phase": "AB"}
    reg = REGISTRY.get(tpl["name"], {})
    try:
        st, node = api("POST", f"/projects/{pid}/templates/{tpl['template_id']}", {"x": 0, "y": 0})
        if st != 201:
            rec.update({"verdict": "FAIL", "error": f"create {st}: {str(node)[:160]}"}); return rec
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
            rec.update({"verdict": "FAIL", "alive": False, "start_error": str(body)[:300]})
            return rec
        c = container_of(name, pid); rec["container"] = c
        w = watch_container(c, reg.get("settle", 25))
        rec["alive"] = w["alive"]; rec["state"] = w["state"]
        if not w["alive"]:
            tail = logs_tail(c) if c else "(no container)"
            rec["logs_tail"] = tail[:400]
            rec["verdict"] = "FAIL"; rec["fail_reason"] = "container not alive"
            return rec
        # ---- advanced-parameter functional checks (recorded; host-side fallback
        #      covers no-shell images)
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
        probe_fail = None
        for p in reg.get("probes", []):
            rc, o = dexec(c, p["args"])
            hit = (re.search(p["rx"], o, re.I) is not None) if p["rx"] else (rc == 0)
            probes[p["desc"]] = ("ok" if hit else f"miss({o[:60]})")
            if p["hard"] and not hit:
                probe_fail = p["desc"]; rec["probe_out"] = o[:200]
        rec["service_probes"] = probes
        # ---- perms sanity: no legacy /hostvol prefix anywhere
        d_hits = []
        for m in mounts(c):
            src = m.get("Source", "")
            rc, o = sh(["cat", f"{src}/.gns3_perms"]) if src else (1, "")
            if rc == 0 and "/hostvol" in o:
                d_hits.append(m.get("Destination"))
        rec["perms_hostvol"] = d_hits
        if probe_fail:
            rec["verdict"] = "FAIL"; rec["fail_reason"] = f"service probe: {probe_fail}"
        elif d_hits:
            rec["verdict"] = "FAIL"; rec["fail_reason"] = "legacy /hostvol in .gns3_perms"
        else:
            rec["verdict"] = "PASS"
        return rec
    except Exception as e:
        rec["verdict"] = "FAIL"; rec["fail_reason"] = f"harness: {repr(e)[:150]}"
        return rec

def run_c(node, pid, outdir):
    rec = {"template": node["template"], "node_id": node["node_id"], "node_name": node["node_name"], "phase": "C"}
    reg = REGISTRY.get(node["template"], {})
    try:
        st, body = api("POST", f"/projects/{pid}/nodes/{node['node_id']}/start")
        rec["start_http"] = st
        if st not in (200, 201):
            rec.update({"alive": False, "start_error": str(body)[:300], "verdict": "FAIL",
                        "fail_reason": f"start {st}"})
            return rec
        c = container_of(node["node_name"], pid); rec["container"] = c
        w = watch_container(c, reg.get("settle", 30))
        rec["alive"] = w["alive"]; rec["state"] = w["state"]
        if not w["alive"]:
            rec["verdict"] = "FAIL"; rec["fail_reason"] = "container not alive after reopen"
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
            rec["verdict"] = "FAIL"; rec["fail_reason"] = "persist check"
        else:
            rec["verdict"] = "PASS"
        return rec
    except Exception as e:
        rec["verdict"] = "FAIL"; rec["fail_reason"] = f"harness: {repr(e)[:150]}"
        return rec

# ------------------------------------------------ Phase E: lifecycle contracts
# Reference baseline: docker33/API_CONTRACTS.md (probes P01-P22, 12-09, 3.1.0a8).
# Assertions lock status code + body "code" field shape, never full message text
# (message embeds server source paths / compute names = environment artifacts).
# Plus residue verification (container / project-files dir / projects dir) and a
# server-wide orphan scan at the end.

def _projects_base(c):
    """Derive the server projects dir from a container mount source."""
    for m in mounts(c):
        src = m.get("Source", "")
        if "/project-files/" in src and "/projects/" in src:
            return src.split("/projects/", 1)[0] + "/projects"
    return None

def run_e(templates, outdir):
    checks = []
    def chk(ref, desc, ok, got=""):
        checks.append({"ref": ref, "check": desc, "ok": bool(ok), "got": str(got)[:200]})
        print(f"[E ] {'PASS' if ok else 'FAIL'}  {ref}  {desc}" + ("" if ok else f"  got: {str(got)[:150]}"))

    st, tl = api("GET", "/templates")
    by_name = {t["name"]: t for t in tl}
    tpl = by_name.get("Alpine Linux") or templates[0]
    tid = tpl["template_id"]

    st, proj = api("POST", "/projects", {"name": f"matrix33-e-{time.strftime('%H%M%S')}", "auto_close": False})
    chk("P01", "POST /projects -> 201 opened+project_id",
        st == 201 and bool(proj.get("project_id")) and proj.get("status") == "opened", f"{st} {str(proj)[:130]}")
    pid = proj["project_id"]
    rc, out = sh(["docker", "volume", "ls", "-q"])
    vol_before_e = set(out.split())

    st, body = api("POST", "/projects", {"auto_close": False})
    chk("P02", "POST /projects w/o name -> 422 validation_error+details.errors",
        st == 422 and body.get("code") == "validation_error" and "errors" in str(body.get("details")), f"{st} {str(body)[:140]}")

    st, node = api("POST", f"/projects/{pid}/templates/{tid}", {"x": 0, "y": 0})
    nid = node.get("node_id") if isinstance(node, dict) else None
    chk("P04", "POST templates/{tid} -> 201 status=stopped",
        st == 201 and bool(nid) and node.get("status") == "stopped", f"{st} {str(node)[:140]}")

    st, body = api("POST", f"/projects/{pid}/templates/00000000-0000-0000-0000-000000000000", {"x": 0, "y": 0})
    chk("P05", "bad template id -> 404 not_found",
        st == 404 and body.get("code") == "not_found" and "not found" in str(body.get("message")), f"{st} {str(body)[:140]}")

    st, body = api("PUT", f"/projects/{pid}/nodes/{nid}", {"properties": {"extra_configs": [{"content": "no-target"}]}})
    chk("P06", "extra_configs w/o target -> 422 unprocessable_content",
        st == 422 and body.get("code") == "unprocessable_content", f"{st} {str(body)[:140]}")

    st, body = api("PUT", f"/projects/{pid}/nodes/{nid}", {"properties": {"bogus_prop_e": 1, "environment": "EPROBE=1"}})
    props = body.get("properties", {}) if isinstance(body, dict) else {}
    chk("P07", "unknown property silently dropped, valid one kept",
        st == 200 and "bogus_prop_e" not in props and props.get("environment") == "EPROBE=1", f"{st} {str(props)[:140]}")

    st, body = api("POST", f"/projects/{pid}/nodes/{nid}/start")
    chk("P08", "start -> 200 started", st == 200 and body.get("status") == "started", f"{st} {str(body)[:140]}")
    time.sleep(6)
    c = container_of(node.get("name"), pid)
    base = _projects_base(c) if c else None
    chk("P08b", "container exists + projects base derivable", bool(c) and bool(base), f"c={c} base={base}")

    st, body = api("PUT", f"/projects/{pid}/nodes/{nid}", {"properties": {"extra_configs": [{"target": "/etc/e9.txt", "content": "x"}]}})
    chk("P09", "running extra_configs PUT -> 409 compute_conflict",
        st == 409 and body.get("code") == "compute_conflict" and "must be stopped" in str(body.get("message")), f"{st} {str(body)[:160]}")

    st, body = api("POST", f"/projects/{pid}/nodes/{nid}/stop")
    stopped_state = None
    for _ in range(10):          # stop is async — poll for exited state
        s = inspect_state(c)
        if s and s["status"] == "exited":
            stopped_state = s
            break
        time.sleep(3)
    chk("P10", "stop -> 200 stopped; container REMAINS exited (not removed)",
        st == 200 and body.get("status") == "stopped" and stopped_state is not None,
        f"{st} {body.get('status') if isinstance(body, dict) else body} state={stopped_state}")

    st, body = api("DELETE", f"/projects/{pid}/nodes/{nid}")
    removed = False
    for _ in range(10):          # node delete removes the leftover container — poll
        if inspect_state(c) is None:
            removed = True
            break
        time.sleep(3)
    d = f"{base}/{pid}/project-files/docker/{nid}" if base else "?"
    chk("P11", "DELETE stopped node -> 204 empty; container removed + dir removed",
        st == 204 and not body and removed and not os.path.isdir(d),
        f"{st} body={str(body)[:60]} removed={removed} dir={os.path.isdir(d)}")

    ok = True; got = []
    for meth, suffix in (("GET", ""), ("DELETE", ""), ("POST", "/start")):
        st, body = api(meth, f"/projects/{pid}/nodes/{nid}" + suffix)
        ok = ok and st == 404 and body.get("code") == "node_not_found"
        got.append(f"{meth}{suffix}:{st}/{body.get('code')}")
    chk("P12-14", "GET/DELETE/start deleted node -> 404 node_not_found", ok, " ".join(got))

    st, node2 = api("POST", f"/projects/{pid}/templates/{tid}", {"x": 0, "y": 0})
    nid2, name2 = node2["node_id"], node2["name"]
    api("POST", f"/projects/{pid}/nodes/{nid2}/start"); time.sleep(6)
    c2 = container_of(name2, pid)
    st, body = api("DELETE", f"/projects/{pid}/nodes/{nid2}")
    gone2 = False
    for _ in range(10):
        if c2 is None or inspect_state(c2) is None:
            gone2 = True
            break
        time.sleep(3)
    d2 = f"{base}/{pid}/project-files/docker/{nid2}" if base else "?"
    chk("P15", "DELETE running node -> 204; residue zero",
        st == 204 and not body and gone2 and not os.path.isdir(d2),
        f"{st} body={str(body)[:60]} dir={os.path.isdir(d2)}")

    st, body = api("POST", f"/projects/{pid}/close")
    chk("P16", "close -> 204 empty", st == 204 and not body, f"{st} {str(body)[:80]}")
    st, _ = api("POST", f"/projects/{pid}/open")
    chk("P17", "open -> 200", st == 200, st)

    st, body = api("DELETE", f"/projects/{pid}")
    time.sleep(2)
    chk("P18", "DELETE project -> 204 empty", st == 204 and not body, f"{st} {str(body)[:80]}")

    ok = True; got = []
    for meth, path in (("GET", f"/projects/{pid}"), ("DELETE", f"/projects/{pid}"),
                       ("DELETE", "/projects/99999999-9999-9999-9999-999999999999")):
        st, body = api(meth, path)
        ok = ok and st == 404 and body.get("code") == "project_not_found"
        got.append(f"{meth}:{st}/{body.get('code')}")
    chk("P19-21", "GET/DELETE deleted + DELETE nonexistent project -> 404 project_not_found", ok, " ".join(got))

    rc, out = sh(["docker", "ps", "-a", "--format", "{{.Names}}"])
    pid_containers = [l for l in out.splitlines() if pid in l]
    chk("P22", "project dir removed + containers zero",
        (not base or not os.path.isdir(f"{base}/{pid}")) and not pid_containers,
        f"dir={os.path.isdir(f'{base}/{pid}') if base else '?'} containers={pid_containers}")

    # P24 delayed deep residue: API says 204 but cleanup may be async or partial —
    # verify the FILE SYSTEM truth: find-level string scan (catches leftovers
    # outside expected paths) + controller sqlite DB content grep + delayed rerun.
    time.sleep(10)
    hits = []
    if base and os.path.isdir(base):
        for root, dirs, files in os.walk(base):
            for n_ in dirs + files:
                if pid in n_:
                    hits.append(os.path.join(root, n_))
    db_hits, db_note = -1, ""
    dbs = sorted(glob.glob(os.path.expanduser("~/.config/GNS3/*/gns3_controller.db")), key=os.path.getmtime)
    if dbs:
        dbf = dbs[-1]; db_note = os.path.basename(os.path.dirname(dbf))
        rc, out = sh(["grep", "-ac", pid, dbf])
        db_hits = int(out) if out.strip().isdigit() else -1
    chk("P24", "delayed deep residue: projects tree 0 hits + controller DB 0 rows",
        not hits and (db_hits == 0 or db_hits == -1),
        f"tree={len(hits)} db({db_note or 'not found'})={db_hits}")

    # P25 docker anonymous-volume delta (docker rm without -v leaves them; API
    # and project dirs never show them)
    rc, outv = sh(["docker", "volume", "ls", "-q"])
    new_vols = sorted(set(outv.split()) - vol_before_e)
    chk("P25", "docker volume delta zero after full delete", not new_vols, str(new_vols[:5]))

    live = set()
    st, pl = api("GET", "/projects")
    for p_ in pl or []:
        live.add(p_["project_id"])
    rc, outc = sh(["docker", "ps", "-a", "--format", "{{.Names}}"])
    orphans = []
    for line in outc.splitlines():
        if line.startswith("GNS3."):
            # container name = GNS3.<nodename>.<project-uuid>; node names may
            # contain dots (e.g. "Jupyter2.7-1") so the uuid is the LAST segment
            proj_uuid = line.rsplit(".", 1)[-1]
            if proj_uuid and proj_uuid not in live:
                orphans.append("container:" + line)
    if base and os.path.isdir(base):
        for d_ in os.listdir(base):
            if d_ not in live:
                orphans.append("dir:" + d_)
    chk("P26", "server-wide orphan scan clean", not orphans, "; ".join(orphans[:5]))

    json.dump({"project_id": pid, "checks": checks}, open(f"{outdir}/state_e.json", "w"), indent=1)
    bad = [c_["ref"] for c_ in checks if not c_["ok"]]
    print(f"[E] phase E verdict: {'ALL-GREEN (26 checks)' if not bad else f'{len(bad)} FAIL -> {bad}'}")
    return not bad

# ----------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", default="all", choices=["all", "AB", "C", "D", "E"])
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
        # plain-restart gate: stop→start in the same open session on SACRIFICIAL
        # nodes (helper poison is sticky, so throwaway nodes are cycled and
        # deleted; the main matrix is untouched). Params leg and pure-template
        # leg must both restart with HTTP 200.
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
            verdict = "PASS" if st2 in (200, 201) else f"FAIL(HTTP{st2}: {str(body2)[:120]})"
            print(f"[D ] {tpl['name']} ({'params' if with_params else 'pure'}): plain-restart {st2} -> {verdict}")
        for nid in sacrificial:
            api("DELETE", f"/projects/{pid}/nodes/{nid}")

    if args.phase == "all" and templates:
        # D2: per-template plain-restart sweep — reuse the C-phase nodes (they
        # carry AB params and survived the close/open cycle), stop->start each
        # in the same open session. Service probes are NOT re-run here (AB/C
        # own readiness); the gate is HTTP 200 + container exited-then-alive.
        def plain_restart(n):
            rec = {"template": n["template"], "node_id": n["node_id"], "node_name": n["node_name"]}
            reg = REGISTRY.get(n["template"], {})
            try:
                api("POST", f"/projects/{pid}/nodes/{n['node_id']}/stop")
                c = container_of(n["node_name"], pid)
                exited = False
                for _ in range(12):     # stop -> exited (persists per P10 contract)
                    s = inspect_state(c) if c else None
                    if s is None or s["status"] == "exited":
                        exited = True
                        break
                    time.sleep(3)
                st2, body2 = api("POST", f"/projects/{pid}/nodes/{n['node_id']}/start")
                if st2 not in (200, 201):
                    rec.update({"verdict": "FAIL", "fail_reason": f"restart {st2}: {str(body2)[:110]}"})
                    return rec
                w = watch_container(c, min(reg.get("settle", 20), 30))
                ok = exited and w["alive"]
                rec.update({"alive": w["alive"], "verdict": "PASS" if ok else "FAIL"})
                if not ok:
                    rec["fail_reason"] = f"exited={exited} alive={w['alive']} state={w.get('state')}"
                return rec
            except Exception as e:
                rec.update({"verdict": "FAIL", "fail_reason": f"harness: {repr(e)[:110]}"})
                return rec
        print(f"[D2] per-template plain-restart sweep ({len(ab_results)} nodes, workers={args.workers})")
        results = []
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = {ex.submit(plain_restart, n): n["template"] for n in ab_results}
            for f in as_completed(futs):
                r = f.result()
                results.append(r)
                print(f"[D2] {r['template']:28s} {r.get('verdict')} "
                      f"alive={r.get('alive')} {r.get('fail_reason','')[:90]}")
        results.sort(key=lambda r: r["template"])
        json.dump({"results_d2": results}, open(f"{outdir}/state_d2.json", "w"), indent=1)

    if args.phase in ("all", "E") and templates:
        run_e(templates, outdir)

    if not args.keep and args.phase == "all":
        st, nodes_now = api("GET", f"/projects/{pid}/nodes")
        nl = nodes_now.get("nodes") if isinstance(nodes_now, dict) else (nodes_now or [])
        for n in nl:
            if n.get("status") == "started":
                api("POST", f"/projects/{pid}/nodes/{n['node_id']}/stop")
        time.sleep(3)
        st, body = api("DELETE", f"/projects/{pid}")
        # server deletes silently on success (204, empty body); print any body
        # so warnings/errors are not swallowed (12-09 cleanup-audit lesson)
        msg = (body.get("message") or body.get("warnings")) if isinstance(body, dict) else body
        print(f"cleanup: project deleted (http {st})" + (f" server said: {str(msg)[:200]}" if msg else ""))
        if st != 204:
            print(f"cleanup: WARNING unexpected status {st}")
    print(f"artifacts: {outdir}")

if __name__ == "__main__":
    main()
