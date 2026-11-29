#!/usr/bin/env python3
"""READ-ONLY App Store Connect review check for SWISH ARCADE.

App ID 6834987638 (bundle com.swishgame.arcade). GET requests ONLY --
no PATCH/POST/DELETE to Apple anywhere in this script. Purpose: read the
current version state, the review submission + item states, the Remove
Ads IAP state, and probe the Resolution Center API surface for the
reviewer's message after Apple's 2026-11-29 "issue with your submission"
email (legacy submission ba1de2b9-9b2c-4011-92fb-ba921fe759e9).

Writes asc-check.json. Never prints the API key or any token.
Token route mirrors asc_diag.py (proven 2026-11-29): locate the
codemagic-cli-tools site-packages, mint the JWT through the library
itself using the APP_STORE_CONNECT_* env vars the swish-asc-key
integration injects.
"""
import glob, importlib, inspect, json, os, re, shutil, subprocess, sys, traceback
import urllib.request, urllib.error, urllib.parse

APP_ID = "6834987638"
LEGACY_SUBMISSION_ID = "ba1de2b9-9b2c-4011-92fb-ba921fe759e9"
BASE = "https://api.appstoreconnect.apple.com"
OUT = {"app": APP_ID, "queries": {}, "cli": {}, "errors": []}

# ---------------- CLI cross-checks (read-only subcommands) ----------------
def run_cli(label, args, timeout=180):
    try:
        p = subprocess.run(["app-store-connect"] + args,
                           capture_output=True, text=True, timeout=timeout)
        out = re.sub(r"\x1b\[[0-9;]*m", "", p.stdout or "")
        err = re.sub(r"\x1b\[[0-9;]*m", "", p.stderr or "")
        data = None
        starts = [i for i in (out.find("{"), out.find("[")) if i >= 0]
        if starts:
            try:
                data = json.loads(out[min(starts):])
            except Exception:
                data = None
        OUT["cli"][label] = {"rc": p.returncode, "data": data,
                             "stdout_tail": None if data is not None else out[-1200:],
                             "stderr_tail": err[-600:] if p.returncode != 0 else ""}
    except Exception as e:
        OUT["cli"][label] = {"rc": -1, "error": type(e).__name__ + ": " + str(e)[:200]}

run_cli("list_review_submissions", ["apps", "list-review-submissions", APP_ID, "--json"])
run_cli("builds_list", ["builds", "list", "--app-id", APP_ID, "--json"])

# ---------------- Token via the codemagic library ----------------
def locate_cli_site_packages():
    cli = shutil.which("app-store-connect")
    if cli:
        bindir = os.path.dirname(os.path.realpath(cli))
        for pat in (os.path.join(bindir, "..", "lib", "python*", "site-packages"),
                    os.path.join(bindir, "..", "lib", "python*", "dist-packages"),
                    os.path.join(bindir, "..", "..", "lib", "python*", "site-packages")):
            for cand in glob.glob(pat):
                if os.path.isdir(os.path.join(cand, "codemagic")):
                    return cand
        for root in (os.path.expanduser("~/.local/pipx/venvs"), "/opt", "/usr/local"):
            for cand in glob.glob(os.path.join(root, "**", "site-packages"), recursive=True)[:20]:
                if os.path.isdir(os.path.join(cand, "codemagic")):
                    return cand
    return None

