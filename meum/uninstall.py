# -*- coding: utf-8 -*-
"""
메움 지우기.

폴더만 지우면 이것들이 남는다 — 시작 메뉴·바탕화면 바로가기, 자동 실행
등록(작업 스케줄러·레지스트리·시작프로그램), 할 일·메모 기록
(%LOCALAPPDATA%\\메움). 남은 바로가기를 누르면 '찾을 수 없음' 이 뜬다.

그래서 지우는 길을 셋 둔다. 셋 다 같은 일을 한다.
  · 폴더 안의 '메움 지우기' 를 두 번 클릭
  · 윈도우 설정 → 앱 → 설치된 앱 → 메움 → 제거
  · 메움.exe --uninstall

관리자 권한은 필요 없다. 모든 등록이 이 사용자 몫(HKCU·내 폴더)이다.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from . import APP_NAME, __version__, config

UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\Meum"


def _frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_dir() -> Path:
    return Path(sys.executable).resolve().parent if _frozen() \
        else Path(__file__).resolve().parents[1]


# --------------------------------------------------------------------------
# 윈도우 '설치된 앱' 목록에 올리기
# --------------------------------------------------------------------------
def register_in_apps() -> bool:
    """
    설정 → 앱 → 설치된 앱 에 '메움' 을 올린다. 거기서 '제거' 를 누르면
    메움.exe --uninstall 이 불린다. 설치본(exe)에서만 한다.
    켤 때마다 불러도 된다(덮어쓸 뿐이다) — 폴더를 옮겨도 경로가 따라간다.
    """
    if not _frozen():
        return False
    try:
        import winreg
        exe = str(Path(sys.executable).resolve())
        size_kb = 0
        try:
            size_kb = sum(f.stat().st_size for f in app_dir().rglob("*")
                          if f.is_file()) // 1024
        except Exception:
            pass
        k = winreg.CreateKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY)
        try:
            for name, val in (
                    ("DisplayName", APP_NAME),
                    ("DisplayVersion", __version__),
                    ("Publisher", "이재영 (양지고등학교)"),
                    ("DisplayIcon", exe),
                    ("InstallLocation", str(app_dir())),
                    ("UninstallString", f'"{exe}" --uninstall'),
                    ("URLInfoAbout", "https://github.com/created412/meum")):
                winreg.SetValueEx(k, name, 0, winreg.REG_SZ, val)
            for name, val in (("NoModify", 1), ("NoRepair", 1),
                              ("EstimatedSize", int(size_kb))):
                winreg.SetValueEx(k, name, 0, winreg.REG_DWORD, val)
        finally:
            winreg.CloseKey(k)
        return True
    except Exception:
        return False


def _unregister_from_apps() -> None:
    try:
        import winreg
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY)
    except Exception:
        pass


# --------------------------------------------------------------------------
# 지우기
# --------------------------------------------------------------------------
def _desktop_dirs() -> list:
    out = []
    try:
        import winreg
        k = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders")
        try:
            out.append(Path(os.path.expandvars(winreg.QueryValueEx(k, "Desktop")[0])))
        finally:
            winreg.CloseKey(k)
    except Exception:
        pass
    out += [Path.home() / "Desktop", Path.home() / "바탕 화면"]
    return out


def _remove_shortcuts() -> None:
    names = [f"{APP_NAME}.lnk", f"{APP_NAME} - 쪽지 정리.lnk",
             f"{APP_NAME} - 할 일 패널.lnk"]
    places = _desktop_dirs() + [
        Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs"]
    for folder in places:
        for n in names:
            try:
                (folder / n).unlink()
            except Exception:
                pass


def _close_other_panels() -> None:
    """떠 있는 메움 패널을 닫는다. 파일이 잡혀 있으면 폴더가 안 지워진다."""
    try:
        import win32api
        import win32con
        import win32gui
        import win32process
        me = os.getpid()
        pids = set()

        def cb(h, _):
            if win32gui.GetWindowText(h).startswith(f"{APP_NAME} 할 일"):
                pid = win32process.GetWindowThreadProcessId(h)[1]
                if pid != me:
                    pids.add(pid)
            return True

        win32gui.EnumWindows(cb, None)
        for pid in pids:
            try:
                hp = win32api.OpenProcess(win32con.PROCESS_TERMINATE, False, pid)
                win32api.TerminateProcess(hp, 0)
                win32api.CloseHandle(hp)
            except Exception:
                pass
    except Exception:
        pass


def _safe_to_delete(folder: Path) -> bool:
    """
    프로그램 폴더를 지워도 되는지. 엉뚱한 곳을 통째로 지우는 일만은
    없어야 한다 — 메움 설치본 모양(메움.exe + _internal)일 때만 지운다.
    """
    try:
        folder = folder.resolve()
        if not (folder / f"{APP_NAME}.exe").exists():
            return False
        if not (folder / "_internal").is_dir():
            return False
        bad = {Path(folder.anchor).resolve(), Path.home().resolve()}
        bad |= {d.resolve() for d in _desktop_dirs() if d.exists()}
        return folder not in bad and len(folder.parts) >= 2
    except Exception:
        return False


def _schedule_folder_delete(folder: Path) -> None:
    """
    실행 중인 자신은 지울 수 없으니, 끝난 뒤 지우도록 맡기고 나간다.
    폴더가 남아 있는 동안 '조금 기다렸다 지우기' 를 되풀이한다(최대 30번).
    ping 은 창 없는 cmd 에서 쓸 수 있는 대기인데, 보안 프로그램이 막으면
    한 번에 몇 초씩 걸리기도 해서 한 번만 기다리고 지우면 놓친다.
    """
    cmd = (f'for /l %i in (1,1,30) do @if exist "{folder}" '
           f'(ping 127.0.0.1 -n 2 >nul & rmdir /s /q "{folder}" 2>nul)')
    flags = 0x08000000 | 0x00000008          # CREATE_NO_WINDOW | DETACHED_PROCESS
    # 목록으로 넘기면 안쪽 따옴표가 \" 로 바뀌어 cmd 가 경로를 못 읽는다 — 글줄로 넘긴다
    subprocess.Popen(f'cmd /c "{cmd}"', creationflags=flags,
                     close_fds=True, cwd=os.environ.get("TEMP", "C:\\"))


def uninstall(delete_data: bool, delete_program: bool = True) -> list:
    """실제로 지운다. 한 일을 줄글로 돌려준다."""
    done = []
    _close_other_panels()

    from .wizard import disable_autostart
    disable_autostart()
    done.append("자동 실행 등록 해제")

    _remove_shortcuts()
    done.append("바탕화면·시작 메뉴 바로가기 삭제")

    _unregister_from_apps()

    if delete_data:
        shutil.rmtree(config.APP_DIR, ignore_errors=True)
        done.append("할 일·메모 기록 삭제")

    if delete_program and _frozen():
        folder = app_dir()
        if _safe_to_delete(folder):
            _schedule_folder_delete(folder)
            done.append(f"프로그램 폴더 삭제 ({folder})")
    return done


def run(silent: bool = False, keep_data: bool = False) -> int:
    """메움.exe --uninstall. 두 번 묻고 지운다."""
    if silent:
        uninstall(delete_data=not keep_data)
        return 0

    import tkinter as tk
    from tkinter import messagebox
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)

    if not messagebox.askyesno(
            f"{APP_NAME} 지우기",
            f"{APP_NAME}을(를) 이 컴퓨터에서 지울까요?\n\n"
            "프로그램, 바로가기, 자동 실행 등록이 모두 지워집니다.",
            parent=root):
        root.destroy()
        return 0

    delete_data = messagebox.askyesno(
        f"{APP_NAME} 지우기",
        "할 일·메모 기록도 함께 지울까요?\n\n"
        "· 예 — 깨끗이 지웁니다\n"
        "· 아니요 — 기록은 남겨 둡니다. 다시 설치하면 그대로 이어집니다",
        parent=root)

    done = uninstall(delete_data=delete_data)
    messagebox.showinfo(
        f"{APP_NAME} 지우기",
        "지웠습니다.\n\n" + "\n".join("· " + d for d in done) +
        "\n\n그동안 써 주셔서 고맙습니다.",
        parent=root)
    root.destroy()
    return 0
