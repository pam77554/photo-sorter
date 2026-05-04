#!/usr/bin/env python3
"""rename_photos.py — Review and rename photos one by one with a simple GUI.

Usage:
    python rename_photos.py FOLDER

Requires Pillow: pip install pillow

Controls:
    Enter          Rename and advance to next photo
    Right arrow    Skip (no rename)
    Left arrow     Go back
    R              Rotate right (saves to file)
    Delete         Delete photo (with confirmation)
"""

import sys
import re
import io
import base64
import subprocess
import tkinter as tk
from tkinter import messagebox
from pathlib import Path

try:
    from PIL import Image, ImageTk
except ImportError:
    print("Pillow is required:  pip install pillow")
    sys.exit(1)

try:
    from send2trash import send2trash
except ImportError:
    print("send2trash is required:  pip install send2trash")
    sys.exit(1)

IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.tif', '.tiff', '.bmp', '.gif', '.heic', '.webp'}
MAX_W, MAX_H = 900, 580


class PhotoRenamer:
    def __init__(self, root: tk.Tk, folder: Path, suggestions: dict = None):
        self.root = root
        self.folder = folder
        self.suggestions = suggestions or {}
        self.files = sorted(
            f for f in folder.iterdir()
            if f.is_file() and f.suffix.lower() in IMAGE_EXTENSIONS
        )
        if not self.files:
            messagebox.showerror("No images", f"No image files found in:\n{folder}")
            root.destroy()
            return

        self.index = 0
        self._build_ui()
        self._load()

    def _build_ui(self):
        self.root.title("Photo Renamer")
        self.root.resizable(True, True)

        # Image
        self.img_label = tk.Label(self.root, bg="black")
        self.img_label.pack(fill=tk.BOTH, expand=True, padx=10, pady=(10, 0))

        # Progress and original filename
        info = tk.Frame(self.root)
        info.pack(fill=tk.X, padx=10, pady=(5, 0))
        self.progress_var = tk.StringVar()
        tk.Label(info, textvariable=self.progress_var, fg="gray").pack(side=tk.LEFT)
        self.orig_var = tk.StringVar()
        tk.Label(info, textvariable=self.orig_var, fg="gray").pack(side=tk.RIGHT)

        # Name entry
        entry_frame = tk.Frame(self.root)
        entry_frame.pack(fill=tk.X, padx=10, pady=5)
        self.name_var = tk.StringVar()
        self.entry = tk.Entry(entry_frame, textvariable=self.name_var, font=("", 13))
        self.entry.pack(fill=tk.X, ipady=5)
        self.entry.bind("<Return>", lambda e: self._rename_and_next())

        # Buttons
        btns = tk.Frame(self.root)
        btns.pack(pady=(0, 10))
        tk.Button(btns, text="← Back", width=10, command=self._back).pack(side=tk.LEFT, padx=4)
        tk.Button(btns, text="Skip →", width=10, command=self._skip).pack(side=tk.LEFT, padx=4)
        tk.Button(btns, text="Rename & Next →", width=16, command=self._rename_and_next,
                  bg="#4a90d9", fg="white").pack(side=tk.LEFT, padx=4)
        tk.Button(btns, text="Rotate R", width=10, command=self._rotate_right).pack(side=tk.LEFT, padx=4)
        tk.Button(btns, text="Delete", width=8, command=self._delete,
                  bg="#d9534f", fg="white").pack(side=tk.LEFT, padx=4)

        # Keyboard shortcuts
        self.root.bind("<Right>", lambda e: self._skip())
        self.root.bind("<Left>", lambda e: self._back())
        self.root.bind("r", lambda e: self._rotate_right_if_not_typing())
        self.root.bind("R", lambda e: self._rotate_right_if_not_typing())
        self.root.bind("<Delete>", lambda e: self._delete() if self.root.focus_get() is not self.entry else None)

    def _load(self):
        f = self.files[self.index]
        self.progress_var.set(f"{self.index + 1} / {len(self.files)}")
        self.orig_var.set(f.name)
        self.name_var.set(self.suggestions.get(f, f.stem))
        self.entry.selection_range(0, tk.END)
        self.entry.focus()
        self._show_image(f)

    def _show_image(self, path: Path):
        try:
            img = Image.open(path)
            img.thumbnail((MAX_W, MAX_H), Image.LANCZOS)
            self._tk_img = ImageTk.PhotoImage(img)
            self.img_label.config(image=self._tk_img, text="")
        except Exception as e:
            self.img_label.config(image="", text=f"Could not load image\n{e}", fg="red")

    def _rotate_right_if_not_typing(self):
        if self.root.focus_get() is self.entry:
            return
        self._rotate_right()

    def _rotate_right(self):
        current = self.files[self.index]
        try:
            img = Image.open(current)
            img = img.rotate(-90, expand=True)
            img.save(current)
            self._show_image(current)
        except Exception as e:
            messagebox.showerror("Rotate failed", str(e))

    def _delete(self):
        current = self.files[self.index]
        send2trash(str(current))
        self.files.pop(self.index)
        if not self.files:
            messagebox.showinfo("Done", "No more photos.")
            self.root.destroy()
            return
        if self.index >= len(self.files):
            self.index = len(self.files) - 1
        self._load()

    def _rename_and_next(self):
        new_stem = self.name_var.get().strip()
        current = self.files[self.index]
        if new_stem and new_stem != current.stem:
            new_path = current.parent / (new_stem + current.suffix)
            if new_path.exists():
                messagebox.showwarning("Name taken", f"'{new_path.name}' already exists.")
                return
            current.rename(new_path)
            self.files[self.index] = new_path
        self._advance()

    def _skip(self):
        self._advance()

    def _advance(self):
        if self.index < len(self.files) - 1:
            self.index += 1
            self._load()
        else:
            messagebox.showinfo("Done", "All photos reviewed!")
            self.root.destroy()

    def _back(self):
        if self.index > 0:
            self.index -= 1
            self._load()


