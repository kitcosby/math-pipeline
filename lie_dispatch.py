#!/usr/bin/env python3
"""lie_dispatch.py — run a LiE script on the desktop build + native build.

Usage:
  lie_dispatch.py script.lie [--grade proved|checked] [--no-cache]
  lie_dispatch.py -e 'setdefault A4' -e 'dim([1,0,0,1])'   (ad hoc lines)
  echo 'setdefault A4\ndim([1,0,0,1])' | lie_dispatch.py -

Grades:
  proved  (default) — both engines must run and agree verbatim, else exit 2.
  checked           — desktop only; native leg skipped and reported as such.

The desktop leg pipes the script over SSH stdin directly into Lie.exe
(no command-string quoting layers). The native leg pipes stdin locally.
Results are cached by sha256(script+grade) under cache/ unless --no-cache.

Exit codes: 0 ok, 1 engine error / LiE error line in output, 2 disagreement
or missing engine at proved grade, 3 usage.
"""
import argparse, hashlib, json, os, subprocess, sys, datetime

HERE = os.path.dirname(os.path.abspath(__file__))
NATIVE_DIR = os.path.expanduser("~/workspace/lie-build/LiE-native")
NATIVE = os.path.join(NATIVE_DIR, "Lie.exe")  # the `lie` wrapper has no shebang; call the ELF directly
PROXY = os.path.expanduser("~/workspace/toetop-ssh-proxy.sh")
DESKTOP = "muse@100.102.159.85"
KEY = os.path.expanduser("~/.ssh/id_toe")
CACHE = os.path.join(HERE, "cache")

