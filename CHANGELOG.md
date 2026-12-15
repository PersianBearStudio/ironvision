# Changelog

All notable changes to IronVision are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

---

## [2.3.1] — 2026-12-15

Patch release on top of 2.3.0.

### Fixed

- **Screenshot fallback.** `screenshot()` used to run only the first installed
  tool. A tool that is present but unsupported by the compositor (for example
  `grim` without the screencopy protocol) failed silently. The app now walks the
  installed tools in order and stops at the first success.
- **Clearer camera failure on Linux.** `--doctor` now points at `/dev/video*`
  and the `video` group instead of a bare "no camera answered".

### Tests

- Added 4 screenshot-selection/fallback cases. Total: **90 tests**.

---

## [2.3.0] — 2026-12-15 — the Linux release

A focused Linux overhaul. Every item below fixes a real problem that made the
app slow, silent or broken on a Linux desktop.

### Added

- **Wayland pointer backend (`ydotool`).** Pointer movement, left/right clicks,
  dragging and scrolling now work on Wayland, where compositors refuse synthetic
  input from X11 clients. Commands are sent from a background worker that
  coalesces stale moves, so the gesture loop never blocks on a process spawn.
- **`light` brightness backend**, alongside `brightnessctl` and sysfs.
- **Wayland-aware screenshots.** `grim` is preferred on Wayland; `flameshot`,
  `maim` and `xfce4-screenshooter` were added, and files are saved to an
  XDG-aware pictures directory.
- **Linux diagnostics in `--doctor`.** A dedicated table lists every helper tool
  with the package that provides it, checks `/dev/uinput` access and reports the
  `libGL` status.
- **`CHANGELOG.md`** and a "What's new" section in both READMEs.

### Fixed

- **Invalid Wayland shortcuts.** `wtype -k alt+Tab` was not a valid wtype
  invocation and silently did nothing. Shortcuts now use explicit
  `-M/-P/-p/-m` modifier and key sequences, and the session picks `wtype`
  (Wayland) or `xdotool` (X11) automatically.
- **Screenshots created a literal `~` directory.** Subprocesses do not expand the
  tilde, so `~/Desktop/...` was treated as a relative path. Paths are now
  expanded and the target directory is created and checked.
- **Wrong camera backend on Linux.** The Windows DirectShow constant was tried
  first on every platform. Linux now opens V4L2 directly (AVFoundation on macOS,
  DirectShow on Windows).
- **False-positive audio/brightness availability.** `pactl`, `wpctl`, `amixer`
  and `light` are probed with a real query before being used, and mute state is
  read on startup.
- **Session detection without `XDG_SESSION_TYPE`.** `WAYLAND_DISPLAY` and
  `DISPLAY` are now inspected as fallbacks.
- **Headless package detection.** The doctor no longer reports a correctly
  installed `pyautogui` as missing just because there is no `DISPLAY`.
- **Safe-mode note.** `--safe` no longer prints a misleading "pointer could not
  start" warning.

### Changed

- **XDG data location on Linux.** User data now lives in
  `$XDG_DATA_HOME/ironvision` (`~/.local/share/ironvision` by default). A
  pre-existing `~/.ironvision` is still honoured, and `IRONVISION_HOME` still
  overrides everything.
- **Installer hardens the Linux launcher.** `run.sh` gets its executable bit
  back, the `.desktop` entry quotes its paths, adds `StartupNotify=false` and
  installs a themed icon under `~/.local/share/icons`.
- **`run.sh` preflight checks.** Verifies Python >= 3.10, detects a graphical
  session, and warns when Wayland is missing `ydotoold`.
- **`opencv-python` 5.x / Python 3.14** are supported.

### Tests

- Added `tests/test_linux.py` (17 new cases) covering xrandr parsing, session
  detection, camera backends, audio output parsing, wtype/xdotool command
  construction and ydotool move coalescing. Total: **86 tests**.

---

## [2.2.0] — 2026-12-14

- One-command installer, diagnostics (`--doctor`) and desktop launchers for
  Windows, macOS and Linux.
- Correct install paths and a complete Persian README.

## [2.1.0] — 2026-12-14

- Cross-platform support (Windows, macOS, Linux) and release builds.

## [2.0.0]

- Hand-gesture control with a holographic HUD: One-Euro filtering, calibration,
  guided tutorial, low-light recovery and a radial control menu.

---

<div dir="rtl">

## نسخه‌ی ۲.۳.۰ — نسخه‌ی لینوکس

این نسخه یک بازنگری کامل و متمرکز روی لینوکس است.

### اضافه شد

- **پشتیبانی از Wayland با `ydotool`** برای نشانگر، کلیک، درگ و اسکرول، با ارسال
  پس‌زمینه‌ای و ادغام حرکت‌های تکراری.
- **بک‌اند نور `light`** در کنار `brightnessctl` و sysfs.
- **اسکرین‌شات آگاه از Wayland** با اولویت `grim` و پشتیبانی از `flameshot`،
  `maim` و `xfce4-screenshooter`، ذخیره در پوشه‌ی تصاویر طبق XDG.
- **بخش تشخیص لینوکس در `--doctor`** با جدول ابزارها، بررسی `/dev/uinput` و وضعیت
  `libGL`.
- فایل **`CHANGELOG.md`** و بخش «چه چیزی جدید است» در هر دو README.

### اصلاح شد

- **میان‌برهای نامعتبر Wayland** (`wtype -k alt+Tab`) که هیچ کاری نمی‌کردند.
- **ساخته شدن پوشه‌ی `~`** هنگام اسکرین‌شات به‌خاطر باز نشدن tilde.
- **بک‌اند اشتباه دوربین در لینوکس** (DirectShow ویندوز به‌جای V4L2).
- **گزارش نادرست صدا/نور** با بررسی واقعی `pactl`/`wpctl`/`amixer`/`light`.
- **تشخیص نشست** بدون `XDG_SESSION_TYPE` با استفاده از `WAYLAND_DISPLAY`/`DISPLAY`.
- **تشخیص بسته‌های بدون نمایشگر** در دکتر.
- **هشدار گمراه‌کننده در حالت `--safe`**.

### تغییر کرد

- محل داده‌ها در لینوکس به `~/.local/share/ironvision` (XDG) منتقل شد؛ مسیر قدیمی
  `~/.ironvision` و متغیر `IRONVISION_HOME` هنوز کار می‌کنند.
- نصب‌کننده مجوز اجرای `run.sh` را برمی‌گرداند، `.desktop` را با مسیرهای quoteشده
  و آیکون تم می‌سازد، و `run.sh` نسخه‌ی پایتون و نشست گرافیکی را بررسی می‌کند.
- پشتیبانی از `opencv-python` نسخه‌ی ۵ و Python 3.14.

### تست‌ها

- فایل `tests/test_linux.py` با ۱۷ تست جدید اضافه شد؛ مجموعاً **۸۶ تست**.

</div>