def prompt_folder(label="Enter folder path: ") -> Path:
    raw = input(label).strip().strip('"')
    folder = Path(raw)
    if not folder.is_dir():
        print(f"Error: not a folder: {folder}")
        sys.exit(1)
    return folder


def _image_to_api_payload(path: Path):
    """Return (base64_data, media_type) for the Claude API, converting if needed."""
    ext = path.suffix.lower()
    supported = {'.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
                 '.png': 'image/png', '.gif': 'image/gif', '.webp': 'image/webp'}
    if ext in supported:
        with open(path, 'rb') as f:
            return base64.standard_b64encode(f.read()).decode(), supported[ext]
    else:
        img = Image.open(path).convert('RGB')
        buf = io.BytesIO()
        img.save(buf, format='JPEG', quality=85)
        return base64.standard_b64encode(buf.getvalue()).decode(), 'image/jpeg'


GENERIC_PATTERN = re.compile(
    r'^(?:PD|IMG|DSC|DSCN|DSCF|MVI|P|scan|image|photo|picture|pic)\d+$', re.IGNORECASE
)


def _load_suggestions_from_file(folder: Path) -> dict:
    """Load suggestions from _suggestions.json if present, keyed by filename stem."""
    import json
    suggestions_file = folder / "_suggestions.json"
    if not suggestions_file.exists():
        return {}
    try:
        with open(suggestions_file, encoding="utf-8") as f:
            data = json.load(f)
        print(f"  Loaded {len(data)} suggestion(s) from _suggestions.json")
        return data  # {filename: suggested_stem}
    except Exception as e:
        print(f"  Could not read _suggestions.json: {e}")
        return {}


def run_ai_rename():
    try:
        import anthropic
    except ImportError:
        print("anthropic is required:  pip install anthropic")
        input("Press Enter to return to menu.")
        return

    print()
    folder = prompt_folder("Enter folder path: ")
    all_files = sorted(f for f in folder.iterdir()
                       if f.is_file() and f.suffix.lower() in IMAGE_EXTENSIONS)

    if not all_files:
        print("No image files found.")
        input("Press Enter to return to menu.")
        return

    # Only process files with generic scanner names (e.g. PD_0001, IMG_0001, DSC_0001, scan001)
    unnamed = [f for f in all_files if GENERIC_PATTERN.match(f.stem)]
    if unnamed:
        print(f"\nFound {len(unnamed)} unrecognized filename(s) out of {len(all_files)} total.")
        files = unnamed
    else:
        print(f"\nAll {len(all_files)} files appear to already be named.")
        files = all_files

    # Show unnamed files and ask user to get Claude suggestions
    print(f"\nUnnamed files to rename ({len(files)}):")
    for f in files:
        print(f"  {f.name}")
    print()
    trigger = f"Generate name suggestions for: {folder}"
    print("--- Opening Claude Code ---")
    print(f"Sending: {trigger}")
    print()
    import tempfile
    bat_path = Path(tempfile.gettempdir()) / "_photo_rename_claude.bat"
    bat_path.write_text(
        f'@echo off\nclaude "{trigger}"\n', encoding="utf-8"
    )
    subprocess.Popen(["cmd", "/c", "start", "cmd", "/k", str(bat_path)])
    print("Claude is opening in a new window.")
    print("When it finishes and says the _suggestions.json is ready,")
    print("come back here and press Enter.")
    print()
    input("Press Enter when suggestions are ready (or just Enter to name manually)...")

    # Load suggestions file if present
    file_suggestions = _load_suggestions_from_file(folder)
    if file_suggestions:
        suggestions = {f: file_suggestions.get(f.name, f.stem) for f in files}
    else:
        print("No _suggestions.json found — opening with original filenames.")
        suggestions = {}

    print("\nOpening review window — accept, edit, or skip each suggestion.\n")
    root = tk.Tk()
    root.state("zoomed")
    PhotoRenamer(root, folder, suggestions=suggestions)
    root.mainloop()
    return


def run_rename():
    print()
    folder = prompt_folder("Enter folder path: ")
    root = tk.Tk()
    root.state("zoomed")
    PhotoRenamer(root, folder)
    root.mainloop()


def main():
    while True:
        print()
        print("Photo Tools")
        print("-----------")
        print("1) Auto-name photos with AI")
        print("2) Review and rename photos")
        print("Q) Quit")
        print()
        choice = input("Choose (1 / 2 / Q): ").strip().lower()
        if choice == "1":
            run_ai_rename()
        elif choice == "2":
            run_rename()
            break
        elif choice == "q":
            break
        else:
            print("Please enter 1, 2, or Q.")


if __name__ == "__main__":
    main()
