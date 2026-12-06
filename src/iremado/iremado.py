#!/usr/bin/python3
# いれ窓 (IreMado) - DEBファイルをかんたんに入れるインストーラー
# Copyright (c) 2026 飯田顕治
# MIT License

import json
import os
import re
import shutil
import subprocess
import sys
import ast
import signal
import tempfile
import threading
import time

from PySide6.QtCore import (Qt, QThread, Signal, QProcess, QByteArray, QSize, QUrl,
                            QStandardPaths, QFileSystemWatcher, QTimer, QLockFile,
                            QCoreApplication)
from PySide6.QtGui import QPixmap, QIcon, QFont, QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QApplication, QWidget, QMainWindow, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QFileDialog, QFrame, QProgressBar, QPlainTextEdit, QCheckBox,
    QMessageBox, QScrollArea, QGridLayout, QMenu, QDialog, QTabWidget,
    QDialogButtonBox, QSizePolicy, QLineEdit, QTableWidget, QTableWidgetItem,
    QHeaderView, QAbstractItemView,
)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import debinfo  # noqa: E402
from debinfo import OK, INFO, WARN, DANGER, BLOCK  # noqa: E402

APP_NAME = "いれ窓"
APP_VERSION = "0.3.0"
DESKTOP_ID = "iremado.desktop"
DEB_MIME = "application/vnd.debian.binary-package"
HELPER = "/usr/lib/iremado/iremado-helper"
GITHUB_URL = "https://github.com/kenjiiida-commits/IreMado"
HISTORY_PATH = os.path.join(os.path.expanduser("~"), ".local", "share", "iremado", "history.json")
HISTORY_MAX = 500
AUTOSTART_PATH = os.path.join(os.path.expanduser("~"), ".config", "autostart", "iremado-watch.desktop")
WATCH_PID = os.path.join(os.path.expanduser("~"), ".cache", "iremado", "watch.pid")
TAZUNE_URL = "https://github.com/kenjiiida-commits/TazuneMado"

LEVEL_STYLE = {
    OK: ("✅", "#e8f5e9", "#2e7d32"),
    INFO: ("ℹ️", "#e3f2fd", "#1565c0"),
    WARN: ("⚠️", "#fff8e1", "#b26a00"),
    DANGER: ("⛔", "#ffebee", "#c62828"),
    BLOCK: ("🚫", "#ffebee", "#c62828"),
}

STYLE = """
QMainWindow, QWidget#root { background: #f7f7fa; }
QLabel { color: #222; }
QFrame#card { background: white; border: 1px solid #e0e0e6; border-radius: 12px; }
QFrame#drop { background: white; border: 3px dashed #b0b8c8; border-radius: 16px; }
QFrame#drop[hover="true"] { background: #eef4ff; border-color: #3d7bfd; }
QPushButton { padding: 8px 16px; border-radius: 8px; border: 1px solid #c8c8d0;
              background: white; font-size: 14px; }
QPushButton:hover { background: #f0f0f5; }
QPushButton:disabled { color: #aaa; background: #f2f2f2; }
QPushButton#primary { background: #3d7bfd; color: white; border: none;
                      font-size: 16px; font-weight: bold; padding: 10px 24px; }
QPushButton#primary:hover { background: #2f68e0; }
QPushButton#primary:disabled { background: #a9c2f5; }
QPushButton#danger { color: #c62828; border-color: #e7a8a8; }
QProgressBar { border: 1px solid #c8c8d0; border-radius: 6px; text-align: center;
               height: 22px; background: white; }
QProgressBar::chunk { background: #3d7bfd; border-radius: 5px; }
"""


def friendly_error(code, log):
    """失敗の理由を、やさしい日本語にする"""
    if code == 126:
        return "パスワードの入力が取り消されました。もう一度ボタンを押せば、やり直せます。"
    if code == 127:
        return ("パスワードが違うか、このユーザーには管理者の許可がありません。"
                "Ubuntuにログインするときのパスワードを入れてください。")
    if "IREMADO-ERROR: checksum-mismatch" in log or "package-mismatch" in log:
        return ("確認したあとにファイルが変わりました。安全のため中止しました。"
                "ファイルを開き直してください。")
    if "IREMADO-ERROR: protected" in log:
        return "Ubuntuが動くために必要な部品なので、いれ窓では消せません。"
    if "Could not get lock" in log or "is held by process" in log \
            or "Unable to acquire the dpkg frontend lock" in log:
        return ("ほかのソフトの更新（アップデート）が動いているため、待っても始められませんでした。"
                "数分待ってから、もう一度ためしてください。")
    if "dpkg was interrupted" in log:
        return ("前回のインストールが途中で止まったままになっています。"
                "下の「修復する」ボタンを押してから、もう一度ためしてください。")
    if "No space left" in log:
        return "パソコンの空き容量が足りません。いらないファイルを消してから、もう一度ためしてください。"
    if "Temporary failure resolving" in log or "Unable to fetch" in log \
            or "Could not resolve" in log:
        return ("必要な部品をダウンロードできませんでした。"
                "インターネットにつながっているか確かめてください。")
    if "Unmet dependencies" in log or "unmet dependencies" in log \
            or "Depends:" in log and "but it is not" in log:
        return ("このソフトに必要な部品が、このUbuntuでは見つかりませんでした。"
                "ほかのUbuntuの版向けに作られたファイルかもしれません。"
                "配布ページで「Ubuntu 26.04」用のファイルがないか探してください。")
    if "wrong architecture" in log or "package architecture" in log:
        return "このパソコン向けのファイルではありません（amd64 用などを選んでください）。"
    if "not a Debian format archive" in log or "corrupted" in log \
            or "unexpected end of file" in log:
        return "ファイルが壊れているようです。もう一度ダウンロードしてください。"
    if "trying to overwrite" in log:
        return ("このソフトのファイルが、すでに入っている別のソフトとぶつかりました。"
                "同じようなソフトが入っていないか確かめてください。")
    if "subprocess" in log and "returned error exit status" in log:
        return ("ソフトの中の設定処理でエラーが起きました。"
                "作者に「くわしい記録」を送ると、直してもらえるかもしれません。")
    return "うまくいきませんでした。「くわしい記録を見る」で原因を確かめられます。"


# ---------------------------------------------------------------- 調べる作業

class AnalyzeThread(QThread):
    """1つ以上のDEBファイルを順番に調べる"""
    progress = Signal(int, int, str)
    done = Signal(list)

    def __init__(self, paths):
        super().__init__()
        self.paths = list(paths)

    def run(self):
        result = []
        for i, path in enumerate(self.paths):
            self.progress.emit(i + 1, len(self.paths), os.path.basename(path))
            try:
                info = debinfo.analyze(path)
            except Exception as e:  # 予想外のエラーでも画面は止めない
                info = debinfo.DebInfo(path=path)
                info.error = f"ファイルを調べている途中でエラーが起きました: {e}"
            result.append(info)
        self.done.emit(result)


class LatestThread(QThread):
    """GitHub に新しい版が出ていないか調べる"""
    done = Signal(str, object)

    def __init__(self, package, owner, repo):
        super().__init__()
        self.package, self.owner, self.repo = package, owner, repo

    def run(self):
        self.done.emit(self.package, debinfo.github_release(self.owner, self.repo))


class UpdateCheckThread(QThread):
    """DEB から入れた GitHub のソフトを全部調べる"""
    progress = Signal(int, int, str)
    done = Signal(list, int)

    def run(self):
        pkgs = debinfo.github_packages()
        items, failed = [], 0
        for i, p in enumerate(pkgs):
            self.progress.emit(i + 1, len(pkgs), p["name"])
            rel = debinfo.github_release(p["owner"], p["repo"])
            if not rel:
                failed += 1
                continue
            asset = debinfo.pick_deb_asset(rel, p["package"])
            item = dict(p)
            item.update({"latest": rel["version"], "page": rel["page"], "asset": asset})
            if asset:
                item["sha"], item["sha_from"] = debinfo.release_sha256(rel, asset)
            item["newer"] = bool(asset) and debinfo.compare_versions(rel["version"], "gt", p["version"])
            items.append(item)
        self.done.emit(items, failed)


class DownloadThread(QThread):
    """GitHub から DEB をダウンロードして、指紋を確かめる"""
    progress = Signal(int, int, str, int, int)
    done = Signal(list)

    def __init__(self, items, folder):
        super().__init__()
        self.items, self.folder = items, folder

    def run(self):
        results = []
        for i, it in enumerate(self.items):
            name = it["asset"]["name"]
            dest = unique_path(self.folder, name)
            try:
                debinfo.download_file(
                    it["asset"]["url"], dest,
                    lambda d, t, i=i, n=name: self.progress.emit(i + 1, len(self.items), n, d, t))
                results.append({"path": dest, "sha": it.get("sha", ""),
                                "sha_from": it.get("sha_from", ""), "error": ""})
            except Exception as e:
                results.append({"path": "", "sha": "", "sha_from": "", "name": name,
                                "error": f"{name} をダウンロードできませんでした（{e}）"})
        self.done.emit(results)


def unique_path(folder, name):
    os.makedirs(folder, exist_ok=True)
    base, ext = os.path.splitext(name)
    path = os.path.join(folder, name)
    n = 2
    while os.path.exists(path):
        path = os.path.join(folder, f"{base} ({n}){ext}")
        n += 1
    return path


def download_folder():
    d = QStandardPaths.writableLocation(QStandardPaths.DownloadLocation)
    return d or os.path.expanduser("~/Downloads")


