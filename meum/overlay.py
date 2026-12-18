# -*- coding: utf-8 -*-
"""
브리티 '받은 쪽지함' 위에 마감 색을 겹쳐 그린다.

메움 패널을 따로 열어 보지 않아도, 브리티에서 쪽지를 보는 그 자리에서
급한 쪽지가 눈에 띄게 하려는 것이다.

  빨강  오늘 · 내일 (마감이든 회의·연수 같은 행사든)
  노랑  2~3일 남음
  없음  날짜가 지났거나, 4일 넘게 남았거나, 완료했거나, 날짜가 없는 쪽지

브리티는 바꾸지 않는다. 브리티 창 바로 위에 클릭이 그대로 통과하는 투명한
창을 하나 띄우고, 쪽지 줄마다 왼쪽 얼굴 그림 칸과 테두리만 칠한다.

글자 위에는 아무것도 올리지 않는다. 처음에는 줄 전체에 반투명한 색을 덮었는데
글자가 흐려졌다(제목 명암비 8.2 → 4.7, 작은 글자 4.0 → 2.8. 사용자 지적,
2026-12-17). 남은 날('내일')은 보낸 사람 이름 뒤 빈자리에만 적고, 자리가
모자라면 적지 않는다. 어디가 글자인지 모르는 줄은 아예 칠하지 않는다.

하는 일  : 브리티 화면 읽기(접근성), 메움 기록 읽기(읽기 전용), 투명 창에 그리기
하지 않는 일: 누르기 · 스크롤 · 쪽지 열기 · 브리티 파일 건드리기
"""
from __future__ import annotations

import ctypes
import os
import sqlite3
import threading
import time
from ctypes import wintypes as w
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Callable, Dict, Optional

import win32api
import win32con
import win32gui
import win32process
from PIL import Image, ImageDraw, ImageFont

from . import collector as C
from . import config


# --------------------------------------------------------------------------
# 색 규칙
# --------------------------------------------------------------------------
RED, YELLOW = "빨강", "노랑"
PAINT = {RED: (220, 38, 38), YELLOW: (245, 180, 0)}
LABEL_INK = {RED: (255, 255, 255), YELLOW: (60, 40, 0)}


def color_of(left: Optional[int]) -> Optional[str]:
    """남은 날 → 색. 오늘·내일은 빨강, 2~3일은 노랑. 지났거나 멀면 칠하지 않는다."""
    if left is None or not 0 <= left <= 3:
        return None
    return RED if left <= 1 else YELLOW


def label_of(left: int) -> str:
    return ("오늘", "내일")[left] if left < 2 else f"{left}일 남음"


def days_left(db: Path, today: date) -> Dict[str, int]:
    """
    {목록 열쇠: 남은 날}. 칠할 쪽지만 담는다.

    한 쪽지에 할 일이 여럿이면 아직 지나지 않은 것 가운데 가장 급한 것을 쓴다.
    기록은 읽기 전용으로만 연다 — 파일이 없어도 새로 만들지 않는다.
    """
    db = Path(db)
    if not db.exists():
        return {}
    con = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=1.0)
    try:
        rows = con.execute(
            "SELECT m.list_key, t.due_at FROM messages m "
            "JOIN tasks t ON t.msg_id = m.msg_id "
            "WHERE m.source = 'brity' AND m.list_key IS NOT NULL "
            "AND t.due_at IS NOT NULL AND t.status IN ('pending', 'approved')").fetchall()
    finally:
        con.close()
    out: Dict[str, int] = {}
    for key, due in rows:
        try:
            left = (date.fromisoformat(str(due)[:10]) - today).days
        except ValueError:
            continue
        if color_of(left) and left < out.get(key, 99):
            out[key] = left
    return out


# --------------------------------------------------------------------------
# 그리기
# --------------------------------------------------------------------------
SMOOTH = 4            # 네 배로 그려 줄이면 둥근 모서리가 매끈하다


@lru_cache(maxsize=64)
def card(w: int, h: int, color: str, pic, column: int, scale: float):
    """
    한 줄에 얹을 그림. 왼쪽 그림 칸과 테두리만 칠한다.

    pic    : 얼굴 그림 자리 (줄 왼쪽 위 기준) — 동그랗게 비운다
    column : 글자 칸이 시작하는 x — 그 4점 앞부터 오른쪽 끝까지 비운다
    """
    n = SMOOTH
    px = lambda v: max(1, round(v * scale * n))
    mask = Image.new("L", (w * n, h * n), 0)
    d = ImageDraw.Draw(mask)
    edge = (0, 0, w * n - 1, h * n - 1)
    d.rounded_rectangle(edge, px(8), fill=255)
    d.rectangle((column * n - px(4), 0, w * n, h * n), fill=0)
    if pic:
        g = px(2)
        d.ellipse((pic[0] * n - g, pic[1] * n - g, pic[2] * n + g, pic[3] * n + g), fill=0)
    d.rounded_rectangle(edge, px(8), outline=255, width=px(1.6))
    out = Image.new("RGBA", (w, h), PAINT[color] + (0,))
    out.putalpha(mask.resize((w, h), Image.BOX))
    return out


