#!/usr/bin/env python3
"""Read-only sync: Tencent Docs (public) -> data.json for the heatmap page.
Never calls any write API. Only GET on the public opendoc endpoint."""
import base64, json, os, sys, time, urllib.request, zlib

DOC_ID = "DWkt0aWRxWVVBbG1m"
TAB = "000001"
DOC_URL = "https://docs.qq.com/sheet/DWkt0aWRxWVVBbG1m?tab=000001"
API = f"https://docs.qq.com/dop-api/opendoc?tab={TAB}&id={DOC_ID}&outformat=1&normal=1"
XOR_KEY = b"njtc-wai24-2-heatmap-2026"

def rv(b, i):
    x = 0; s = 0
    while True:
        c = b[i]; i += 1; x |= (c & 0x7f) << s; s += 7
        if not c & 0x80:
            return x, i

def pbuf(b):
    i = 0; out = []
    while i < len(b):
        key, i = rv(b, i); f = key >> 3; w = key & 7
        if w == 0:
            v, i = rv(b, i); out.append((f, w, v))
        elif w == 2:
            l, i = rv(b, i); v = b[i:i + l]; i += l; out.append((f, w, v))
        elif w == 1:
            v = b[i:i + 8]; i += 8; out.append((f, w, v))
        elif w == 5:
            v = b[i:i + 4]; i += 4; out.append((f, w, v))
        else:
            raise ValueError("bad wire type %d" % w)
    return out

def decode_cells(sheet_blob):
    """Parse the zlib-protobuf sheet block -> 2D string grid."""
    raw = zlib.decompress(base64.b64decode(sheet_blob))
    top = pbuf(raw)
    f19 = pbuf(pbuf(pbuf(top[0][2])[6][2])[1][2])
    strings = []
    for f, w, v in f19:
        if f == 5:
            for ff, ww, vv in pbuf(v):
                ps = pbuf(vv)
                if ps and ps[0][1] == 2:
                    strings.append(ps[0][2].decode("utf-8", "replace"))
    grid = {}; maxr = maxc = 0
    for f, w, v in f19:
        if f != 6:
            continue
        d = {ff: vv for ff, ww, vv in pbuf(v)}
        row = d.get(1, 0); col = d.get(2, 0); val = d.get(3, b"")
        vd = {ff: vv for ff, ww, vv in pbuf(val)} if val else {}
        typ = vd.get(1); txt = ""
        if typ == 4 and vd.get(2):
            ps = pbuf(vd[2])
            if ps:
                idx = ps[0][2]
                if 0 <= idx < len(strings):
                    txt = strings[idx]
        elif typ == 2 and vd.get(2):
            inner = pbuf(vd[2])
            if inner:
                txt = str(inner[0][2])
        if txt != "":
            grid[(row, col)] = txt
            maxr = max(maxr, row); maxc = max(maxc, col)
    out = []
    for r in range(maxr + 1):
        out.append([grid.get((r, c), "") for c in range(maxc + 1)])
    return out, (maxr + 1, maxc + 1)

def fetch():
    req = urllib.request.Request(API, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
        "Referer": DOC_URL,
        "Accept": "application/json, text/plain, */*",
    })
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))

def xor_b64(s: str) -> str:
    b = s.encode("utf-8")
    x = bytes(b[i] ^ XOR_KEY[i % len(XOR_KEY)] for i in range(len(b)))
    return base64.b64encode(x).decode("ascii")

def main():
    out_path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "data.json")
    last_err = None
    for attempt in range(3):
        try:
            j = fetch()
            cv = j["clientVars"]; cc = cv["collab_client_vars"]
            t0 = cc["initialAttributedText"]["text"][0]
            sheet = t0["related_sheet"] if isinstance(t0, dict) else json.loads(t0)["related_sheet"]
            grid, dims = decode_cells(sheet)
            rows = []
            for r in grid:
                if not r or not r[0].strip():
                    continue
                if r[0].strip() in ("学校",) or r[0].startswith("2024级"):
                    continue
                names = []
                for c in r[2:]:
                    c = c.strip()
                    if c and not c.startswith("姓名"):
                        names.append(c)
                rows.append({"school": r[0].strip(), "names": names})
            rows = [x for x in rows if x["school"]]
            payload = {
                "v": 1,
                "updated_at": int(time.time() * 1000),
                "updated_at_text": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
                "rev": cc.get("rev"),
                "save_time": cc.get("lastSaveTimestamp") or "",
                "school_count": len(rows),
                "total_picks": sum(len(x["names"]) for x in rows),
                "enc": xor_b64(json.dumps({"rows": rows}, ensure_ascii=False)),
            }
            with open(out_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=1)
            print("OK", payload["updated_at_text"], "rev", payload["rev"], "schools", payload["school_count"], "picks", payload["total_picks"])
            return
        except Exception as e:
            last_err = e
            time.sleep(2 + attempt * 2)
    print("FAIL", repr(last_err)); sys.exit(1)

if __name__ == "__main__":
    main()