def notify(title, body, wait_action=None):
    """画面のすみにお知らせを出す。wait_action を渡すとボタンを付けて、押されたら True"""
    cmd = ["notify-send", "--app-name=いれ窓", "--icon=iremado"]
    if wait_action:
        cmd += ["-A", f"open={wait_action}"]
    cmd += [title, body]
    try:
        if wait_action:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
            return r.stdout.strip() == "open"
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        pass
    return False


def self_command(*args):
    """いれ窓自身を起動するコマンド"""
    if os.path.exists("/usr/bin/iremado"):
        return ["/usr/bin/iremado", *args]
    return [sys.executable, os.path.abspath(__file__), *args]


def find_tazunemado():
    """たずね窓の起動用 .desktop を探す"""
    dirs = ["/usr/share/applications", os.path.expanduser("~/.local/share/applications")]
    for d in dirs:
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for n in names:
            if not n.endswith(".desktop"):
                continue
            path = os.path.join(d, n)
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    text = f.read(20000)
            except OSError:
                continue
            if "たずね窓" in text or "TazuneMado" in text or "tazunemado" in n.lower():
                return path
    return ""


def dock_list():
    r = subprocess.run(["gsettings", "get", "org.gnome.shell", "favorite-apps"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        return None
    text = r.stdout.strip()
    if text.startswith("@as"):
        text = text[3:].strip()
    try:
        val = ast.literal_eval(text)
        return list(val) if isinstance(val, (list, tuple)) else None
    except (ValueError, SyntaxError):
        return None


def add_to_dock(desktop_path):
    """左のドック（お気に入り）にソフトを置く。(成功, メッセージ)"""
    app_id = os.path.basename(desktop_path)
    apps = dock_list()
    if apps is None:
        return False, "ドックの設定を読めませんでした。"
    if app_id in apps:
        return True, "すでにドックに置いてあります。"
    apps.append(app_id)
    value = "[" + ", ".join("'" + a.replace("\\", "").replace("'", "") + "'" for a in apps) + "]"
    r = subprocess.run(["gsettings", "set", "org.gnome.shell", "favorite-apps", value],
                       capture_output=True, text=True)
    if r.returncode != 0:
        return False, "ドックに置けませんでした。" + r.stderr
    return True, "左のドックに置きました！"


# ---------------------------------------------------------------- ダウンロードフォルダーの見張り

def watch_enabled():
    return os.path.exists(AUTOSTART_PATH)


def watcher_running():
    try:
        with open(WATCH_PID) as f:
            pid = int(f.read().strip())
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            cmd = f.read().decode("utf-8", "replace")
        return pid if ("iremado" in cmd and "--watch" in cmd) else 0
    except (OSError, ValueError):
        return 0


def set_watch(enabled):
    if enabled:
        os.makedirs(os.path.dirname(AUTOSTART_PATH), exist_ok=True)
        with open(AUTOSTART_PATH, "w", encoding="utf-8") as f:
            f.write("[Desktop Entry]\nType=Application\nName=IreMado watcher\n"
                    "Name[ja]=いれ窓（ダウンロードの見張り）\n"
                    "Comment=Notify when a new .deb file is downloaded\n"
                    "Exec=iremado --watch\nIcon=iremado\nNoDisplay=true\n"
                    "X-GNOME-Autostart-enabled=true\n")
        if not watcher_running():
            subprocess.Popen(self_command("--watch"), start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        try:
            os.remove(AUTOSTART_PATH)
        except OSError:
            pass
        pid = watcher_running()
        if pid:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass


class DownloadWatcher:
    """ダウンロードフォルダーに新しい DEB が来たらお知らせする（画面なしで動く）"""

    def __init__(self):
        self.folder = download_folder()
        self.known = set(self.list_debs())
        self.pending = {}
        self.fs = QFileSystemWatcher([self.folder])
        self.fs.directoryChanged.connect(self.on_change)
        self.timer = QTimer()
        self.timer.timeout.connect(self.check_pending)
        self.timer.start(2000)

    def list_debs(self):
        try:
            return [n for n in os.listdir(self.folder) if n.lower().endswith(".deb")]
        except OSError:
            return []

    def on_change(self, _path):
        for n in self.list_debs():
            if n not in self.known and n not in self.pending:
                self.pending[n] = -1

    def check_pending(self):
        for n, last in list(self.pending.items()):
            path = os.path.join(self.folder, n)
            if not os.path.exists(path):
                del self.pending[n]
                continue
            if os.path.exists(path + ".part") or os.path.exists(path + ".crdownload"):
                continue
            size = os.path.getsize(path)
            if size > 0 and size == last:
                del self.pending[n]
                self.known.add(n)
                threading.Thread(target=self.ask, args=(path,), daemon=True).start()
            else:
                self.pending[n] = size

    @staticmethod
    def ask(path):
        if notify("新しいDEBファイルがダウンロードされました", os.path.basename(path),
                  wait_action="いれ窓で開く"):
            subprocess.Popen(self_command(path), start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def run_watcher():
    app = QCoreApplication(sys.argv)
    os.makedirs(os.path.dirname(WATCH_PID), exist_ok=True)
    lock = QLockFile(WATCH_PID + ".lock")
    if not lock.tryLock(100):
        return 0   # すでに見張っている
    with open(WATCH_PID, "w") as f:
        f.write(str(os.getpid()))
    signal.signal(signal.SIGTERM, lambda *_: app.quit())
    tick = QTimer()          # Python が SIGTERM を受け取れるように
    tick.timeout.connect(lambda: None)
    tick.start(500)
    w = DownloadWatcher()  # noqa: F841
    code = app.exec()
    lock.unlock()
    return code


# ---------------------------------------------------------------- 記録

def load_history():
    try:
        with open(HISTORY_PATH, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def add_history(entries):
    data = load_history() + entries
    data = data[-HISTORY_MAX:]
    try:
        os.makedirs(os.path.dirname(HISTORY_PATH), exist_ok=True)
        tmp = HISTORY_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, HISTORY_PATH)
    except OSError:
        pass


ACTION_NAMES = {"install": "インストール", "update": "更新", "reinstall": "入れ直し",
                "downgrade": "古い版に戻す", "remove": "アンインストール",
                "purge": "アンインストール（設定も）"}


class HistoryDialog(QDialog):
    """いれ窓で入れたり消したりしたソフトの記録"""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("いれ窓の記録")
        self.resize(760, 460)
        v = QVBoxLayout(self)
        v.addWidget(QLabel("いれ窓で入れたり消したりしたソフトの記録です（新しい順）。"
                           "ソフトを選んで、ここからアンインストールもできます。"))
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["日時", "したこと", "ソフト", "版", "結果"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.itemSelectionChanged.connect(self.update_buttons)
        v.addWidget(self.table)
        row = QHBoxLayout()
        self.state = QLabel("")
        row.addWidget(self.state, 1)
        self.remove_btn = QPushButton("🗑️ 選んだソフトをアンインストール")
        self.remove_btn.setObjectName("danger")
        self.remove_btn.clicked.connect(self.remove_selected)
        clear = QPushButton("記録を消す")
        clear.clicked.connect(self.clear)
        close = QPushButton("閉じる")
        close.clicked.connect(self.accept)
        row.addWidget(self.remove_btn)
        row.addWidget(clear)
        row.addWidget(close)
        v.addLayout(row)
        self.entries = []
        self.reload()

    def reload(self):
        self.entries = list(reversed(load_history()))
        self.table.setRowCount(len(self.entries))
        for r, e in enumerate(self.entries):
            when = time.strftime("%Y/%m/%d %H:%M", time.localtime(e.get("time", 0)))
            vals = [when, ACTION_NAMES.get(e.get("action"), e.get("action", "")),
                    e.get("name") or e.get("package", ""), e.get("version", ""),
                    "✅ 成功" if e.get("ok") else "❌ 失敗"]
            for c, val in enumerate(vals):
                self.table.setItem(r, c, QTableWidgetItem(str(val)))
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.update_buttons()

    def selected(self):
        rows = self.table.selectionModel().selectedRows()
        return self.entries[rows[0].row()] if rows else None

    def update_buttons(self):
        e = self.selected()
        if not e:
            self.remove_btn.setEnabled(False)
            self.state.setText("")
            return
        ver = debinfo.installed_version(e.get("package", ""))
        self.remove_btn.setEnabled(bool(ver) and not self.win.busy())
        self.state.setText(f"いま入っている版：{ver}" if ver else "いまは入っていません")

    def remove_selected(self):
        e = self.selected()
        if e:
            self.accept()
            self.win.uninstall_package(e.get("package", ""), e.get("name", ""))

    def clear(self):
        if QMessageBox.question(self, APP_NAME, "記録をすべて消しますか？\n（入っているソフトはそのままです）") \
                == QMessageBox.Yes:
            try:
                os.remove(HISTORY_PATH)
            except OSError:
                pass
            self.reload()


class UninstallDialog(QDialog):
    """アンインストールの確認（設定ごと消すかどうかも選ぶ）"""

    def __init__(self, parent, name, others):
        super().__init__(parent)
        self.setWindowTitle("アンインストールの確認")
        self.setMinimumWidth(560)
        v = QVBoxLayout(self)
        v.setSizeConstraint(QVBoxLayout.SetMinimumSize)
        t = QLabel(f"「{name}」をアンインストールします。")
        t.setStyleSheet("font-size: 16px; font-weight: bold;")
        v.addWidget(t)
        if others:
            w = QLabel("⚠️ 一緒に次のソフトも消えます：\n・" + "\n・".join(others[:20]))
            w.setStyleSheet("color: #b26a00;")
            v.addWidget(w)
        self.purge = QCheckBox("パソコン全体の設定ファイル（/etc など）も一緒に消す")
        v.addWidget(self.purge)
        note = QLabel("ふつうはチェックなしで大丈夫です。\n"
                      "入れ直したときに、前の設定のまま使えます。\n"
                      "ホームフォルダーの中のあなた個人の設定やファイルは、どちらでも消えません。")
        note.setStyleSheet("color: #666;")
        v.addWidget(note)
        bb = QDialogButtonBox()
        ok = bb.addButton("アンインストールする", QDialogButtonBox.AcceptRole)
        ok.setObjectName("danger")
        bb.addButton("やめる", QDialogButtonBox.RejectRole)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self.adjustSize()


# ---------------------------------------------------------------- 部品

class DropArea(QFrame):
    """ファイルを落とせる大きな枠"""
    clicked = Signal()
    updates = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("drop")
        self.setMinimumHeight(260)
        lay = QVBoxLayout(self)
        lay.setAlignment(Qt.AlignCenter)
        icon = QLabel("📦")
        icon.setAlignment(Qt.AlignCenter)
        icon.setStyleSheet("font-size: 64px;")
        t1 = QLabel("ここに DEBファイル をドラッグ＆ドロップ")
        t1.setAlignment(Qt.AlignCenter)
        t1.setStyleSheet("font-size: 20px; font-weight: bold;")
        t2 = QLabel("または")
        t2.setAlignment(Qt.AlignCenter)
        t2.setStyleSheet("color: #777;")
        btn = QPushButton("📂  ファイルを選ぶ")
        btn.setObjectName("primary")
        btn.clicked.connect(self.clicked)
        lay.addWidget(icon)
        lay.addWidget(t1)
        lay.addWidget(t2)
        lay.addWidget(btn, 0, Qt.AlignCenter)
        tip = QLabel("ヒント：DEBファイルをダブルクリックしても、いれ窓で開けるようにできます")
        tip.setAlignment(Qt.AlignCenter)
        tip.setStyleSheet("color: #888; margin-top: 12px;")
        lay.addWidget(tip)
        upd = QPushButton("🔄  入れたソフトに新しい版がないか調べる")
        upd.setStyleSheet("margin-top: 18px;")
        upd.clicked.connect(self.updates)
        lay.addWidget(upd, 0, Qt.AlignCenter)

    def set_hover(self, on):
        self.setProperty("hover", "true" if on else "false")
        self.style().unpolish(self)
        self.style().polish(self)


class CheckItem(QFrame):
    """安全チェックの1行"""

    def __init__(self, check):
        super().__init__()
        mark, bg, fg = LEVEL_STYLE[check.level]
        self.setObjectName("check")
        self.setStyleSheet(f"QFrame#check {{ background: {bg}; border-radius: 8px; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        head = QHBoxLayout()
        title = QLabel(f"{mark}  {check.title}")
        title.setStyleSheet(f"color: {fg}; font-weight: bold; background: transparent;")
        title.setWordWrap(True)
        head.addWidget(title, 1)
        lay.addLayout(head)
        if check.detail:
            first, _, rest = check.detail.partition("\n")
            d = QLabel(first)
            d.setWordWrap(True)
            d.setStyleSheet("background: transparent; color: #333;")
            lay.addWidget(d)
            if rest:
                more = QPushButton("くわしく")
                more.setStyleSheet("padding: 2px 10px; font-size: 12px;")
                box = QLabel(rest)
                box.setTextInteractionFlags(Qt.TextSelectableByMouse)
                box.setStyleSheet("background: transparent; color: #555;"
                                  "font-family: monospace; font-size: 12px;")
                box.setVisible(False)
                more.clicked.connect(lambda: box.setVisible(not box.isVisible()))
                head.addWidget(more)
                lay.addWidget(box)


class DropOverlay(QLabel):
    """ファイルをドラッグしている間だけ、画面全体に出す案内"""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAlignment(Qt.AlignCenter)
        self.setWordWrap(True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.hide()

    def show_message(self, text, ok=True):
        color = "61, 123, 253" if ok else "120, 120, 120"
        self.setStyleSheet(
            f"background: rgba({color}, 0.96); color: white; border-radius: 16px;"
            "font-size: 22px; font-weight: bold; padding: 40px;")
        self.setText(text)
        self.setGeometry(self.parentWidget().rect().adjusted(12, 12, -12, -12))
        self.raise_()
        self.show()


# ---------------------------------------------------------------- 本体

class MainWindow(QMainWindow):
    def __init__(self, first_file=None):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} - DEBファイルをかんたんに入れる")
        self.resize(760, 820)
        self.setAcceptDrops(True)
        self.info = None
        self.thread = None
        self.proc = None
        self.log = ""
        self.last_action = ""
        self.last_code = 0
        self.last_names = []
        self.current_installed = ""
        self.batch = []            # まとめて入れるときの DebInfo の一覧
        self.mode = "empty"
        self.pending = []          # 実行中の作業の記録（あとで history に書く）
        self.latest_threads = []
        self.expected_sha = {}     # ダウンロードしたファイル → (正しい指紋, どこから)
        self.release = None

        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(20, 16, 20, 16)

        # ---- 上の帯 ----
        top = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(app_icon().pixmap(40, 40))
        title = QLabel(f"<b style='font-size:22px'>{APP_NAME}</b>"
                       f"<span style='color:#888'>　DEBファイルをかんたんに入れる</span>")
        top.addWidget(logo)
        top.addWidget(title, 1)
        self.open_btn = QPushButton("📂 ファイルを選ぶ")
        self.open_btn.clicked.connect(self.choose_file)
        menu_btn = QPushButton("☰")
        menu = QMenu(self)
        menu.addAction("🔄 入れたソフトに新しい版がないか調べる", self.check_updates)
        menu.addAction("いれ窓で入れたソフトの記録", self.show_history)
        self.watch_action = menu.addAction("ダウンロードフォルダーを見張る（新しいDEBが来たら知らせる）")
        self.watch_action.setCheckable(True)
        self.watch_action.setChecked(watch_enabled())
        self.watch_action.toggled.connect(self.toggle_watch)
        menu.addAction("DEBファイルをダブルクリックで開けるようにする", self.make_default)
        menu.addAction("途中で止まったインストールを修復する", self.repair)
        menu.addSeparator()
        menu.addAction("いれ窓について", self.about)
        menu_btn.setMenu(menu)
        top.addWidget(self.open_btn)
        top.addWidget(menu_btn)
        outer.addLayout(top)

        # ---- 標準アプリにするお知らせ ----
        self.default_bar = QFrame()
        self.default_bar.setObjectName("bar")
        self.default_bar.setStyleSheet(
            "QFrame#bar { background: #fff8e1; border: 1px solid #f0d58a; border-radius: 10px; }"
            "QLabel { background: transparent; border: none; }")
        db = QHBoxLayout(self.default_bar)
        db.addWidget(QLabel("💡 DEBファイルをダブルクリックしたとき、いれ窓で開くようにしますか？"), 1)
        b1 = QPushButton("はい、そうする")
        b1.clicked.connect(self.make_default)
        b2 = QPushButton("あとで")
        b2.clicked.connect(lambda: self.default_bar.hide())
        db.addWidget(b1)
        db.addWidget(b2)
        outer.addWidget(self.default_bar)
        self.default_bar.setVisible(not is_default_app())

        # ---- 別のファイルも開けることの案内（情報を表示しているときだけ） ----
        self.drop_hint = QLabel("💡 別のDEBファイルを開きたいときは、この画面にドラッグ＆ドロップするか、"
                                "右上の「ファイルを選ぶ」を押してください。")
        self.drop_hint.setWordWrap(True)
        self.drop_hint.setStyleSheet(
            "background: #eef4ff; color: #1f4fb0; border: 1px solid #c7d8fb;"
            "border-radius: 8px; padding: 6px 10px;")
        self.drop_hint.setVisible(False)
        outer.addWidget(self.drop_hint)

        # ---- 真ん中（ドロップ枠 か 情報） ----
        self.drop = DropArea()
        self.drop.clicked.connect(self.choose_file)
        self.drop.updates.connect(self.check_updates)
        outer.addWidget(self.drop, 1)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setStyleSheet("QScrollArea { background: transparent; }"
                                  "QScrollArea > QWidget > QWidget { background: transparent; }")
        self.scroll.setVisible(False)
        outer.addWidget(self.scroll, 1)

        # ---- 下（ボタンと進み具合） ----
        self.bottom = QFrame()
        self.bottom.setObjectName("card")
        bl = QVBoxLayout(self.bottom)
        self.result_label = QLabel()
        self.result_label.setWordWrap(True)
        self.result_label.setVisible(False)
        bl.addWidget(self.result_label)
        self.stage_label = QLabel()
        self.stage_label.setVisible(False)
        bl.addWidget(self.stage_label)
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        bl.addWidget(self.progress)
        self.confirm = QCheckBox("注意の内容を読み、作者を信頼できるので入れます")
        self.confirm.setStyleSheet("color: #c62828; font-weight: bold;")
        self.confirm.setVisible(False)
        self.confirm.toggled.connect(self.update_buttons)
        bl.addWidget(self.confirm)
        self.btn_row = QHBoxLayout()
        bl.addLayout(self.btn_row)
        logrow = QHBoxLayout()
        self.log_btn = QPushButton("くわしい記録を見る")
        self.log_btn.setStyleSheet("padding: 3px 10px; font-size: 12px;")
        self.log_btn.setVisible(False)
        self.log_btn.clicked.connect(self.toggle_log)
        self.repair_btn = QPushButton("🔧 修復する")
        self.repair_btn.setVisible(False)
        self.repair_btn.clicked.connect(self.repair)
        self.tazune_btn = QPushButton("🤔 たずね窓に相談")
        self.tazune_btn.setVisible(False)
        self.tazune_btn.clicked.connect(self.ask_tazunemado)
        logrow.addWidget(self.log_btn)
        logrow.addWidget(self.repair_btn)
        logrow.addWidget(self.tazune_btn)
        logrow.addStretch(1)
        bl.addLayout(logrow)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumHeight(180)
        self.log_view.setStyleSheet("font-family: monospace; font-size: 12px;")
        self.log_view.setVisible(False)
        bl.addWidget(self.log_view)
        self.bottom.setVisible(False)
        outer.addWidget(self.bottom)

        self.overlay = DropOverlay(root)

        if first_file:
            self.open_files(first_file if isinstance(first_file, list) else [first_file])

    # ---------- ファイルを開く ----------
    def choose_file(self):
        if self.busy():
            return
        start = os.path.expanduser("~/ダウンロード")
        if not os.path.isdir(start):
            start = os.path.expanduser("~/Downloads")
        if not os.path.isdir(start):
            start = os.path.expanduser("~")
        paths, _ = QFileDialog.getOpenFileNames(
            self, "DEBファイルを選んでください（Ctrl を押しながらで、いくつでも選べます）",
            start, "DEBファイル (*.deb)")
        if paths:
            self.open_files(paths)

    @staticmethod
    def _debs_from(e):
        result = []
        if e.mimeData().hasUrls():
            for u in e.mimeData().urls():
                if u.isLocalFile() and u.toLocalFile().lower().endswith(".deb"):
                    result.append(u.toLocalFile())
        return result

    def dragEnterEvent(self, e):
        paths = self._debs_from(e)
        if not paths:
            e.ignore()
            return
        e.acceptProposedAction()
        name = os.path.basename(paths[0]) if len(paths) == 1 else f"{len(paths)} 個のDEBファイル"
        if self.busy():
            self.overlay.show_message(
                "⏳ いまは作業中です\n\n終わってから、もう一度ドラッグしてください", ok=False)
        elif self.drop.isVisible():
            self.drop.set_hover(True)
        else:
            self.overlay.show_message(
                f"📦 ここで手をはなすと\n「{name}」\nを開きます\n\n"
                "（いま表示しているファイルから切りかわります）")

    def dragLeaveEvent(self, e):
        self.drop.set_hover(False)
        self.overlay.hide()

    def dropEvent(self, e):
        self.drop.set_hover(False)
        self.overlay.hide()
        paths = self._debs_from(e)
        if paths and not self.busy():
            self.open_files(paths)

    def busy(self):
        return (self.proc is not None and self.proc.state() != QProcess.NotRunning) or \
               (self.thread is not None and self.thread.isRunning())

    def open_file(self, path):
        self.open_files([path])

    def open_files(self, paths, keep_batch=False):
        paths = [QUrl(p).toLocalFile() if p.startswith("file://") else p for p in paths]
        # 同じファイルが2回入っていたら1つにする
        seen, uniq = set(), []
        for p in paths:
            ap = os.path.abspath(p)
            if ap not in seen:
                seen.add(ap)
                uniq.append(ap)
        paths = uniq[:30]
        self.info = None
        if not keep_batch:
            self.batch = []
        self.drop.setVisible(False)
        self.scroll.setVisible(True)
        self.drop_hint.setVisible(True)
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setAlignment(Qt.AlignCenter)
        lab = QLabel(f"🔍 ファイルを調べています…\n\n{os.path.basename(paths[0])}\n\n"
                     "（大きなファイルは少し時間がかかります）")
        lab.setAlignment(Qt.AlignCenter)
        lab.setStyleSheet("font-size: 16px; color: #555;")
        lay.addWidget(lab)
        self.loading_label = lab
        self.scroll.setWidget(w)
        self.bottom.setVisible(False)
        self.open_btn.setEnabled(False)
        self.thread = AnalyzeThread(paths)
        self.thread.progress.connect(self.on_analyze_progress)
        self.thread.done.connect(self.on_analyzed)
        self.thread.start()

    def on_analyze_progress(self, i, n, name):
        extra = f"（{i} / {n} 個目）\n\n" if n > 1 else ""
        try:
            self.loading_label.setText(f"🔍 ファイルを調べています…\n\n{extra}{name}\n\n"
                                       "（大きなファイルは少し時間がかかります）")
        except RuntimeError:
            pass

    def on_analyzed(self, infos):
        for inf in infos:
            exp = self.expected_sha.get(inf.path)
            if exp and exp[0] and inf.sha256 and exp[0] != inf.sha256:
                inf.checks.insert(0, debinfo.Check(
                    BLOCK, "指紋が一致しません",
                    f"{exp[1]}に書かれた指紋と、ダウンロードしたファイルの指紋が違います。"
                    "途中で壊れたか、すり替えられた可能性があるので入れられません。"))
        if len(infos) == 1:
            self.show_info(infos[0])
        else:
            self.show_batch(infos)

    # ---------- 情報を表示 ----------
    def show_info(self, info):
        self.mode = "single"
        self.open_btn.setEnabled(True)
        self.info = info
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)

        if self.batch:
            back = QPushButton("← まとめて入れる画面に戻る")
            back.clicked.connect(lambda: self.show_batch(self.batch))
            lay.addWidget(back, 0, Qt.AlignLeft)

        card = QFrame()
        card.setObjectName("card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(20, 16, 20, 16)

        if info.error:
            t = QLabel(f"<b style='font-size:18px;color:#c62828'>🚫 開けませんでした</b><br><br>{info.error}")
            t.setWordWrap(True)
            cl.addWidget(t)
            cl.addWidget(QLabel(f"ファイル：{info.path}"))
            lay.addWidget(card)
            lay.addStretch(1)
            self.scroll.setWidget(w)
            self.bottom.setVisible(False)
            return

        head = QHBoxLayout()
        icon = QLabel()
        pm = QPixmap()
        if info.icon_data and pm.loadFromData(QByteArray(info.icon_data)):
            icon.setPixmap(pm.scaled(64, 64, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            icon.setText("📦")
            icon.setStyleSheet("font-size: 48px;")
        icon.setFixedSize(72, 72)
        icon.setAlignment(Qt.AlignCenter)
        head.addWidget(icon)
        names = QVBoxLayout()
        big = QLabel(info.display_name or info.package)
        big.setStyleSheet("font-size: 24px; font-weight: bold;")
        big.setWordWrap(True)
        names.addWidget(big)
        sub = QLabel(f"版 {info.version}")
        sub.setStyleSheet("font-size: 15px; color: #555;")
        names.addWidget(sub)
        head.addLayout(names, 1)
        cl.addLayout(head)

        # GitHub に新しい版があるかのお知らせ（調べ終わったら表示）
        self.latest_label = QLabel()
        self.latest_label.setWordWrap(True)
        self.latest_label.setOpenExternalLinks(True)
        self.latest_label.setVisible(False)
        cl.addWidget(self.latest_label)
        self.start_latest_check(info)

        if info.summary:
            s = QLabel(info.summary)
            s.setWordWrap(True)
            s.setStyleSheet("font-size: 15px; font-weight: bold; margin-top: 8px;")
            cl.addWidget(s)
        if info.long_description:
            ld = QLabel(info.long_description)
            ld.setWordWrap(True)
            ld.setStyleSheet("color: #555;")
            ld.setTextInteractionFlags(Qt.TextSelectableByMouse)
            cl.addWidget(ld)

        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setColumnStretch(1, 1)
        rows = [
            ("ソフトの名前", info.display_name or "（なし）"),
            ("パッケージ名", info.package),
            ("バージョン", info.version),
            ("ファイルの大きさ", debinfo.human_size(info.file_size)),
            ("入れたあとの大きさ", installed_size_text(info)),
            ("作者（自己申告）", info.maintainer or "不明"),
            ("対応するパソコン", "すべて（all）" if info.architecture == "all" else info.architecture),
        ]
        if info.homepage:
            rows.append(("公式サイト", f"<a href='{info.homepage}'>{info.homepage}</a>"))
        rows.append(("ファイルの場所", info.path))
        for i, (k, v) in enumerate(rows):
            kl = QLabel(k)
            kl.setStyleSheet("color: #777;")
            vl = QLabel(v)
            vl.setWordWrap(True)
            vl.setTextInteractionFlags(Qt.TextBrowserInteraction)
            vl.setOpenExternalLinks(True)
            grid.addWidget(kl, i, 0, Qt.AlignTop)
            grid.addWidget(vl, i, 1)
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setStyleSheet("color: #eee;")
        cl.addWidget(line)
        cl.addLayout(grid)

        # SHA-256（配布ページと見比べる用）
        shrow = QHBoxLayout()
        shl = QLabel(f"<span style='color:#777'>ファイルの指紋（SHA-256）</span><br>"
                     f"<span style='font-family:monospace;font-size:11px'>{info.sha256}</span>")
        shl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        shl.setWordWrap(True)
        cp = QPushButton("コピー")
        cp.setStyleSheet("padding: 3px 10px; font-size: 12px;")
        cp.clicked.connect(lambda: QGuiApplication.clipboard().setText(info.sha256))
        shrow.addWidget(shl, 1)
        shrow.addWidget(cp)
        cl.addLayout(shrow)

        # 配布ページの指紋を貼りつけて照合する
        vrow = QHBoxLayout()
        self.sha_edit = QLineEdit()
        self.sha_edit.setPlaceholderText("配布ページに書いてある指紋（SHA-256）をここに貼りつけると、同じか調べます")
        self.sha_edit.setClearButtonEnabled(True)
        paste = QPushButton("📋 貼りつけ")
        paste.setStyleSheet("padding: 3px 10px; font-size: 12px;")
        paste.clicked.connect(lambda: self.sha_edit.setText(QGuiApplication.clipboard().text()))
        vrow.addWidget(self.sha_edit, 1)
        vrow.addWidget(paste)
        cl.addLayout(vrow)
        self.sha_result = QLabel()
        self.sha_result.setWordWrap(True)
        self.sha_result.setVisible(False)
        cl.addWidget(self.sha_result)
        self.sha_edit.textChanged.connect(self.check_sha)
        exp = self.expected_sha.get(info.path)
        if exp and exp[0]:
            self.sha_edit.setText(exp[0])
            src = QLabel(f"（正しい指紋は、GitHub の{exp[1]}から自動で入れました）"
                         if exp[1] != "GitHub" else "（正しい指紋は、GitHub の記録から自動で入れました）")
            src.setStyleSheet("color: #666; font-size: 12px;")
            cl.addWidget(src)
        elif exp:
            src = QLabel("ℹ️ このリリースには指紋が書かれていなかったので、自動で照合できませんでした。")
            src.setStyleSheet("color: #666; font-size: 12px;")
            src.setWordWrap(True)
            cl.addWidget(src)
        # 安全チェック
        safe = QFrame()
        safe.setObjectName("card")
        sl = QVBoxLayout(safe)
        sl.setContentsMargins(20, 14, 20, 14)
        st = QLabel("<b style='font-size:16px'>🛡️ 安全チェック</b>")
        sl.addWidget(st)
        order = {BLOCK: 0, DANGER: 1, WARN: 2, OK: 3, INFO: 4}
        for c in sorted(info.checks, key=lambda c: order[c.level]):
            sl.addWidget(CheckItem(c))
        if info.maintainer_scripts:
            sb = QPushButton("インストール時に動く処理の中身を見る（上級者向け）")
            sb.setStyleSheet("padding: 3px 10px; font-size: 12px;")
            sb.clicked.connect(self.show_scripts)
            sl.addWidget(sb, 0, Qt.AlignLeft)
        note = QLabel(
            "📝 DEBファイルを入れると、そのソフトはパソコン全体を変更できます。"
            "作者の公式サイトやGitHubなど、<b>信頼できる場所からダウンロードしたファイル</b>だけを入れましょう。"
            "知らない人からSNSやメールで送られてきたファイルは入れないでください。")
        note.setWordWrap(True)
        note.setStyleSheet("color: #555; margin-top: 6px;")
        sl.addWidget(note)
        # 注意があるときは、安全チェックを先に見せる
        if any(c.level in (WARN, DANGER, BLOCK) for c in info.checks):
            lay.addWidget(safe)
            lay.addWidget(card)
        else:
            lay.addWidget(card)
            lay.addWidget(safe)
        lay.addStretch(1)
        self.scroll.setWidget(w)

        self.reset_bottom()
        self.refresh_state()

    def check_sha(self, text):
        want = debinfo.find_sha256(text)
        if not text.strip():
            self.sha_result.setVisible(False)
            return
        self.sha_result.setVisible(True)
        if not want:
            self.sha_result.setStyleSheet("color: #666;")
            self.sha_result.setText("64文字の指紋が見つかりません。配布ページの値をそのまま貼りつけてください。")
        elif want == self.info.sha256:
            self.sha_result.setStyleSheet(
                "background: #e8f5e9; color: #1b5e20; border-radius: 8px; padding: 8px; font-weight: bold;")
            self.sha_result.setText("✅ 一致しました。配布ページと同じ、本物のファイルです。")
        else:
            self.sha_result.setStyleSheet(
                "background: #ffebee; color: #b71c1c; border-radius: 8px; padding: 8px; font-weight: bold;")
            self.sha_result.setText(
                "❌ 一致しません。ダウンロードが途中で切れたか、別の版のファイル、"
                "またはすり替えられたファイルかもしれません。入れる前に、配布ページからダウンロードし直してください。")

    def start_latest_check(self, info):
        repo = debinfo.github_repo(info.homepage)
        if not repo:
            return
        t = LatestThread(info.package, *repo)
        t.done.connect(self.on_latest)
        t.finished.connect(lambda: self.latest_threads.remove(t) if t in self.latest_threads else None)
        self.latest_threads.append(t)
        t.start()

    def on_latest(self, package, release):
        info = self.info
        if not info or info.package != package or not release:
            return
        try:
            label = self.latest_label
            label.isVisible()
        except RuntimeError:
            return
        latest, page = release["version"], release["page"]
        asset = debinfo.pick_deb_asset(release, info.package)
        if debinfo.compare_versions(latest, "gt", info.version):
            label.setStyleSheet("background: #fff8e1; color: #8a5300; border-radius: 8px; padding: 8px;")
            label.setText(f"🆕 GitHub に、このファイルより新しい版 <b>{latest}</b> が公開されています。"
                          f"<a href='{page}'>リリースのページを開く</a>")
            if asset:
                installed = debinfo.installed_version(info.package)
                btn = QPushButton(f"⬇️  新しい版 {latest} をダウンロードして"
                                  + ("更新" if installed else "開く"))
                btn.setObjectName("primary")
                sha, sha_from = debinfo.release_sha256(release, asset)
                item = {"name": info.display_name or info.package, "package": info.package,
                        "asset": asset, "sha": sha, "sha_from": sha_from}
                btn.clicked.connect(lambda: self.download_and_open([item]))
                label.parentWidget().layout().insertWidget(
                    label.parentWidget().layout().indexOf(label) + 1, btn, 0, Qt.AlignLeft)
        elif debinfo.compare_versions(latest, "eq", info.version):
            label.setStyleSheet("color: #2e7d32;")
            label.setText("✅ GitHub で公開されている最新の版です。")
        else:
            return
        label.setVisible(True)

    # ---------- ダウンロード ----------
    def download_and_open(self, items):
        if self.busy() or not items:
            return
        self.info = None
        self.drop.setVisible(False)
        self.drop_hint.setVisible(False)
        self.scroll.setVisible(True)
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setAlignment(Qt.AlignCenter)
        self.dl_label = QLabel("🌐 GitHub からダウンロードしています…")
        self.dl_label.setAlignment(Qt.AlignCenter)
        self.dl_label.setStyleSheet("font-size: 16px; color: #555;")
        self.dl_bar = QProgressBar()
        self.dl_bar.setMinimumWidth(420)
        lay.addWidget(self.dl_label)
        lay.addWidget(self.dl_bar, 0, Qt.AlignCenter)
        note = QLabel(f"保存先：{download_folder()}")
        note.setStyleSheet("color: #888;")
        note.setAlignment(Qt.AlignCenter)
        lay.addWidget(note)
        self.scroll.setWidget(w)
        self.bottom.setVisible(False)
        self.open_btn.setEnabled(False)
        self.thread = DownloadThread(items, download_folder())
        self.thread.progress.connect(self.on_download_progress)
        self.thread.done.connect(self.on_downloaded)
        self.thread.start()

    def on_download_progress(self, i, n, name, done, total):
        try:
            extra = f"（{i} / {n} 個目）\n" if n > 1 else ""
            self.dl_label.setText(f"🌐 GitHub からダウンロードしています…\n{extra}{name}")
            if total:
                self.dl_bar.setRange(0, 100)
                self.dl_bar.setValue(int(done * 100 / total))
            else:
                self.dl_bar.setRange(0, 0)
        except RuntimeError:
            pass

    def on_downloaded(self, results):
        self.open_btn.setEnabled(True)
        errors = [r["error"] for r in results if r["error"]]
        paths = [r["path"] for r in results if r["path"]]
        for r in results:
            if r["path"]:
                self.expected_sha[os.path.abspath(r["path"])] = (r["sha"], r["sha_from"])
        if errors:
            QMessageBox.warning(self, APP_NAME,
                                "\n".join(errors) + "\n\nインターネットにつながっているか確かめてください。")
        if paths:
            self.open_files(paths)
        else:
            self.go_home()

    def go_home(self):
        self.info = None
        self.batch = []
        self.mode = "empty"
        self.scroll.setVisible(False)
        self.drop_hint.setVisible(False)
        self.bottom.setVisible(False)
        self.drop.setVisible(True)

    # ---------- まとめて更新 ----------
    def check_updates(self):
        if self.busy():
            return
        self.info = None
        self.drop.setVisible(False)
        self.drop_hint.setVisible(False)
        self.scroll.setVisible(True)
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setAlignment(Qt.AlignCenter)
        self.upd_label = QLabel("🔄 入れたソフトに新しい版がないか、GitHub で調べています…")
        self.upd_label.setAlignment(Qt.AlignCenter)
        self.upd_label.setStyleSheet("font-size: 16px; color: #555;")
        lay.addWidget(self.upd_label)
        self.scroll.setWidget(w)
        self.bottom.setVisible(False)
        self.open_btn.setEnabled(False)
        self.thread = UpdateCheckThread()
        self.thread.progress.connect(self.on_update_progress)
        self.thread.done.connect(self.show_updates)
        self.thread.start()

    def on_update_progress(self, i, n, name):
        try:
            self.upd_label.setText(f"🔄 入れたソフトに新しい版がないか、GitHub で調べています…\n\n"
                                   f"（{i} / {n}）{name}")
        except RuntimeError:
            pass

    def show_updates(self, items, failed):
        self.open_btn.setEnabled(True)
        self.mode = "updates"
        self.info = None
        self.batch = []
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        newer = [it for it in items if it["newer"]]
        latest = [it for it in items if not it["newer"] and it.get("asset")
                  and debinfo.compare_versions(it["latest"], "eq", it["version"])]
        if newer:
            head = (f"<b style='font-size:18px'>🆕 新しい版があるソフト：{len(newer)} 個</b>"
                    "<span style='color:#666'>　更新したいものにチェックを入れて、下のボタンを押してください。</span>")
        else:
            head = "<b style='font-size:18px'>✅ 新しい版のあるソフトはありませんでした</b>"
        t = QLabel(head)
        t.setWordWrap(True)
        lay.addWidget(t)
        self.update_checks = []
        for it in newer:
            row = QFrame()
            row.setObjectName("card")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(12, 8, 12, 8)
            cb = QCheckBox()
            cb.setChecked(True)
            cb.toggled.connect(self.update_buttons)
            rl.addWidget(cb)
            texts = QVBoxLayout()
            texts.addWidget(QLabel(f"<b style='font-size:15px'>{it['name']}</b>"
                                   f"　<span style='color:#666'>{it['version']} → "
                                   f"<b style='color:#2e7d32'>{it['latest']}</b></span>"))
            sha_note = ("🔐 指紋を自動で照合します" if it.get("sha")
                        else "ℹ️ 指紋が公開されていないため、照合はできません")
            sub = QLabel(f"{sha_note}　<a href='{it['page']}'>リリースのページ</a>")
            sub.setOpenExternalLinks(True)
            sub.setStyleSheet("color: #555;")
            texts.addWidget(sub)
            rl.addLayout(texts, 1)
            lay.addWidget(row)
            self.update_checks.append((it, cb))
        if latest:
            names = "、".join(it["name"] for it in latest)
            l2 = QLabel(f"✅ 最新の版が入っているソフト：{len(latest)} 個（{names}）")
            l2.setWordWrap(True)
            l2.setStyleSheet("color: #2e7d32; margin-top: 8px;")
            lay.addWidget(l2)
        if not items and not failed:
            l3 = QLabel("GitHub で配られているソフトで、DEBファイルから入れたものは見つかりませんでした。")
            l3.setWordWrap(True)
            lay.addWidget(l3)
        if failed:
            l4 = QLabel(f"⚠️ {failed} 個のソフトは調べられませんでした。インターネットにつながっていないか、"
                        "GitHub の「1時間に調べられる回数」を超えたのかもしれません。しばらくしてからためしてください。")
            l4.setWordWrap(True)
            l4.setStyleSheet("color: #b26a00; margin-top: 8px;")
            lay.addWidget(l4)
        note = QLabel("調べるのは、DEBファイルから入れたソフトのうち、公式サイトが GitHub のものだけです。"
                      "Ubuntu の「ソフトウェアの更新」で更新されるソフトは含みません。")
        note.setWordWrap(True)
        note.setStyleSheet("color: #888; margin-top: 8px;")
        lay.addWidget(note)
        lay.addStretch(1)
        self.scroll.setWidget(w)
        self.reset_bottom()
        self.clear_buttons()
        self.main_buttons = []
        self.confirm.setVisible(False)
        self.batch_summary = QLabel()
        self.btn_row.addWidget(self.batch_summary, 1)
        self.add_button("閉じる", self.go_home)
        self.batch_btn = self.add_button("⬇️  ダウンロードしてまとめて更新", self.download_updates, "primary")
        self.update_buttons()

    def download_updates(self):
        sel = [it for it, cb in getattr(self, "update_checks", []) if cb.isChecked()]
        self.download_and_open(sel)

    def show_scripts(self):
        d = tempfile.mkdtemp(prefix="iremado-view-")
        try:
            scripts = debinfo.extract_scripts(self.info.path, d)
        finally:
            shutil.rmtree(d, ignore_errors=True)
        dlg = QDialog(self)
        dlg.setWindowTitle("インストール時に動く処理")
        dlg.resize(700, 500)
        v = QVBoxLayout(dlg)
        v.addWidget(QLabel("管理者権限で動くプログラムの中身です。読むだけで、ここでは何も実行しません。"))
        tabs = QTabWidget()
        for name, text in scripts.items():
            t = QPlainTextEdit(text)
            t.setReadOnly(True)
            t.setStyleSheet("font-family: monospace;")
            tabs.addTab(t, name)
        v.addWidget(tabs)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(dlg.reject)
        v.addWidget(bb)
        dlg.exec()

    # ---------- ボタンの状態 ----------
    def clear_buttons(self):
        while self.btn_row.count():
            it = self.btn_row.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

    def add_button(self, text, slot, kind=""):
        b = QPushButton(text)
        if kind:
            b.setObjectName(kind)
        b.clicked.connect(slot)
        self.btn_row.addWidget(b)
        return b

    def reset_bottom(self):
        self.bottom.setVisible(True)
        self.result_label.setVisible(False)
        self.stage_label.setVisible(False)
        self.progress.setVisible(False)
        self.log_btn.setVisible(False)
        self.repair_btn.setVisible(False)
        self.tazune_btn.setVisible(False)
        self.log_view.setVisible(False)
        self.log_btn.setText("くわしい記録を見る")

    def refresh_state(self):
        """入っているかどうかを調べ、出すボタンを決める"""
        info = self.info
        self.clear_buttons()
        self.main_buttons = []
        installed = debinfo.installed_version(info.package)
        self.current_installed = installed

        status = QLabel()
        status.setWordWrap(True)
        if info.is_blocked:
            status.setText("🚫 このファイルは入れられません（上の安全チェックを見てください）")
            status.setStyleSheet("color: #c62828; font-weight: bold;")
            self.btn_row.addWidget(status, 1)
            self.confirm.setVisible(False)
            return

        if not installed:
            status.setText("このソフトは、まだ入っていません。")
            self.btn_row.addWidget(status, 1)
            self.main_buttons.append(
                self.add_button("⬇️  インストール", lambda: self.install(), "primary"))
        else:
            if debinfo.compare_versions(info.version, "gt", installed):
                status.setText(f"🆕 古い版（{installed}）が入っています。\nこのファイルは新しい版です。")
                self.btn_row.addWidget(status, 1)
                self.main_buttons.append(
                    self.add_button("⬆️  新しい版に更新", lambda: self.install(), "primary"))
            elif debinfo.compare_versions(info.version, "eq", installed):
                status.setText(f"✔️ 同じ版（{installed}）がすでに入っています。")
                self.btn_row.addWidget(status, 1)
                self.add_button("▶️  起動する", self.launch)
                if debinfo.installed_launchers(info.package):
                    self.add_button("📌 ドックに置く", self.pin_to_dock)
                self.main_buttons.append(
                    self.add_button("🔁  同じ版を入れ直す",
                                    lambda: self.install(["--reinstall"])))
            else:
                status.setText(f"⚠️ もっと新しい版（{installed}）が入っています。\n"
                               "このファイルは古い版です。")
                self.btn_row.addWidget(status, 1)
                self.add_button("▶️  起動する", self.launch)
                self.main_buttons.append(
                    self.add_button("⬇️  古い版に戻す", self.downgrade))
            self.add_button("🗑️  アンインストール", self.uninstall, "danger")

        self.confirm.setVisible(info.has_danger)
        self.confirm.setChecked(False)
        self.update_buttons()

    def update_buttons(self):
        if self.mode == "updates":
            n = sum(1 for _, cb in getattr(self, "update_checks", []) if cb.isChecked())
            self.batch_summary.setText(f"{n} 個を選んでいます。" if n else "")
            self.batch_btn.setText(f"⬇️  {n} 個をダウンロードしてまとめて更新" if n
                                   else "⬇️  ダウンロードしてまとめて更新")
            self.batch_btn.setEnabled(n > 0)
            self.batch_btn.setVisible(bool(getattr(self, "update_checks", [])))
            return
        if self.mode == "batch":
            sel = self.batch_selected()
            danger = any(inf.has_danger for inf in sel)
            self.confirm.setVisible(danger)
            ok = bool(sel) and (not danger or self.confirm.isChecked())
            self.batch_summary.setText(f"{len(sel)} 個を選んでいます。" if sel
                                       else "入れるものが選ばれていません。")
            self.batch_btn.setText(f"⬇️  {len(sel)} 個をまとめてインストール" if sel
                                   else "⬇️  まとめてインストール")
            self.batch_btn.setEnabled(ok)
            return
        ok = not (self.info and self.info.has_danger) or self.confirm.isChecked()
        for b in getattr(self, "main_buttons", []):
            b.setEnabled(ok)

    def set_buttons_enabled(self, on):
        for i in range(self.btn_row.count()):
            w = self.btn_row.itemAt(i).widget()
            if isinstance(w, QPushButton):
                w.setEnabled(on)
        self.open_btn.setEnabled(on)
        self.confirm.setEnabled(on)

    # ---------- 管理者権限での作業 ----------
    def helper_available(self):
        if os.path.exists(HELPER):
            return True
        QMessageBox.warning(self, APP_NAME,
                            "いれ窓の部品（iremado-helper）が見つかりません。\n"
                            "いれ窓をDEBファイルから入れ直してください。")
        return False

    def history_entry(self, info, action):
        return {"time": int(time.time()), "action": action, "package": info.package,
                "name": info.display_name or info.package, "version": info.version}

    def install(self, flags=None):
        if not self.helper_available():
            return
        flags = flags or []
        info = self.info
        if "--reinstall" in flags:
            action = "reinstall"
        elif "--allow-downgrade" in flags:
            action = "downgrade"
        elif self.current_installed:
            action = "update"
        else:
            action = "install"
        args = [HELPER, "install"] + flags + [info.path, info.package, info.sha256]
        self.run_helper(args, "install", [self.history_entry(info, action)])

    def downgrade(self):
        r = QMessageBox.question(
            self, APP_NAME,
            "古い版に戻します。\n\n古い版では、新しい版で作った設定やデータが"
            "うまく使えないことがあります。よろしいですか？")
        if r == QMessageBox.Yes:
            self.install(["--allow-downgrade"])

    def uninstall(self):
        self.uninstall_package(self.info.package, self.info.display_name)

    def uninstall_package(self, pkg, name=""):
        if not pkg or self.busy() or not self.helper_available():
            return
        name = name or pkg
        removed = debinfo.simulate_remove(pkg)
        others = [p for p in (removed or []) if p != pkg]
        if any(debinfo.is_protected(p) for p in others + [pkg]):
            QMessageBox.critical(
                self, APP_NAME,
                f"「{name}」を消すと、Ubuntuの大事な部品も一緒に消えてしまうため、中止しました。\n\n"
                + "\n".join("・" + p for p in others[:20]))
            return
        dlg = UninstallDialog(self, name, others)
        if dlg.exec() != QDialog.Accepted:
            return
        purge = dlg.purge.isChecked()
        ver = debinfo.installed_version(pkg)
        entry = {"time": int(time.time()), "action": "purge" if purge else "remove",
                 "package": pkg, "name": name, "version": ver}
        if not self.bottom.isVisible():
            self.bottom.setVisible(True)
            self.clear_buttons()
        args = [HELPER, "remove"] + (["--purge"] if purge else []) + [pkg]
        self.run_helper(args, "remove", [entry])

    def show_history(self):
        HistoryDialog(self).exec()

    def repair(self):
        if self.busy() or not self.helper_available():
            return
        r = QMessageBox.question(
            self, APP_NAME,
            "途中で止まったインストールの続きを行い、こわれた状態を直します。\n"
            "（「sudo dpkg --configure -a」と同じことをします）\n\nはじめますか？")
        if r != QMessageBox.Yes:
            return
        if not self.bottom.isVisible():
            self.bottom.setVisible(True)
            self.clear_buttons()
        self.run_helper([HELPER, "repair"], "repair")

    def run_helper(self, args, action, pending=None):
        self.last_action = action
        self.pending = pending or []
        self.log = ""
        self.log_view.clear()
        self.result_label.setVisible(False)
        self.repair_btn.setVisible(False)
        self.tazune_btn.setVisible(False)
        self.stage_label.setVisible(True)
        self.stage_label.setText("🔑 パスワードを入れてください（Ubuntuにログインするときのパスワードです）")
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        self.log_btn.setVisible(True)
        self.set_buttons_enabled(False)
        self.proc = QProcess(self)
        self.proc.setProcessChannelMode(QProcess.MergedChannels)
        self.proc.readyReadStandardOutput.connect(self.on_output)
        self.proc.finished.connect(self.on_finished)
        self.proc.errorOccurred.connect(self.on_proc_error)
        self.proc.start("pkexec", args)

    def on_proc_error(self, err):
        if err == QProcess.FailedToStart:
            self.progress.setVisible(False)
            self.show_result(False, "pkexec が見つかりませんでした。"
                                    "「pkexec」をインストールしてください。")
            self.set_buttons_enabled(True)

    def on_output(self):
        data = bytes(self.proc.readAllStandardOutput()).decode("utf-8", "replace")
        self.log += data
        for line in data.splitlines():
            if line.startswith("IREMADO-STAGE:"):
                stage = line.split(":", 1)[1].strip()
                self.stage_label.setText({
                    "install": "⏳ インストールしています…",
                    "update": "🔄 部品の一覧を新しくしています…",
                    "remove": "🗑️ アンインストールしています…",
                    "repair": "🔧 修復しています…",
                }.get(stage, "⏳ 作業中…"))
                if self.progress.maximum() == 0:
                    self.progress.setRange(0, 100)
                    self.progress.setValue(0)
                continue
            m = re.match(r"^(dlstatus|pmstatus):[^:]*:([\d.]+):(.*)$", line)
            if m:
                kind, pct = m.group(1), float(m.group(2))
                if self.progress.maximum() == 0:
                    self.progress.setRange(0, 100)
                if kind == "dlstatus":
                    self.stage_label.setText("🌐 必要な部品をダウンロードしています…")
                    self.progress.setValue(int(pct * 0.3))
                else:
                    if self.last_action in ("install", "batch"):
                        self.stage_label.setText("⏳ インストールしています…")
                    self.progress.setValue(30 + int(pct * 0.7))
                continue
            if line.strip():
                self.log_view.appendPlainText(line)

    def on_finished(self, code, _status):
        self.set_buttons_enabled(True)
        self.progress.setRange(0, 100)
        self.stage_label.setVisible(False)
        self.progress.setVisible(False)
        ok = (code == 0)
        self.last_code = code
        self.last_names = [e["name"] for e in self.pending]
        if self.pending and code not in (126, 127):  # パスワードを取り消したときは記録しない
            for e in self.pending:
                e["ok"] = ok
            add_history(self.pending)
        names = [e["name"] for e in self.pending]
        self.pending = []
        action = self.last_action

        if action == "batch":
            self.show_batch(self.batch)
            if ok:
                self.show_result(True, f"{len(names)} 個のソフトのインストールが終わりました！\n"
                                       + "、".join(names))
            else:
                self.show_result(False, friendly_error(code, self.log))
            self.after_failure(ok)
            return

        if ok:
            if action == "remove":
                self.show_result(True, f"「{names[0] if names else ''}」のアンインストールが終わりました。")
            elif action == "repair":
                self.show_result(True, "修復が終わりました。もう一度インストールをためせます。")
            else:
                self.show_result(True, f"インストールが終わりました！\n"
                                       f"「{self.info.display_name or self.info.package}」"
                                       "はアプリ一覧からも起動できます。")
        else:
            self.show_result(False, friendly_error(code, self.log))
        self.after_failure(ok)

        if self.info and not self.info.error and self.mode == "single":
            self.refresh_state()
            if ok and action == "install":
                # 起動ボタンを一番目立つ場所に
                self.clear_buttons()
                self.main_buttons = []
                lab = QLabel("🎉 入りました！")
                lab.setStyleSheet("font-size: 16px; font-weight: bold; color: #2e7d32;")
                self.btn_row.addWidget(lab, 1)
                launchers = debinfo.installed_launchers(self.info.package)
                b = self.add_button("▶️  起動する", self.launch, "primary")
                b.setEnabled(bool(launchers))
                if not launchers:
                    b.setToolTip("このソフトはメニューから起動するタイプではありません")
                if launchers:
                    self.add_button("📌 ドックに置く", self.pin_to_dock)
                self.add_button("📂 ほかのファイルを開く", self.choose_file)
                self.confirm.setVisible(False)
        elif self.mode == "batch" and self.batch:
            res = self.result_label.text(), self.result_label.styleSheet()
            self.show_batch(self.batch)
            self.result_label.setText(res[0])
            self.result_label.setStyleSheet(res[1])
            self.result_label.setVisible(True)
            self.log_btn.setVisible(True)

    def after_failure(self, ok):
        self.log_btn.setVisible(True)
        if not ok and "dpkg was interrupted" in self.log:
            self.repair_btn.setVisible(True)
        self.tazune_btn.setVisible(not ok and self.last_code not in (126, 127))
        # ほかの窓を見ていたら、終わったことを知らせる
        if not self.isActiveWindow():
            notify("いれ窓：" + ("終わりました" if ok else "うまくいきませんでした"),
                   self.result_label.text().replace("✅ 成功　", "").replace("❌ 失敗　", ""))
            QApplication.alert(self)

    # ---------- まとめて入れる ----------
    def show_batch(self, infos):
        self.mode = "batch"
        self.info = None
        self.open_btn.setEnabled(True)
        # 同じソフトが何個もあるときは、いちばん新しい版だけを使う
        best = {}
        for inf in infos:
            if inf.error or not inf.package:
                continue
            cur = best.get(inf.package)
            if cur is None or debinfo.compare_versions(inf.version, "gt", cur.version):
                best[inf.package] = inf
        self.batch = list(infos)

        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        title = QLabel(f"<b style='font-size:18px'>📦 {len(infos)} 個のDEBファイル</b>"
                       "<span style='color:#666'>　入れたいものにチェックを入れて、下のボタンを押してください。"
                       "パスワードは1回だけです。</span>")
        title.setWordWrap(True)
        lay.addWidget(title)

        self.batch_checks = []
        for inf in infos:
            row = QFrame()
            row.setObjectName("card")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(12, 8, 12, 8)
            cb = QCheckBox()
            rl.addWidget(cb)
            icon = QLabel()
            pm = QPixmap()
            if inf.icon_data and pm.loadFromData(QByteArray(inf.icon_data)):
                icon.setPixmap(pm.scaled(40, 40, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            else:
                icon.setText("📦")
                icon.setStyleSheet("font-size: 28px;")
            icon.setFixedSize(44, 44)
            icon.setAlignment(Qt.AlignCenter)
            rl.addWidget(icon)
            texts = QVBoxLayout()
            name = QLabel(f"<b style='font-size:15px'>{inf.display_name or inf.package or os.path.basename(inf.path)}</b>"
                          f"　<span style='color:#666'>版 {inf.version}</span>")
            texts.addWidget(name)

            can, default, status = False, False, ""
            installed = debinfo.installed_version(inf.package) if inf.package else ""
            if inf.is_blocked:
                status = "🚫 入れられません（" + (inf.error or next(
                    (c.title for c in inf.checks if c.level == BLOCK), "")) + "）"
            elif best.get(inf.package) is not inf:
                status = "同じソフトの、もっと新しい版のファイルも選ばれています"
            elif not installed:
                can, default, status = True, True, "🆕 新しく入れます"
            elif debinfo.compare_versions(inf.version, "gt", installed):
                can, default, status = True, True, f"⬆️ 新しい版に更新します（今は {installed}）"
            elif debinfo.compare_versions(inf.version, "eq", installed):
                status = "✔️ 同じ版がすでに入っています"
            else:
                status = f"もっと新しい版（{installed}）が入っています"
            if can and inf.has_danger:
                default = False
                status += "　<span style='color:#c62828;font-weight:bold'>⛔ 強い注意があります</span>"
            elif can and any(c.level == WARN for c in inf.checks):
                status += "　<span style='color:#b26a00'>⚠️ 注意があります</span>"
            exp = self.expected_sha.get(inf.path)
            if can and exp and exp[0] == inf.sha256:
                status += "　<span style='color:#2e7d32'>🔐 指紋一致</span>"
            st = QLabel(status)
            st.setWordWrap(True)
            st.setStyleSheet("color: #444;")
            texts.addWidget(st)
            rl.addLayout(texts, 1)
            cb.setEnabled(can)
            cb.setChecked(default)
            cb.toggled.connect(self.update_buttons)
            more = QPushButton("くわしく")
            more.setStyleSheet("padding: 3px 10px; font-size: 12px;")
            more.clicked.connect(lambda _=False, i=inf: self.show_info(i))
            rl.addWidget(more)
            lay.addWidget(row)
            self.batch_checks.append((inf, cb))
        lay.addStretch(1)
        self.scroll.setWidget(w)

        self.reset_bottom()
        self.clear_buttons()
        self.main_buttons = []
        self.batch_summary = QLabel()
        self.batch_summary.setWordWrap(True)
        self.btn_row.addWidget(self.batch_summary, 1)
        self.batch_btn = self.add_button("⬇️  まとめてインストール", self.batch_install, "primary")
        self.main_buttons.append(self.batch_btn)
        self.confirm.setChecked(False)
        self.update_buttons()

    def batch_selected(self):
        return [inf for inf, cb in getattr(self, "batch_checks", []) if cb.isChecked() and cb.isEnabled()]

    def batch_install(self):
        sel = self.batch_selected()
        if not sel or not self.helper_available():
            return
        args = [HELPER, "install"]
        pending = []
        for inf in sel:
            args += [inf.path, inf.package, inf.sha256]
            action = "update" if debinfo.installed_version(inf.package) else "install"
            pending.append(self.history_entry(inf, action))
        self.run_helper(args, "batch", pending)

    def show_result(self, ok, text):
        self.result_label.setVisible(True)
        if ok:
            self.result_label.setStyleSheet(
                "background: #e8f5e9; color: #1b5e20; border-radius: 8px; padding: 12px;"
                "font-size: 15px;")
            self.result_label.setText("✅ 成功　" + text)
        else:
            self.result_label.setStyleSheet(
                "background: #ffebee; color: #b71c1c; border-radius: 8px; padding: 12px;"
                "font-size: 15px;")
            self.result_label.setText("❌ 失敗　" + text)

    def toggle_log(self):
        vis = not self.log_view.isVisible()
        self.log_view.setVisible(vis)
        self.log_btn.setText("くわしい記録を隠す" if vis else "くわしい記録を見る")

    # ---------- 起動 ----------
    def launch(self):
        launchers = debinfo.installed_launchers(self.info.package)
        if not launchers:
            QMessageBox.information(
                self, APP_NAME,
                "このソフトには、メニューから起動するための設定がありませんでした。\n"
                "端末（ターミナル）から使うタイプのソフトかもしれません。")
            return
        if len(launchers) == 1:
            self.start_desktop(launchers[0][1])
            return
        m = QMenu(self)
        for name, path in launchers:
            m.addAction(name, lambda p=path: self.start_desktop(p))
        m.exec(self.cursor().pos())

    def start_desktop(self, path):
        if shutil.which("gio"):
            ok = QProcess.startDetached("gio", ["launch", path])[0]
        elif shutil.which("gtk-launch"):
            ok = QProcess.startDetached("gtk-launch", [os.path.basename(path)])[0]
        else:
            ok = False
        if not ok:
            QMessageBox.warning(self, APP_NAME, "起動できませんでした。アプリ一覧から起動してみてください。")

    def pin_to_dock(self):
        launchers = debinfo.installed_launchers(self.info.package)
        if not launchers:
            return
        ok, msg = add_to_dock(launchers[0][1])
        (QMessageBox.information if ok else QMessageBox.warning)(self, APP_NAME, msg)

    # ---------- たずね窓に相談 ----------
    def ask_tazunemado(self):
        name = "、".join(self.last_names) or (self.info.display_name if self.info else "")
        fname = os.path.basename(self.info.path) if self.info else ""
        lines = [ln for ln in self.log.splitlines()
                 if ln.strip() and not ln.startswith(("pmstatus:", "dlstatus:", "IREMADO-STAGE"))]
        tail = "\n".join(lines[-40:])
        reason = self.result_label.text().replace("❌ 失敗　", "")
        text = ("Ubuntu でソフトのインストール（DEBファイル）に失敗しました。\n"
                f"ソフト：{name}" + (f"（{fname}）" if fname else "") + "\n"
                f"いれ窓の説明：{reason}\n\n"
                f"エラーの記録（最後の部分）：\n{tail}\n\n"
                "どういう意味で、どうすれば直せますか？初心者にもわかるように教えてください。")
        QGuiApplication.clipboard().setText(text)
        desktop = find_tazunemado()
        if desktop:
            self.start_desktop(desktop)
            QMessageBox.information(
                self, APP_NAME,
                "相談する文をコピーしました。\n\n"
                "たずね窓が開いたら、入力欄をクリックして Ctrl + V で貼りつけ、送ってください。")
        else:
            r = QMessageBox.question(
                self, APP_NAME,
                "相談する文をコピーしました。\n\n"
                "たずね窓（Ubuntu の困りごとを AI に聞けるソフト）が入っていないようです。\n"
                "たずね窓の配布ページを開きますか？\n"
                "（ほかの AI に Ctrl + V で貼りつけて聞くこともできます）")
            if r == QMessageBox.Yes:
                QDesktopServices.openUrl(QUrl(TAZUNE_URL))

    # ---------- ダウンロードフォルダーの見張り ----------
    def toggle_watch(self, on):
        set_watch(on)
        if on:
            QMessageBox.information(
                self, APP_NAME,
                f"ダウンロードフォルダー（{download_folder()}）の見張りを始めました。\n\n"
                "新しい DEB ファイルがダウンロードされると、画面の上にお知らせが出ます。"
                "「いれ窓で開く」を押すと、すぐに開けます。\n\n"
                "パソコンを起動したときも、自動で見張りを始めます。"
                "やめたいときは、もう一度このメニューを押してください。")

    # ---------- その他 ----------
    def make_default(self):
        r = subprocess.run(["xdg-mime", "default", DESKTOP_ID, DEB_MIME],
                           capture_output=True, text=True)
        if r.returncode == 0:
            self.default_bar.hide()
            QMessageBox.information(
                self, APP_NAME,
                "設定しました！\nこれからは DEBファイルをダブルクリックすると、いれ窓が開きます。\n\n"
                "（もとに戻したいときは、ファイルを右クリック →「別のアプリで開く」で選び直せます）")
        else:
            QMessageBox.warning(self, APP_NAME, "設定できませんでした。\n" + r.stderr)

    def about(self):
        QMessageBox.about(
            self, f"{APP_NAME}について",
            f"<b>{APP_NAME}（IreMado）</b> 版 {APP_VERSION}<br><br>"
            "DEBファイルを、コマンドを使わずにかんたんに入れるためのソフトです。<br><br>"
            "作者：飯田顕治<br>ライセンス：MIT<br>"
            f"<a href='{GITHUB_URL}'>{GITHUB_URL}</a>")

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.overlay.isVisible():
            self.overlay.setGeometry(self.overlay.parentWidget().rect().adjusted(12, 12, -12, -12))

    def closeEvent(self, e):
        if self.proc is not None and self.proc.state() != QProcess.NotRunning:
            QMessageBox.information(self, APP_NAME,
                                    "作業中です。終わるまで少し待ってください。\n"
                                    "途中で閉じると、ソフトがこわれた状態になることがあります。")
            e.ignore()
            return
        e.accept()


def installed_size_text(info):
    if info.installed_size_kib:
        return debinfo.human_size(info.installed_size_kib * 1024)
    if info.estimated_size:
        return "約 " + debinfo.human_size(info.estimated_size) + "（中身から計算）"
    return "不明"


def is_default_app():
    try:
        r = subprocess.run(["xdg-mime", "query", "default", DEB_MIME],
                           capture_output=True, text=True, timeout=5)
        return r.stdout.strip() == DESKTOP_ID
    except (OSError, subprocess.TimeoutExpired):
        return True  # 調べられないときは、お知らせを出さない


def app_icon():
    for p in ("/usr/share/icons/hicolor/scalable/apps/iremado.svg",
              os.path.join(os.path.dirname(os.path.abspath(__file__)), "iremado.svg")):
        if os.path.exists(p):
            return QIcon(p)
    return QIcon.fromTheme("system-software-install")


def main():
    if "--watch" in sys.argv[1:]:
        sys.exit(run_watcher())
    app = QApplication(sys.argv)
    app.setApplicationName("iremado")
    app.setDesktopFileName("iremado")
    app.setWindowIcon(app_icon())
    f = app.font()
    f.setPointSize(max(f.pointSize(), 11))
    app.setFont(f)
    app.setStyleSheet(STYLE)
    files = [a for a in sys.argv[1:] if not a.startswith("-")]
    win = MainWindow(files or None)
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
