import queue
import shutil
import subprocess
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk


FORMATS = {
    "MP3": ("mp3", "libmp3lame", True),
    "WAV": ("wav", "pcm_s16le", False),
    "FLAC": ("flac", "flac", False),
    "M4A": ("m4a", "aac", True),
    "AAC": ("aac", "aac", True),
    "OGG": ("ogg", "libvorbis", True),
    "OPUS": ("opus", "libopus", True),
}
BITRATES = ("128", "192", "256", "320")
INPUT_TYPES = (
    "*.mp3 *.wav *.flac *.m4a *.aac *.ogg *.opus *.wma "
    "*.aif *.aiff *.ape *.mp4 *.webm"
)


def build_ffmpeg_command(ffmpeg, source, destination, format_name, bitrate):
    extension, codec, lossy = FORMATS[format_name]
    command = [
        ffmpeg,
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(source),
        "-vn",
        "-c:a",
        codec,
    ]
    if lossy:
        command.extend(["-b:a", bitrate + "k"])
    if format_name == "M4A":
        command.extend(["-f", "mp4"])
    elif format_name == "AAC":
        command.extend(["-f", "adts"])
    command.append(str(destination))
    return command


def unique_output_path(folder, source, extension):
    destination = folder / (source.stem + "." + extension)
    index = 1
    while destination.exists():
        destination = folder / (source.stem + " (" + str(index) + ")." + extension)
        index += 1
    return destination