@lru_cache(maxsize=8)
def _font(size: int):
    for name in ("malgunbd.ttf", "malgun.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return None


@lru_cache(maxsize=16)
def tag(label: str, color: str, scale: float):
    """'내일' 같은 짧은 표시. 글꼴이 없으면 None (색만 칠한다)."""
    font = _font(round(10.5 * scale))
    if font is None:
        return None
    n = SMOOTH
    w, h = round(font.getlength(label) + 12 * scale), round(16 * scale)
    mask = Image.new("L", (w * n, h * n), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w * n - 1, h * n - 1), h * n // 2, fill=255)
    out = Image.new("RGBA", (w, h), PAINT[color] + (0,))
    out.putalpha(mask.resize((w, h), Image.BOX))
    ImageDraw.Draw(out).text((w / 2, h / 2), label, font=font,
                             fill=LABEL_INK[color] + (255,), anchor="mm")
    return out


def tag_spot(size, row_w: int, texts, scale: float):
    """
    남은 날 표시를 놓을 자리 — 둘째 줄의 보낸 사람 이름 바로 뒤.

    글자 순서가 아니라 **자리**로 가린다. 맨 위 글자가 제목, 그 아래 줄의
    가장 왼쪽 글자가 보낸 사람이다. 자리가 모자라거나 어느 글자와라도
    겹치면 None — 글자를 가리느니 안 적는다.
    """
    if len(texts) < 2:
        return None
    top = min(texts, key=lambda t: (t[1], -(t[2] - t[0])))
    lower = [t for t in texts if t[1] >= top[3] - 4 * scale]
    if not lower:
        return None
    anchor = min(lower, key=lambda t: (t[1], t[0]))
    line = [t for t in lower if t[1] < anchor[3] and t[3] > anchor[1]]
    sender = min(line, key=lambda t: t[0])
    x = round(sender[2] + 8 * scale)
    after = [t[0] for t in line if t[0] >= sender[2]]
    limit = min(after, default=row_w - 50 * scale) - 8 * scale
    if x + size[0] > limit:
        return None
    y = round((sender[1] + sender[3] - size[1]) / 2)
    box = (x, y, x + size[0], y + size[1])
    if any(l < box[2] and box[0] < r and t < box[3] and box[1] < b for l, t, r, b in texts):
        return None
    return x, y


def _put(img, layer, x: int, y: int) -> None:
    """보이는 부분만 잘라 붙인다 (목록 위아래로 걸친 줄)."""
    sx, sy = max(0, -x), max(0, -y)
    w = min(layer.width, img.width - x) - sx
    h = min(layer.height, img.height - y) - sy
    if w <= 0 or h <= 0:
        return
    img.alpha_composite(layer.crop((sx, sy, sx + w, sy + h)), (x + sx, y + sy))


def compose(view, rows, scale: float):
    """
    목록 크기의 그림 한 장.

    view : 목록이 보이는 자리 (화면 좌표)
    rows : [(줄 자리, 남은 날, 얼굴 그림 자리, 글자 자리들)] — 그림·글자는 줄 기준
    """
    l, t, r, b = view
    img = Image.new("RGBA", (max(1, r - l), max(1, b - t)))
    for (x0, y0, x1, y1), left, pic, texts in rows:
        color = color_of(left)
        if not color or not texts:
            continue
        if y1 <= t or y0 >= b or x1 <= l or x0 >= r:
            continue
        column = min(tx[0] for tx in texts)
        _put(img, card(x1 - x0, y1 - y0, color, pic, column, scale), x0 - l, y0 - t)
        label = tag(label_of(left), color, scale)
        if label is not None:
            spot = tag_spot(label.size, x1 - x0, texts, scale)
            if spot:
                _put(img, label, x0 - l + spot[0], y0 - t + spot[1])
    return img


# --------------------------------------------------------------------------
# 목록 줄 읽기
# --------------------------------------------------------------------------
LIST, ITEM, TAB, IMAGE, TEXT = 50008, 50007, 50019, 50006, 50020


class Cached:
    """한꺼번에 받아 온(캐시된) 부품을 수집기의 줄 해석기가 읽을 수 있게 감싼다."""
    KINDS = {TEXT: "TextControl", IMAGE: "ImageControl"}

    def __init__(self, el):
        self.el = el
        self.ControlTypeName = self.KINDS.get(el.CachedControlType, "")
        self.Name = el.CachedName
        self.BoundingRectangle = el.CachedBoundingRectangle

    def GetChildren(self):
        kids = self.el.GetCachedChildren()
        return [Cached(kids.GetElement(i)) for i in range(kids.Length)] if kids else []


def read_row(el, parse, keys: dict):
    """
    목록 한 줄 → (줄 자리, 목록 열쇠, 얼굴 그림 자리, 글자 자리들).

    열쇠는 수집기와 **같은 해석기**로 만든다. 다르면 기록의 쪽지와 짝이 안 맞아
    색이 영영 붙지 않는다. 같은 줄을 매번 다시 해석하지 않도록 줄 이름으로 기억한다.
    """
    b = el.CachedBoundingRectangle
    item = Cached(el)
    name = el.CachedName
    if name not in keys:
        note = parse(item)
        keys[name] = note.list_key if note else None
    pics, texts = [], []
    for x, _ in C._walk(item, maxdepth=8):
        r = x.BoundingRectangle
        if r.right <= r.left or r.bottom <= r.top:
            continue
        rel = (r.left - b.left, r.top - b.top, r.right - b.left, r.bottom - b.top)
        if x.ControlTypeName == "ImageControl":
            pics.append(rel)
        elif x.ControlTypeName == "TextControl":
            texts.append(rel)
    return (b.left, b.top, b.right, b.bottom), keys[name], (pics[0] if pics else None), texts


class NoteList:
    """
    브리티 본창의 받은 쪽지함을 '읽기만' 한다. 만든 스레드에서만 쓴다.

    줄을 하나씩 물어보면 브리티와 수백 번 오가야 해서 느리다(줄 열 개에 0.3초 남짓).
    그래서 줄과 그 안의 글자·그림을 한 번에 받아 온다(14~27밀리초). 받아 오는 범위는
    '모든 부품'이어야 한다 — 기본값은 글자 부품을 빼고 준다.
    """
    UIA = "{ff48dba4-60ef-4201-aa87-54103eef594e}"
    TYPE, NAME, RECT, SELECTED = 30003, 30005, 30001, 30079
    DESCENDANTS, SUBTREE = 4, 7

    def __init__(self):
        import comtypes.client
        core = comtypes.client.GetModule("UIAutomationCore.dll")
        self.cli = comtypes.client.CreateObject(self.UIA, interface=core.IUIAutomation)
        is_ = self.cli.CreatePropertyCondition
        self.is_list, self.is_item = is_(self.TYPE, LIST), is_(self.TYPE, ITEM)
        self.is_sent_tab = self.cli.CreateAndCondition(is_(self.TYPE, TAB),
                                                       is_(self.NAME, "보낸 쪽지함"))
        self.req = self.cli.CreateCacheRequest()
        for p in (self.TYPE, self.NAME, self.RECT):
            self.req.AddProperty(p)
        self.req.TreeScope = self.SUBTREE
        self.req.TreeFilter = self.cli.RawViewCondition
        self.parse = C.BrityCollector({}, None)._parse_list_item
        self.hwnd = self.list = self.sent = None
        self.keys: dict = {}
        self.day = date.today()

    def attach(self, cands) -> bool:
        """후보 창 가운데 쪽지함이 떠 있는 본창을 붙든다. 쪽지 화면이 아니면 False."""
        self.reset()
        for h in cands:
            C.wake_accessibility(h)
            root = self.cli.ElementFromHandle(h)
            sent = root.FindFirst(self.DESCENDANTS, self.is_sent_tab)
            lst = root.FindFirst(self.DESCENDANTS, self.is_list) if sent else None
            if lst:
                self.hwnd, self.list, self.sent = h, lst, sent
                return True
        return False

    def reset(self) -> None:
        self.hwnd = self.list = self.sent = None

    def read(self):
        """(목록 자리, [줄...]). 보낸 쪽지함을 보고 계시면 줄을 비워 돌려준다."""
        if date.today() != self.day or len(self.keys) > 2000:
            self.keys.clear()               # 날짜 글자('13:15' → '12-18')가 바뀌는 때
            self.day = date.today()
        r = self.list.CurrentBoundingRectangle
        view = (r.left, r.top, r.right, r.bottom)
        if view[2] <= view[0] or view[3] <= view[1]:
            raise LookupError("목록이 사라짐")
        if self.sent.GetCurrentPropertyValue(self.SELECTED):
            return view, []
        found = self.list.FindAllBuildCache(self.DESCENDANTS, self.is_item, self.req)
        return view, [read_row(found.GetElement(i), self.parse, self.keys)
                      for i in range(found.Length)]


# --------------------------------------------------------------------------
# 겹쳐 그리는 창
# --------------------------------------------------------------------------
_user32 = ctypes.WinDLL("user32", use_last_error=True)     # 다른 모듈과 함수 선언이 섞이지 않게
_gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_dwm = ctypes.WinDLL("dwmapi")


class _Blend(ctypes.Structure):
    _fields_ = [(n, ctypes.c_ubyte) for n in ("op", "flags", "alpha", "format")]


class _RawDevice(ctypes.Structure):
    _fields_ = [("page", w.USHORT), ("usage", w.USHORT), ("flags", w.DWORD), ("hwnd", w.HWND)]


_EVENT_PROC = ctypes.WINFUNCTYPE(None, w.HANDLE, w.DWORD, w.HWND, w.LONG, w.LONG,
                                 w.DWORD, w.DWORD)

_user32.GetDC.restype = w.HDC
_user32.GetDC.argtypes = [w.HWND]
_user32.ReleaseDC.argtypes = [w.HWND, w.HDC]
_gdi32.CreateCompatibleDC.restype = w.HDC
_gdi32.CreateCompatibleDC.argtypes = [w.HDC]
_gdi32.DeleteDC.argtypes = [w.HDC]
_gdi32.CreateDIBSection.restype = w.HBITMAP
_gdi32.CreateDIBSection.argtypes = [w.HDC, ctypes.c_void_p, w.UINT,
                                    ctypes.POINTER(ctypes.c_void_p), w.HANDLE, w.DWORD]
_gdi32.SelectObject.restype = w.HGDIOBJ
_gdi32.SelectObject.argtypes = [w.HDC, w.HGDIOBJ]
_gdi32.DeleteObject.argtypes = [w.HGDIOBJ]
_user32.UpdateLayeredWindow.argtypes = [
    w.HWND, w.HDC, ctypes.POINTER(w.POINT), ctypes.POINTER(w.SIZE), w.HDC,
    ctypes.POINTER(w.POINT), w.COLORREF, ctypes.POINTER(_Blend), w.DWORD]
_user32.RegisterRawInputDevices.argtypes = [ctypes.POINTER(_RawDevice), w.UINT, w.UINT]
_user32.GetRawInputData.restype = w.UINT
_user32.GetRawInputData.argtypes = [w.HANDLE, w.UINT, ctypes.c_void_p,
                                    ctypes.POINTER(w.UINT), w.UINT]
_user32.SetWinEventHook.restype = w.HANDLE
_user32.SetWinEventHook.argtypes = [w.DWORD, w.DWORD, w.HMODULE, _EVENT_PROC,
                                    w.DWORD, w.DWORD, w.DWORD]
_user32.UnhookWinEvent.argtypes = [w.HANDLE]
_user32.MsgWaitForMultipleObjects.argtypes = [w.DWORD, ctypes.c_void_p, w.BOOL,
                                              w.DWORD, w.DWORD]
_user32.PostThreadMessageW.argtypes = [w.DWORD, w.UINT, w.WPARAM, w.LPARAM]
_user32.GetDpiForWindow.restype = w.UINT
_user32.GetDpiForWindow.argtypes = [w.HWND]
_dwm.DwmGetWindowAttribute.argtypes = [w.HWND, w.DWORD, ctypes.c_void_p, w.DWORD]
_k32.OpenProcess.restype = w.HANDLE
_k32.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
_k32.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR,
                                            ctypes.POINTER(w.DWORD)]
