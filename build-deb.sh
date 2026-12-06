#!/bin/sh
# いれ窓の DEB ファイルを作るスクリプト
set -e
VERSION=0.3.0
PKG=iremado
ROOT=build/${PKG}_${VERSION}_all
rm -rf build
mkdir -p $ROOT/DEBIAN $ROOT/usr/bin $ROOT/usr/lib/iremado \
  $ROOT/usr/share/applications $ROOT/usr/share/polkit-1/actions \
  $ROOT/usr/share/icons/hicolor/scalable/apps $ROOT/usr/share/doc/iremado

install -m 755 packaging/iremado.sh $ROOT/usr/bin/iremado
install -m 644 src/iremado/iremado.py src/iremado/debinfo.py $ROOT/usr/lib/iremado/
install -m 755 src/iremado/iremado-helper $ROOT/usr/lib/iremado/iremado-helper
install -m 644 src/iremado/iremado.svg $ROOT/usr/share/icons/hicolor/scalable/apps/iremado.svg
install -m 644 packaging/iremado.desktop $ROOT/usr/share/applications/iremado.desktop
install -m 644 packaging/io.github.kenjiiida-commits.iremado.policy $ROOT/usr/share/polkit-1/actions/
install -m 644 LICENSE $ROOT/usr/share/doc/iremado/copyright

SIZE=$(du -sk $ROOT --exclude=DEBIAN | cut -f1)
cat > $ROOT/DEBIAN/control <<CTRL
Package: $PKG
Version: $VERSION
Section: admin
Priority: optional
Architecture: all
Maintainer: Kenji Iida <kenjiiida-commits@users.noreply.github.com>
Installed-Size: $SIZE
Depends: python3, python3-pyside6.qtcore, python3-pyside6.qtgui, python3-pyside6.qtwidgets, dpkg, apt, pkexec | policykit-1, xdg-utils, libglib2.0-bin, libnotify-bin
Homepage: https://github.com/kenjiiida-commits/IreMado
Description: Easy DEB package installer for beginners
 IreMado is a simple graphical installer for .deb files.
 Double-click a .deb file (or drag and drop it) to see the software
 name, version, description and size, then install it with one button.
 Missing dependencies are installed automatically.
 .
 It also checks the package for risky contents (such as removing other
 software or adding new software sources) before installing, and lets
 you update, reinstall or uninstall software that is already installed.
 .
 Other features: install several .deb files at once with one password,
 compare the SHA-256 checksum with the one on the download page, check
 GitHub for a newer release, and keep a history of what was installed.
 .
 For software distributed on GitHub, IreMado can download the newest
 release, verify its SHA-256 checksum automatically, and update several
 programs at once. It can also watch the Downloads folder and show a
 notification when a new .deb file arrives.
 .
 The user interface is in Japanese.
CTRL

cat > $ROOT/DEBIAN/postinst <<'SH'
#!/bin/sh
set -e
if [ "$1" = "configure" ]; then
  command -v update-desktop-database >/dev/null && update-desktop-database -q /usr/share/applications || true
  command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor || true
fi
exit 0
SH
cat > $ROOT/DEBIAN/postrm <<'SH'
#!/bin/sh
set -e
command -v update-desktop-database >/dev/null && update-desktop-database -q /usr/share/applications || true
exit 0
SH
chmod 755 $ROOT/DEBIAN/postinst $ROOT/DEBIAN/postrm
dpkg-deb --root-owner-group --build $ROOT
mv build/${PKG}_${VERSION}_all.deb .
echo "できました: ${PKG}_${VERSION}_all.deb"
