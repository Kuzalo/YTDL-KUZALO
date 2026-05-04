"""First-run / re-config wizard for YTDL-Kuzalo.

Lets the user pick:
  - UI language (FR / EN / ES, auto-detected from the OS on first run)
  - Optional custom download folder (default: %USERPROFILE%\\Downloads)
  - Optional custom server port (default: 7531)

Writes <app_dir>/config.py with only the fields the user explicitly
customized — server_entry.py applies its own defaults via try/except for
the rest, so the file stays minimal and forward-compatible.

Exit codes (read by the Inno installer):
  0 = saved (Inno proceeds)
  1 = cancelled (Inno rolls the install back via deferred uninstall)
"""

from __future__ import annotations

import argparse
import ast
import locale
import sys
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from ._paths import app_dir, is_frozen


DEFAULT_PORT = 7531
DEFAULT_OUTPUT = Path.home() / "Downloads"


# ============================================================ translations

LANGUAGES = [
    ("en", "English"),
    ("fr", "Français"),
    ("es", "Español"),
]

T = {
    "en": {
        "title": "YTDL-Kuzalo Setup",
        "subtitle": "Configure your local YouTube downloader.",
        "language": "Language:",
        "use_folder": "Use a custom download folder",
        "folder_default": "(default: your Windows Downloads folder)",
        "folder_label": "Folder:",
        "browse": "Browse...",
        "info_folder": (
            "When unchecked, every download lands in your Windows Downloads "
            "folder. Tick this to send files to a different location "
            "(external drive, project folder, NAS share, ...)."
        ),
        "use_port": "Use a custom server port",
        "not_recommended": "(NOT RECOMMENDED)",
        "port_label": "Port:",
        "info_port": (
            "The local server listens on port 7531 by default. The Firefox "
            "extension is hard-coded to that port — changing it here will "
            "break the buttons until the extension is rebuilt to match."
        ),
        "more_info": "More info",
        "less_info": "Hide info",
        "save": "Save and finish",
        "cancel": "Cancel",
        "err_port_title": "Invalid port",
        "err_port_msg": "Port must be a number between 1024 and 65535.",
        "err_folder_title": "Invalid folder",
        "err_folder_msg": "Please choose a valid folder.",
        "save_failed_title": "Could not save",
    },
    "fr": {
        "title": "Configuration de YTDL-Kuzalo",
        "subtitle": "Configure ton téléchargeur YouTube local.",
        "language": "Langue :",
        "use_folder": "Utiliser un dossier de téléchargement personnalisé",
        "folder_default": "(par défaut : ton dossier Téléchargements Windows)",
        "folder_label": "Dossier :",
        "browse": "Parcourir...",
        "info_folder": (
            "Si la case n'est pas cochée, chaque téléchargement va dans ton "
            "dossier Téléchargements Windows. Coche pour envoyer ailleurs "
            "(disque externe, dossier projet, partage NAS, etc.)."
        ),
        "use_port": "Utiliser un port serveur personnalisé",
        "not_recommended": "(NON RECOMMANDÉ)",
        "port_label": "Port :",
        "info_port": (
            "Le serveur local écoute par défaut sur le port 7531. L'extension "
            "Firefox est codée en dur sur ce port — le changer ici cassera "
            "les boutons tant que l'extension n'a pas été rebuildée."
        ),
        "more_info": "Plus d'infos",
        "less_info": "Masquer",
        "save": "Enregistrer et terminer",
        "cancel": "Annuler",
        "err_port_title": "Port invalide",
        "err_port_msg": "Le port doit être un nombre entre 1024 et 65535.",
        "err_folder_title": "Dossier invalide",
        "err_folder_msg": "Choisis un dossier valide.",
        "save_failed_title": "Impossible d'enregistrer",
    },
    "es": {
        "title": "Configuración de YTDL-Kuzalo",
        "subtitle": "Configura tu descargador de YouTube local.",
        "language": "Idioma:",
        "use_folder": "Usar una carpeta de descarga personalizada",
        "folder_default": "(por defecto: tu carpeta Descargas de Windows)",
        "folder_label": "Carpeta:",
        "browse": "Examinar...",
        "info_folder": (
            "Si está desmarcado, todas las descargas van a tu carpeta "
            "Descargas de Windows. Marca esta opción para enviar archivos "
            "a otra ubicación (disco externo, carpeta de proyecto, NAS...)."
        ),
        "use_port": "Usar un puerto de servidor personalizado",
        "not_recommended": "(NO RECOMENDADO)",
        "port_label": "Puerto:",
        "info_port": (
            "El servidor local escucha por defecto en el puerto 7531. La "
            "extensión de Firefox está fijada en ese puerto — cambiarlo aquí "
            "romperá los botones hasta que la extensión sea reconstruida."
        ),
        "more_info": "Más info",
        "less_info": "Ocultar",
        "save": "Guardar y terminar",
        "cancel": "Cancelar",
        "err_port_title": "Puerto inválido",
        "err_port_msg": "El puerto debe ser un número entre 1024 y 65535.",
        "err_folder_title": "Carpeta inválida",
        "err_folder_msg": "Elige una carpeta válida.",
        "save_failed_title": "No se pudo guardar",
    },
}


