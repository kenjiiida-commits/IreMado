# いれ窓 (IreMado) - DEBファイルの中身を調べる部分
# Copyright (c) 2026 飯田顕治
# MIT License
"""DEBファイルの情報を読み取り、安全チェックを行うモジュール。

ここでは管理者権限を使いません（読むだけ）。
"""

import hashlib
import os
import re
import subprocess
import tarfile
from dataclasses import dataclass, field

# Ubuntuの土台になる大事な部品（置き換え・削除に強い注意を出す）
PROTECTED_PACKAGES = {
    "apt", "dpkg", "libc6", "libc-bin", "systemd", "systemd-sysv", "sudo",
    "base-files", "base-passwd", "bash", "coreutils", "login", "passwd",
    "util-linux", "init", "grub-common", "grub-pc", "grub-efi-amd64",
    "grub-efi-amd64-signed", "shim-signed", "ubuntu-desktop",
    "ubuntu-desktop-minimal", "ubuntu-minimal", "ubuntu-standard",
    "gnome-shell", "gdm3", "network-manager", "policykit-1", "polkitd",
    "pkexec", "openssh-server", "linux-firmware", "python3",
}
PROTECTED_PREFIXES = ("linux-image", "linux-generic", "linux-headers")

# 安全チェックの重さ
OK = "ok"          # 問題なし
INFO = "info"      # 知っておくとよいこと
WARN = "warn"      # 注意
DANGER = "danger"  # 強い注意（確認チェックが必要）
BLOCK = "block"    # 入れられない


@dataclass
class Check:
    level: str
    title: str
    detail: str = ""


@dataclass
class DebInfo:
    path: str
    package: str = ""
    version: str = ""
    architecture: str = ""
    maintainer: str = ""
    homepage: str = ""
    summary: str = ""
    long_description: str = ""
    depends: str = ""
    installed_size_kib: int = 0
    estimated_size: int = 0       # 中身のファイルを足し算した大きさ（バイト）
    file_size: int = 0
    sha256: str = ""
    display_name: str = ""        # .desktop の Name（日本語があれば日本語）
    icon_data: bytes = b""        # 中に入っているアイコン画像
    icon_is_svg: bool = False
    desktop_files: list = field(default_factory=list)
    maintainer_scripts: list = field(default_factory=list)
    checks: list = field(default_factory=list)
    error: str = ""

    @property
    def has_danger(self):
        return any(c.level == DANGER for c in self.checks)

    @property
    def is_blocked(self):
        return bool(self.error) or any(c.level == BLOCK for c in self.checks)


def human_size(n):
    """バイト数を見やすい大きさの文字にする"""
    if n <= 0:
        return "不明"
    units = ["バイト", "KB", "MB", "GB"]
    size = float(n)
    for u in units:
        if size < 1024 or u == units[-1]:
            if u == "バイト":
                return f"{int(size)} {u}"
            return f"{size:.1f} {u}"
        size /= 1024
    return f"{n} バイト"


def run(cmd, timeout=60):
    """コマンドを実行して (終了コード, 標準出力, エラー出力) を返す"""
    env = dict(os.environ, LC_ALL="C.UTF-8", LANG="C.UTF-8")
    try:
        p = subprocess.run(cmd, capture_output=True, text=True,
                           timeout=timeout, env=env)
        return p.returncode, p.stdout, p.stderr
    except FileNotFoundError:
        return 127, "", f"{cmd[0]} が見つかりません"
    except subprocess.TimeoutExpired:
        return 124, "", "時間がかかりすぎたため中止しました"


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def system_arch():
    code, out, _ = run(["dpkg", "--print-architecture"])
    return out.strip() if code == 0 else ""


def installed_version(package):
    """入っている版を返す。入っていなければ空文字"""
    if not package:
        return ""
    code, out, _ = run(["dpkg-query", "-W",
                        "-f=${db:Status-Abbrev}|${Version}", package])
    if code != 0:
        return ""
    status, _, ver = out.partition("|")
    if status.startswith("ii") or status.startswith("hi"):
        return ver.strip()
    return ""


def compare_versions(a, op, b):
    """dpkg の決まりで版を比べる（op は lt / eq / gt）"""
    code, _, _ = run(["dpkg", "--compare-versions", a, op, b])
    return code == 0


def is_protected(package):
    return package in PROTECTED_PACKAGES or package.startswith(PROTECTED_PREFIXES)


