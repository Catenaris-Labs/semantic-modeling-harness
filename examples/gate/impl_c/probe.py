"""Probe for the C gate: builds gate.c into a shared library and calls it.

The logic under test is entirely in gate.c. This file only translates between
the JSON protocol and the C function's arguments.
"""
import ctypes
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
DECISION = {"allow": 0, "deny": 1, "ask": 2}
APPROVAL = {None: 0, "granted": 1, "rejected": 2}

with tempfile.TemporaryDirectory() as tmp:
    lib_path = os.path.join(tmp, "libgate.so")
    subprocess.run(["cc", "-shared", "-fPIC", "-O1", "-o", lib_path, os.path.join(HERE, "gate.c")], check=True)
    lib = ctypes.CDLL(lib_path)
    lib.gate_runs.restype = ctypes.c_bool
    lib.gate_runs.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_bool,
                              ctypes.POINTER(ctypes.c_bool), ctypes.c_size_t]
    for line in sys.stdin:
        case = json.loads(line)
        i = case["input"]
        guards = (ctypes.c_bool * len(i["guards"]))(*i["guards"])
        ran = lib.gate_runs(DECISION[i["decision"]], APPROVAL[i["approval"]], i["hasAgent"], guards, len(i["guards"]))
        print(json.dumps({"id": case["id"], "output": {"runs": bool(ran)}}))