_k32.CloseHandle.argtypes = [w.HANDLE]
_k32.GetCurrentThreadId.restype = w.DWORD

WM_NULL, WM_INPUT = 0x0000, 0x00FF
WM_CLICKED = 0x8000 + 77           # WM_APP — 다른 스레드가 '여기를 눌렀다'고 알려 올 때
RID_INPUT, RIDEV_REMOVE, RIDEV_INPUTSINK = 0x10000003, 0x1, 0x100
RI_MOUSE_LEFT_UP, RI_MOUSE_WHEEL = 0x0002, 0x0400
_HEADER = 24 if ctypes.sizeof(ctypes.c_void_p) == 8 else 16     # 원시 입력 머리 크기
QS_ALLINPUT = 0x04FF
OBJID_WINDOW, OBJID_CARET, OBJID_CURSOR = 0, -8, -9
FOREGROUND, SCROLL_START, SCROLL_END, MIN_START, MIN_END = 0x0003, 0x0012, 0x0013, 0x0016, 0x0017
CREATE, DESTROY, SHOW, HIDE, REORDER, MOVED, RENAMED = (
    0x8000, 0x8001, 0x8002, 0x8003, 0x8004, 0x800B, 0x800C)
_KEEP = win32con.SWP_NOACTIVATE | win32con.SWP_NOMOVE | win32con.SWP_NOSIZE

