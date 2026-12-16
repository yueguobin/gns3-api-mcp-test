# Docker IOL (iol-runner): whole-node data plane silently stops after ~15 min when any port is unconnected

## Summary

On the 3.1 development branch with docker IOL nodes (iol-runner images, `GNS3_IOL_RUNNER=1`), a topology in which one or more adapter ports are left unconnected loses its entire data plane after ~15 minutes of uptime: all links of all IOL nodes stop forwarding in both directions (not even STP BPDUs leave the node), while node consoles remain fully responsive. Captures on the links show zero frames. The only recovery is stopping and starting every IOL node; the stall then reoccurs at the same uptime.

The trigger is unrelated to traffic, captures, or any user action: the failure occurred under continuous pings, under pure idle, and right after capture start/stop alike.

## Environment

- gns3-server 3.1.0.dev9 (commit e0dc0a696), local compute, Linux
- Images: `iol-xe/ioll2-xe:17-18-02` (iol-runner, unix-socket NIO)
- Links on kernel datapath (anchors + per-link bridges), ubridge ≥ 1.3.1
- Lab: 3× IOL-L2 + 1× IOL-XE + 2× VPCS, VLANs 10/20, dot1q trunks; 44 of 60 IOL ports unconnected

## Reproduction (deterministic)

1. Create any topology with ≥ 2 docker IOL nodes and leave at least one port per node unconnected.
2. Start everything and run continuous pings across the fabric.
3. After ~11–17 minutes of node uptime, forwarding stops fabric-wide (ARP fails first; consoles keep working).
4. `stop` + `start` every IOL node → recovered within a minute; the cycle repeats at the same uptime.

Measured uptime at failure across five node incarnations:

| incarnation | ports unconnected | uptime at failure |
|---|---|---|
| 1 | 44 | ~14.5 min |
| 2 | 44 | ~12–14 min |
| 3 | 44 | ~12–13 min |
| 4 | 44 | ≤ 45 min (unobserved interval) |
| 5 | 0 (all absorbed, see below) | > 31 min, 2800/2800 pings OK |

## Evidence

Dead state, verified from the outside in (all read-only):

- NetworkManager: all anchor TAPs unmanaged — not involved
- Per-link kernel bridges: membership intact (both anchors still enslaved)
- ubridge processes alive; port bridges running with correct `[unix ↔ tap]` NIO pairs
- `cNN.sock` receive queues empty — the IOS emits nothing at all
- 14 s idle capture on a connected link: 0 frames, no STP BPDU (healthy state: BPDUs every 2 s)
- IOS counters on connected ports: output errors/collisions climb (up to 384 per port), reliability drops 255 → 129–230 — the driver counts failed transmit attempts
- Node consoles fully responsive during the stall: the IOS process itself is alive
- iol-runner `process.log`: no error, no log line after startup — a silent internal stall

Dose-response and discriminating experiment:

- 16-port IOL-L2 nodes (14 sockets with no reader): stall at ~15 min, 4/4 incarnations
- 8-port IOL-XE node (7 sockets with no reader): alive after 6 h (not isolated-tested; reference only)
- After connecting all 48 unused ports to dumb switches (one isolated VLAN per port pair): both the L2 fabric and the L3 node survived 31 min under continuous load, 2800/2800 pings, crossing the entire historical failure window
- After that change every previously parked 60-byte frame was drained: all `cNN.sock` Recv-Q = 0

Conclusion: the netiomux fabric inside the runner wedges when interface sockets have no reader, and takes down the whole node data plane.

## Root cause (GNS3 side)

At node start the server attaches the unix NIO for every adapter port, but a ubridge port bridge only starts once it has exactly two NIOs (`bridge start` requires 2) — i.e. once a link NIO (UDP/tap leg) is added on connection. Unconnected ports are therefore left with a bound-but-never-read `cNN.sock`, and the netiomux fabric eventually wedges on exactly that condition.

The same fabric is served by always-reading consumers in CML and in containerlab (iouyap binds/reads every port), which is consistent with this stall not surfacing from those ecosystems. containerlab#3422 documents a sibling failure mode of the same design (a single port error stopping all forwarding on the node), fixed there with per-port failure isolation.

## Proposed fix

Give every IOL port a reader from node start:

1. ubridge: add a `nio_null` (blackhole sink) NIO type that consumes and drops frames.
2. `iol_docker_vm`: on start, for ports without a link NIO, attach `[unix ↔ null]` and start the port bridge in drain mode. When a link is later created on that port, the existing re-attach contract replaces the null leg with the real one (the same stop → re-attach → start sequence used today).

This is generic for the `GNS3_UNIX_SOCKET_NIO` vendor-docker class and has no effect on the visible topology.

The internal wedge condition itself (what makes netiomux stop after ~15 min without readers) can only be addressed by Cisco; the GNS3-side reader coverage removes the trigger entirely.

## Workaround (until fixed)

- Connect unused ports to a dummy switch — use one isolated VLAN per port pair to avoid loops; note that VLANs 1002–1005 default to non-Ethernet media on IOS and make ports inactive — or
- Reduce the adapter count to what the topology actually needs (adapters are editable while the node is stopped; each adapter is a 4-port unit).

## Notes

- Periodic `EXCESSCOLL` log lines (including on unconnected ports) are inherent noise of the emulated half-duplex driver, present from boot in healthy nodes too, and are unrelated to the stall. The stock IOU-L2 base config ships a `logging discriminator` that suppresses them; `iol-xe-base.txt` does not.