def try_library_token():
    notes = []
    sp = locate_cli_site_packages()
    if sp and sp not in sys.path:
        sys.path.insert(0, sp)
        importlib.invalidate_caches()
    key_id = os.environ.get("APP_STORE_CONNECT_KEY_IDENTIFIER", "")
    issuer = os.environ.get("APP_STORE_CONNECT_ISSUER_ID", "")
    priv = os.environ.get("APP_STORE_CONNECT_PRIVATE_KEY", "")
    notes.append("env lens: key_id=%d issuer=%d priv=%d" % (len(key_id), len(issuer), len(priv)))

    def sget(obj, name):
        try:
            return getattr(obj, name, None)
        except Exception:
            return None

    def sig_params(cls):
        try:
            return [p for p in inspect.signature(cls.__init__).parameters if p != "self"]
        except Exception:
            return []

    def build_kwargs(params):
        kw = {}
        for p in params:
            lp = p.lower()
            if "key_identifier" in lp or lp in ("kid", "key_id"):
                kw[p] = key_id
            elif "issuer" in lp:
                kw[p] = issuer
            elif "private" in lp or lp == "key":
                kw[p] = priv
        return kw

    def extract_token(val):
        if isinstance(val, str) and val.count(".") == 2:
            return val
        if isinstance(val, dict):
            for v in val.values():
                if isinstance(v, str) and v.startswith("Bearer "):
                    t = v[len("Bearer "):]
                    if t.count(".") == 2:
                        return t
                if isinstance(val, str) and v.count(".") == 2:
                    return v
        return None

    api_key_obj = None
    try:
        td = importlib.import_module("codemagic.apple.app_store_connect.type_declarations")
        for name in [n for n in dir(td) if "Key" in n]:
            cls = sget(td, name)
            if not isinstance(cls, type):
                continue
            params = sig_params(cls)
            kw = build_kwargs(params)
            try:
                api_key_obj = cls(**kw) if kw else cls(key_id, issuer, priv)
                notes.append(name + ": constructed")
                break
            except Exception as e:
                notes.append(name + ": construct " + type(e).__name__)
    except Exception as e:
        notes.append("type_declarations: " + type(e).__name__)

    try:
        mod = importlib.import_module("codemagic.apple.app_store_connect.api_client")
        cls = sget(mod, "AppStoreConnectApiClient")
        params = sig_params(cls)
        attempts = []
        if api_key_obj is not None:
            attempts.append(lambda: cls(api_key_obj))
        kw = build_kwargs(params)
        if kw:
            attempts.append(lambda: cls(**kw))
        attempts.append(lambda: cls(key_id, issuer, priv))
        client = None
        for ctor in attempts:
            try:
                client = ctor()
                break
            except Exception as e:
                notes.append("ApiClient ctor: " + type(e).__name__)
        if client is not None:
            fn = sget(client, "generate_auth_headers")
            if callable(fn):
                try:
                    tok = extract_token(fn())
                except Exception as e:
                    notes.append("generate_auth_headers: " + type(e).__name__)
                    tok = None
                if tok:
                    OUT["token_route"] = "library:ApiClient.generate_auth_headers"
                    OUT["library_notes"] = notes
                    return tok
            jm = sget(client, "_jwt_manager") or sget(client, "jwt_manager")
            holders = [("client", client)] + ([("jwt_manager", jm)] if jm is not None else [])
            for hname, h in holders:
                for meth in ("generate_token", "create_token", "get_token", "token", "jwt", "get_jwt", "encode"):
                    val = sget(h, meth)
                    if callable(val):
                        try:
                            val = val()
                        except Exception as e:
                            notes.append("%s.%s call: %s" % (hname, meth, type(e).__name__))
                            val = None
                    tok = extract_token(val)
                    if tok:
                        OUT["token_route"] = "library:ApiClient.%s.%s" % (hname, meth)
                        OUT["library_notes"] = notes
                        return tok
    except Exception as e:
        notes.append("api_client module: " + type(e).__name__)

    try:
        mod = importlib.import_module("codemagic.apple.app_store_connect.json_web_token_manager")
        for name in [n for n in dir(mod) if isinstance(sget(mod, n), type)]:
            cls = sget(mod, name)
            params = sig_params(cls)
            obj = None
            ctors = []
            if api_key_obj is not None:
                ctors.append(lambda: cls(api_key_obj))
            kw = build_kwargs(params)
            if kw:
                ctors.append(lambda: cls(**kw))
            ctors.append(lambda: cls(key_id, issuer, priv))
            for ctor in ctors:
                try:
                    obj = ctor()
                    break
                except Exception as e:
                    notes.append(name + " ctor: " + type(e).__name__)
            if obj is None:
                continue
            for meth in ("generate_token", "create_token", "get_token", "token", "jwt", "get_jwt", "encode", "generate"):
                val = sget(obj, meth)
                if callable(val):
                    try:
                        val = val()
                    except Exception as e:
                        notes.append("%s.%s call: %s" % (name, meth, type(e).__name__))
                        val = None
                tok = extract_token(val)
                if tok:
                    OUT["token_route"] = "library:%s.%s" % (name, meth)
                    OUT["library_notes"] = notes
                    return tok
    except Exception as e:
        notes.append("jwt module: " + type(e).__name__)

    OUT["library_notes"] = notes
    return None

