"""stackview studio: the app. It runs a small server on this computer only and shows the
tool as a window, so nothing has to be typed in a terminal.

    python3 studio.py              open in the browser
    python3 studio.py file.gds     open with a layout
The Mac app (macapp/) starts it with --app and shows it in its own window.
"""
from __future__ import annotations

import argparse
import base64
import gc
import json
import re
import secrets
import shutil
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

import numpy as np

import analysis
import devicelab
import itf2stack
import stackview as sv
from window import Cancelled, Layout, shape_limit

HERE = Path(__file__).resolve().parent
PAGE = HERE / "studio.html"
EXAMPLES = {"SKY130 divide-by-4 (standard cells)": HERE / "examples/sky130/div4_sky130.gds"}
for _p in sorted((HERE / "examples/sky130_div2").glob("*/*.gds")):
    EXAMPLES[f"SKY130 divide-by-2, full custom ({_p.parent.name})"] = _p
HIDE_AT_START = {"PSUB", "PSUB_BULK", "STI", "OXIDE"}
MAX_UPLOAD = 4 * 1024 ** 3          # a layout file: it goes straight to the disk
MAX_BODY = 300 * 1024 * 1024       # any other request: it is held in memory
DIRECT = 100_000                   # more flat shapes than this: show the map first
KEEP_SHAPES = 400_000              # 3D models kept open, counted in shapes (and at most 6)
SPEED = 80_000                     # time estimate = shapes ** 1.15 / speed (measured); every build corrects it
PNG_TRIANGLES = 60_000             # matplotlib needs minutes above this, and cannot be stopped


def layout_name(name: str) -> bool:
    return name.lower().endswith((".gds", ".gds2", ".gdsii", ".gz"))


def is_private(path: Path) -> bool:
    return path.name.startswith("private")


