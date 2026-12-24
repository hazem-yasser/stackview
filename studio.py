"""stackview studio: the app. It runs a small server on this computer only and shows the
tool as a window, so nothing has to be typed in a terminal.

    python3 studio.py              open in the browser
    python3 studio.py file.gds     open with a layout
The Mac app (macapp/) starts it with --app and shows it in its own window.
"""
from __future__ import annotations

import argparse
import base64
import json
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import analysis
import devicelab
import itf2stack
import stackview as sv

HERE = Path(__file__).resolve().parent
PAGE = HERE / "studio.html"
EXAMPLES = {"SKY130 divide-by-4 (standard cells)": HERE / "examples/sky130/div4_sky130.gds"}
for _p in sorted((HERE / "examples/sky130_div2").glob("*/*.gds")):
    EXAMPLES[f"SKY130 divide-by-2, full custom ({_p.parent.name})"] = _p
HIDE_AT_START = {"PSUB", "PSUB_BULK", "STI", "OXIDE"}
MAX_UPLOAD = 300 * 1024 * 1024


def is_private(path: Path) -> bool:
    return path.name.startswith("private")


class Studio:
    def __init__(self, exports: Path | None = None):
        self.tmp = Path(tempfile.mkdtemp(prefix="stackview_"))
        self.exports = exports or Path.home() / "Downloads" / "stackview"
        self.docs: dict[str, dict] = {}
        self.lock = threading.Lock()

    # ---- opening
    def stacks(self) -> list[dict]:
        out = []
        for p in sorted(sv.STACK_DIR.glob("*.json")):
            try:
                out.append({"file": p.name, "name": sv.load_stack(p).name, "private": is_private(p)})
            except (KeyError, ValueError):
                continue                       # a map file for itf2stack, not a stack
        return out

    def stack_path(self, name: str | None, gds: Path) -> Path:
        if name:
            p = sv.STACK_DIR / Path(name).name
            if not p.is_file():
                raise ValueError(f"no stack called {name}")
            return p
        return sv.auto_stack(gds)[0]

    def cells(self, gds: Path) -> list[str]:
        import gdstk
        return sorted(c.name for c in gdstk.read_gds(str(gds)).cells)

    def open(self, gds: Path, title: str, stack=None, cell=None, extra=None, spath: Path | None = None) -> dict:
        t0 = time.time()
        spath = spath or self.stack_path(stack, gds)
        st = sv.load_stack(spath)
        hide = HIDE_AT_START & set(st.by_name())
        model = sv.build_model(gds, st, cell or None, hide=hide)
        if not model.meshes:
            raise ValueError("this stack does not know any layer of the file; choose another stack")
        key = secrets.token_hex(6)
        html = sv.write_html(model, self.tmp / key)[0]
        res = json.loads(spath.read_text(encoding="utf-8")).get("resist", {})
        self.docs[key] = {"gds": gds, "title": title, "stack": st, "spath": spath, "cell": model.cell,
                          "model": model, "hide": hide, "html": html}
        for old in list(self.docs)[:-6]:       # keep the last few open
            self.docs.pop(old)["html"].unlink(missing_ok=True)
        r = model.report
        return {"id": key, "title": title, "cell": model.cell, "cells": self.cells(gds), "stack": spath.name,
                "private": is_private(spath), "unknown": r["unknown"], "seconds": round(time.time() - t0, 2),
                "bbox": r["bbox_um"], "devices": analysis.devices(model, st), "layers": analysis.layer_table(model, st),
                "nets": analysis.net_table(model, st), "resist": res,
                "wires": [l.name for l in st.layers if l.kind in ("metal", "poly") and model.geo["shapes"].get(l.name)],
                "vias": [l.name for l in st.layers if l.is_via and model.geo["shapes"].get(l.name)], **(extra or {})}

    def doc(self, key: str) -> dict:
        if key not in self.docs:
            raise ValueError("this layout is not open any more; open it again")
        return self.docs[key]

    # ---- real heights from an ITF file
    def itf(self, key: str, text: str, name: str, chosen: dict | None) -> dict:
        """Without `chosen`: what the file holds. With it: write a private stack and open the layout with it."""
        d = self.doc(key)
        base = json.loads(d["spath"].read_text(encoding="utf-8"))
        used = {n for n, shapes in d["model"].geo["shapes"].items() if shapes}
        info = itf2stack.read_itf(text, base, used)
        if chosen is None:
            return info
        stem = re.sub(r"[^\w\-]+", "_", Path(name).stem)[:60] or "itf"
        stack = itf2stack.apply_itf(text, base, chosen, used, f"{stem}, from ITF")
        p, i = sv.STACK_DIR / f"private_app_{stem}.json", 2
        while p.exists() and not json.loads(p.read_text(encoding="utf-8")).get("from_app"):
            p, i = sv.STACK_DIR / f"private_app_{stem}_{i}.json", i + 1
        new = p.with_suffix(".new")
        new.write_text(json.dumps(stack, indent=1), encoding="utf-8")
        try:
            sv.load_stack(new)                 # check it before it replaces an older one
            new.replace(p)
        finally:
            new.unlink(missing_ok=True)
        return self.open(d["gds"], d["title"], p.name, d["cell"], extra={"stacks": self.stacks()})

    # ---- actions
    def save(self, name: str, data: bytes) -> Path:
        self.exports.mkdir(parents=True, exist_ok=True)
        name = re.sub(r"[^\w.\- ]+", "_", Path(name).name) or "file"
        p, i = self.exports / name, 2
        while p.exists():                      # never write over an older export
            p = self.exports / f"{Path(name).stem}_{i}{Path(name).suffix}"
            i += 1
        p.write_bytes(data)
        return p

    def export(self, key: str, fmt: str, neutral: bool) -> Path:
        d = self.doc(key)
        if fmt == "gds":
            return self.save(f"{d['cell']}.gds", d["gds"].read_bytes())
        if fmt not in ("html", "glb", "stl", "png"):
            raise ValueError("unknown format")
        model = d["model"]
        if neutral:
            model = sv.build_model(d["gds"], analysis.neutral(d["stack"]), d["cell"], hide=d["hide"])
        out = sv.WRITERS[fmt](model, self.tmp / f"export_{secrets.token_hex(4)}")[0]
        p = self.save(f"{d['cell']}_3D{out.suffix}", out.read_bytes())
        out.unlink()
        return p


