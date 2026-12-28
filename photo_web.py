#!/usr/bin/env python3
"""photo_web.py — Browser interface for the photo tools.

Runs a small server on this computer only (http://127.0.0.1:8765) and opens it
in your web browser (http://127.0.0.1:8770). Everything works on your local
files, nothing leaves the PC.

    python photo_web.py

Does the same things as rename_photos.py and flatten_photos.py:
  - Review & rename photos (rotate, straighten, crop, add label, delete to Recycle Bin)
  - Pre-fill names from _suggestions.json, or start Claude to write that file
  - Flatten a year folder (with preview)

Requires: pip install pillow send2trash
"""

import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

from PIL import Image, ImageDraw, ImageFont, ImageOps
from send2trash import send2trash

sys.path.insert(0, str(Path.home()))
import flatten_photos  # noqa: E402  (C:\Users\pamst\flatten_photos.py)

HOST, PORT = "127.0.0.1", 8770
HERE = Path(__file__).resolve().parent
IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.tif', '.tiff', '.bmp', '.gif', '.heic', '.webp'}
GENERIC_PATTERN = re.compile(
    r'^(?:PD|IMG|DSC|DSCN|DSCF|MVI|P|scan|image|photo|picture|pic)_?\d+$', re.IGNORECASE
)
BAD_NAME_CHARS = set('<>:"/\\|?*')


class ApiError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


# ---------- helpers ----------

def image_file(p: str) -> Path:
    path = Path(p)
    if not path.is_file() or path.suffix.lower() not in IMAGE_EXTENSIONS:
        raise ApiError(f"Not an image file: {p}", 404)
    return path


def folder(p: str) -> Path:
    path = Path(p)
    if not path.is_dir():
        raise ApiError(f"Folder not found: {p}", 404)
    return path


def clean_stem(stem: str) -> str:
    stem = (stem or "").strip()
    if any(c in BAD_NAME_CHARS for c in stem):
        raise ApiError('A name can\'t contain any of these:  < > : " / \\ | ? *')
    return stem


def save_image(img: Image.Image, dest: Path, exif=None):
    kwargs = {}
    if exif:
        kwargs["exif"] = exif
    if dest.suffix.lower() in ('.jpg', '.jpeg'):
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        kwargs["quality"] = 95
    img.save(dest, **kwargs)


def file_info(path: Path) -> dict:
    st = path.stat()
    return {"name": path.name, "path": str(path), "stem": path.stem,
            "ext": path.suffix, "size": st.st_size, "mtime": int(st.st_mtime * 1000)}


def edit_file(path: Path, fn):
    img = Image.open(path)
    exif = img.info.get("exif")
    img = fn(img)
    save_image(img, path, exif)
    return file_info(path)


# ---------- API actions ----------

ONEDRIVE = Path.home() / "OneDrive"
ONEDRIVE_PICTURES = ONEDRIVE / "Pictures"


def api_browse(q):
    """List a folder's subfolders and photos for the in-page OneDrive browser."""
    path = folder(q.get("path") or str(ONEDRIVE_PICTURES))
    dirs, images = [], []
    try:
        for entry in os.scandir(path):
            if entry.name.startswith(('.', '$')):
                continue
            try:
                if entry.is_dir():
                    dirs.append({"name": entry.name, "path": entry.path})
                elif Path(entry.name).suffix.lower() in IMAGE_EXTENSIONS:
                    images.append(file_info(Path(entry.path)))
            except OSError:
                pass
    except PermissionError:
        raise ApiError(f"No permission to open {path}", 403)
    dirs.sort(key=lambda d: d["name"].lower())
    images.sort(key=lambda f: f["name"])

    # Breadcrumbs, starting at OneDrive when inside it
    try:
        rel = path.relative_to(ONEDRIVE)
        crumbs, cur = [{"name": "OneDrive", "path": str(ONEDRIVE)}], ONEDRIVE
    except ValueError:
        rel = Path(*path.parts[1:])
        cur = Path(path.anchor)
        crumbs = [{"name": path.anchor, "path": str(cur)}]
    for part in rel.parts:
        cur = cur / part
        crumbs.append({"name": part, "path": str(cur)})
    return {"path": str(path), "crumbs": crumbs, "dirs": dirs, "images": images}