class Studio:
    def __init__(self, exports: Path | None = None):
        self.tmp = Path(tempfile.mkdtemp(prefix="stackview_"))
        self.exports = exports or Path.home() / "Downloads" / "stackview"
        self.docs: dict[str, dict] = {}
        self.lock = threading.Lock()
        self.step = ""                         # what the app is doing now, for the window
        self.stop = threading.Event()
        self.speed = SPEED
        self.current: Layout | None = None     # one open file at a time
        self.uploads: set[Path] = set()

    # ---- progress, cancel, and the one open file
    def tick(self, step: str | None):
        if self.stop.is_set():
            raise Cancelled("cancelled")
        if step:
            self.step = step

    def layout(self, gds: Path) -> Layout:
        c = self.current
        if c is None or c.path != Path(gds) or not c.fresh():
            c = self.current = None            # let go of the old file before the new one is read
            gc.collect()
            self.step = "Reading the file"
            if Path(gds).stat().st_size > 20e6:
                time.sleep(0.6)                # reading blocks the app: let the window show this step first
            self.current = Layout(gds, self.tick)
        return self.current

    def limit_text(self, n: int) -> str:
        return f"{n:,} shapes do not fit in memory as a 3D model (the limit here is {shape_limit():,}). Choose a smaller window."

    # ---- opening
    def stacks(self) -> list[dict]:
        out = []
        for p in sorted(sv.STACK_DIR.glob("*.json")):
            try:
                out.append({"file": p.name, "name": sv.load_stack(p).name, "private": is_private(p)})
            except (KeyError, ValueError):
                continue                       # a map file for itf2stack, not a stack
        return out

    def stack_path(self, name: str | None, gds: Layout) -> Path:
        if name:
            p = sv.STACK_DIR / Path(name).name
            if not p.is_file():
                raise ValueError(f"no stack called {name}")
            return p
        return sv.auto_stack(gds)[0]

    def open(self, gds: Path, title: str, stack=None, cell=None, extra=None, spath: Path | None = None,
             bbox=None, whole: bool = False) -> dict:
        """Open a cell in 3D: all of it, or the window `bbox`. A cell with many shapes gives the map instead."""
        t0 = time.time()
        lay = self.layout(gds)
        self.tick("Counting shapes")
        cell = sv.pick_cell(lay.lib, cell or None).name
        spath = spath or self.stack_path(stack, lay)
        st = sv.load_stack(spath)
        base = {"title": title, "cell": cell, "cells": sorted(lay.cells), "stack": spath.name, "private": is_private(spath)}
        doc = {"gds": Path(gds), "title": title, "stack": st, "spath": spath, "cell": cell, "bbox": None,
               "whole": whole, "model": None, "html": None, "shapes": 0}
        if bbox is None:
            n = lay.total(cell)
            if n > DIRECT and not whole:
                m = self.map(lay, cell)
                return {"id": self.keep(doc), **base, "seconds": round(time.time() - t0, 2), "map": m, **(extra or {})}
        else:
            bbox = tuple(float(v) for v in bbox)
            if len(bbox) != 4 or not all(abs(v) < 1e7 for v in bbox) or bbox[2] <= bbox[0] or bbox[3] <= bbox[1]:
                raise ValueError("the window needs a position and a size")
            n = lay.count(cell, bbox, self.tick, shape_limit())
            if not n:
                raise ValueError("this place is empty: there is no shape in the window")
        if n > shape_limit():
            raise ValueError(self.limit_text(n))
        hide = HIDE_AT_START & set(st.by_name())
        t1 = time.time()
        model = sv.build_model(lay, st, cell, bbox=bbox, hide=hide, tick=self.tick)
        if not model.meshes:
            raise ValueError("nothing to draw in this window: it holds only markers, or layers this stack does not list" if bbox
                             else "this stack does not know any layer of the file; choose another stack")
        self.tick("Writing the 3D page")
        html = sv.write_html(model, self.tmp / secrets.token_hex(6))[0]
        if n > 5000:                           # learn how fast this computer is
            self.speed = (self.speed + n ** 1.15 / max(time.time() - t1, 0.01)) / 2
        res = json.loads(spath.read_text(encoding="utf-8")).get("resist", {})
        r = model.report
        out = {**base, "unknown": r["unknown"], "bbox": r["bbox_um"], "window": list(bbox) if bbox else None, "shapes": n,
               "devices": analysis.devices(model, st), "layers": analysis.layer_table(model, st),
               "nets": analysis.net_table(model, st), "resist": res,
               "wires": [l.name for l in st.layers if l.kind in ("metal", "poly") and model.geo["shapes"].get(l.name)],
               "vias": [l.name for l in st.layers if l.is_via and model.geo["shapes"].get(l.name)], **(extra or {})}
        doc.update(bbox=bbox, model=model, hide=hide, html=html, shapes=n)
        return {"id": self.keep(doc), **out, "seconds": round(time.time() - t0, 2)}

    def keep(self, doc: dict) -> str:
        """Remember an open layout, and let the oldest ones go when they take too much room."""
        key = secrets.token_hex(6)
        self.docs[key] = doc
        while len(self.docs) > 6 or (len(self.docs) > 1 and sum(d["shapes"] for d in self.docs.values()) > KEEP_SHAPES):
            old = self.docs.pop(next(iter(self.docs)))
            if old["html"]:
                old["html"].unlink(missing_ok=True)
        used = {d["gds"] for d in self.docs.values()}
        for p in [p for p in self.uploads if p not in used]:
            self.uploads.discard(p)
            p.unlink(missing_ok=True)
        return key

    def map(self, lay: Layout, cell: str) -> dict:
        m = lay.overview(cell, self.tick)
        d = np.log1p(m["density"])
        top = float(np.percentile(d[d > 0], 99.5)) if (d > 0).any() else 1.0
        pic = np.ceil(np.clip(d / top, 0, 1) * 255).astype(np.uint8)
        return {k: m[k] for k in ("bbox", "tile", "nx", "ny", "blocks", "shapes")} | {
            "picture": base64.b64encode(pic.tobytes()).decode(), "limit": shape_limit(),
            "whole": self.guess(m["shapes"]) if m["shapes"] <= shape_limit() else None}

    def guess(self, n: int) -> float:
        return round(n ** 1.15 / self.speed, 1)

    def count(self, key: str, bbox) -> dict:
        d = self.doc(key, False)
        n = self.layout(d["gds"]).count(d["cell"], [float(v) for v in bbox], self.tick)
        return {"shapes": n, "seconds": self.guess(n), "fits": n <= shape_limit(), "limit": shape_limit()}

    def doc(self, key: str, built: bool = True) -> dict:
        if key not in self.docs:
            raise ValueError("this layout is not open any more; open it again")
        if built and self.docs[key]["model"] is None:
            raise ValueError("open a window in 3D first")
        return self.docs[key]

    # ---- real heights from an ITF file
    def itf(self, key: str, text: str, name: str, chosen: dict | None) -> dict:
        """Without `chosen`: what the file holds. With it: write a private stack and open the layout with it."""
        d = self.doc(key, False)
        base = json.loads(d["spath"].read_text(encoding="utf-8"))
        if d["model"] is None:                 # only the map is open: go by the layers of the file
            known = self.layout(d["gds"]).layers
            used = {l.name for l in d["stack"].layers if l.gds and {l.gds, *l.also_gds} & known}
        else:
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
        return self.open(d["gds"], d["title"], p.name, d["cell"], extra={"stacks": self.stacks()},
                         bbox=d["bbox"], whole=d["whole"])

    # ---- actions
    def target(self, name: str) -> Path:
        self.exports.mkdir(parents=True, exist_ok=True)
        name = re.sub(r"[^\w.\- ]+", "_", Path(name).name) or "file"
        stem, dot, rest = name.partition(".")
        p, i = self.exports / name, 2
        while p.exists():                      # never write over an older export
            p = self.exports / f"{stem}_{i}{dot}{rest}"
            i += 1
        return p

    def save(self, name: str, data: bytes) -> Path:
        p = self.target(name)
        p.write_bytes(data)
        return p

    def export(self, key: str, fmt: str, neutral: bool) -> Path:
        d = self.doc(key)
        win = d["bbox"]
        name = d["cell"] + ("_window_{:g}_{:g}_{:g}um".format((win[0] + win[2]) / 2, (win[1] + win[3]) / 2, win[2] - win[0])
                            .replace(".", "p") if win else "")
        if fmt == "gds" and not win:
            p = self.target(name + (".gds.gz" if d["gds"].suffix.lower() == ".gz" else ".gds"))
            shutil.copyfile(d["gds"], p)
            return p
        if fmt == "gds":
            p = self.target(name + ".gds")
            self.layout(d["gds"]).cut(d["cell"], win, p, self.tick)
            return p
        if fmt not in ("html", "glb", "stl", "png"):
            raise ValueError("unknown format")
        model = d["model"]
        if fmt == "png" and sum(len(m.faces) for m in model.meshes) > PNG_TRIANGLES:
            raise ValueError("this model is too big for the picture export. Click the 3D view and press S: that saves what you see at once")
        if neutral:
            model = sv.build_model(self.layout(d["gds"]), analysis.neutral(d["stack"]), d["cell"], bbox=win,
                                   hide=d["hide"], tick=self.tick)
        self.tick("Writing the file")
        out = sv.WRITERS[fmt](model, self.tmp / f"export_{secrets.token_hex(4)}")[0]
        p = self.target(f"{name}_3D{out.suffix}")
        shutil.move(out, p)
        return p

    def compare(self, key: str, other: Path) -> dict:
        """The open layout, or the open window of it, against another file."""
        d = self.doc(key)
        lay = self.layout(d["gds"])
        old = Layout(other, self.tick)
        cell = sv.pick_cell(old.lib, d["cell"] if d["cell"] in old.cells else None).name
        n = old.count(cell, d["bbox"], self.tick) if d["bbox"] else old.total(cell)
        if n > shape_limit():
            raise ValueError(f"the other file has {n:,} shapes here, too many to compare. Open a window first, then compare.")
        r = analysis.compare(old, lay, cell, d["cell"], d["bbox"], self.tick)
        known = {f"{g[0]};{g[1]}": l.name for l in d["stack"].layers if l.gds for g in (l.gds, *l.also_gds)}
        for row in r["layers"]:
            row["name"] = known.get(row["gds"], "")
        return {**r, "window": bool(d["bbox"])}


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

        def send_file(self, p: Path, ctype: str):
            with open(p, "rb") as f:
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(p.stat().st_size))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                shutil.copyfileobj(f, self.wfile, 1 << 20)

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
            if parts[0] == "view" and len(parts) == 2 and (app.docs.get(parts[1]) or {}).get("html"):
                return self.send_file(app.docs[parts[1]]["html"], "text/html; charset=utf-8")
            if parts == ["status"]:            # asked while a request is running, so it takes no lock
                return self.js({"step": app.step})
            if parts == ["start"]:
                lab = {k: {"title": v["title"], "params": v["params"], "notes": v["notes"]}
                       for k, v in devicelab.LAB.items()}
                return self.js({"stacks": app.stacks(), "examples": list(EXAMPLES), "lab": lab,
                                "exports": str(app.exports).replace(str(Path.home()), "~")})
            self.reply(404, b"not found", "text/plain")

        def do_POST(self):
            parts = self.allowed()
            size = int(self.headers.get("Content-Length") or 0)
            what = parts[0] if parts else ""
            is_file = what in ("open", "compare")
            if parts is None or size > (MAX_UPLOAD if is_file else MAX_BODY):
                self.close_connection = True
                if parts is not None:
                    return self.js({"error": f"the file is too big: the limit is {MAX_UPLOAD / 1e9:.1f} GB"}, 413)
                return self.reply(403, b"forbidden", "text/plain")
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            if what == "cancel":
                self.rfile.read(size)
                app.stop.set()
                return self.js({})
            try:
                body = self.upload(Path(q.get("name", "layout.gds")).name, size) if is_file else self.rfile.read(size)
                with app.lock:
                    app.stop.clear()
                    app.step = "Working"
                    try:
                        answer = self.act(what, q, body)
                    finally:
                        app.step = ""
                self.js(answer)
            except ConnectionError:
                self.close_connection = True   # the window went away
            except (ValueError, SystemExit, KeyError, OSError, RuntimeError) as e:
                self.js({"error": str(e) or type(e).__name__}, 400)
            except MemoryError:
                self.js({"error": "this computer ran out of memory; choose a smaller window"}, 400)
            except Exception as e:             # noqa: BLE001  show it in the window, keep running
                traceback.print_exc()
                self.js({"error": f"{type(e).__name__}: {e}"}, 500)

        def upload(self, name: str, size: int) -> Path:
            """Write the file to the disk as it arrives, so a big one is never held in memory."""
            p = app.tmp / f"{secrets.token_hex(4)}.gds{'.gz' if name.lower().endswith('.gz') else ''}"
            left = size
            try:
                if size > shutil.disk_usage(app.tmp).free:
                    self.close_connection = True
                    raise ValueError("not enough free disk space for this file")
                with open(p, "wb") as f:
                    while left:
                        chunk = self.rfile.read(min(left, 1 << 20))
                        if not chunk:
                            raise ConnectionError("the upload stopped")
                        f.write(chunk)
                        left -= len(chunk)
                with open(p, "rb") as f:
                    head = f.read(4)
                if head[2:4] != b"\x00\x02" and head[:2] != b"\x1f\x8b":
                    raise ValueError(f"{name} is not a GDS file")
            except BaseException:
                p.unlink(missing_ok=True)
                raise
            return p

        def act(self, what: str, q: dict, body) -> dict:
            if what == "open":
                name = Path(q.get("name", "layout.gds")).name
                app.uploads.add(body)
                try:
                    return app.open(body, name, q.get("stack"), q.get("cell"))
                except BaseException:
                    app.uploads.discard(body)
                    if app.current and app.current.path == body:
                        app.current = None
                    body.unlink(missing_ok=True)
                    raise
            if what == "compare":
                try:
                    return app.compare(q["id"], body)
                finally:
                    body.unlink(missing_ok=True)
            j = json.loads(body or b"{}")
            if what == "path":
                p = Path(j["path"]).expanduser()
                if not layout_name(p.name):
                    raise ValueError("open a .gds or .gds.gz file")
                return app.open(p, p.name)
            if what == "example":
                return app.open(EXAMPLES[j["name"]], j["name"])
            if what == "reopen":
                d = app.doc(j["id"], False)
                same = j.get("cell") in (None, d["cell"]) and not j.get("map")     # another cell: not the same window
                bbox, whole = j.get("bbox"), bool(j.get("whole"))
                if same and bbox is None and not whole:
                    bbox, whole = d["bbox"], d["whole"]
                return app.open(d["gds"], d["title"], j.get("stack") or d["spath"].name, j.get("cell") or d["cell"],
                                bbox=bbox, whole=whole)
            if what == "count":
                return app.count(j["id"], j["bbox"])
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
        shutil.rmtree(app.tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
