# -*- coding: utf-8 -*-
"""
직접 넣는 할 일·메모.

쪽지에서 날짜를 다 잡아낼 수는 없다('다음에 시간 될 때', 말로 들은 일정,
쪽지가 아닌 일). 그런 것을 선생님이 직접 넣는다.

  · 할 일 — 목록·빨간 '오늘 처리' 판·마감 알림에 쪽지 할 일과 똑같이 나온다
  · 메모  — 달력에 적어 두기만 한다 (알림 없음)

날짜 칸은 자유롭게 쓴다. '금요일', '다음 주 화요일', '내일 3시', '10/23',
'2026-10-23 14:00' 모두 된다(쪽지를 읽는 해석기를 그대로 쓴다). 저장 전에
'→ 10월 23일(금) 15:00' 처럼 해석 결과를 보여 줘 잘못 읽었는지 바로 안다.
"""
from __future__ import annotations

import tkinter as tk
from datetime import date, datetime, time
from typing import Optional, Tuple

from . import dateparse

WEEK = "월화수목금토일"
MANUAL = "manual"          # 직접 넣은 할 일의 source 값


def parse_when(text: str, base: Optional[date] = None
               ) -> Tuple[Optional[date], Optional[time]]:
    """
    날짜 칸 글자를 (날짜, 시각) 으로 읽는다. 시각이 없으면 None(종일).

    시각만 쓰면('3시') 기준일(보통 고른 날)로 본다.
    """
    base = base or date.today()
    t = (text or "").strip()
    if not t:
        return base, None
    d, _ = dateparse._extract_date(t, base)
    tm = dateparse._extract_time(t)
    if d is None and tm is not None:
        d = base
    return d, tm


def describe(d: Optional[date], tm: Optional[time]) -> str:
    if d is None:
        return "날짜를 알아보지 못했습니다 — 예: 금요일, 10/23, 내일 3시"
    s = f"{d.month}월 {d.day}일({WEEK[d.weekday()]})"
    return s + (f" {tm:%H:%M}" if tm else " · 시각 없음(종일)")


def due_string(d: date, tm: Optional[time]) -> str:
    """tasks.due_at 형식. 시각이 없으면 날짜만 (패널은 '종일' 로 그린다)."""
    if tm is None:
        return d.isoformat()
    return datetime.combine(d, tm).isoformat(timespec="minutes")


