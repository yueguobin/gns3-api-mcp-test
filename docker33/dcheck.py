#!/usr/bin/env python3
"""docker33 dcheck — defect-D/noise evidence pass on the Fatal-glibc trio.

Keeps an evidence project (matrix33-dcheck-*) with AAA / Python-Go-Perl-PHP /
OpenLDAP started under the same merged advanced params as the matrix AB phase,
then verifies — per 12-08 b1b0/de1f round convention:
  - processes alive (freeradius / language runtimes / slapd)
  - container logs: zero "Fatal glibc error"
  - INIT log noise: zero "chmod: :" / "chown: unknown" parse failures
  - .gns3_perms: no /hostvol legacy prefix, zero '#' comment lines
  - key file ownership on bind sources = image-native (host-side stat)

Usage: python3 dcheck.py [--keep]   (project is kept by default; --keep is a no-op)
"""
import json, os, re, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import matrix as M

TRIO = [
    ("AAA",                   {"probe": ["sh", "-c", "pgrep -f freeradius"],          "rx": r"\d", "settle": 30}),
    ("Python-Go-Perl-PHP",    {"probe": ["sh", "-c", "python3 --version 2>&1|head -1"], "rx": r".", "settle": 25}),
    ("OpenLDAP",              {"probe": ["sh", "-c", "pgrep -f slapd"],               "rx": r"\d", "settle": 120}),
]
# ownership expectations keyed by exact mount DESTINATION:
# (mount_dest, rel_path_inside_mount, mode, uid, gid); rel "" = the mount source itself.
# Verified against 3.1.0a8 build 12-09 (radiusd.conf lives at /etc/freeradius/3.0/).
OWN_UNIVERSAL = [("/etc/network", "", "755", "1000", "1000"), ("/opt/advtest33", "", "755", "1000", "1000")]
OWN = {
    "AAA":       [("/etc/tacacs+", "tac_plus.conf", "644", "0", "0"),
                  ("/etc/freeradius", "3.0/radiusd.conf", "640", "101", "101")],
    "OpenLDAP":  [("/etc/openldap/slapd.d", "", "700", "911", "911"),
                  ("/var/lib/openldap/openldap-data", "", "700", "911", "911")],
    "Python-Go-Perl-PHP": [],   # C-fix evidence = process + no Fatal, no perm file expectations
}
NOISE_RX = re.compile(r"chmod: ?:? ?No such file|chown: unknown user/group|Fatal glibc", re.I)

def main():
    outdir = f"{M.WORKDIR}/out/run-{time.strftime('%Y%m%d-%H%M%S')}-dcheck"
    os.makedirs(outdir, exist_ok=True)
    st, ver = M.api("GET", "/version")
    print(f"server: {ver.get('version') if st == 200 else '?'} (http {st})")

    st, tl = M.api("GET", "/templates")
    by_name = {t["name"]: t for t in tl}
    name = f"matrix33-dcheck-{time.strftime('%H%M%S')}"
    st, proj = M.api("POST", "/projects", {"name": name, "auto_close": False})
    pid = proj["project_id"]
    print(f"evidence project {name} = {pid}")

    rec = {"project": name, "project_id": pid, "server": ver.get("version"), "templates": {}}
    for tpl_name, spec in TRIO:
        tpl = by_name.get(tpl_name)
        r = {"template": tpl_name}
        st, node = M.api("POST", f"/projects/{pid}/templates/{tpl['template_id']}", {"x": 0, "y": 0})
        if st != 201:
            r["error"] = f"create {st}: {str(node)[:120]}"; rec["templates"][tpl_name] = r
            print(f"[dc] {tpl_name}: create FAILED {st}"); continue
        nid, nname = node["node_id"], node["name"]
        M.api("PUT", f"/projects/{pid}/nodes/{nid}", {"properties": M.merged(tpl)})
        st, _ = M.api("POST", f"/projects/{pid}/nodes/{nid}/start")
        r["start_http"] = st
        c = M.container_of(nname, pid)
        time.sleep(3)
        w = M.watch_container(c, spec["settle"])
        r["alive"] = w["alive"]; r["container"] = c
        # in-container process probe
        rc, o = M.dexec(c, spec["probe"])
        r["process"] = "ok" if re.search(spec["rx"], o) else f"miss({o[:60]})"
        # container log scan: Fatal glibc + INIT perms noise
        logs = M.logs_tail(c, 200)
        r["fatal_glibc"] = len(re.findall(r"Fatal glibc", logs))
        r["init_noise"] = len(re.findall(r"chmod: ?:? ?No such file|chown: unknown user/group", logs))
        # host-side perms evidence
        perms, own = [], {}
        for m in M.mounts(c):
            src = m.get("Source", "")
            if not src:
                continue
            rc, o = M.sh(["cat", f"{src}/.gns3_perms"])
            if rc == 0 and o.strip():
                lines = [l for l in o.splitlines() if l.strip()]
                perms.append({"mount": m.get("Destination"),
                              "hostvol_lines": sum(1 for l in lines if "/hostvol" in l),
                              "comment_lines": sum(1 for l in lines if l.strip().startswith("#")),
                              "total_lines": len(lines)})
        for dest, rel, mode, uid, gid in OWN.get(tpl_name, []) + OWN_UNIVERSAL:
            mnt = next((m for m in M.mounts(c) if m.get("Destination") == dest), None)
            if not mnt:
                own[f"{dest}/{rel}"] = "no such mount"
                continue
            p = os.path.join(mnt["Source"], rel) if rel else mnt["Source"]
            rc, o = M.sh(["stat", "-c", "%a %u %g", p])
            own[dest + ("/" + rel if rel else "")] = \
                "native" if o.strip() == f"{mode} {uid} {gid}" else f"got[{o.strip()[:60]}] (want {mode} {uid} {gid})"
        r["perms"] = perms; r["ownership"] = own
        rec["templates"][tpl_name] = r
        print(f"[dc] {tpl_name:22s} alive={r['alive']} proc={r['process']} "
              f"fatal={r['fatal_glibc']} noise={r['init_noise']} "
              f"hostvol={sum(p['hostvol_lines'] for p in perms)} comments={sum(p['comment_lines'] for p in perms)}")
        for k, v in own.items():
            print(f"       own {k}: {v}")

    json.dump(rec, open(f"{outdir}/dcheck.json", "w"), indent=1)
    print(f"artifacts: {outdir}  (project kept as evidence)")
    bad = []
    for t, r in rec["templates"].items():
        # comment lines in .gns3_perms are EXPECTED since 3.1.0a8 ("# gns3: volume
        # not provided by the image" for extra_volumes); they are only a defect if
        # init.sh fails to skip them, which shows up as init_noise > 0.
        if not r.get("alive") or not str(r.get("process", "")).startswith("ok") \
           or r.get("fatal_glibc") or r.get("init_noise") \
           or any(p["hostvol_lines"] for p in r.get("perms", [])) \
           or any(not v.startswith("native") for v in r.get("ownership", {}).values()):
            bad.append(t)
    print("dcheck verdict:", "ALL-GREEN" if not bad else f"ATTENTION: {bad}")

if __name__ == "__main__":
    main()