_CLASS = "MeumBrityColors"
_LAYERS: dict = {}                  # 창 → Layer. 창 처리 함수가 주인을 찾아가는 데 쓴다
_class_lock = threading.Lock()
_class_ref = []                     # 등록한 창 종류를 붙들어 둔다


def _on_input(hwnd, msg, wp, lp):
    layer = _LAYERS.get(hwnd)
    if layer is not None:
        layer._raw_input(lp)
    return win32gui.DefWindowProc(hwnd, msg, wp, lp)


def _pack(x: int, y: int) -> int:
    return ((y & 0xFFFF) << 16) | (x & 0xFFFF)


def _unpack(lp: int):
    x, y = lp & 0xFFFF, (lp >> 16) & 0xFFFF
    return x - 0x10000 if x & 0x8000 else x, y - 0x10000 if y & 0x8000 else y


def _on_clicked(hwnd, msg, wp, lp):
    layer = _LAYERS.get(hwnd)
    if layer is not None and layer.on_click:
        layer.on_click(*_unpack(lp))
    return 0


def _register_class() -> None:
    with _class_lock:
        if _class_ref:
            return
        wc = win32gui.WNDCLASS()
        wc.lpszClassName = _CLASS
        wc.lpfnWndProc = {WM_INPUT: _on_input, WM_CLICKED: _on_clicked}
        win32gui.RegisterClass(wc)
        _class_ref.append(wc)


class Layer:
    """클릭이 그대로 통과하는 투명 창. 포커스를 받지 않고 작업 표시줄에도 안 뜬다."""
    EX = (win32con.WS_EX_LAYERED | win32con.WS_EX_TRANSPARENT
          | win32con.WS_EX_NOACTIVATE | win32con.WS_EX_TOOLWINDOW)

    def __init__(self, on_wheel: Optional[Callable[[], None]] = None,
                 on_click: Optional[Callable[[int, int], None]] = None):
        _register_class()
        self.hwnd = win32gui.CreateWindowEx(self.EX, _CLASS, "메움 색 표시",
                                            win32con.WS_POPUP, 0, 0, 1, 1, 0, 0, 0, None)
        _LAYERS[self.hwnd] = self
        self.on_wheel = on_wheel
        self.on_click = on_click
        self.shown = False
        self.pos = None
        self.raw = False
        if on_wheel or on_click:
            # 휠을 돌리고 단추를 뗀 순간만 알면 된다. '마우스' 신호만, 엿듣기(훅)가 아니라
            # 나중에 받아 보는 방식이라 마우스를 느리게 만들지 않는다. 키보드는 받지 않는다.
            dev = _RawDevice(1, 2, RIDEV_INPUTSINK, self.hwnd)
            self.raw = bool(_user32.RegisterRawInputDevices(ctypes.byref(dev), 1,
                                                            ctypes.sizeof(dev)))

    def _raw_input(self, lp) -> None:
        buf, n = (ctypes.c_ubyte * 64)(), w.UINT(64)
        got = _user32.GetRawInputData(lp, RID_INPUT, buf, ctypes.byref(n), _HEADER)
        if got == 0xFFFFFFFF or got < 16:
            return
        kind = int.from_bytes(bytes(buf[0:4]), "little")
        size = int.from_bytes(bytes(buf[4:8]), "little")
        if kind != 0 or size not in (40, 48) or size > got:
            return                          # 마우스가 아니거나 모양이 낯설면 건드리지 않는다
        head = size - 24                    # 마우스 자료는 24바이트 — 앞은 머리
        flags = int.from_bytes(bytes(buf[head + 4:head + 6]), "little")
        if flags & RI_MOUSE_WHEEL and self.on_wheel:
            self.on_wheel()
        if flags & RI_MOUSE_LEFT_UP and self.on_click:
            try:
                x, y = win32api.GetCursorPos()
            except Exception:
                return
            self.on_click(x, y)

    def paint(self, img, x: int, y: int) -> None:
        wd, ht = img.size
        bits = img.convert("RGBa").tobytes("raw", "BGRa")
        info = (ctypes.c_int32 * 10)(40, wd, -ht, 1 | (32 << 16), 0, 0, 0, 0, 0, 0)
        screen = _user32.GetDC(None)
        mem = _gdi32.CreateCompatibleDC(screen)
        ptr = ctypes.c_void_p()
        bmp = _gdi32.CreateDIBSection(mem, info, 0, ctypes.byref(ptr), None, 0)
        ok = False
        try:
            if bmp and ptr:
                ctypes.memmove(ptr, bits, len(bits))
                old = _gdi32.SelectObject(mem, bmp)
                ok = _user32.UpdateLayeredWindow(
                    self.hwnd, screen, ctypes.byref(w.POINT(x, y)), ctypes.byref(w.SIZE(wd, ht)),
                    mem, ctypes.byref(w.POINT(0, 0)), 0, ctypes.byref(_Blend(0, 0, 255, 1)), 2)
                _gdi32.SelectObject(mem, old)
        finally:
            if bmp:
                _gdi32.DeleteObject(bmp)
            _gdi32.DeleteDC(mem)
            _user32.ReleaseDC(None, screen)
        if not ok:
            raise ctypes.WinError(ctypes.get_last_error())
        self.pos = (x, y)

    def move(self, x: int, y: int) -> None:
        if (x, y) != self.pos:
            win32gui.SetWindowPos(self.hwnd, 0, x, y, 0, 0, win32con.SWP_NOACTIVATE
                                  | win32con.SWP_NOSIZE | win32con.SWP_NOZORDER)
            self.pos = (x, y)

    def show_above(self, host: int) -> None:
        """브리티 바로 위에 둔다. 다른 창이 브리티를 덮으면 색도 함께 덮인다."""
        top = lambda h: bool(win32gui.GetWindowLong(h, win32con.GWL_EXSTYLE)
                             & win32con.WS_EX_TOPMOST)
        if top(self.hwnd) != top(host):
            win32gui.SetWindowPos(self.hwnd, win32con.HWND_TOPMOST if top(host)
                                  else win32con.HWND_NOTOPMOST, 0, 0, 0, 0, _KEEP)
        prev = win32gui.GetWindow(host, win32con.GW_HWNDPREV)
        if prev != self.hwnd:
            win32gui.SetWindowPos(self.hwnd, prev or (win32con.HWND_TOPMOST if top(host)
                                                      else win32con.HWND_TOP), 0, 0, 0, 0, _KEEP)
        if not self.shown:
            win32gui.ShowWindow(self.hwnd, win32con.SW_SHOWNOACTIVATE)
            self.shown = True

    def hide(self) -> None:
        if self.shown:
            win32gui.ShowWindow(self.hwnd, win32con.SW_HIDE)
            self.shown = False

    def close(self) -> None:
        try:
            self.hide()
        except Exception:
            pass
        if self.raw:
            dev = _RawDevice(1, 2, RIDEV_REMOVE, None)
            _user32.RegisterRawInputDevices(ctypes.byref(dev), 1, ctypes.sizeof(dev))
            self.raw = False
        _LAYERS.pop(self.hwnd, None)
        try:
            win32gui.DestroyWindow(self.hwnd)
        except Exception:
            pass


