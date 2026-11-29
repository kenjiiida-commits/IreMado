#!/usr/bin/python3
# いれ窓 (IreMado) - DEBファイルをかんたんに入れるインストーラー
# Copyright (c) 2026 飯田顕治
# MIT License

import os
import re
import shutil
import subprocess
import sys
import tempfile

from PySide6.QtCore import Qt, QThread, Signal, QProcess, QByteArray, QSize, QUrl
from PySide6.QtGui import QPixmap, QIcon, QFont, QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QApplication, QWidget, QMainWindow, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QFileDialog, QFrame, QProgressBar, QPlainTextEdit, QCheckBox,
    QMessageBox, QScrollArea, QGridLayout, QMenu, QDialog, QTabWidget,
    QDialogButtonBox, QSizePolicy,
)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import debinfo  # noqa: E402
from debinfo import OK, INFO, WARN, DANGER, BLOCK  # noqa: E402

APP_NAME = "いれ窓"
APP_VERSION = "0.1.1"
DESKTOP_ID = "iremado.desktop"
DEB_MIME = "application/vnd.debian.binary-package"
HELPER = "/usr/lib/iremado/iremado-helper"
GITHUB_URL = "https://github.com/kenjiiida-commits/IreMado"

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
    done = Signal(object)

    def __init__(self, path):
        super().__init__()
        self.path = path

    def run(self):
        try:
            info = debinfo.analyze(self.path)
        except Exception as e:  # 予想外のエラーでも画面は止めない
            info = debinfo.DebInfo(path=self.path)
            info.error = f"ファイルを調べている途中でエラーが起きました: {e}"
        self.done.emit(info)


# ---------------------------------------------------------------- 部品

