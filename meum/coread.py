# -*- coding: utf-8 -*-
"""
선생님이 브리티에서 직접 여신 쪽지를 메움이 함께 읽는다.

메움은 보통 선생님이 자리를 비우신 사이에 쪽지를 열어 정리한다. 그러면 방금
여신 쪽지에는 다음 정리 때까지 마감 색이 붙지 않는다. 그래서 브리티에 쪽지
창이 새로 뜨면(색칠 스레드가 알려 준다, overlay.Painter) 그 창을 **읽기만** 해서
곧바로 기록에 넣는다.

  · 누르지도, 닫지도, 굴리지도 않는다 — 선생님이 연 창과 본창 목록을 읽기만 한다
  · 정리가 도는 중이면 손대지 않는다 — 그때 뜬 쪽지 창은 정리가 스스로 연 것이다
  · 본창 목록에서 같은 쪽지인 줄을 **정확히 하나** 찾았을 때만 넣는다.
    목록 열쇠를 잘못 붙이면 정리가 그 쪽지를 영영 건너뛰거나 할 일이 두 번
    생긴다. 애매하면 넣지 않고 다음 정리에 맡긴다.
  · 넣는 모양과 바로 확정하는 규칙은 정리와 똑같다(app.store_note · app.pick_auto)

화면 스레드가 아닌 작업 스레드에서 부른다. UI Automation 을 쓰므로 그 스레드에서
BrityCollector.init_thread() 로 COM 을 먼저 열어 둬야 한다.
"""
from __future__ import annotations

import re
import time
from datetime import timedelta
from typing import Callable, List, Optional

import win32gui

from . import app
from . import extractor as extractor_mod
from .collector import (HHMM_RE, BrityCollector, ListedNote, NoteDetail, _find_all,
                        _find_first, _name, auto, wake_accessibility)
from .state import State


def _norm(s: str) -> str:
    """공백을 한 칸으로. 원문 열기(reopen.py)와 같은 방식으로 제목을 맞춘다."""
    return re.sub(r"\s+", " ", (s or "")).strip()


def _complete(d: Optional[NoteDetail]) -> bool:
    return bool(d and d.body and d.subject and d.sender and d.received_at)


# --------------------------------------------------------------------------
# 짝 맞추기
# --------------------------------------------------------------------------
def match(detail: NoteDetail, rows: List[ListedNote]) -> Optional[ListedNote]:
    """
    열린 쪽지와 같은 쪽지인 목록 줄. **정확히 하나**일 때만 돌려준다.

    보낸 사람과 날짜가 같고 제목 앞부분이 맞아야 한다. 오늘 온 쪽지는 목록에
    시각('09:12')이 떠 있으므로 시각까지 맞춘다 — 같은 분이 같은 제목으로
    하루 두 번 보내시는 일이 실제로 있다.
    """
    want = _norm(detail.subject)[:24]
    if not (want and detail.sender and detail.received_at):
        return None
    when = detail.received_at
    hits = []
    for r in rows:
        if _norm(r.sender) != _norm(detail.sender):
            continue
        if not r.approx_dt or r.approx_dt.date() != when.date():
            continue
        if HHMM_RE.match(r.date_text or "") and \
                (r.approx_dt.hour, r.approx_dt.minute) != (when.hour, when.minute):
            continue
        got = _norm(r.preview)
        if got[:24] == want or want in got:
            hits.append(r)
    return hits[0] if len(hits) == 1 else None


# --------------------------------------------------------------------------
# 브리티 화면 읽기 (읽기만)
# --------------------------------------------------------------------------
def visible_rows(main_hwnd: Optional[int],
                 control_from: Optional[Callable] = None) -> Optional[List[ListedNote]]:
    """
    본창 받은 쪽지함에 지금 보이는 줄들. 누르거나 굴리지 않는다.

    보낸 쪽지함을 보고 계시거나, 쪽지 화면이 아니거나, 읽지 못하면 None.
    (보낸 쪽지를 받은 쪽지로 넣으면 안 된다)
    """
    if not main_hwnd:
        return None
    try:
        if control_from is None:
            wake_accessibility(main_hwnd)
            control_from = auto.ControlFromHandle
        root = control_from(main_hwnd)
        if root is None:
            return None
        sent = _find_first(root, lambda x: x.ControlTypeName == "TabItemControl"
                           and _name(x) == "보낸 쪽지함")
        if sent is None:
            return None
        try:
            if sent.GetSelectionItemPattern().IsSelected:
                return None
        except Exception:
            return None                     # 어느 쪽지함인지 모르면 읽지 않는다
        lst = _find_first(root, lambda x: x.ControlTypeName == "ListControl")
        if lst is None:
            return None
        parse = BrityCollector({}, None)._parse_list_item
        out = []
        for item in _find_all(lst, lambda x: x.ControlTypeName == "ListItemControl",
                              maxdepth=6):
            note = parse(item)
            if note:
                out.append(note)
        return out
    except Exception:
        return None