def on_screen(hwnd: int) -> bool:
    """화면에 보이는 창인가. 내려 두었거나, 숨겼거나, 다른 가상 바탕화면에 있으면 아니다."""
    if not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
        return False
    cloaked = w.DWORD()
    _dwm.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), 4)     # DWMWA_CLOAKED
    return not cloaked.value


_pid_cache: dict = {}


def _is_brity_pid(pid: int) -> bool:
    now = time.monotonic()
    hit = _pid_cache.get(pid)
    if hit and now - hit[0] < 30:
        return hit[1]
    name = ""
    h = _k32.OpenProcess(0x1000, False, pid)        # PROCESS_QUERY_LIMITED_INFORMATION
    if h:
        try:
            buf, n = ctypes.create_unicode_buffer(1024), w.DWORD(1024)
            if _k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
                name = Path(buf.value).name.lower()
        finally:
            _k32.CloseHandle(h)
    _pid_cache[pid] = (now, "brity" in name)
    return "brity" in name


def brity_hosts() -> list:
    """브리티 본창 후보 — 보이는 창 가운데 본창다운 제목인 것, 넓은 것부터(알림 창도 제목이 같다)."""
    out = []

    def cb(h, _):
        try:
            if (win32gui.IsWindowVisible(h) and win32gui.GetClassName(h) == C.WIDGET_CLASS
                    and C._looks_like_main(win32gui.GetWindowText(h))
                    and _is_brity_pid(win32process.GetWindowThreadProcessId(h)[1])):
                l, t, r, b = win32gui.GetWindowRect(h)
                out.append(((r - l) * (b - t), h))
        except Exception:
            pass
        return True

    win32gui.EnumWindows(cb, None)
    return [h for _, h in sorted(out, reverse=True)]


def _thread_dpi_aware() -> None:
    """이 스레드만 '화면마다 배율을 아는' 상태로. 125% 화면에서 줄 자리가 어긋나지 않게."""
    try:
        f = _user32.SetThreadDpiAwarenessContext
        f.restype, f.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
        f(ctypes.c_void_p(-4))
    except Exception:
        pass