class DropArea(QFrame):
    """ファイルを落とせる大きな枠"""
    clicked = Signal()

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
        self.current_installed = ""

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
        outer.addWidget(self.drop, 1)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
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
        logrow.addWidget(self.log_btn)
        logrow.addWidget(self.repair_btn)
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
            self.open_file(first_file)

    # ---------- ファイルを開く ----------
    def choose_file(self):
        if self.busy():
            return
        start = os.path.expanduser("~/ダウンロード")
        if not os.path.isdir(start):
            start = os.path.expanduser("~/Downloads")
        if not os.path.isdir(start):
            start = os.path.expanduser("~")
        path, _ = QFileDialog.getOpenFileName(
            self, "DEBファイルを選んでください", start, "DEBファイル (*.deb)")
        if path:
            self.open_file(path)

    @staticmethod
    def _deb_from(e):
        if e.mimeData().hasUrls():
            for u in e.mimeData().urls():
                if u.isLocalFile() and u.toLocalFile().lower().endswith(".deb"):
                    return u.toLocalFile()
        return None

    def dragEnterEvent(self, e):
        path = self._deb_from(e)
        if not path:
            e.ignore()
            return
        e.acceptProposedAction()
        name = os.path.basename(path)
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
        path = self._deb_from(e)
        if path and not self.busy():
            self.open_file(path)

    def busy(self):
        return (self.proc is not None and self.proc.state() != QProcess.NotRunning) or \
               (self.thread is not None and self.thread.isRunning())

    def open_file(self, path):
        if path.startswith("file://"):
            path = QUrl(path).toLocalFile()
        self.info = None
        self.drop.setVisible(False)
        self.scroll.setVisible(True)
        self.drop_hint.setVisible(True)
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setAlignment(Qt.AlignCenter)
        lab = QLabel(f"🔍 ファイルを調べています…\n\n{os.path.basename(path)}\n\n"
                     "（大きなファイルは少し時間がかかります）")
        lab.setAlignment(Qt.AlignCenter)
        lab.setStyleSheet("font-size: 16px; color: #555;")
        lay.addWidget(lab)
        self.scroll.setWidget(w)
        self.bottom.setVisible(False)
        self.open_btn.setEnabled(False)
        self.thread = AnalyzeThread(path)
        self.thread.done.connect(self.show_info)
        self.thread.start()

    # ---------- 情報を表示 ----------
    def show_info(self, info):
        self.open_btn.setEnabled(True)
        self.info = info
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)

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
            ("入れたあとの大きさ", debinfo.human_size(info.installed_size_kib * 1024)
             if info.installed_size_kib else "不明"),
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

    def install(self, flags=None):
        if not self.helper_available():
            return
        args = [HELPER, "install", self.info.path, self.info.package, self.info.sha256]
        args += flags or []
        self.run_helper(args, "install")

    def downgrade(self):
        r = QMessageBox.question(
            self, APP_NAME,
            "古い版に戻します。\n\n古い版では、新しい版で作った設定やデータが"
            "うまく使えないことがあります。よろしいですか？")
        if r == QMessageBox.Yes:
            self.install(["--allow-downgrade"])

    def uninstall(self):
        if not self.helper_available():
            return
        pkg = self.info.package
        removed = debinfo.simulate_remove(pkg)
        others = [p for p in (removed or []) if p != pkg]
        msg = f"「{self.info.display_name or pkg}」をアンインストールします。"
        if others:
            msg += ("\n\n⚠️ 一緒に次のソフトも消えます：\n・" + "\n・".join(others[:20]))
            if any(debinfo.is_protected(p) for p in others):
                QMessageBox.critical(self, APP_NAME, msg + "\n\nUbuntuの大事な部品が含まれるため、中止しました。")
                return
        msg += "\n\nよろしいですか？（作ったファイルや設定は、ふつうは残ります）"
        if QMessageBox.question(self, APP_NAME, msg) != QMessageBox.Yes:
            return
        self.run_helper([HELPER, "remove", pkg], "remove")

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

    def run_helper(self, args, action):
        self.last_action = action
        self.log = ""
        self.log_view.clear()
        self.result_label.setVisible(False)
        self.repair_btn.setVisible(False)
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
                    if self.last_action == "install":
                        self.stage_label.setText("⏳ インストールしています…")
                    self.progress.setValue(30 + int(pct * 0.7))
                continue
            if line.strip():
                self.log_view.appendPlainText(line)

    def on_finished(self, code, _status):
        self.set_buttons_enabled(True)
        self.progress.setRange(0, 100)
        self.stage_label.setVisible(False)
        if code == 0:
            self.progress.setValue(100)
            self.progress.setVisible(False)
            if self.last_action == "remove":
                self.show_result(True, "アンインストールが終わりました。")
            elif self.last_action == "repair":
                self.show_result(True, "修復が終わりました。もう一度インストールをためせます。")
            else:
                self.show_result(True, f"インストールが終わりました！\n"
                                       f"「{self.info.display_name or self.info.package}」"
                                       "はアプリ一覧からも起動できます。")
        else:
            self.progress.setVisible(False)
            self.show_result(False, friendly_error(code, self.log))
            if "dpkg was interrupted" in self.log:
                self.repair_btn.setVisible(True)
        if self.info and not self.info.error:
            self.refresh_state()
            if code == 0 and self.last_action == "install":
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
                self.add_button("📂 ほかのファイルを開く", self.choose_file)
                self.confirm.setVisible(False)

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
            ok = QProcess.startDetached("gio", ["launch", path])
        elif shutil.which("gtk-launch"):
            ok = QProcess.startDetached("gtk-launch", [os.path.basename(path)])
        else:
            ok = False
        if not ok:
            QMessageBox.warning(self, APP_NAME, "起動できませんでした。アプリ一覧から起動してみてください。")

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
    app = QApplication(sys.argv)
    app.setApplicationName("iremado")
    app.setDesktopFileName("iremado")
    app.setWindowIcon(app_icon())
    f = app.font()
    f.setPointSize(max(f.pointSize(), 11))
    app.setFont(f)
    app.setStyleSheet(STYLE)
    files = [a for a in sys.argv[1:] if not a.startswith("-")]
    win = MainWindow(files[0] if files else None)
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