def api_folder(q):
    path = folder(q["path"])
    files = sorted(
        (f for f in path.iterdir() if f.is_file() and f.suffix.lower() in IMAGE_EXTENSIONS),
        key=lambda f: f.name,
    )
    suggestions = {}
    sfile = path / "_suggestions.json"
    if sfile.exists():
        try:
            suggestions = json.loads(sfile.read_text(encoding="utf-8"))
        except Exception:
            suggestions = {}
    return {"path": str(path), "files": [file_info(f) for f in files], "suggestions": suggestions}


PICKER_SCRIPT = r'''
import sys, json, tkinter as tk
from tkinter import filedialog
mode, start = sys.argv[1], sys.argv[2]
root = tk.Tk()
root.withdraw()
root.attributes("-topmost", True)
root.update()
if mode == "folder":
    path = filedialog.askdirectory(parent=root, title="Choose a folder", initialdir=start or None)
else:
    path = filedialog.askopenfilename(
        parent=root, title="Choose a photo (its whole folder opens)", initialdir=start or None,
        filetypes=[("Photos", "*.jpg *.jpeg *.png *.tif *.tiff *.bmp *.gif *.heic *.webp"), ("All files", "*.*")])
root.destroy()
print(json.dumps(path or ""))
'''


def api_pick(b):
    """Open the normal Windows Open / folder window on this PC and return the choice."""
    mode = "folder" if b.get("mode") == "folder" else "photo"
    # Always start in OneDrive Pictures, where the photos live.
    pictures = Path.home() / "OneDrive" / "Pictures"
    start = str(pictures) if pictures.is_dir() else ""
    result = subprocess.run([sys.executable, "-c", PICKER_SCRIPT, mode, start],
                            capture_output=True, text=True, timeout=3600)
    try:
        chosen = json.loads(result.stdout.strip() or '""')
    except ValueError:
        raise ApiError("Couldn't open the Windows file window. " + result.stderr[-300:])
    if not chosen:
        return {"cancelled": True}
    chosen = Path(chosen)
    if chosen.is_file():
        return {"folder": str(chosen.parent), "file": chosen.name}
    return {"folder": str(chosen)}


def search_roots():
    home = Path.home()
    roots = [home / "OneDrive" / "Pictures", home / "OneDrive" / "Desktop", home / "OneDrive" / "Documents",
             home / "OneDrive", home / "Pictures", home / "Desktop", home / "Downloads", Path("D:/PHOTO1")]
    seen, out = set(), []
    for r in roots:
        if r.is_dir() and str(r).lower() not in seen:
            seen.add(str(r).lower())
            out.append(r)
    return out


def api_locate(b):
    """Find a folder on this PC from what a browser drag-and-drop reveals:
    the folder's name (if a folder was dropped) and the names of photos in it."""
    name = (b.get("folder") or "").strip().lower()
    files = [f for f in (b.get("files") or []) if f][:40]
    if not name and not files:
        raise ApiError("Nothing to look for.")
    probe = files[0] if files else None
    scores, visited = {}, set()
    for root in search_roots():
        for dirpath, dirnames, _ in os.walk(root):
            dirnames[:] = [d for d in dirnames if not d.startswith(('.', '$'))]
            key = dirpath.lower()
            if key in visited:
                dirnames[:] = []
                continue
            visited.add(key)
            if dirpath[len(str(root)):].count(os.sep) >= 8:
                dirnames[:] = []
            if name and os.path.basename(dirpath).lower() != name:
                continue
            if probe and not os.path.exists(os.path.join(dirpath, probe)):
                continue
            hits = sum(os.path.exists(os.path.join(dirpath, f)) for f in files)
            scores[dirpath] = hits
    if not scores:
        return {"matches": []}
    best = max(scores.values())
    matches = sorted(p for p, s in scores.items() if s == best)
    return {"matches": matches[:12]}