def read_detail_stable(hwnd: int, read: Optional[Callable] = None, wait: float = 0.8,
                       gap: float = 0.4, timeout: float = 6.0) -> Optional[NoteDetail]:
    """
    쪽지 창을 읽는다. 다 뜰 때까지 기다렸다가 **두 번 똑같이** 읽히면 그것을 믿는다.

    창이 막 뜬 순간에는 제목만 있고 본문이 비어 있거나, 날짜가 아직 없다.
    덜 뜬 것을 읽으면 쪽지 번호가 달라져 같은 쪽지가 두 번 들어간다.
    """
    if read is None:
        col = BrityCollector({}, None)

        def read(h):
            if not win32gui.IsWindow(h):
                return None
            wake_accessibility(h)
            return col._read_detail(h)

    time.sleep(wait)
    end = time.monotonic() + timeout
    prev = None
    while True:
        try:
            d = read(hwnd)
        except Exception:
            d = None
        sig = None
        if _complete(d):
            sig = (d.subject, d.sender, d.received_at, d.body)
            if sig == prev:
                return d
        prev = sig
        if time.monotonic() >= end:
            return None
        time.sleep(gap)


# --------------------------------------------------------------------------
# 함께 읽기
# --------------------------------------------------------------------------
def _find_main() -> Optional[int]:
    """보이는 브리티 본창(가장 넓은 것). 색칠 쪽이 아직 붙들지 못했을 때 쓴다."""
    try:
        from .overlay import brity_hosts
        hosts = brity_hosts()
        return hosts[0] if hosts else None
    except Exception:
        return None


def _sync(cfg: dict, approved: List[dict], items: List[dict]) -> None:
    """정리 때처럼 달력에 넣는다(구글·ICS·휴대폰). 화면은 띄우지 않는다."""
    runner = app.Runner(cfg, trigger="coread", headless=True)
    try:
        runner._sync(approved, items, reviewed=False)
    finally:
        runner.state.close()


def handle(note_hwnd: int, main_hwnd: Optional[int], cfg: dict, *,
           read_detail: Optional[Callable] = None, read_rows: Optional[Callable] = None,
           find_main: Optional[Callable[[], Optional[int]]] = None,
           sync: Optional[Callable] = None,
           log: Optional[Callable[[str], None]] = None) -> int:
    """
    브리티에 새로 뜬 쪽지 창 하나를 함께 읽는다. 새로 넣은 할 일 수를 돌려준다.

    main_hwnd 는 색칠 쪽이 붙들고 있던 본창이다. 없으면(막 켰을 때 등) 직접 찾는다.
    넣지 않은 경우(이미 있음 · 정리 중 · 짝이 애매함 · 덜 읽힘)는 0.
    로그에는 쪽지 내용을 적지 않는다.
    """
    log = log or (lambda s: None)
    st = State()
    try:
        if st.run_in_progress():
            return 0
        d = (read_detail or read_detail_stable)(note_hwnd)
        if not _complete(d) or st.has_msg(d.msg_id):
            return 0
        start = st.window_start(int(cfg.get("first_run_lookback_days", 14)))
        if d.received_at.date() < (start - timedelta(days=1)).date():
            return 0                        # 정리도 넘보지 않는 지난 쪽지
        main_hwnd = main_hwnd or (find_main or _find_main)()
        rows = (read_rows or visible_rows)(main_hwnd) if main_hwnd else None
        note = match(d, rows or [])
        if note is None:
            log("함께 읽기: 목록에서 그 쪽지를 하나로 집어내지 못해 정리에 맡깁니다")
            return 0
        if note.list_key in st.known_list_keys() or st.run_in_progress():
            return 0
        items = app.store_note(st, extractor_mod.build(cfg), note, d)
        approved = app.pick_auto(cfg, items)
        if approved:
            try:
                (sync or _sync)(cfg, approved, items)
            except Exception as e:
                log(f"함께 읽기: 달력에 넣지 못함 ({type(e).__name__})")
        log(f"함께 읽기: 할 일 {len(items)}건")
        return len(items)
    finally:
        st.close()