def make_handler(app: Studio, token: str):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def reply(self, code: int, body: bytes, ctype: str):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def js(self, obj, code=200):
            self.reply(code, json.dumps(obj).encode(), "application/json")

        def allowed(self) -> list[str] | None:
            """Only this computer, and only pages that know the secret in the address."""
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
            parts = urlparse(self.path).path.strip("/").split("/")
            if host not in ("127.0.0.1", "localhost") or not secrets.compare_digest(parts[0], token):
                return None
            return parts[1:]

        def do_GET(self):
            parts = self.allowed()
            if parts is None:
                return self.reply(403, b"forbidden", "text/plain")
            if not parts:
                return self.reply(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            if parts[0] == "view" and len(parts) == 2 and parts[1] in app.docs:
                return self.reply(200, app.docs[parts[1]]["html"].read_bytes(), "text/html; charset=utf-8")
            if parts == ["start"]:
                lab = {k: {"title": v["title"], "params": v["params"], "notes": v["notes"]}
                       for k, v in devicelab.LAB.items()}
                return self.js({"stacks": app.stacks(), "examples": list(EXAMPLES), "lab": lab,
                                "exports": str(app.exports).replace(str(Path.home()), "~")})
            self.reply(404, b"not found", "text/plain")

        def do_POST(self):
            parts = self.allowed()
            size = int(self.headers.get("Content-Length") or 0)
            if parts is None or size > MAX_UPLOAD:
                self.close_connection = True
                return self.reply(403, b"forbidden", "text/plain")
            body = self.rfile.read(size)
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            try:
                with app.lock:
                    self.js(self.act(parts[0] if parts else "", q, body))
            except (ValueError, SystemExit, KeyError, OSError, RuntimeError) as e:
                self.js({"error": str(e) or type(e).__name__}, 400)
            except Exception as e:             # noqa: BLE001  show it in the window, keep running
                traceback.print_exc()
                self.js({"error": f"{type(e).__name__}: {e}"}, 500)

        def upload(self, name: str, body: bytes) -> Path:
            if len(body) < 8 or body[2:4] != b"\x00\x02":
                raise ValueError(f"{name} is not a GDS file")
            p = app.tmp / f"{secrets.token_hex(4)}.gds"
            p.write_bytes(body)
            return p

        def act(self, what: str, q: dict, body: bytes) -> dict:
            if what == "open":
                name = Path(q.get("name", "layout.gds")).name
                return app.open(self.upload(name, body), name, q.get("stack"), q.get("cell"))
            j = json.loads(body or b"{}")
            if what == "path":
                p = Path(j["path"]).expanduser()
                if p.suffix.lower() not in (".gds", ".gds2", ".gdsii"):
                    raise ValueError("open a .gds file")
                return app.open(p, p.name)
            if what == "example":
                return app.open(EXAMPLES[j["name"]], j["name"])
            if what == "reopen":
                d = app.doc(j["id"])
                return app.open(d["gds"], d["title"], j.get("stack"), j.get("cell"))
            if what == "itf":
                return app.itf(j["id"], str(j["text"]), str(j.get("name", "itf")), j.get("map"))
            if what == "device":
                if j["device"] not in devicelab.LAB:
                    raise ValueError("unknown device")
                p = app.tmp / f"device_{secrets.token_hex(4)}.gds"
                params, facts = devicelab.build(j["device"], j.get("params", {}), p)
                return app.open(p, devicelab.LAB[j["device"]]["title"], spath=sv.STACK_DIR / "teaching.json",
                                extra={"facts": facts, "params": params})
            if what == "resistance":
                d = app.doc(j["id"])
                num = lambda m: {k: float(v) for k, v in m.items() if float(v) > 0}
                a, b = ((p["layer"], float(p["x"]), float(p["y"])) for p in (j["a"], j["b"]))
                return analysis.resistance(d["model"], d["stack"], a, b, num(j["sheet"]), num(j["via"]))
            if what == "compare":
                d = app.doc(j["id"])
                other = self.upload(j["name"], base64.b64decode(j["data"]))
                try:
                    names = app.cells(other)
                    r = analysis.compare(other, d["gds"], d["cell"] if d["cell"] in names else None, d["cell"])
                    known = {f"{g[0]};{g[1]}": l.name for l in d["stack"].layers if l.gds for g in (l.gds, *l.also_gds)}
                    for row in r["layers"]:
                        row["name"] = known.get(row["gds"], "")
                    return r
                finally:
                    other.unlink()
            if what == "export":
                return {"path": str(app.export(j["id"], j["format"], bool(j.get("neutral"))))}
            if what == "save":
                head, data = j["url"].split(",", 1)
                if head != "data:image/png;base64":
                    raise ValueError("only PNG pictures")
                return {"path": str(app.save(j["name"], base64.b64decode(data)))}
            if what == "reveal":
                p = Path(j["path"]).resolve()
                if app.exports.resolve() not in p.parents:
                    raise ValueError("not an export")
                cmd = {"darwin": ["open", "-R", str(p)], "win32": ["explorer", "/select,", str(p)]}
                subprocess.run(cmd.get(sys.platform, ["xdg-open", str(p.parent)]), check=False)
                return {}
            raise ValueError("unknown request")
    return Handler


def serve(port: int = 0, exports: Path | None = None):
    token = secrets.token_urlsafe(18)
    app = Studio(exports)
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(app, token))
    srv.daemon_threads = True
    return srv, app, f"http://127.0.0.1:{srv.server_address[1]}/{token}/"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="stackview studio")
    ap.add_argument("gds", nargs="?", type=Path)
    ap.add_argument("--app", action="store_true", help="print the address and stop when the parent closes stdin")
    ap.add_argument("--no-open", action="store_true", help="do not open the browser")
    a = ap.parse_args(argv)
    srv, app, url = serve()
    print(url, flush=True)
    if a.app:
        def watch():                           # the window closed: stop too
            sys.stdin.read()
            srv.shutdown()
        threading.Thread(target=watch, daemon=True).start()
    elif not a.no_open:
        import urllib.parse
        webbrowser.open(url + ("#" + urllib.parse.quote(str(a.gds.resolve())) if a.gds else ""))
        print("Leave this running while you use the page. Ctrl+C stops it.")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        import shutil
        shutil.rmtree(app.tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
