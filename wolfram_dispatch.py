#!/usr/bin/env python3
"""wolfram_dispatch.py — run Wolfram Language code on the LAPTOP engine.

Kit's directive 2026-11-03: offload calculations to the laptop. The only
licensed Wolfram Engine is the staged 15.0 tree in the laptop's `lampy`
WSL distro (activated 2026-11-03, hotmail sign-in; this VM's own copy is
unlicensed). This dispatcher ships WL code to that engine and returns
its output, mirroring the LiE workflow's dispatch pattern.

Usage:
    wolfram_dispatch.py [--timeout SECONDS] <file.wl>
    wolfram_dispatch.py [--timeout SECONDS] -        # code from stdin
    echo 'Print[2+2]' | wolfram_dispatch.py -

Transport: the code is base64'd into a bash script piped over stdin
through ~/workspace/lampy-ssh.sh — the distro's own Tailscale node
(lampy, 100.123.143.78), landing directly in the distro as root
(route changed 2026-11-12; previously via toetop-ssh-kitco.sh and
`wsl -d lampy -u root` on the Windows host). The distro runs
wolframscript -file under timeout.

Exit codes: 0 = the engine ran (inspect output for WL-level errors);
3 = transport failure (laptop/tunnel unreachable); 4 = engine reports
a licensing problem. WL convention: results exist only when PRINTED.
Gotcha (audit record): in a .wl file `1e-8` parses as `1*e - 8`;
write `1*^-8`.
"""
import base64, subprocess, sys
from pathlib import Path

WS = "/opt/Wolfram/WolframScript/bin/wolframscript"
WRAPPER = Path.home() / "workspace/lampy-ssh.sh"
LICENSE_SIGS = ("No valid password found", "not activated")

def main():
    args = sys.argv[1:]
    timeout = 600
    if "--timeout" in args:
        i = args.index("--timeout")
        timeout = int(args[i + 1])
        del args[i:i + 2]
    if len(args) != 1:
        print(__doc__)
        return 2
    code = sys.stdin.read() if args[0] == "-" else Path(args[0]).read_text()
    b64 = base64.b64encode(code.encode()).decode()
    remote = f"""set -u
D=$(mktemp -d)
echo '{b64}' | base64 -d > "$D/run.wl"
timeout {timeout} {WS} -file "$D/run.wl" < /dev/null > "$D/out.txt" 2>&1
echo "WL_EXIT: $?"
cat "$D/out.txt"
rm -rf "$D"
"""
    try:
        p = subprocess.run([str(WRAPPER), "bash"],
                           input=remote, capture_output=True, text=True,
                           timeout=timeout + 120)
    except subprocess.TimeoutExpired:
        print("wolfram_dispatch: transport timed out", file=sys.stderr)
        return 3
    out = p.stdout or ""
    # strip the ssh known-hosts warning line if present
    lines = [l for l in out.splitlines() if not l.startswith("Warning: Permanently added")]
    out = "\n".join(lines)
    if "WL_EXIT:" not in out:
        print("wolfram_dispatch: no engine output (laptop unreachable?)\n" + out
              + (p.stderr or ""), file=sys.stderr)
        return 3
    print(out)
    if any(sig in out for sig in LICENSE_SIGS):
        return 4
    return 0

if __name__ == "__main__":
    sys.exit(main())