def run_native(script: bytes):
    p = subprocess.run([NATIVE, "initfile", NATIVE_DIR], input=script,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    return p.stdout.decode("utf-8", "replace"), p.returncode

SENTINEL = "987654321"

def with_sentinel(script: bytes):
    # Append a sentinel expression before any trailing `quit`: the desktop
    # SSH channel intermittently drops the tail of the output stream
    # (observed twice 2026-11-01: last 1-2 result lines lost, verdict
    # ERROR despite both engines agreeing). If the sentinel line is
    # missing from a leg's output, that leg's capture was truncated:
    # retry it (up to 3 attempts) rather than reporting a disagreement.
    text = script.decode("utf-8", "replace")
    lines = text.splitlines()
    idx = len(lines)
    while idx > 0 and (lines[idx - 1].strip() == "" or lines[idx - 1].strip().lower() == "quit"):
        idx -= 1
    lines.insert(idx, SENTINEL)
    return ("\n".join(lines) + "\n").encode()

def strip_sentinel(out: str):
    lines = out.replace("\r\n", "\n").split("\n")
    kept = [ln for ln in lines if ln.strip() != SENTINEL]
    return "\n".join(kept), len(kept) != len(lines)

def run_desktop(script: bytes):
    cmd = ["ssh", "-i", KEY, "-o", f"ProxyCommand={PROXY} %h %p",
           "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new",
           "-o", "LogLevel=ERROR", "-o", "ConnectTimeout=45", DESKTOP,
           "cd C:\\Users\\Muse\\LiE && Lie.exe"]
    script = with_sentinel(script)
    out, rc = "", 1
    for _ in range(3):
        p = subprocess.run(cmd, input=script, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=180)
        out, rc = p.stdout.decode("utf-8", "replace"), p.returncode
        out, found = strip_sentinel(out)
        if found:
            break
    return out, rc

def normalize(out: str):
    # LiE echoes nothing from stdin scripts except results/errors; strip
    # blank lines and trailing whitespace so engine comparison is verbatim
    # on substance.
    lines = [ln.rstrip() for ln in out.replace("\r\n", "\n").split("\n")]
    return "\n".join(ln for ln in lines if ln.strip() != "")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("script", nargs="?", help="path to .lie script, or - for stdin (omit with -e)")
    ap.add_argument("-e", action="append", default=[], help="extra/ad hoc line")
    ap.add_argument("--grade", choices=["proved", "checked"], default="proved")
    ap.add_argument("--engine", choices=["both", "desktop", "native"], default="both",
                    help="single-engine run (verdict states the leg honestly)")
    ap.add_argument("--no-cache", action="store_true")
    a = ap.parse_args()

    if a.e:
        text = "\n".join(a.e) + "\n"
    elif a.script is None:
        ap.error("script is required unless -e lines are given")
    elif a.script == "-":
        text = sys.stdin.read()
    else:
        with open(a.script) as f:
            text = f.read()
    if "quit" not in text:
        text = text.rstrip("\n") + "\nquit\n"
    script = text.encode()

    h = hashlib.sha256(script + a.grade.encode() + a.engine.encode()).hexdigest()[:16]
    os.makedirs(CACHE, exist_ok=True)
    cpath = os.path.join(CACHE, h + ".json")
    if not a.no_cache and os.path.exists(cpath):
        with open(cpath) as f:
            rec = json.load(f)
        print(f"[cache hit {h} grade={rec['grade']} date={rec['date']}]")
        for leg in ("desktop_out", "native_out"):
            if rec.get(leg) is not None:
                print(rec[leg])
        print(f"verdict: {rec['verdict']}")
        return 0 if rec["verdict"] in ("AGREE", "NATIVE-ONLY", "DESKTOP-ONLY") or rec["grade"] == "checked" else 2

    stamp = datetime.datetime.now(datetime.timezone.utc).isoformat()
    rec = {"hash": h, "date": stamp, "grade": a.grade, "script": text,
           "desktop_out": None, "native_out": None, "verdict": None}

    if a.engine == "native":
        try:
            nout, nrc = run_native(script)
        except Exception as e:
            nout, nrc = f"NATIVE FAILED: {e}", -1
        rec["native_out"] = normalize(nout)
        bad = ("Error" in nout) or nrc != 0 or "FAILED" in nout or "(in " in nout
        rec["verdict"] = "NATIVE-ONLY" if not bad else "ERROR"
        with open(cpath, "w") as f: json.dump(rec, f, indent=1)
        print(rec["native_out"])
        print(f"verdict: {rec['verdict']} (engine=native only) hash={h}")
        return 1 if bad else 0

    try:
        dout, drc = run_desktop(script)
    except Exception as e:
        dout, drc = f"DESKTOP UNREACHABLE: {e}", -1
    rec["desktop_out"] = normalize(dout)
    derr = ("Error" in dout) or ("argument" in dout.lower() and "do not match" in dout) or drc != 0 or "UNREACHABLE" in dout
    if a.engine == "desktop":
        rec["verdict"] = "DESKTOP-ONLY" if not derr else "ERROR"
        with open(cpath, "w") as f: json.dump(rec, f, indent=1)
        print(rec["desktop_out"])
        print(f"verdict: {rec['verdict']} (engine=desktop only) hash={h}")
        return 1 if derr else 0

    if a.grade == "checked":
        rec["verdict"] = "CHECKED-DESKTOP-ONLY" if not derr else "ERROR"
        with open(cpath, "w") as f: json.dump(rec, f, indent=1)
        print(rec["desktop_out"])
        print(f"verdict: {rec['verdict']} (grade=checked, native leg not run) hash={h}")
        return 1 if derr else 0

    try:
        nout, nrc = run_native(script)
    except Exception as e:
        nout, nrc = f"NATIVE FAILED: {e}", -1
    rec["native_out"] = normalize(nout)
    nerr = ("Error" in nout) or nrc != 0 or "FAILED" in nout
    agree = (rec["desktop_out"] == rec["native_out"]) and not derr and not nerr
    rec["verdict"] = "AGREE" if agree else ("ERROR" if (derr or nerr) else "DISAGREE")
    with open(cpath, "w") as f: json.dump(rec, f, indent=1)
    print("--- desktop ---"); print(rec["desktop_out"])
    print("--- native ----"); print(rec["native_out"])
    print(f"verdict: {rec['verdict']} (grade=proved) hash={h}")
    return 0 if agree else (1 if rec["verdict"] == "ERROR" else 2)

if __name__ == "__main__":
    sys.exit(main())
