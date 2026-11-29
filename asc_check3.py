#!/usr/bin/env python3
"""READ-ONLY ASC review check v3 for SWISH ARCADE (app 6834987638).

Resolves the two review-submission items to their resources, reads the
version detail, and records the ASC API *identifiers* (issuer ID + key
ID -- identifiers, not key material; no private key, no token) so the
companion local check can mint a JWT with the owner's local .p8 for the
endpoints the CLI does not cover (IAP states, Resolution Center probe).
GET/list/help commands only. Writes asc-check3.json.
"""
import json, os, re, subprocess

APP_ID = "6834987638"
VERSION_ID = "645c1120-f01a-4476-a1e5-1af97bf3cba0"
ITEM_A = "YmExZGUyYjktOWIyYy00MDExLTkyZmItYmE5MjFmZTc1OWU5fDE3fDJmYTEyZjViLTJmNmMtNDU2ZC1iYzMzLTZhZDQ3YzdhZWM0NQ"
ITEM_B = "YmExZGUyYjktOWIyYy00MDExLTkyZmItYmE5MjFmZTc1OWU5fDZ8ODk1MzE2MDU1"
OUT = {"app": APP_ID, "calls": {}, "helps": {}}

def run(args, json_out=True, timeout=180):
    cmd = ["app-store-connect"] + args + (["--json"] if json_out else [])
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        out = re.sub(r"\x1b\[[0-9;]*m", "", p.stdout or "")
        err = re.sub(r"\x1b\[[0-9;]*m", "", p.stderr or "")
        data = None
        if json_out:
            starts = [i for i in (out.find("{"), out.find("[")) if i >= 0]
            if starts:
                try:
                    data = json.loads(out[min(starts):])
                except Exception:
                    data = None
        return {"rc": p.returncode, "data": data,
                "stdout_tail": out[-3000:] if data is None else None,
                "stderr_tail": err[-800:] if p.returncode != 0 else ""}
    except Exception as e:
        return {"rc": -1, "error": type(e).__name__ + ": " + str(e)[:200]}

def call(label, args, json_out=True):
    r = run(args, json_out=json_out)
    OUT["calls"][label] = r
    print("CALL", label, "rc=", r["rc"], flush=True)
    return r

r = run(["review-submission-items", "--help"], json_out=False)
OUT["helps"]["review_submission_items"] = {"rc": r["rc"], "text": (r.get("stdout_tail") or "")[-4000:]}

call("item_a_get", ["review-submission-items", "get", ITEM_A])
call("item_b_get", ["review-submission-items", "get", ITEM_B])
call("version_get", ["app-store-versions", "get", VERSION_ID])
call("app_get", ["apps", "get", APP_ID])

OUT["asc_identifiers"] = {
    "issuer_id": os.environ.get("APP_STORE_CONNECT_ISSUER_ID"),
    "key_id": os.environ.get("APP_STORE_CONNECT_KEY_IDENTIFIER"),
}
json.dump(OUT, open("asc-check3.json", "w"), indent=2)
print("DONE")