# --------------------------------------------------------------------------
# 지켜보며 칠하기
# --------------------------------------------------------------------------
class Painter:
    """
    브리티 받은 쪽지함을 지켜보며 색을 칠하는 스레드. 패널 프로세스 안에서 돈다.

    get_days()      {목록 열쇠: 남은 날} — 메움 기록에서 읽는다
    on_note_opened  브리티에 쪽지 창이 새로 떴을 때 (쪽지 창, 본창) 으로 부른다
    notes · hosts   목록 읽기와 본창 찾기. 시험에서는 가짜로 갈아 끼운다

    브리티가 보내는 화면 신호를 받아 움직인다.
      · 창을 옮기면 색도 같은 만큼 바로 옮긴다
      · 목록을 굴리면 색을 감췄다가, 멈추면 다시 읽어 칠한다(굴러가는 줄을
        쫓아가며 칠하면 한 박자씩 늦어 엉뚱한 줄에 색이 묻는다)
      · 마우스만 움직여도 커서 신호가 초당 수십 개 온다 — 그런 신호는 버리고,
        화면이 바뀐 신호도 묶어서 한 번만 읽는다
      · 신호를 놓쳤을 때를 대비해 2초마다 한 번 다시 읽는다
    """
    SETTLE = 0.25          # 마지막 움직임 뒤 이만큼 조용하면 다시 칠한다
    GIVE_UP = 0.45         # 휠을 돌렸는데 목록이 안 움직이면(맨 끝) 이때 되살린다
    RECHECK = 2.0          # 신호를 놓쳤을 때를 대비한 느린 점검
    SOON, SOON_MAX = 0.08, 0.3     # 화면이 바뀐 신호가 이어지면 묶어서 한 번 읽는다
    # 쪽지함이 아닐 때(대화 화면 등) 목록을 찾아보는 데 한 번에 30밀리초쯤 든다.
    # 대화가 오가거나 마우스가 지나가면 화면 신호가 쉴 새 없이 오므로, 그 신호로는
    # 찾지 않는다. 브리티 안을 누르셨거나(쪽지 메뉴 등) 브리티를 다시 꺼내셨을 때만
    # 곧바로 — 화면이 바뀔 틈을 두고 두어 번 — 찾고, 그 밖에는 가끔 한 번 찾는다.
    ATTACH_EVERY = 10.0
    AFTER_CLICK, BURST_GAP = 0.3, 0.8

    def __init__(self, get_days: Callable[[], Dict[str, int]], *, notes=None,
                 hosts: Optional[Callable[[], list]] = None,
                 on_note_opened: Optional[Callable[[int, Optional[int]], None]] = None,
                 log: Optional[Callable[[str], None]] = None):
        self.get_days = get_days
        self.notes = notes
        self._own_notes = notes is None
        self.hosts = hosts or brity_hosts
        self.on_note_opened = on_note_opened
        self.log = log or (lambda s: None)
        self.layer: Optional[Layer] = None
        self.last_image = None
        self._thread: Optional[threading.Thread] = None
        self._tid = 0
        self._stop = threading.Event()
        self._poked = False
        self._errors: set = set()

    @property
    def layer_hwnd(self) -> Optional[int]:
        return self.layer.hwnd if self.layer else None

    # ---- 바깥에서 부르는 것 ----
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._main, name="meum-colors", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 3.0) -> bool:
        """멈춘다. 스레드가 끝났으면 True."""
        self._stop.set()
        self._wake()
        t = self._thread
        if t and t is not threading.current_thread():
            t.join(timeout)
        return not (t and t.is_alive())

    def poke(self) -> None:
        """메움 기록이 바뀌었다 — 곧 다시 읽어 칠한다 (완료를 누른 때 등)."""
        self._poked = True
        self._wake()

    def clicked(self, x: int, y: int) -> None:
        """화면의 (x, y)를 눌렀다고 알린다. 어느 스레드에서 불러도 된다."""
        h = self.layer_hwnd
        if h:
            win32gui.PostMessage(h, WM_CLICKED, 0, _pack(x, y))

    def _wake(self) -> None:
        if self._tid:
            _user32.PostThreadMessageW(self._tid, WM_NULL, 0, 0)

    # ---- 스레드 ----
    def _main(self) -> None:
        _thread_dpi_aware()
        com = False
        try:
            import comtypes
            comtypes.CoInitializeEx(comtypes.COINIT_APARTMENTTHREADED)
            com = True
        except Exception:
            pass
        self._hooks, self._pid, self._fg_hook = [], None, None
        try:
            self.layer = Layer(on_wheel=self._on_wheel, on_click=self._clicked)
            self._tid = _k32.GetCurrentThreadId()
            if self.notes is not None:
                self.notes.reset()          # 다시 켠 때 — 새로 붙어야 신호도 다시 받는다
            self._proc = _EVENT_PROC(self._on_event)
            self._fg_hook = _user32.SetWinEventHook(FOREGROUND, FOREGROUND, None,
                                                    self._proc, 0, 0, 0)
            self._loop()
        except Exception as e:
            self._note_error(e)
        finally:
            self._unhook()
            if self._fg_hook:
                _user32.UnhookWinEvent(self._fg_hook)
            if self.layer:
                self.layer.close()
            self._tid = 0
            if self._own_notes:
                self.notes = None
            if com:
                import gc
                gc.collect()                # 접근성 객체를 먼저 놓아야 COM 을 닫을 수 있다
                try:
                    import comtypes
                    comtypes.CoUninitialize()
                except Exception:
                    pass

    def _loop(self) -> None:
        self._days_cache, self._days_at = {}, None
        self._dirty, self._restack = True, False
        self._hold = self._read_at = self._first_dirty = 0.0
        self._attach_at, self._burst, self._cands = 0.0, 0, []
        self._origin = self._size = self._offset = None
        self._notes_seen: set = set()
        last_check, fails = time.perf_counter(), 0
        while not self._stop.is_set():
            now = time.perf_counter()
            try:
                wait = self._step(now)
                fails = 0
            except Exception as e:
                # 화면이 바뀌는 중이면 흔히 실패한다(메뉴가 뜬 때 등). 감추고 다시 찾는다.
                fails += 1
                if fails == 1:
                    self._note_error(e)
                self.layer.hide()
                if self.notes is not None:
                    self.notes.reset()
                self._attach_at = now + min(5.0, 0.15 * 2 ** min(fails - 1, 5))
                wait = self._attach_at - now
            if self._stop.is_set():
                break
            _user32.MsgWaitForMultipleObjects(0, None, False, max(0, int(wait * 1000)),
                                              QS_ALLINPUT)
            win32gui.PumpWaitingMessages()
            if time.perf_counter() - last_check >= self.RECHECK:
                last_check = time.perf_counter()
                self._dirty = self._restack = True

    def _step(self, now: float) -> float:
        """할 일을 하고, 다음에 깨어날 때까지 쉬어도 되는 시간(초)을 돌려준다."""
        if self._poked:
            self._poked = False
            self._days_at = None
            self._dirty, self._read_at = True, 0.0
        host = self.notes.hwnd if self.notes is not None else None
        if host and not win32gui.IsWindow(host):
            self.notes.reset()
            host = None
        if not host:
            self.layer.hide()
            if now < self._attach_at:
                return self._attach_at - now
            if self.notes is None:
                # 접근성 장치는 한 프로그램 안의 두 스레드가 처음에 동시에 만들면
                # 늦은 쪽이 실패한다(E_FAIL — 정리 스레드와 겹칠 때). 그러면 위
                # _loop 가 조금 쉬었다가 여기로 다시 온다.
                self.notes = NoteList()
            self._cands = cands = self.hosts()
            if not cands:
                self._unhook()
                self._attach_at = now + self.RECHECK
                return self.RECHECK
            self._hook(cands[0])            # 내리셨다 올리시는 것도 알아야 한다
            cands = [h for h in cands if on_screen(h)]
            if not (cands and self.notes.attach(cands)):
                if self._burst:
                    self._burst -= 1
                    self._attach_at = now + self.BURST_GAP
                else:
                    self._attach_at = now + self.ATTACH_EVERY
                return self._attach_at - now
            self._burst = 0
            host = self.notes.hwnd
            self._hook(host)
            self._dirty, self._hold, self._read_at = True, 0.0, 0.0
        if not on_screen(host):
            self.layer.hide()
            self._dirty = True
            return self.RECHECK
        if self._hold:
            if now < self._hold:
                return self._hold - now
            self._hold = 0.0
        if self._dirty:
            if now < self._read_at:
                return self._read_at - now
            self._dirty, self._first_dirty = False, 0.0
            self._redraw(host)
        if self._restack:
            self._restack = False
            if self.layer.shown:
                self.layer.show_above(host)
        return self.RECHECK

    def _redraw(self, host: int) -> None:
        for _ in range(3):
            before = win32gui.GetWindowRect(host)
            view, rows = self.notes.read()
            if win32gui.GetWindowRect(host) == before:
                break                       # 읽는 동안 창이 안 움직였다 — 믿어도 된다
        else:
            self._dirty = True
            return
        self._origin = before[:2]
        self._size = (before[2] - before[0], before[3] - before[1])
        self._offset = (view[0] - before[0], view[1] - before[1])
        days = self._days()
        boxes = [(rect, days[key], pic, texts) for rect, key, pic, texts in rows if key in days]
        img = compose(view, boxes, (_user32.GetDpiForWindow(host) or 96) / 96) if boxes else None
        if img is None or img.getbbox() is None:
            self.layer.hide()
            self.last_image = None
            return
        self.last_image = img               # 보이기 전에 — 보이는 순간 들여다봐도 맞게
        self.layer.paint(img, view[0], view[1])
        self.layer.show_above(host)

    def _days(self) -> dict:
        now = time.monotonic()
        if self._days_at is None or now - self._days_at > self.RECHECK:
            try:
                self._days_cache = self.get_days()
            except Exception as e:          # 기록을 쓰는 중이면 잠깐 못 읽는다 — 지난 값을 쓴다
                self._note_error(e)
            self._days_at = now
        return self._days_cache

    # ---- 신호 ----
    def _on_wheel(self) -> None:
        host = self.notes.hwnd if self.notes else None
        if not host:
            return
        try:
            l, t, r, b = win32gui.GetWindowRect(host)
            x, y = win32api.GetCursorPos()
        except Exception:
            return
        if l <= x < r and t <= y < b:
            self.layer.hide()
            self._hold = time.perf_counter() + self.GIVE_UP
            self._dirty, self._read_at = True, 0.0

    def _on_event(self, _hook, event, hwnd, obj, child, _thread, _ms) -> None:
        try:
            if obj in (OBJID_CURSOR, OBJID_CARET) or (hwnd and hwnd == self.layer_hwnd):
                return                      # 마우스·글자 커서는 움직일 때마다 쏟아진다
            now = time.perf_counter()
            host = self.notes.hwnd if self.notes else None
            if not host:                    # 쪽지함을 아직 못 찾은 때 — 브리티가 앞에 나왔는가만 본다
                if (event in (FOREGROUND, MIN_END) or (event == SHOW and obj == OBJID_WINDOW)) \
                        and hwnd in self._cands:
                    self._try_soon(now, 1)
                if event == SHOW and obj == OBJID_WINDOW and child == 0 and hwnd:
                    self._maybe_note_window(hwnd)
                return
            if event == FOREGROUND:
                self._restack = True
                return
            if event in (SCROLL_START, SCROLL_END):     # 휠 말고 막대·키보드로 굴린 때도
                self.layer.hide()
                self._dirty, self._read_at = True, 0.0
                self._hold = now + self.SETTLE
                return
            if event == MOVED:
                if obj == OBJID_WINDOW and hwnd and hwnd == host:
                    self._follow(host, now)
                elif self._hold:
                    self._hold = now + self.SETTLE      # 굴러가는 중 — 멈출 때까지 기다린다
                return
            if event in (SHOW, RENAMED) and obj == OBJID_WINDOW and child == 0 and hwnd:
                self._maybe_note_window(hwnd)
            if event == RENAMED:
                return
            if self._hold:
                self._hold = now + self.SETTLE
            self._soon(now)
        except Exception:
            pass

    def _soon(self, now: float) -> None:
        if not self._dirty or not self._first_dirty:
            self._first_dirty = now
        self._dirty = True
        self._read_at = min(self._first_dirty + self.SOON_MAX, now + self.SOON)

    def _try_soon(self, now: float, burst: int) -> None:
        """쪽지함이 막 떴을 수 있다 — 곧 찾아보고, 못 찾으면 burst 번 더 본다."""
        self._attach_at = min(self._attach_at, now + self.AFTER_CLICK)
        self._burst = max(self._burst, burst)

    def _clicked(self, x: int, y: int) -> None:
        if self.notes is None or self.notes.hwnd:
            return                          # 이미 칠하는 중이면 화면 신호로 충분하다
        for h in self._cands:
            try:
                l, t, r, b = win32gui.GetWindowRect(h)
            except Exception:
                continue
            if l <= x < r and t <= y < b:
                self._try_soon(time.perf_counter(), 2)
                return

    def _follow(self, host: int, now: float) -> None:
        """창이 움직이면 색도 같은 만큼 바로 옮긴다. 크기가 바뀌면 다시 읽는다."""
        l, t, r, b = win32gui.GetWindowRect(host)
        size = (r - l, b - t)
        if size != self._size:
            self.layer.hide()
            self._dirty, self._read_at = True, 0.0
            self._hold = now + self.SETTLE
        elif self._offset and (l, t) != self._origin:
            self.layer.move(l + self._offset[0], t + self._offset[1])
        self._origin, self._size = (l, t), size

    def _hook(self, hwnd: int) -> None:
        pid = win32process.GetWindowThreadProcessId(hwnd)[1]
        if pid == self._pid:
            return
        self._unhook()
        add = lambda a, b: _user32.SetWinEventHook(a, b, None, self._proc, pid, 0, 0)
        # 스크롤 · 최소화 · 생김~순서 바뀜 · 자리·이름 바뀜. 상태 바뀜(마우스 올림)은 받지 않는다
        self._hooks = [add(SCROLL_START, SCROLL_END), add(MIN_START, MIN_END),
                       add(CREATE, REORDER), add(MOVED, RENAMED)]
        self._pid = pid
        self._seed_note_windows(pid)

    def _unhook(self) -> None:
        for h in self._hooks:
            _user32.UnhookWinEvent(h)
        self._hooks, self._pid = [], None

    # ---- 쪽지 창 ----
    def _is_note_window(self, hwnd: int) -> bool:
        try:
            return (win32gui.GetClassName(hwnd) == C.WIDGET_CLASS
                    and win32gui.GetWindowText(hwnd) == C.DETAIL_TITLE
                    and win32gui.GetAncestor(hwnd, 2) == hwnd          # GA_ROOT
                    and bool(win32gui.IsWindowVisible(hwnd)))
        except Exception:
            return False

    def _seed_note_windows(self, pid: int) -> None:
        """지켜보기 전부터 열려 있던 쪽지 창은 새로 연 것으로 치지 않는다."""
        def cb(h, _):
            try:
                if win32process.GetWindowThreadProcessId(h)[1] == pid and self._is_note_window(h):
                    self._notes_seen.add(h)
            except Exception:
                pass
            return True
        try:
            win32gui.EnumWindows(cb, None)
        except Exception:
            pass

    def _maybe_note_window(self, hwnd: int) -> None:
        if not self.on_note_opened or hwnd in self._notes_seen or not self._is_note_window(hwnd):
            return
        if len(self._notes_seen) > 64:
            self._notes_seen = {h for h in self._notes_seen if win32gui.IsWindow(h)}
        self._notes_seen.add(hwnd)
        try:
            self.on_note_opened(hwnd, self.notes.hwnd if self.notes else None)
        except Exception as e:
            self._note_error(e)

    def _note_error(self, e: Exception) -> None:
        """같은 종류의 문제는 한 번만 적는다. 쪽지 내용은 적지 않는다."""
        kind = type(e).__name__
        if kind not in self._errors:
            self._errors.add(kind)
            self.log(f"색 표시: {kind}")