# --------------------------------------------------------------------------
def ask_entry(parent, day: Optional[date] = None, task: Optional[dict] = None,
              allow_memo: bool = True) -> Optional[dict]:
    """
    할 일·메모 입력창. 반환:
      {"kind": "task"|"memo", "text": …, "day": date, "time": time|None}
      {"delete": True}           (고치기 창에서 '지우기')
      None                       (취소)

    task 를 주면 '고치기' 창이 된다(메모 선택은 숨긴다).
    '항상 위' 패널 뒤에 숨지 않도록 맨 위로 띄운다.
    """
    day = day or date.today()
    editing = task is not None

    win = tk.Toplevel(parent)
    win.title("할 일 고치기" if editing else "할 일 · 메모 넣기")
    win.attributes("-topmost", True)
    win.transient(parent)
    win.resizable(False, False)
    try:
        px, py = parent.winfo_rootx(), parent.winfo_rooty()
        win.geometry(f"+{max(40, px - 60)}+{max(40, py + 110)}")
    except Exception:
        pass

    BG = "white"
    body = tk.Frame(win, bg=BG, padx=16, pady=12)
    body.pack(fill="both", expand=True)

    kind = tk.StringVar(value="task")
    if allow_memo and not editing:
        kr = tk.Frame(body, bg=BG)
        kr.pack(fill="x", pady=(0, 8))
        tk.Radiobutton(kr, text="할 일 (마감 알림)", variable=kind, value="task",
                       bg=BG, activebackground=BG).pack(side="left")
        tk.Radiobutton(kr, text="메모 (알림 없음)", variable=kind, value="memo",
                       bg=BG, activebackground=BG).pack(side="left", padx=(12, 0))

    tk.Label(body, text="내용", bg=BG, anchor="w").pack(fill="x")
    text_var = tk.StringVar(value=(task or {}).get("title", ""))
    ent = tk.Entry(body, textvariable=text_var, width=38)
    ent.pack(fill="x", pady=(2, 8))

    tk.Label(body, text="언제 — 예: 금요일, 내일 3시, 10/23, 다음 주 화요일",
             bg=BG, fg="#64748b", anchor="w").pack(fill="x")
    if editing and task.get("due_at"):
        due = task["due_at"]
        d0 = date.fromisoformat(due[:10])
        when0 = f"{d0.month}/{d0.day}" + (f" {due[11:16]}" if "T" in due else "")
    else:
        when0 = f"{day.month}/{day.day}"
    when_var = tk.StringVar(value=when0)
    tk.Entry(body, textvariable=when_var, width=38).pack(fill="x", pady=(2, 4))

    preview = tk.Label(body, text="", bg=BG, fg="#2563eb", anchor="w")
    preview.pack(fill="x", pady=(0, 10))

    def refresh_preview(*_):
        d, tm = parse_when(when_var.get(), day)
        preview.configure(text="→ " + describe(d, tm),
                          fg="#2563eb" if d else "#b91c1c")

    when_var.trace_add("write", refresh_preview)
    refresh_preview()

    out = {"v": None}

    def ok(_=None):
        txt = text_var.get().strip()
        d, tm = parse_when(when_var.get(), day)
        if not txt:
            preview.configure(text="내용을 적어 주세요.", fg="#b91c1c")
            ent.focus_set()
            return
        if d is None:
            refresh_preview()
            return
        out["v"] = {"kind": kind.get(), "text": txt, "day": d, "time": tm}
        win.destroy()

    def delete():
        out["v"] = {"delete": True}
        win.destroy()

    btns = tk.Frame(body, bg=BG)
    btns.pack(fill="x")
    tk.Button(btns, text="저장", width=8, command=ok).pack(side="right")
    tk.Button(btns, text="취소", width=8, command=win.destroy)\
        .pack(side="right", padx=(0, 6))
    if editing:
        tk.Button(btns, text="지우기", width=8, fg="#b91c1c",
                  command=delete).pack(side="left")

    ent.bind("<Return>", ok)
    win.bind("<Escape>", lambda e: win.destroy())
    ent.focus_force()
    win.grab_set()
    win.wait_window()
    return out["v"]


# --------------------------------------------------------------------------
def save(result: dict) -> None:
    """ask_entry 결과를 저장한다."""
    from .state import State
    st = State()
    try:
        if result["kind"] == "memo":
            text = result["text"]
            if result.get("time"):
                text = f"{result['time']:%H:%M} {text}"
            st.add_memo(result["day"].isoformat(), text)
            return
        now = datetime.now().isoformat(timespec="seconds")
        tid = st.add_task({
            "msg_id": None, "source": MANUAL, "thread_key": None,
            "title": result["text"], "detail": "",
            "due_at": due_string(result["day"], result.get("time")),
            "due_kind": "deadline", "requester": "직접 입력",
            "category": "직접", "confidence": 1.0,
            "status": "approved", "warn": "", "created_at": now,
        })
        st.con.execute("UPDATE tasks SET short_title=?, kind='mine' WHERE task_id=?",
                       (result["text"][:40], tid))
        st.con.commit()
    finally:
        st.close()


def edit(task: dict, result: dict) -> None:
    """고치기 창 결과를 반영한다 (고치거나 지운다)."""
    from .state import State
    st = State()
    try:
        if result.get("delete"):
            st.con.execute("DELETE FROM tasks WHERE task_id=?", (task["task_id"],))
        else:
            st.con.execute(
                "UPDATE tasks SET title=?, short_title=?, due_at=? WHERE task_id=?",
                (result["text"], result["text"][:40],
                 due_string(result["day"], result.get("time")), task["task_id"]))
        st.con.commit()
    finally:
        st.close()
