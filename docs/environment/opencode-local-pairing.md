# OpenCode Local Pairing

**Reaching a localhost-only OpenCode server from the iOS app or a browser on the same LAN.**

Recorded 2026-12-07 on the macOS engineering host · Scope: the local OpenCode
background service and the `opencode local-pairing` commandlet · Companion to
`docs/runbook.md` (OpenCode/OpenChamber setup) and `docs/openchamber-reference.md`

## The problem

OpenCode runs a password-protected HTTP server as a background service. By
default it binds `127.0.0.1`, so the pairing links printed by `opencode pair`
are only reachable from the same machine. Opening one from a phone on the same
Wi-Fi fails even though both hosts share a subnet.

The documented escape hatch is:

```sh
opencode service set hostname 0.0.0.0
```

On this macOS host (OpenCode v2.4.5, 2026-12-07), running that from inside a
live session restarted the service and aborted the command before it could
persist: `opencode service get` stayed `{}` and the listener stayed on
`127.0.0.1:<port>`. The restart also bounces the session you are working in.
`opencode local-pairing` avoids both problems.

## The commandlet

`opencode local-pairing` is a shell function in `~/.zshrc` that dispatches to
`~/.local/bin/opencode-local-pairing`. It starts a small TCP relay and asks
OpenCode for a pairing link that points at the LAN address.

### Layout

| Path | Role |
| --- | --- |
| `~/.local/bin/opencode-local-pairing` | Commandlet: discovery, relay lifecycle, pairing |
| `~/.local/share/opencode-local-pairing/relay.py` | Dependency-free Python TCP relay |
| `~/.zshrc` | `opencode()` wrapper mapping `local-pairing` to the commandlet |
| `~/.local/state/opencode-local-pairing/` | PID, target and log files for the relay |

### Usage

```sh
opencode local-pairing           # start relay if needed; print link + QR
opencode local-pairing status    # relay state and LAN URL
opencode local-pairing stop      # stop the relay
opencode local-pairing restart   # re-point the relay at the current server
```

`OPENCODE_PAIRING_PORT` selects the LAN-facing port (default `49375`).

Open the printed link on the phone within five minutes, or scan the QR code
from the iOS app. Links are single use; rerun the command for a fresh one.

## How it works

```mermaid
flowchart LR
    P["iPhone / LAN client<br/>http://LAN-IP:49375"] --> R["relay.py<br/>0.0.0.0:49375"]
    R --> S["OpenCode server<br/>127.0.0.1:49374"]
    C["opencode local-pairing"] -->|"starts / checks"| R
    C -->|"opencode pair --url ..."| S
```

The relay is a transparent TCP proxy: it accepts connections on all interfaces
and forwards bytes both ways to the loopback server. The commandlet reads the
live server URL from `~/.local/state/opencode/service.json`, so it follows the
service when its port changes; `restart` re-points the relay if the target
changed while it was running.

The pairing token is still minted by the OpenCode server. `--url` only changes
the base address printed in the link, which is why the relay and the link must
use the same port.

## Security posture

- The relay exposes the OpenCode server to every device on the LAN, not just
  the phone.
- The server is password-protected (`~/.config/opencode/service.json`), and
  pairing links are single use and expire after five minutes.
- Traffic over the relay is plain HTTP; do not use it on untrusted networks.
- Run `opencode local-pairing stop` when finished.
- For access from outside the LAN, `opencode pair --remote` uses OpenTunnel
  instead, which exposes the server to the internet. That is a separate,
  explicit decision and is not used by this commandlet.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Phone cannot reach the link | Same SSID and subnet? Guest networks and AP/client isolation block device-to-device traffic. |
| Connection refused | `opencode local-pairing status`; is the OpenCode service running? |
| macOS firewall prompt | Allow incoming connections for `python3` (the relay) when prompted. |
| Link expired or already used | Rerun `opencode local-pairing`; links last five minutes and work once. |
| Wrong interface | The commandlet follows the default route; with multiple NICs (VPN, Ethernet) confirm `status` shows the expected address. |
| Relay points at an old port | `opencode local-pairing restart`. |

## Verification record

Verified 2026-12-07 on the macOS host:

- `curl http://<lan-ip>:49375/` through the relay: HTTP 200.
- A freshly minted pairing link fetched through the LAN address: HTTP 200.
- `opencode local-pairing stop` released the listener; `status` reported
  `stopped`.

Not verified: a full sign-in from the iOS app. The link and relay path were
exercised with HTTP clients only.

## Limitations

- The relay is a per-user process, not a `launchd` service: it does not survive
  a reboot and is restarted on demand.
- No service discovery; the LAN address is whatever the default route
  resolves to.
- IPv4 only.
- The commandlet and relay are installed in the user's home, not in this
  repository; this document records the behavior, not the code.
- No TLS and no per-device authorization beyond the server password and
  one-time tokens.