# --------------------------------------------------------------------------
# 패널의 '브리티에 색 표시' 스위치
# --------------------------------------------------------------------------
def wanted(cfg: dict, environ=None) -> bool:
    """
    칠할까. 패널 발치의 '브리티에 색 표시'(처음엔 켜짐)를 따른다.

    시연 모드는 지어낸 자료라 진짜 브리티에 칠하면 안 되고, 브리티를 읽지 않게
    설정해 두신 분께도 칠하지 않는다.
    """
    env = os.environ if environ is None else environ
    return (bool(cfg.get("overlay_enabled", True))
            and "brity" in (cfg.get("sources") or [])
            and not env.get("MEUM_DEMO"))


def panel_days() -> Dict[str, int]:
    """패널이 쓰는 기록에서 오늘 기준 남은 날."""
    return days_left(config.STATE_PATH, date.today())


class Switch:
    """
    패널이 쥐는 손잡이. 켜면 설정에 남기고 칠하기를 시작하고, 끄면 멈추고 색을 거둔다.

    칠하는 일꾼(Painter)은 처음 칠할 때 하나만 만들어 두고 껐다 켰다 한다.
    """

    def __init__(self, cfg: dict, make_painter: Callable[[], "Painter"], environ=None,
                 save: Optional[Callable[..., dict]] = None):
        self.cfg = cfg
        self.make_painter = make_painter
        self.environ = environ
        self.save = save or config.update
        self.painter = None
        self.running = False
        self.apply()

    def apply(self) -> None:
        if wanted(self.cfg, self.environ):
            if self.painter is None:
                self.painter = self.make_painter()
            self.painter.start()
            self.running = True
        elif self.running:
            self.painter.stop()
            self.running = False

    def set(self, on: bool) -> dict:
        """스위치를 바꾼다. 바뀐 설정을 돌려준다."""
        self.cfg = self.save(overlay_enabled=bool(on))
        self.apply()
        return self.cfg

    def changed(self) -> None:
        """메움 기록이 바뀌었다(완료·되돌리기·새로 정리) — 곧 다시 칠한다."""
        if self.running:
            self.painter.poke()

    def close(self) -> None:
        if self.running:
            self.painter.stop()
            self.running = False