def api_rename(b):
    current = image_file(b["path"])
    stem = clean_stem(b.get("stem"))
    if not stem or stem == current.stem:
        return file_info(current)
    new_path = current.with_name(stem + current.suffix)
    if new_path.exists():
        raise ApiError(f"'{new_path.name}' already exists.", 409)
    current.rename(new_path)
    return file_info(new_path)


def api_rotate(b):
    deg = float(b["degrees"])
    return edit_file(image_file(b["path"]), lambda img: img.rotate(deg, expand=True))


def api_straighten(b):
    deg = float(b["degrees"])
    return edit_file(image_file(b["path"]),
                     lambda img: img.rotate(deg, expand=False, resample=Image.BICUBIC))


def api_crop(b):
    def do_crop(img):
        w, h = img.size
        x0 = max(0, int(min(b["x0"], b["x1"]) * w))
        y0 = max(0, int(min(b["y0"], b["y1"]) * h))
        x1 = min(w, int(max(b["x0"], b["x1"]) * w))
        y1 = min(h, int(max(b["y0"], b["y1"]) * h))
        if x1 - x0 < 2 or y1 - y0 < 2:
            raise ApiError("Selection is outside the image.")
        return img.crop((x0, y0, x1, y1))
    return edit_file(image_file(b["path"]), do_crop)