class AudioConverter:
    def __init__(self, root):
        self.root = root
        self.root.title("音频转换器 v1.0.0")
        self.root.geometry("1400x800")
        self.root.minsize(680, 500)
        self.root.configure(bg="#f4f6fa")

        self.files = []
        self.events = queue.Queue()
        self.cancel_event = threading.Event()
        self.worker = None
        self.is_running = False
        self.close_when_finished = False

        bundled_ffmpeg = Path(__file__).resolve().with_name("ffmpeg.exe")
        self.ffmpeg_var = tk.StringVar(
            value=str(bundled_ffmpeg) if bundled_ffmpeg.is_file()
            else (shutil.which("ffmpeg") or "")
        )
        self.output_var = tk.StringVar()
        self.format_var = tk.StringVar(value="MP3")
        self.bitrate_var = tk.StringVar(value="192")
        self.status_var = tk.StringVar(value="添加音频文件开始转换")

        self._setup_style()
        self._build_ui()
        self._refresh_ffmpeg_status()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(100, self._poll_events)

    def _setup_style(self):
        self.style = ttk.Style(self.root)
        self.style.theme_use("clam")
        self.style.configure(".", font=("Microsoft YaHei UI", 10))
        self.style.configure("TFrame", background="#f4f6fa")
        self.style.configure("TLabel", background="#f4f6fa", foreground="#172033")
        self.style.configure("Title.TLabel", font=("Microsoft YaHei UI", 20, "bold"))
        self.style.configure("Hint.TLabel", foreground="#64748b")
        self.style.configure("Accent.TButton", background="#2563eb", foreground="white", padding=(18, 9))
        self.style.map("Accent.TButton", background=[("active", "#1d4ed8")])
        self.style.configure("Treeview", rowheight=30, background="white", fieldbackground="white")
        self.style.configure("Treeview.Heading", font=("Microsoft YaHei UI", 9, "bold"))

    def _build_ui(self):
        outer = ttk.Frame(self.root, padding=20)
        outer.pack(fill="both", expand=True)

        header = ttk.Frame(outer)
        header.pack(fill="x", pady=(0, 14))
        ttk.Label(header, text="音频转换器", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            header,
            text="批量转换本地音频文件 · 转换由 FFmpeg 完成",
            style="Hint.TLabel",
        ).pack(anchor="w", pady=(3, 0))

        toolbar = ttk.Frame(outer)
        toolbar.pack(fill="x", pady=(0, 10))
        self.add_button = ttk.Button(toolbar, text="添加音频", command=self._add_files)
        self.add_button.pack(side="left")
        self.remove_button = ttk.Button(toolbar, text="移除选中", command=self._remove_selected)
        self.remove_button.pack(side="left", padx=(8, 0))
        self.clear_button = ttk.Button(toolbar, text="清空列表", command=self._clear_files)
        self.clear_button.pack(side="left", padx=(8, 0))
        self.start_button = ttk.Button(
            toolbar,
            text="开始转换",
            style="Accent.TButton",
            command=self._start_conversion,
        )
        self.start_button.pack(side="right")

        list_frame = ttk.Frame(outer)
        list_frame.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(
            list_frame,
            columns=("format", "path"),
            show="headings",
            selectmode="extended",
        )
        self.tree.heading("format", text="格式")
        self.tree.heading("path", text="文件路径")
        self.tree.column("format", width=75, anchor="center", stretch=False)
        self.tree.column("path", width=600)
        scrollbar = ttk.Scrollbar(list_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.tree.bind("<Delete>", lambda _event: self._remove_selected())

        settings = ttk.LabelFrame(outer, text="转换设置", padding=12)
        settings.pack(fill="x", pady=(14, 0))

        ttk.Label(settings, text="输出格式").grid(row=0, column=0, sticky="w")
        self.format_box = ttk.Combobox(
            settings,
            textvariable=self.format_var,
            values=tuple(FORMATS),
            state="readonly",
            width=10,
        )
        self.format_box.grid(row=0, column=1, sticky="w", padx=(8, 24))
        self.format_box.bind("<<ComboboxSelected>>", self._format_changed)

        ttk.Label(settings, text="音频码率").grid(row=0, column=2, sticky="w")
        self.bitrate_box = ttk.Combobox(
            settings,
            textvariable=self.bitrate_var,
            values=BITRATES,
            state="readonly",
            width=7,
        )
        self.bitrate_box.grid(row=0, column=3, sticky="w", padx=8)
        ttk.Label(settings, text="kb/s（有损格式）", style="Hint.TLabel").grid(
            row=0, column=4, sticky="w"
        )

        ttk.Label(settings, text="输出文件夹").grid(row=1, column=0, sticky="w", pady=(12, 0))
        self.output_entry = ttk.Entry(settings, textvariable=self.output_var)
        self.output_entry.grid(row=1, column=1, columnspan=3, sticky="ew", padx=(8, 8), pady=(12, 0))
        self.output_button = ttk.Button(settings, text="浏览…", command=self._choose_output)
        self.output_button.grid(row=1, column=4, sticky="e", pady=(12, 0))
        settings.columnconfigure(3, weight=1)

        ffmpeg_row = ttk.Frame(outer)
        ffmpeg_row.pack(fill="x", pady=(12, 0))
        ttk.Label(ffmpeg_row, text="FFmpeg").pack(side="left")
        self.ffmpeg_entry = ttk.Entry(ffmpeg_row, textvariable=self.ffmpeg_var)
        self.ffmpeg_entry.pack(side="left", fill="x", expand=True, padx=8)
        self.ffmpeg_button = ttk.Button(ffmpeg_row, text="选择 ffmpeg.exe", command=self._choose_ffmpeg)
        self.ffmpeg_button.pack(side="left")
        self.ffmpeg_status = ttk.Label(outer, style="Hint.TLabel")
        self.ffmpeg_status.pack(anchor="w", pady=(4, 0))

        footer = ttk.Frame(outer)
        footer.pack(fill="x", pady=(14, 0))
        self.progress = ttk.Progressbar(footer, mode="determinate")
        self.progress.pack(side="left", fill="x", expand=True, padx=(0, 12))
        self.stop_button = ttk.Button(footer, text="停止队列", command=self._stop_conversion)
        self.stop_button.pack(side="right", padx=(0, 8))
        self.stop_button.state(["disabled"])
        ttk.Label(outer, textvariable=self.status_var, style="Hint.TLabel").pack(anchor="w", pady=(8, 0))

    def _refresh_ffmpeg_status(self):
        executable = self._resolve_ffmpeg()
        if executable:
            self.ffmpeg_status.configure(text="已找到 FFmpeg：" + executable, foreground="#16803c")
        else:
            self.ffmpeg_status.configure(
                text="未找到 FFmpeg。请安装 FFmpeg，或选择 ffmpeg.exe 后再开始转换。",
                foreground="#b45309",
            )

    def _resolve_ffmpeg(self):
        value = self.ffmpeg_var.get().strip().strip('"')
        if not value:
            return None
        path = shutil.which(value)
        if path:
            return path
        candidate = Path(value).expanduser()
        if candidate.is_file():
            return str(candidate.resolve())
        return None

    def _add_files(self):
        paths = filedialog.askopenfilenames(
            title="选择音频文件",
            filetypes=[
                ("音频文件", INPUT_TYPES),
                ("所有文件", "*.*"),
            ],
        )
        if not paths:
            return
        added = 0
        for value in paths:
            path = str(Path(value).resolve())
            if path not in self.files:
                self.files.append(path)
                self.tree.insert("", "end", iid=path, values=(Path(path).suffix.lstrip(".").upper(), path))
                added += 1
        if not self.output_var.get():
            self.output_var.set(str(Path(self.files[0]).parent / "converted"))
        self.status_var.set("已添加 " + str(added) + " 个文件，共 " + str(len(self.files)) + " 个")

    def _remove_selected(self):
        selected = self.tree.selection()
        for path in selected:
            self.tree.delete(path)
            if path in self.files:
                self.files.remove(path)
        self.status_var.set("列表中有 " + str(len(self.files)) + " 个文件")

    def _clear_files(self):
        self.files.clear()
        for item in self.tree.get_children():
            self.tree.delete(item)
        self.progress["value"] = 0
        self.status_var.set("文件列表已清空")

    def _choose_output(self):
        folder = filedialog.askdirectory(title="选择输出文件夹", mustexist=True)
        if folder:
            self.output_var.set(folder)

    def _choose_ffmpeg(self):
        path = filedialog.askopenfilename(
            title="选择 FFmpeg 可执行文件",
            filetypes=[("FFmpeg", "ffmpeg.exe"), ("可执行文件", "*.exe"), ("所有文件", "*.*")],
        )
        if path:
            self.ffmpeg_var.set(path)
            self._refresh_ffmpeg_status()

    def _format_changed(self, _event=None):
        if FORMATS[self.format_var.get()][2]:
            self.bitrate_box.state(["!disabled"])
        else:
            self.bitrate_box.state(["disabled"])

    def _set_running(self, running):
        self.is_running = running
        controls = (
            self.add_button,
            self.remove_button,
            self.clear_button,
            self.format_box,
            self.output_entry,
            self.output_button,
            self.ffmpeg_entry,
            self.ffmpeg_button,
        )
        for control in controls:
            control.state(["disabled"] if running else ["!disabled"])
        self.start_button.state(["disabled"] if running else ["!disabled"])
        self.stop_button.state(["!disabled"] if running else ["disabled"])

    def _start_conversion(self):
        if not self.files:
            messagebox.showwarning("提示", "请先添加至少一个音频文件。", parent=self.root)
            return
        ffmpeg = self._resolve_ffmpeg()
        if not ffmpeg:
            messagebox.showerror(
                "未找到 FFmpeg",
                "请安装 FFmpeg 并加入 PATH，或点击“选择 ffmpeg.exe”指定程序位置。",
                parent=self.root,
            )
            self._refresh_ffmpeg_status()
            return
        output = self.output_var.get().strip()
        if not output:
            messagebox.showwarning("提示", "请选择输出文件夹。", parent=self.root)
            return
        output_folder = Path(output).expanduser()
        try:
            output_folder.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            messagebox.showerror("无法创建输出文件夹", str(error), parent=self.root)
            return

        self.cancel_event.clear()
        self.progress.configure(maximum=len(self.files), value=0)
        self.status_var.set("正在准备转换…")
        self._set_running(True)
        self.worker = threading.Thread(
            target=self._convert_files,
            args=(ffmpeg, list(self.files), output_folder, self.format_var.get(), self.bitrate_var.get()),
            daemon=True,
        )
        self.worker.start()

    def _convert_files(self, ffmpeg, files, output_folder, format_name, bitrate):
        extension = FORMATS[format_name][0]
        completed = 0
        failed = 0
        for index, value in enumerate(files, start=1):
            if self.cancel_event.is_set():
                break
            source = Path(value)
            destination = unique_output_path(output_folder, source, extension)
            self.events.put(("current", index, len(files), source.name))
            try:
                result = subprocess.run(
                    build_ffmpeg_command(ffmpeg, source, destination, format_name, bitrate),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    check=False,
                )
                if result.returncode == 0:
                    completed += 1
                    self.events.put(("result", True, source.name, str(destination)))
                else:
                    failed += 1
                    if destination.exists():
                        destination.unlink()
                    details = (result.stderr or "").strip()
                    self.events.put(("result", False, source.name, details or "FFmpeg 返回错误码 " + str(result.returncode)))
            except OSError as error:
                failed += 1
                if destination.exists():
                    destination.unlink()
                self.events.put(("result", False, source.name, str(error)))
            self.events.put(("progress", index))
        self.events.put(("finished", completed, failed, self.cancel_event.is_set()))

    def _stop_conversion(self):
        if self.is_running:
            self.cancel_event.set()
            self.stop_button.state(["disabled"])
            self.status_var.set("正在停止队列；当前文件完成后将停止…")

    def _poll_events(self):
        try:
            while True:
                event = self.events.get_nowait()
                if event[0] == "current":
                    self.status_var.set("正在转换 " + str(event[1]) + "/" + str(event[2]) + "：" + event[3])
                elif event[0] == "result":
                    if event[1]:
                        self.status_var.set("已完成：" + event[2] + " → " + Path(event[3]).name)
                    else:
                        self.status_var.set("转换失败：" + event[2])
                        messagebox.showwarning(
                            "转换失败",
                            event[2] + "\n\n" + event[3],
                            parent=self.root,
                        )
                elif event[0] == "progress":
                    self.progress["value"] = event[1]
                elif event[0] == "finished":
                    completed, failed, cancelled = event[1:]
                    self._set_running(False)
                    if cancelled:
                        self.status_var.set(
                            "队列已停止：成功 " + str(completed) + " 个，失败 " + str(failed) + " 个"
                        )
                    else:
                        self.status_var.set(
                            "转换完成：成功 " + str(completed) + " 个，失败 " + str(failed) + " 个"
                        )
                    if self.close_when_finished:
                        self.root.destroy()
                        return
        except queue.Empty:
            pass
        self.root.after(100, self._poll_events)

    def _on_close(self):
        if self.is_running:
            if not messagebox.askyesno("退出", "转换任务仍在运行。停止队列并退出吗？", parent=self.root):
                return
            self.close_when_finished = True
            self.cancel_event.set()
            self.status_var.set("正在停止任务…")
        else:
            self.root.destroy()


def main():
    root = tk.Tk()
    AudioConverter(root)
    root.mainloop()


if __name__ == "__main__":
    main()