try:
    TOKEN = try_library_token()
except Exception:
    OUT["errors"].append("library token route crashed:\n" + traceback.format_exc()[-800:])
    TOKEN = None

# ---------------- Raw GET helper ----------------
def get(path):
    r = urllib.request.Request(BASE + path, method="GET",
                               headers={"Authorization": "Bearer " + TOKEN,
                                        "Accept": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=60) as resp:
            txt = resp.read().decode()
            return resp.status, (json.loads(txt) if txt else {})
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode())
        except Exception:
            return e.code, {}
    except Exception as e:
        return -1, {"error": type(e).__name__ + ": " + str(e)[:200]}

def q(name, path):
    st, body = get(path)
    s = json.dumps(body)
    if len(s) > 90000:
        body = {"_truncated": True, "_raw_head": s[:90000]}
    OUT["queries"][name] = {"status": st, "path": path, "body": body}
    return st, body

def qs(params):
    return "?" + urllib.parse.urlencode(params)

if TOKEN:
    q("app", "/v1/apps/%s%s" % (APP_ID, qs({"fields[apps]": "name,bundleId,sku,primaryLocale"})))

    st, versions = q("app_store_versions",
                     "/v1/apps/%s/appStoreVersions%s" % (APP_ID, qs({"limit": "50"})))
    version_id = None
    if st == 200:
        for v in versions.get("data", []):
            a = v.get("attributes", {})
            if a.get("versionString") == "1.0" and a.get("platform") == "IOS":
                version_id = v.get("id")
        OUT["version_1_0_id"] = version_id
    if version_id:
        q("version_detail", "/v1/appStoreVersions/%s%s" % (version_id, qs({"include": "build,appStoreReviewDetail"})))
        q("review_detail", "/v1/appStoreVersions/%s/appStoreReviewDetail" % version_id)

    st, subs = q("review_submissions",
                 "/v1/reviewSubmissions" + qs({"filter[app]": APP_ID, "filter[platform]": "IOS", "limit": "50"}))
    sub_ids = []
    if st == 200:
        sub_ids = [s.get("id") for s in subs.get("data", []) if s.get("id")]
    OUT["review_submission_ids"] = sub_ids
    for sid in sub_ids[:6]:
        q("submission_items_filter_%s" % sid[:8],
          "/v1/reviewSubmissionItems" + qs({"filter[reviewSubmission]": sid, "limit": "50"}))
        q("submission_items_rel_%s" % sid[:8],
          "/v1/reviewSubmissions/%s/items%s" % (sid, qs({"limit": "50"})))

    q("legacy_submission", "/v1/appStoreVersionSubmissions/%s" % LEGACY_SUBMISSION_ID)

    q("iaps_v2", "/v1/apps/%s/inAppPurchasesV2%s" % (APP_ID, qs({"limit": "50"})))
    q("iaps_v1", "/v1/apps/%s/inAppPurchases%s" % (APP_ID, qs({"limit": "50"})))

    # Resolution Center probes (existence unknown; record status + body either way)
    q("rc_threads_via_app", "/v1/apps/%s/resolutionCenterThreads%s" % (APP_ID, qs({"limit": "50"})))
    st, rct = q("rc_threads_filter",
                "/v1/resolutionCenterThreads" + qs({"filter[app]": APP_ID, "limit": "50"}))
    thread_ids = []
    for src in (OUT["queries"].get("rc_threads_via_app", {}), OUT["queries"].get("rc_threads_filter", {})):
        body = src.get("body") or {}
        for t in body.get("data", []) if isinstance(body, dict) else []:
            if t.get("id"):
                thread_ids.append(t["id"])
    OUT["rc_thread_ids"] = thread_ids
    for tid in thread_ids[:4]:
        q("rc_messages_%s" % tid[:8],
          "/v1/resolutionCenterThreads/%s/resolutionCenterMessages%s" % (tid, qs({"limit": "50"})))
else:
    OUT["errors"].append("no token minted; raw API queries skipped")

json.dump(OUT, open("asc-check.json", "w"), indent=2)
print("DONE token_route=", OUT.get("token_route"), "errors=", len(OUT["errors"]))