def api_label(b):
    current = image_file(b["path"])
    new_stem = clean_stem(b.get("stem"))
    label_text = new_stem or current.stem

    if new_stem and new_stem != current.stem:
        new_path = current.with_name(new_stem + current.suffix)
        if new_path.exists():
            raise ApiError(f"'{new_path.name}' already exists.", 409)
    else:
        new_path = current

    img = Image.open(current)
    exif = img.info.get("exif")
    img = img.convert("RGB")
    orig_w, orig_h = img.size
    border_h = max(50, int(orig_h * 0.05))
    font_size = max(20, int(border_h * 0.6))
    try:
        font = ImageFont.truetype("arial.ttf", font_size)
    except Exception:
        font = ImageFont.load_default(size=font_size)

    measure = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    lines, line = [], []
    for word in label_text.split():
        test = " ".join(line + [word])
        bb = measure.textbbox((0, 0), test, font=font)
        if bb[2] - bb[0] <= orig_w - 20 or not line:
            line.append(word)
        else:
            lines.append(" ".join(line))
            line = [word]
    if line:
        lines.append(" ".join(line))

    lb = measure.textbbox((0, 0), "Ag", font=font)
    line_h = lb[3] - lb[1]
    spacing = int(line_h * 0.3)
    text_h = line_h * len(lines) + spacing * (len(lines) - 1)
    border_h = max(border_h, text_h + 20)

    out = Image.new("RGB", (orig_w, orig_h + border_h), "white")
    out.paste(img, (0, 0))
    draw = ImageDraw.Draw(out)
    y = orig_h + (border_h - text_h) // 2
    for ln in lines:
        bb = draw.textbbox((0, 0), ln, font=font)
        draw.text((max(10, (orig_w - (bb[2] - bb[0])) // 2), y), ln, fill="black", font=font)
        y += line_h + spacing

    save_image(out, new_path, exif)
    if new_path != current:
        current.unlink()
    return file_info(new_path)


def api_delete(b):
    send2trash(str(image_file(b["path"])))
    return {"ok": True}


def api_ai(b):
    path = folder(b["path"])
    files = sorted(f for f in path.iterdir() if f.is_file() and f.suffix.lower() in IMAGE_EXTENSIONS)
    if not files:
        raise ApiError("No images in this folder.")
    unnamed = [f for f in files if GENERIC_PATTERN.match(f.stem)]
    sfile = path / "_suggestions.json"
    if sfile.exists():
        sfile.unlink()
    trigger = f"Generate name suggestions for: {path}"
    bat = Path(tempfile.gettempdir()) / "_photo_rename_claude.bat"
    bat.write_text(f'@echo off\ncd /d "{HERE}"\nclaude "{trigger}"\n', encoding="utf-8")
    subprocess.Popen(["cmd", "/c", "start", "cmd", "/k", str(bat)])
    return {"count": len(unnamed or files)}


def api_flatten_preview(b):
    path = folder(b["path"])
    moves = flatten_photos.flatten_year_folder(str(path))
    excluded = flatten_photos.find_excluded_folders(str(path))
    return {
        "moves": [{"from": os.path.relpath(s, path), "to": os.path.basename(d)} for s, d in moves],
        "excluded": [os.path.relpath(p, path) for p in excluded],
    }


def api_flatten_run(b):
    import shutil
    path = folder(b["path"])
    moves = flatten_photos.flatten_year_folder(str(path))
    errors = []
    for src, dst in moves:
        try:
            shutil.move(src, dst)
        except Exception as e:
            errors.append(f"{src}: {e}")
    return {"moved": len(moves) - len(errors), "errors": errors}


def api_cleanup(b):
    path = folder(b["path"])
    return {"failed": flatten_photos.remove_empty_dirs(str(path))}


GET_ROUTES = {"/api/folder": api_folder, "/api/browse": api_browse}
POST_ROUTES = {
    "/api/rename": api_rename, "/api/rotate": api_rotate, "/api/straighten": api_straighten,
    "/api/crop": api_crop, "/api/label": api_label, "/api/delete": api_delete,
    "/api/ai": api_ai, "/api/pick": api_pick, "/api/locate": api_locate,"/api/flatten/preview": api_flatten_preview,
    "/api/flatten/run": api_flatten_run, "/api/cleanup": api_cleanup,
}


# ---------- HTTP ----------

class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _host_ok(self):
        # Only answer pages opened as localhost, so other websites can't drive this server.
        return self.headers.get("Host", "") in (f"{HOST}:{PORT}", f"localhost:{PORT}")

    def _send(self, status, body: bytes, ctype):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store" if ctype.startswith(("application/json", "text/html")) else "max-age=3600")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status, obj):
        self._send(status, json.dumps(obj).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, b"Forbidden", "text/plain")
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            if url.path in ("/", "/index.html"):
                return self._send(200, (HERE / "photo_web.html").read_bytes(), "text/html; charset=utf-8")
            if url.path == "/api/image":
                return self._image(q)
            if url.path in GET_ROUTES:
                return self._json(200, GET_ROUTES[url.path](q))
            self._send(404, b"Not found", "text/plain")
        except ApiError as e:
            self._json(e.status, {"error": str(e)})
        except Exception as e:
            self._json(500, {"error": str(e)})

    def do_POST(self):
        if not self._host_ok() or self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            return self._send(403, b"Forbidden", "text/plain")
        url = urlparse(self.path)
        try:
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length) or b"{}")
            if url.path not in POST_ROUTES:
                return self._send(404, b"Not found", "text/plain")
            self._json(200, POST_ROUTES[url.path](body))
        except ApiError as e:
            self._json(e.status, {"error": str(e)})
        except Exception as e:
            self._json(500, {"error": str(e)})

    def _image(self, q):
        path = image_file(q["path"])
        w = max(64, min(int(q.get("w", 1600)), 4000))
        img = Image.open(path)
        img.draft("RGB", (w, w))  # much faster thumbnails for big JPEG scans
        if q.get("exif") == "1":
            img = ImageOps.exif_transpose(img)
        img.thumbnail((w, w), Image.LANCZOS)
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=88)
        self._send(200, buf.getvalue(), "image/jpeg")


def main():
    url = f"http://{HOST}:{PORT}/"
    try:
        server = ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError:
        print(f"Photo Tools is already running. Opening {url}")
        webbrowser.open(url)
        return
    print(f"Photo Tools running at {url}")
    print("Leave this window open while you work. Close it to stop.")
    if "--no-browser" not in sys.argv:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