def detect_system_language() -> str:
    code = ""
    try:
        loc = locale.getlocale()[0] or ""
        if not loc:
            try:
                loc = locale.getdefaultlocale()[0] or ""
            except Exception:
                loc = ""
        code = loc[:2].lower() if loc else ""
    except Exception:
        pass
    return code if code in T else "en"


# ============================================================ flag rendering

def make_flag_image(code: str, w: int = 24, h: int = 16) -> tk.PhotoImage:
    """Render a tiny country flag as a PhotoImage (no asset files needed)."""
    img = tk.PhotoImage(width=w, height=h)
    if code == "fr":
        third = w // 3
        img.put("#0055A4", to=(0, 0, third, h))
        img.put("#FFFFFF", to=(third, 0, 2 * third, h))
        img.put("#EF4135", to=(2 * third, 0, w, h))
    elif code == "es":
        red_h = h // 4
        img.put("#AA151B", to=(0, 0, w, red_h))
        img.put("#F1BF00", to=(0, red_h, w, h - red_h))
        img.put("#AA151B", to=(0, h - red_h, w, h))
    else:  # 'en' fallback — simplified Union Jack
        img.put("#012169", to=(0, 0, w, h))
        img.put("#FFFFFF", to=(w // 2 - 3, 0, w // 2 + 3, h))
        img.put("#FFFFFF", to=(0, h // 2 - 2, w, h // 2 + 2))
        img.put("#C8102E", to=(w // 2 - 1, 0, w // 2 + 1, h))
        img.put("#C8102E", to=(0, h // 2 - 1, w, h // 2 + 1))
    return img


# ============================================================ config I/O

def default_config_path() -> Path:
    return app_dir() / "config.py"


def _parse_value(rhs: str):
    rhs = rhs.split("#", 1)[0].strip()
    if rhs.startswith(("r", "R")) and len(rhs) > 1 and rhs[1] in ("'", '"'):
        rhs = rhs[1:]
    try:
        return ast.literal_eval(rhs)
    except (ValueError, SyntaxError):
        return rhs.strip("\"'")


def load_existing(path: Path) -> dict:
    out: dict = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        s = line.strip()
        if "=" not in s or s.startswith("#"):
            continue
        key, _, rhs = s.partition("=")
        out[key.strip()] = _parse_value(rhs)
    return out


def write_config(
    path: Path, output_dir: str | None, port: int | None, lang: str
) -> None:
    """Write a minimal config.py — only the fields the user customized."""
    lines = [
        "# ============================================================",
        "#  Generated by the YTDL-Kuzalo configuration wizard.",
        "#  Re-run via Start Menu > Edit YTDL-Kuzalo settings.",
        "# ============================================================",
        "",
        f"LANG = {lang!r}",
    ]
    if output_dir is not None:
        lines += ["", f"OUTPUT_DIR = {output_dir!r}"]
    if port is not None:
        lines += ["", f"PORT = {port}"]
    lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


# ============================================================ daemon control

def _restart_daemon_best_effort(old_port: int, new_port: int) -> None:
    """Tell the running daemon to shut down, then spawn a fresh instance.

    Silent on every failure — this is convenience, not load-bearing. Inno
    starts the daemon itself during the post-install step, so the
    install-time wizard run doesn't rely on this path.
    """
    import subprocess
    import time
    import urllib.request

    # 1) Shut down whatever daemon is on either port (old or new).
    for p in {old_port, new_port}:
        try:
            req = urllib.request.Request(
                f"http://127.0.0.1:{p}/shutdown", method="POST"
            )
            urllib.request.urlopen(req, timeout=2)  # noqa: S310
        except Exception:
            pass

    # 2) Wait briefly for the OS to release the socket.
    time.sleep(1.0)

    # 3) Re-launch the bundled daemon (frozen-mode only — in source mode we
    #    don't know where the user installed pythonw, so leave it alone).
    if not is_frozen():
        return
    server_exe = Path(sys.executable).parent / "ytdl-kuzalo-server.exe"
    if not server_exe.is_file():
        return
    DETACHED_PROCESS = 0x00000008
    CREATE_NEW_PROCESS_GROUP = 0x00000200
    try:
        subprocess.Popen(
            [str(server_exe)],
            creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP,
            close_fds=True,
        )
    except Exception:
        pass


# ============================================================ wizard window

class Wizard(tk.Tk):
    def __init__(self, config_path: Path):
        super().__init__()
        self.config_path = config_path
        self.exit_code = 1  # default: cancelled

        existing = load_existing(config_path)

        # ---- language: existing config wins, else system detection ----
        existing_lang = existing.get("LANG")
        self.lang = existing_lang if existing_lang in T else detect_system_language()
        self.t = T[self.lang]
        self.lang_var = tk.StringVar(
            value=next(lab for c, lab in LANGUAGES if c == self.lang)
        )

        # ---- output folder: checkbox checked iff existing != default ----
        existing_out = existing.get("OUTPUT_DIR")
        if existing_out:
            try:
                is_default = (
                    Path(str(existing_out)).resolve() == DEFAULT_OUTPUT.resolve()
                )
            except (OSError, ValueError):
                is_default = (str(existing_out) == str(DEFAULT_OUTPUT))
            self.use_folder = tk.BooleanVar(value=not is_default)
            self.folder_var = tk.StringVar(value=str(existing_out))
        else:
            self.use_folder = tk.BooleanVar(value=False)
            self.folder_var = tk.StringVar(value=str(DEFAULT_OUTPUT))

        # ---- port: checkbox checked iff existing != default ----
        existing_port = existing.get("PORT")
        if isinstance(existing_port, int) and existing_port != DEFAULT_PORT:
            self.use_port = tk.BooleanVar(value=True)
            self.port_var = tk.StringVar(value=str(existing_port))
            self._initial_port = existing_port
        else:
            self.use_port = tk.BooleanVar(value=False)
            self.port_var = tk.StringVar(value=str(DEFAULT_PORT))
            self._initial_port = DEFAULT_PORT

        self._info_open = {"folder": False, "port": False}

        # ---- window setup ----
        self.title(self.t["title"])
        self.resizable(False, False)
        self._set_icon()
        self._build_ui()
        self._apply_translations()
        self._sync_visibility()
        self._center()
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.bind("<Escape>", lambda _e: self._cancel())
        self.bind("<Return>", lambda _e: self._save())

    # ---------- helpers ----------

    def _set_icon(self) -> None:
        # Frozen: PyInstaller drops datas at sys._MEIPASS / "assets" / ...
        # Source: <project>/assets/logo.ico
        if is_frozen() and hasattr(sys, "_MEIPASS"):
            ico = Path(sys._MEIPASS) / "assets" / "logo.ico"
        else:
            ico = (
                Path(__file__).resolve().parent.parent.parent
                / "assets" / "logo.ico"
            )
        if ico.is_file():
            try:
                self.iconbitmap(str(ico))
            except tk.TclError:
                pass

    def _center(self) -> None:
        """Call ONCE in __init__ — never on resize/state-change events."""
        self.update_idletasks()
        w = self.winfo_reqwidth()
        h = self.winfo_reqheight()
        x = (self.winfo_screenwidth() - w) // 2
        y = (self.winfo_screenheight() - h) // 3
        self.geometry(f"+{x}+{y}")

    # ---------- UI ----------

    def _build_ui(self) -> None:
        root = ttk.Frame(self, padding=18)
        root.grid(row=0, column=0, sticky="nsew")

        # ===== Header: title + language picker on the right =====
        header = ttk.Frame(root)
        header.grid(row=0, column=0, columnspan=3, sticky="we")
        header.columnconfigure(0, weight=1)
        self.title_lbl = ttk.Label(header, font=("Segoe UI", 13, "bold"))
        self.title_lbl.grid(row=0, column=0, sticky="w")
        self.subtitle_lbl = ttk.Label(header, foreground="#555")
        self.subtitle_lbl.grid(row=1, column=0, sticky="w", pady=(2, 0))

        lang_box = ttk.Frame(header)
        lang_box.grid(row=0, column=1, rowspan=2, sticky="ne")
        self.lang_lbl = ttk.Label(lang_box)
        self.lang_lbl.grid(row=0, column=0, padx=(0, 6))
        self._flag_images = {c: make_flag_image(c) for c, _ in LANGUAGES}
        self.flag_lbl = ttk.Label(lang_box, image=self._flag_images[self.lang])
        self.flag_lbl.grid(row=0, column=1, padx=(0, 4))
        self.lang_combo = ttk.Combobox(
            lang_box,
            textvariable=self.lang_var,
            values=[lab for _, lab in LANGUAGES],
            state="readonly",
            width=12,
        )
        self.lang_combo.grid(row=0, column=2)
        self.lang_combo.bind("<<ComboboxSelected>>", self._on_lang_change)

        ttk.Separator(root).grid(
            row=1, column=0, columnspan=3, sticky="we", pady=(12, 12)
        )

        # ===== Optional folder section =====
        fs = ttk.Frame(root)
        fs.grid(row=2, column=0, columnspan=3, sticky="we")
        fs.columnconfigure(1, weight=1)

        self.folder_check = ttk.Checkbutton(
            fs, variable=self.use_folder, command=self._sync_visibility
        )
        self.folder_check.grid(row=0, column=0, columnspan=3, sticky="w")

        self.folder_default_lbl = ttk.Label(fs, foreground="#666")
        self.folder_default_lbl.grid(
            row=1, column=0, columnspan=3, sticky="w", padx=(22, 0)
        )

        self.folder_info_btn = ttk.Button(
            fs, command=lambda: self._toggle_info("folder")
        )
        self.folder_info_btn.grid(
            row=2, column=0, columnspan=3, sticky="w",
            padx=(20, 0), pady=(2, 0),
        )

        self.folder_info_lbl = ttk.Label(
            fs, foreground="#444", wraplength=520, justify="left"
        )

        self.folder_picker = ttk.Frame(fs)
        self.folder_picker.columnconfigure(1, weight=1)
        self.folder_label = ttk.Label(self.folder_picker)
        self.folder_label.grid(
            row=0, column=0, sticky="w", padx=(20, 6), pady=(4, 0)
        )
        ttk.Entry(
            self.folder_picker, textvariable=self.folder_var, width=46
        ).grid(row=0, column=1, sticky="we", padx=6, pady=(4, 0))
        self.browse_btn = ttk.Button(self.folder_picker, command=self._browse)
        self.browse_btn.grid(row=0, column=2, padx=6, pady=(4, 0))

        # ===== Optional port section =====
        ps = ttk.Frame(root)
        ps.grid(row=3, column=0, columnspan=3, sticky="we", pady=(12, 0))
        ps.columnconfigure(2, weight=1)

        self.port_check = ttk.Checkbutton(
            ps, variable=self.use_port, command=self._sync_visibility
        )
        self.port_check.grid(row=0, column=0, sticky="w")
        self.port_warning_lbl = ttk.Label(ps, foreground="#a00000")
        self.port_warning_lbl.grid(row=0, column=1, sticky="w", padx=(6, 0))

        self.port_info_btn = ttk.Button(
            ps, command=lambda: self._toggle_info("port")
        )
        self.port_info_btn.grid(
            row=1, column=0, columnspan=3, sticky="w",
            padx=(20, 0), pady=(2, 0),
        )

        self.port_info_lbl = ttk.Label(
            ps, foreground="#444", wraplength=520, justify="left"
        )

        self.port_picker = ttk.Frame(ps)
        self.port_label = ttk.Label(self.port_picker)
        self.port_label.grid(
            row=0, column=0, sticky="w", padx=(20, 6), pady=(4, 0)
        )
        ttk.Entry(self.port_picker, textvariable=self.port_var, width=8).grid(
            row=0, column=1, sticky="w", padx=6, pady=(4, 0)
        )

        # ===== Action buttons =====
        btns = ttk.Frame(root)
        btns.grid(row=4, column=0, columnspan=3, sticky="e", pady=(18, 0))
        self.cancel_btn = ttk.Button(btns, command=self._cancel)
        self.cancel_btn.grid(row=0, column=0, padx=(0, 8))
        self.save_btn = ttk.Button(btns, command=self._save)
        self.save_btn.grid(row=0, column=1)

    def _apply_translations(self) -> None:
        t = self.t
        self.title(t["title"])
        self.title_lbl.configure(text=t["title"])
        self.subtitle_lbl.configure(text=t["subtitle"])
        self.lang_lbl.configure(text=t["language"])
        self.folder_check.configure(text=t["use_folder"])
        self.folder_default_lbl.configure(text=t["folder_default"])
        self.folder_label.configure(text=t["folder_label"])
        self.browse_btn.configure(text=t["browse"])
        self.folder_info_lbl.configure(text=t["info_folder"])
        self.port_check.configure(text=t["use_port"])
        self.port_warning_lbl.configure(text=t["not_recommended"])
        self.port_label.configure(text=t["port_label"])
        self.port_info_lbl.configure(text=t["info_port"])
        self.cancel_btn.configure(text=t["cancel"])
        self.save_btn.configure(text=t["save"])
        self._update_info_buttons()

    def _update_info_buttons(self) -> None:
        t = self.t
        self.folder_info_btn.configure(
            text=t["less_info"] if self._info_open["folder"] else t["more_info"]
        )
        self.port_info_btn.configure(
            text=t["less_info"] if self._info_open["port"] else t["more_info"]
        )

    # ---------- event handlers ----------

    def _on_lang_change(self, _event=None) -> None:
        label = self.lang_var.get()
        for code, lab in LANGUAGES:
            if lab == label:
                self.lang = code
                self.t = T[code]
                self.flag_lbl.configure(image=self._flag_images[code])
                self._apply_translations()
                return

    def _toggle_info(self, key: str) -> None:
        self._info_open[key] = not self._info_open[key]
        self._sync_visibility()

    def _sync_visibility(self) -> None:
        # Folder picker
        if self.use_folder.get():
            self.folder_picker.grid(row=3, column=0, columnspan=3, sticky="we")
        else:
            self.folder_picker.grid_remove()
        # Folder info
        if self._info_open["folder"]:
            self.folder_info_lbl.grid(
                row=4, column=0, columnspan=3, sticky="we",
                padx=(20, 0), pady=(4, 0),
            )
        else:
            self.folder_info_lbl.grid_remove()
        # Port picker
        if self.use_port.get():
            self.port_picker.grid(row=2, column=0, columnspan=3, sticky="w")
        else:
            self.port_picker.grid_remove()
        # Port info
        if self._info_open["port"]:
            self.port_info_lbl.grid(
                row=3, column=0, columnspan=3, sticky="we",
                padx=(20, 0), pady=(4, 0),
            )
        else:
            self.port_info_lbl.grid_remove()
        self._update_info_buttons()
        self.update_idletasks()
        # Do NOT call self._center() here — see TKINTER-WIZARD-PATTERNS gotcha #2.

    def _browse(self) -> None:
        d = filedialog.askdirectory(
            initialdir=self.folder_var.get(), parent=self
        )
        if d:
            self.folder_var.set(d.replace("/", "\\"))

    # ---------- save / cancel ----------

    def _resolve_folder(self) -> str | None | object:
        """None = silent default, str = override, sentinel = validation failed."""
        if not self.use_folder.get():
            return None
        path = self.folder_var.get().strip()
        if not path:
            messagebox.showerror(
                self.t["err_folder_title"], self.t["err_folder_msg"], parent=self
            )
            return _INVALID
        return path

    def _resolve_port(self) -> int | None | object:
        if not self.use_port.get():
            return None
        try:
            p = int(self.port_var.get().strip())
            if not (1024 <= p <= 65535):
                raise ValueError
            return p
        except ValueError:
            messagebox.showerror(
                self.t["err_port_title"], self.t["err_port_msg"], parent=self
            )
            return _INVALID

    def _save(self) -> None:
        folder = self._resolve_folder()
        if folder is _INVALID:
            return
        port = self._resolve_port()
        if port is _INVALID:
            return

        try:
            write_config(self.config_path, folder, port, self.lang)
        except OSError as e:
            messagebox.showerror(
                self.t["save_failed_title"], str(e), parent=self
            )
            return

        # Best-effort: tell the running daemon (if any) to pick up the new
        # settings now. Skipped during install (no daemon yet) — Inno starts
        # it freshly afterwards.
        _restart_daemon_best_effort(
            old_port=self._initial_port,
            new_port=port if isinstance(port, int) else DEFAULT_PORT,
        )

        self.exit_code = 0
        self.destroy()

    def _cancel(self) -> None:
        self.exit_code = 1
        self.destroy()


_INVALID = object()  # sentinel for validation failures


# ============================================================ entry point

def main() -> int:
    parser = argparse.ArgumentParser(prog="ytdl-kuzalo-wizard")
    parser.add_argument(
        "--config", type=Path, default=None,
        help="Override the config.py path (default: <app_dir>/config.py).",
    )
    args = parser.parse_args()
    cfg = args.config or default_config_path()
    app = Wizard(cfg)
    app.mainloop()
    return app.exit_code


if __name__ == "__main__":
    sys.exit(main())
