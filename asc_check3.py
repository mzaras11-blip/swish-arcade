#!/usr/bin/env python3
"""READ-ONLY ASC review check v2 for SWISH ARCADE (app 6834987638).

CLI-only (codemagic-cli-tools `app-store-connect`, auth via the
swish-asc-key integration env). Every command invoked is a list/get/help
read. Writes asc-check2.json. The submission under inspection is
ba1de2b9-9b2c-4011-92fb-ba921fe759e9 (state UNRESOLVED_ISSUES per v1 run).
"""
import json, re, subprocess, sys

APP_ID = "6834987638"
RS_ID = "ba1de2b9-9b2c-4011-92fb-ba921fe759e9"
OUT = {"app": APP_ID, "review_submission": RS_ID, "helps": {}, "calls": {}}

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
                "stdout_tail": out[-2500:] if data is None else None,
                "stderr_tail": err[-800:] if p.returncode != 0 else ""}
    except Exception as e:
        return {"rc": -1, "error": type(e).__name__ + ": " + str(e)[:200]}

def call(label, args, json_out=True):
    r = run(args, json_out=json_out)
    OUT["calls"][label] = r
    print("CALL", label, "rc=", r["rc"], flush=True)
    return r

# ---- help maps (text) ----
for label, args in [
    ("root", ["--help"]),
    ("apps", ["apps", "--help"]),
    ("app_store_versions", ["app-store-versions", "--help"]),
    ("review_submissions", ["review-submissions", "--help"]),
    ("in_app_purchases", ["in-app-purchases", "--help"]),
]:
    r = run(args, json_out=False)
    txt = (r.get("stdout_tail") or "")
    OUT["helps"][label] = {"rc": r["rc"], "text": txt[-6000:]}

# ---- the submission and its items ----
call("rs_get", ["review-submissions", "get", RS_ID])
items = call("rs_items", ["review-submissions", "items", RS_ID])
call("rs_list_again", ["apps", "list-review-submissions", APP_ID])

# ---- version state: candidate list shapes, then get by id ----
call("versions_via_apps", ["apps", "app-store-versions", APP_ID])
call("versions_list_app_id", ["app-store-versions", "list", "--app-id", APP_ID])

# ---- IAPs: candidate list shapes ----
call("iaps_list_app_id", ["in-app-purchases", "list", "--app-id", APP_ID])
call("iaps_via_apps", ["apps", "in-app-purchases", APP_ID])

# ---- follow the items: get whatever resources they reference ----
uuid_re = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
seen = {RS_ID}
item_ids = set()
items_data = items.get("data")
if isinstance(items_data, list):
    for it in items_data:
        if isinstance(it, dict) and it.get("id"):
            item_ids.add(it["id"])
seen |= item_ids
refs = []
if items_data is not None:
    for u in uuid_re.findall(json.dumps(items_data)):
        if u not in seen and u not in refs:
            refs.append(u)
OUT["referenced_ids_from_items"] = refs
for u in refs[:6]:
    call("version_get_%s" % u[:8], ["app-store-versions", "get", u])
    call("iap_get_%s" % u[:8], ["in-app-purchases", "get", u])

json.dump(OUT, open("asc-check2.json", "w"), indent=2)
print("DONE")