def _parse_desktop(text):
    """.desktop の中身から (表示名, アイコン名, 隠しかどうか) を取り出す"""
    name = name_ja = icon = ""
    hidden = False
    in_entry = False
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("["):
            in_entry = (line == "[Desktop Entry]")
            continue
        if not in_entry or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        val = val.strip()
        if key == "Name":
            name = val
        elif key == "Name[ja]":
            name_ja = val
        elif key == "Icon":
            icon = val
        elif key in ("NoDisplay", "Hidden") and val.lower() == "true":
            hidden = True
    return (name_ja or name), icon, hidden


ICON_DIR_RE = re.compile(
    r"^\.?/?usr/share/(icons/hicolor/(\d+x\d+|scalable)/apps|pixmaps)/[^/]+\.(png|svg)$")


def _scan_contents(info):
    """中に入っているファイルの一覧を1回だけ読み、気になる点を探す"""
    proc = subprocess.Popen(["dpkg-deb", "--fsys-tarfile", info.path],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    desktops = {}      # パス -> 中身
    icons = {}         # パス -> (大きさの点数, データ)
    setuid = []
    sources = []
    sudoers = []
    autostart = []
    boot = []
    total = 0
    try:
        with tarfile.open(fileobj=proc.stdout, mode="r|") as tar:
            for m in tar:
                p = m.name.lstrip("./")
                if m.isfile():
                    total += m.size
                    if m.mode & 0o6000:
                        setuid.append("/" + p)
                    if p.startswith("usr/share/applications/") and p.endswith(".desktop"):
                        f = tar.extractfile(m)
                        if f and m.size < 200_000:
                            desktops["/" + p] = f.read().decode("utf-8", "replace")
                    elif ICON_DIR_RE.match(p) and m.size < 1_000_000:
                        f = tar.extractfile(m)
                        if f:
                            mm = re.search(r"/(\d+)x\d+/", p)
                            score = 1000 if "scalable" in p else (int(mm.group(1)) if mm else 1)
                            icons["/" + p] = (score, f.read())
                if p.startswith(("etc/apt/sources.list.d/", "etc/apt/trusted.gpg.d/")) \
                        or p == "etc/apt/sources.list" \
                        or (p.startswith(("usr/share/keyrings/", "etc/apt/keyrings/")) and m.isfile()):
                    sources.append("/" + p)
                if p.startswith("etc/sudoers") and m.isfile():
                    sudoers.append("/" + p)
                if p.startswith(("etc/cron", "etc/systemd/system/", "lib/systemd/system/",
                                 "usr/lib/systemd/system/", "etc/xdg/autostart/",
                                 "etc/init.d/")) and m.isfile():
                    autostart.append("/" + p)
                if p.startswith("boot/") and m.isfile():
                    boot.append("/" + p)
    except tarfile.TarError as e:
        info.error = "ファイルの中身を読めませんでした。壊れているか、DEBファイルではない可能性があります。"
        info.checks.append(Check(BLOCK, "ファイルが壊れているようです", str(e)))
        return
    finally:
        proc.stdout.close()
        proc.wait()
    info.estimated_size = total

    # 表示名とアイコン
    visible = []
    icon_name = ""
    for path, text in sorted(desktops.items()):
        name, icon, hidden = _parse_desktop(text)
        if not hidden:
            visible.append(path)
            if not info.display_name and name:
                info.display_name = name
                icon_name = icon
    info.desktop_files = visible
    if icon_name:
        base = os.path.basename(icon_name)
        best = None
        for path, (score, data) in icons.items():
            stem = os.path.splitext(os.path.basename(path))[0]
            if icon_name.startswith("/") and path == icon_name or stem == base:
                if best is None or score > best[0]:
                    best = (score, data, path.endswith(".svg"))
        if best:
            info.icon_data = best[1]
            info.icon_is_svg = best[2]

    if setuid:
        info.checks.append(Check(
            DANGER, "特別な権限で動くプログラムが入っています",
            "どのユーザーが動かしても管理者に近い権限で動くプログラムです。"
            "よく知らない作者のものなら入れないでください。\n" + "\n".join(setuid[:10])))
    if sudoers:
        info.checks.append(Check(
            DANGER, "管理者権限の設定（sudo）を書きかえます",
            "パスワードなしで管理者になれる設定などを追加できる場所です。"
            "とても危険なので、理由がわからなければ入れないでください。\n" + "\n".join(sudoers)))
    if boot:
        info.checks.append(Check(
            DANGER, "パソコンの起動に使う部分（/boot）にファイルを置きます",
            "まちがうとUbuntuが起動しなくなることがあります。\n" + "\n".join(boot[:10])))
    if sources:
        info.checks.append(Check(
            WARN, "今後の更新の「入手先」を追加します",
            "Google Chrome などでもよくある仕組みですが、追加された入手先からは"
            "今後もソフトが届くようになります。信頼できる作者か確かめてください。\n"
            + "\n".join(sources[:10])))
    if autostart:
        info.checks.append(Check(
            INFO, "パソコンの起動時などに自動で動く仕組みが入っています",
            "常に動いて働くタイプのソフトによくあります。\n" + "\n".join(autostart[:10])))


def _simulate_install(info):
    """実際には入れずに「入れたら何が起きるか」を試す（管理者権限は不要）"""
    code, out, err = run(["apt-get", "-s", "-q",
                          "-o", "Debug::NoLocking=1",
                          "install", "--no-install-recommends", info.path], timeout=120)
    text = out + err
    if code != 0:
        if "Unmet dependencies" in text or "unmet" in text.lower():
            info.checks.append(Check(
                INFO, "必要な部品が、今の一覧では見つかりませんでした",
                "部品の一覧が古いだけのことがよくあります。インストールを押すと、"
                "一覧を新しくしてからもう一度ためします。それでも失敗するときは、"
                "このUbuntu向けのファイルではない可能性があります。"))
        return
    removed = [p.split(":")[0] for p in re.findall(r"^Remv (\S+)", out, re.M)]
    new = [p.split(":")[0] for p in re.findall(r"^Inst (\S+)", out, re.M)]
    new = [p for p in new if p != info.package]
    if removed:
        level = DANGER
        if any(is_protected(p) for p in removed):
            title = "Ubuntuの大事な部品が消されます！"
        else:
            title = f"ほかのソフトが {len(removed)} 個 消されます"
        info.checks.append(Check(
            level, title,
            "このDEBを入れると、次のソフトが一緒に削除されます。\n" + "\n".join(removed[:30])))
    if new:
        info.checks.append(Check(
            INFO, f"必要な部品を {len(new)} 個 自動で入れます",
            "インターネットからダウンロードします。\n" + "\n".join(new[:30])))


def analyze(path):
    """DEBファイルを調べて DebInfo を返す（少し時間がかかります）"""
    info = DebInfo(path=os.path.abspath(path))
    if not os.path.isfile(info.path):
        info.error = "ファイルが見つかりません。"
        return info
    if not info.path.lower().endswith(".deb"):
        info.error = "DEBファイル（名前が .deb で終わるファイル）を選んでください。"
        return info
    info.file_size = os.path.getsize(info.path)

    code, out, err = run(["dpkg-deb", "-f", info.path, "Package", "Version",
                          "Architecture", "Maintainer", "Homepage",
                          "Installed-Size", "Depends", "Essential", "Priority"])
    if code != 0:
        info.error = ("このファイルはDEBファイルとして読めませんでした。"
                      "ダウンロードが途中で止まったか、壊れている可能性があります。")
        return info
    fields = {}
    for line in out.splitlines():
        if ":" in line and not line.startswith(" "):
            k, _, v = line.partition(":")
            fields[k.strip()] = v.strip()
    info.package = fields.get("Package", "")
    info.version = fields.get("Version", "")
    info.architecture = fields.get("Architecture", "")
    info.maintainer = fields.get("Maintainer", "")
    info.homepage = fields.get("Homepage", "")
    info.depends = fields.get("Depends", "")
    try:
        info.installed_size_kib = int(fields.get("Installed-Size", "0") or 0)
    except ValueError:
        info.installed_size_kib = 0

    code, out, _ = run(["dpkg-deb", "-f", info.path, "Description"])
    lines = out.splitlines()
    if lines:
        # 項目を1つだけ指定すると「Description:」は付かずに値だけが出る
        first = lines[0]
        if first.startswith("Description:"):
            first = first.partition(":")[2]
        info.summary = first.strip()
        # 段落ごとにつなげる（「.」だけの行は段落の区切り）
        paras, cur = [], []
        for ln in lines[1:]:
            ln = ln.strip()
            if ln == ".":
                paras.append(" ".join(cur))
                cur = []
            elif ln:
                cur.append(ln)
        if cur:
            paras.append(" ".join(cur))
        info.long_description = "\n\n".join(p for p in paras if p).strip()

    # インストール時に動くスクリプト
    code, out, _ = run(["dpkg-deb", "-I", info.path])
    for name in ("preinst", "postinst", "prerm", "postrm"):
        if re.search(rf"^\s+\d+ bytes,\s+\d+ lines\s+\*?\s*{name}\b", out, re.M):
            info.maintainer_scripts.append(name)

    info.sha256 = sha256_of(info.path)

    # ---- 安全チェック ----
    if not re.fullmatch(r"[a-z0-9][a-z0-9+.\-]+", info.package or ""):
        info.checks.append(Check(BLOCK, "パッケージ名が正しくありません",
                                 "DEBファイルとしての必要な情報が足りません。"))
        return info
    arch = system_arch()
    if info.architecture not in ("all", arch, ""):
        info.checks.append(Check(
            BLOCK, "このパソコン向けのファイルではありません",
            f"このファイルは「{info.architecture}」用です。"
            f"このパソコンは「{arch}」です。同じ配布ページで「{arch}」"
            "（多くは amd64）と書かれたファイルを探してください。"))
    if fields.get("Essential", "").lower() == "yes" or \
            fields.get("Priority", "") == "required" or is_protected(info.package):
        info.checks.append(Check(
            DANGER, "Ubuntuの土台となる大事な部品を置きかえます",
            f"「{info.package}」はUbuntuが動くために必要な部品です。"
            "ふつうのソフトの配布でこれが入っていることはまずありません。"
            "入れるとUbuntuが起動しなくなるおそれがあります。"))

    _scan_contents(info)
    if info.error:
        return info
    if not any(c.level == BLOCK for c in info.checks):
        _simulate_install(info)

    if info.maintainer_scripts:
        info.checks.append(Check(
            INFO, "インストール時に、作者が用意した処理が管理者権限で動きます",
            "多くのDEBファイルにある、ふつうの仕組みです（"
            + "・".join(info.maintainer_scripts) + "）。"
            "そのぶん、信頼できる作者のファイルだけを入れることが大切です。"))
    if not any(c.level in (WARN, DANGER, BLOCK) for c in info.checks):
        info.checks.insert(0, Check(OK, "気になる点は見つかりませんでした",
                                    "ただし、作者が信頼できるかどうかまでは調べられません。"))
    return info


def extract_scripts(path, dest):
    """インストール時のスクリプトを取り出して {名前: 中身} を返す"""
    code, _, err = run(["dpkg-deb", "-e", path, dest])
    result = {}
    if code != 0:
        return result
    for name in ("preinst", "postinst", "prerm", "postrm"):
        fp = os.path.join(dest, name)
        if os.path.isfile(fp):
            with open(fp, "rb") as f:
                result[name] = f.read(200_000).decode("utf-8", "replace")
    return result


def installed_launchers(package):
    """入っているソフトの起動用 .desktop ファイルを探す"""
    code, out, _ = run(["dpkg", "-L", package])
    if code != 0:
        return []
    result = []
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("/usr/share/applications/") and line.endswith(".desktop") \
                and os.path.isfile(line):
            try:
                with open(line, encoding="utf-8", errors="replace") as f:
                    name, _, hidden = _parse_desktop(f.read())
            except OSError:
                continue
            if not hidden:
                result.append((name or os.path.basename(line), line))
    return result


GITHUB_RE = re.compile(r"^https?://github\.com/([A-Za-z0-9_.\-]+)/([A-Za-z0-9_.\-]+?)(?:\.git)?/?$")


def github_repo(homepage):
    """公式サイトが GitHub なら (持ち主, リポジトリ名) を返す"""
    m = GITHUB_RE.match((homepage or "").strip())
    return (m.group(1), m.group(2)) if m else None


def github_release(owner, repo, timeout=10):
    """GitHub の最新リリースを調べて dict を返す。調べられなければ None

    {"version", "page", "notes", "assets": [{"name", "url", "size", "digest"}]}
    """
    import json
    import urllib.request
    url = f"https://api.github.com/repos/{owner}/{repo}/releases/latest"
    req = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json", "User-Agent": "IreMado"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read(2_000_000).decode("utf-8", "replace"))
    except Exception:
        return None
    tag = str(data.get("tag_name") or "").strip()
    page = str(data.get("html_url") or "")
    if not tag or not page.startswith("https://github.com/"):
        return None
    ver = tag[1:] if tag[:1] in ("v", "V") else tag
    if not re.fullmatch(r"[0-9][A-Za-z0-9.+~\-]*", ver):
        return None
    assets = []
    for a in data.get("assets") or []:
        name = str(a.get("name") or "")
        dl = str(a.get("browser_download_url") or "")
        if name and dl.startswith("https://github.com/"):
            digest = str(a.get("digest") or "")
            digest = digest[7:].lower() if digest.startswith("sha256:") else ""
            assets.append({"name": name, "url": dl, "size": int(a.get("size") or 0),
                           "digest": digest if re.fullmatch(r"[0-9a-f]{64}", digest) else ""})
    return {"version": ver, "page": page, "notes": str(data.get("body") or ""),
            "assets": assets}


def latest_github_release(owner, repo, timeout=8):
    """GitHub の最新リリースを調べて (版, ページのURL) を返す。調べられなければ None"""
    rel = github_release(owner, repo, timeout)
    return (rel["version"], rel["page"]) if rel else None


def pick_deb_asset(release, package=""):
    """リリースの添付ファイルから、このパソコン用の DEB を1つ選ぶ"""
    arch = system_arch() or "amd64"
    debs = [a for a in release.get("assets", []) if a["name"].lower().endswith(".deb")]
    good = []
    for a in debs:
        n = a["name"].lower()
        m = re.search(r"_([a-z0-9]+)\.deb$", n)
        a_arch = m.group(1) if m else ""
        if a_arch in ("all", arch) or a_arch not in KNOWN_ARCHES:
            good.append(a)
    if not good:
        return None
    if package:
        same = [a for a in good if a["name"].lower().startswith(package.lower() + "_")]
        if same:
            return same[0]
    return good[0]


KNOWN_ARCHES = {"amd64", "arm64", "armhf", "armel", "i386", "ppc64el", "riscv64", "s390x", "all"}


def release_sha256(release, asset):
    """そのファイルの正しい指紋を探す（GitHub の記録 → リリースの説明文の順）"""
    if asset.get("digest"):
        return asset["digest"], "GitHub"
    notes = release.get("notes", "")
    name = asset["name"]
    idx = notes.find(name)
    if idx >= 0:
        m = HEX64_RE.search(notes, idx)
        if m:
            return m.group(1).lower(), "リリースの説明"
    found = {h.lower() for h in HEX64_RE.findall(notes)}
    if len(found) == 1:
        return found.pop(), "リリースの説明"
    return "", ""


def download_file(url, dest, progress=None, timeout=30, max_size=4 * 1024 ** 3):
    """URL のファイルを dest に保存する。progress(読んだ量, 全体) を呼ぶ"""
    import urllib.request
    if not url.startswith("https://github.com/"):
        raise ValueError("GitHub 以外からはダウンロードしません")
    req = urllib.request.Request(url, headers={"User-Agent": "IreMado"})
    tmp = dest + ".part"
    with urllib.request.urlopen(req, timeout=timeout) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = r.read(256 * 1024)
            if not chunk:
                break
            done += len(chunk)
            if done > max_size:
                raise ValueError("ファイルが大きすぎます")
            f.write(chunk)
            if progress:
                progress(done, total)
    os.replace(tmp, dest)
    return dest


def local_only(package):
    """apt の入手先からではなく、DEB ファイルから入れたソフトかどうか"""
    code, out, _ = run(["apt-cache", "policy", package])
    if code != 0:
        return True
    in_table = False
    sources = []
    for line in out.splitlines():
        if "Version table:" in line:
            in_table = True
            continue
        if in_table and re.match(r"^\s+\d+ ", line):
            sources.append(line.split(None, 1)[1].strip())
    return all("/var/lib/dpkg/status" in src for src in sources) if sources else True


def github_packages():
    """DEB ファイルから入れた、公式サイトが GitHub のソフトの一覧"""
    code, out, _ = run(["dpkg-query", "-W",
                        "-f=${Package}\t${Version}\t${Homepage}\t${db:Status-Abbrev}\n"])
    result = []
    if code != 0:
        return result
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) < 4 or not parts[3].startswith("ii"):
            continue
        pkg, ver, home = parts[0], parts[1], parts[2]
        repo = github_repo(home)
        if repo and local_only(pkg):
            result.append({"package": pkg, "version": ver, "owner": repo[0], "repo": repo[1],
                           "name": display_name_of(pkg)})
    return result


def display_name_of(package):
    """入っているソフトの表示名（.desktop の名前）"""
    launchers = installed_launchers(package)
    return launchers[0][0] if launchers else package


HEX64_RE = re.compile(r"\b([0-9a-fA-F]{64})\b")


def find_sha256(text):
    """貼りつけた文字の中から SHA-256（64文字の16進）を取り出す"""
    m = HEX64_RE.search(text or "")
    return m.group(1).lower() if m else ""


def simulate_remove(package):
    """アンインストールしたら一緒に消えるソフトを調べる"""
    code, out, _ = run(["apt-get", "-s", "-q", "-o", "Debug::NoLocking=1",
                        "remove", package], timeout=120)
    if code != 0:
        return None
    return [p.split(":")[0] for p in re.findall(r"^Remv (\S+)", out, re.M)]
