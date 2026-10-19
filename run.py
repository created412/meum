# -*- coding: utf-8 -*-
"""
메움 — 메신저에서 놓친 선생님들의 업무를 메워드립니다.

    메움.exe                 처음이면 안내 화면, 이후엔 할 일 패널
    메움.exe --setup         처음 설정 화면 다시 열기
    메움.exe --widget        바탕화면 할 일 패널 (기본과 같음)
    메움.exe --collect       지금 당장 쪽지 정리 (확인 창을 띄움)
    메움.exe --calendar      달력
    메움.exe --trigger daily 작업 스케줄러가 호출하는 형태
    메움.exe --list-only     목록만 읽기 (아무것도 바꾸지 않음)
    메움.exe --status        실행 이력 확인
    메움.exe --doctor        진단 보고서 만들기 (연결이 안 될 때)
    메움.exe --ensure-panel  패널이 꺼져 있으면 되살린다 (스케줄러가 부름)
    메움.exe --set-report URL 진단 보고서를 받을 구글 폼 주소를 설정한다
    메움.exe --catchup       목록을 더 내려가며 지난 쪽지를 메운다
    메움.exe --uninstall     자동 실행 등록만 해제
    메움.exe --demo          연수·시연 모드 (가짜 자료로 패널만, 실제 자료 안 건드림)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parent))

# 시연 모드는 자료 폴더부터 임시 폴더로 돌린다.
# config 가 import 되는 순간 LOCALAPPDATA 를 읽어 굳히므로 반드시 그 전에.
if "--demo" in sys.argv:
    import os as _os
    import shutil as _shutil
    import tempfile as _tempfile
    _demo_dir = Path(_tempfile.gettempdir()) / "메움시연"
    _shutil.rmtree(_demo_dir, ignore_errors=True)   # 늘 오늘 날짜 기준으로 새로
    _os.environ["LOCALAPPDATA"] = str(_demo_dir)

from meum import config                      # noqa: E402

# Runner·State 는 여기서 불러오지 않는다.
# 그것들을 따라가면 uiautomation(COM) 까지 통째로 올라와, 패널을 띄우는
# 가벼운 일에도 몇 초가 걸린다. 구형 노트북에서 특히 크다.
# 필요한 갈래에서만 불러온다.


def out(*a):
    """창 모드(--noconsole)로 빌드하면 stdout 이 없으므로 감싸서 쓴다."""
    if sys.stdout is None:
        return
    try:
        print(*a)
    except Exception:
        pass


def cmd_list_only() -> int:
    from meum.collector import BrityCollector
    from meum.app import setup_logging
    cfg = config.load()
    log = setup_logging()
    c = BrityCollector(cfg, log=log.info)
    try:
        c.attach()
        me = c.detect_my_name()
        if me:
            out(f"로그인 사용자: {me}")
        notes = c.list_notes()
        out(f"\n쪽지함 {len(notes)}건 (읽기 전용, 아무것도 변경하지 않았습니다)\n")
        for n in notes:
            flag = " [첨부]" if n.has_attach else ""
            when = n.approx_dt.strftime("%Y-%m-%d") if n.approx_dt else n.date_text
            out(f"  {when}  {n.sender:<8}{flag}  {n.preview[:56]}")
        return 0
    finally:
        c.restore()


def cmd_status() -> int:
    from meum.calendar_sync import GoogleBackend
    from meum.state import State
    cfg = config.load()
    st = State()
    lr = st.last_run_at
    out(f"마지막 성공 실행: {lr:%Y-%m-%d %H:%M}" if lr else "마지막 성공 실행: 없음")
    out(f"저장 위치      : {', '.join(cfg.get('calendar_backends', ['ics']))}")
    out(f"Google 연결    : {'됨' if GoogleBackend.is_authorized() else '안 됨'}")
    out(f"수집 보관 쪽지 : "
          f"{st.con.execute('SELECT COUNT(*) c FROM messages').fetchone()['c']}건")
    out(f"등록된 할 일   : "
          f"{st.con.execute('SELECT COUNT(*) c FROM tasks').fetchone()['c']}건")
    out("\n최근 실행 이력")
    rows = st.con.execute("SELECT * FROM runs ORDER BY run_id DESC LIMIT 10").fetchall()
    if not rows:
        out("  (없음)")
    for r in rows:
        out(f"  {r['started_at']}  {r['trigger']:<8} {r['status']:<8} "
              f"수집 {r['collected']} 추출 {r['extracted']} 저장 {r['synced']}"
              + (f"  · {(r['error'] or '')[:50]}" if r["error"] else ""))
    st.close()
    return 0


def cmd_ensure_panel() -> int:
    """
    메신저가 떠 있는데 메움 패널이 없으면 패널을 띄운다.

    메움은 '패널이 곧 엔진'이라, 패널이 꺼져 있으면 쪽지 정리도 멈춘다.
    로그온 자동 실행만으로는 부족했다 — 패널을 닫으셨거나 어떤 이유로
    꺼진 뒤에는 다음 로그인까지 아무도 메신저를 지켜보지 않았다.
    (실제로 '브리티를 켰는데 메움이 안 뜬다'는 일이 있었다)

    그래서 작업 스케줄러가 이 명령을 주기적으로 부른다.
    이미 패널이 떠 있으면 아무것도 하지 않고 곧바로 끝난다.
    """
    import win32gui

    from meum import APP_NAME

    title = f"{APP_NAME} 할 일"
    found = []
    win32gui.EnumWindows(
        lambda h, _: (found.append(h)
                      if win32gui.IsWindowVisible(h)
                      and win32gui.GetWindowText(h) == title else None, True)[-1],
        None)
    if found:
        out("패널이 이미 떠 있습니다.")
        return 0

    # 메신저가 하나도 없으면 굳이 띄우지 않는다 (퇴근 후 등)
    from meum.watcher import scan_windows
    snap = scan_windows()
    if not (snap["brity"] or snap["goe"]):
        out("메신저가 실행되어 있지 않아 그대로 둡니다.")
        return 0

    import subprocess
    if getattr(sys, "frozen", False):
        cmd = [sys.executable, "--widget"]
    else:
        cmd = [sys.executable, str(Path(__file__).resolve()), "--widget"]
    subprocess.Popen(cmd, creationflags=0x00000008,          # DETACHED_PROCESS
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     stdin=subprocess.DEVNULL)
    out("메신저가 켜져 있어 패널을 띄웠습니다.")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(prog="메움",
                                description="메움 — 메신저에서 놓친 선생님들의 업무를 메워드립니다")
    p.add_argument("--trigger", default="manual",
                   choices=["manual", "daily", "logon", "extra", "watch"])
    p.add_argument("--setup", action="store_true", help="처음 설정 화면 열기")
    p.add_argument("--yes", action="store_true",
                   help="--uninstall 과 함께: 묻지 않고 지운다 (학교 일괄 삭제용)")
    p.add_argument("--keep-data", action="store_true",
                   help="--uninstall --yes 와 함께: 할 일·메모 기록은 남긴다")
    p.add_argument("--autostart", action="store_true",
                   help=argparse.SUPPRESS)   # 로그인 자동 실행이 붙이는 표시
    p.add_argument("--demo", action="store_true",
                   help="연수·시연 모드 — 가짜 자료로 패널만 띄운다")
    p.add_argument("--headless", action="store_true", help="확인 창 없이 실행")
    p.add_argument("--list-only", action="store_true", help="목록만 읽고 종료")
    p.add_argument("--status", action="store_true", help="실행 이력 확인")
    p.add_argument("--doctor", action="store_true",
                   help="진단 보고서를 만든다 (연결이 안 될 때)")
    p.add_argument("--force", action="store_true", help="오늘 이미 실행했어도 다시 실행")
    p.add_argument("--uninstall", action="store_true", help="자동 실행 등록 해제")
    p.add_argument("--widget", action="store_true", help="바탕화면 할 일 패널 열기")
    p.add_argument("--collect", action="store_true",
                   help="지금 쪽지를 정리한다 (확인 창을 띄움)")
    p.add_argument("--calendar", action="store_true", help="달력 열기")
    p.add_argument("--ensure-panel", action="store_true",
                   help="메신저가 켜져 있는데 패널이 없으면 띄운다")
    p.add_argument("--set-report", metavar="URL", default=None,
                   help="진단 보고서를 받을 구글 폼 주소 (칸 번호는 알아서 찾는다)")
    p.add_argument("--catchup", type=int, nargs="?", const=4, default=0,
                   metavar="N",
                   help="목록을 N화면만큼 더 내려가며 지난 쪽지를 메운다 (기본 4)")
    args = p.parse_args()

    # 자동 실행은 **고르신 분만**. 끈 상태에서 스스로 불린 실행은 아무것도
    # 띄우지 않고, 남아 있는 자동 실행 등록을 걷어 낸 뒤 끝낸다.
    # (예전 판이 걸어 둔 것들 — 10분마다 되살리기·로그인 실행 — 이 새 판에서도
    #  계속 패널을 띄우는 일을 막는다. 시연 모드는 실제 설정이 아니므로 제외)
    if not args.demo and not args.uninstall:
        try:
            from meum import uninstall as _un
            _un.register_in_apps()
        except Exception:
            pass

    if not args.demo:
        _cfg0 = config.load()
        _auto = bool(_cfg0.get("autostart", False))
        _self_started = (args.autostart or args.ensure_panel
                         or args.trigger in ("daily", "logon"))
        if not _auto and (_self_started or not _cfg0.get("autostart_cleaned")):
            from meum import wizard as _wz
            _wz.disable_autostart()
            config.update(autostart_cleaned=True)
            if _self_started:
                out("자동 실행이 꺼져 있어 종료합니다.")
                return 0

    if args.demo:
        import os as _os2
        _os2.environ["MEUM_DEMO"] = "1"      # 패널이 '시연'임을 알게 한다
        # 메신저도 쪽지도 없는 연수장 컴퓨터에서, 채워진 패널을 바로 보여 준다.
        from meum import demo, wizard
        n_m, n_t = demo.seed()
        config.update(watch_enabled=False,       # 메신저를 찾지 않는다
                      times_confirmed=True, widget_always_on_top=True)
        wizard.mark_configured()                 # 안내 화면 건너뛰기
        out(f"시연 자료: 쪽지 {n_m}건 · 할 일 {n_t}건 (임시 폴더, 실제 자료 무관)")
        from meum.widget import show
        show()
        return 0

    if args.calendar:
        from meum.calendar_view import show
        show()
        return 0
    if args.widget:
        from meum.widget import show
        show()
        return 0
    if args.set_report:
        from meum.doctor import configure_endpoint
        ok, msg, cfg = configure_endpoint(args.set_report)
        out(msg)
        if ok:
            out(f"  주소 : {cfg['report_endpoint']}")
            out(f"  칸   : {cfg['report_field']}")
        return 0 if ok else 1
    if args.ensure_panel:
        return cmd_ensure_panel()
    if args.doctor:
        from meum.doctor import run_doctor
        return run_doctor()
    if args.status:
        return cmd_status()
    if args.list_only:
        return cmd_list_only()

    from meum import wizard

    if args.uninstall:
        from meum import uninstall
        return uninstall.run(silent=args.yes, keep_data=args.keep_data)

    # 처음 실행이거나 --setup 이면 마법사
    if args.setup or (not wizard.is_configured() and args.trigger == "manual"
                      and not args.headless):
        wizard.run_wizard()
        return 0

    # 그냥 두 번 클릭했다면 '할 일 패널'을 연다.
    # 쪽지 정리는 패널이 지켜보다가 조용할 때 알아서 하므로,
    # 선생님이 정리를 '실행'하실 일은 없다. (--collect 로는 여전히 가능)
    if (args.trigger == "manual" and not args.collect and not args.catchup
            and not args.headless):
        from meum.widget import show
        show()
        return 0

    # 중복 실행 방지.
    # 하루 두 번(아침·저녁) 돌므로 '오늘 이미 했나'가 아니라
    # '최근 90분 안에 했나'로 거른다 — 보충 실행이 겹치는 것만 막는다.
    if args.trigger in ("daily", "logon") and not args.force:
        from meum.state import State
        st = State()
        recent = st.ran_successfully_within(90)
        st.close()
        if recent:
            out("조금 전에 이미 정리했습니다. 종료합니다.")
            return 0

    # 예약 실행은 창 없이 조용히 정리한다 (auto_mode).
    # 확신도 높은 할 일은 바로 저장되고, 애매한 것은 패널에 '미확정'으로 남아
    # 교사가 패널에서 판단한다. 바로가기로 직접 실행하면 확인 창이 뜬다.
    cfg = config.load()
    headless = args.headless or bool(args.catchup) or (
        args.trigger in ("daily", "logon", "watch") and cfg.get("auto_mode", True))

    # 감시가 부른 정리는, 선생님이 자리에 돌아오시면 그 자리에서 멈춘다.
    # (이미 읽은 쪽지는 저장되고, 못 읽은 쪽지는 다음 기회에 그대로 다시 온다)
    should_stop = None
    if args.trigger == "watch":
        from meum.watcher import user_is_back
        should_stop = user_is_back

    from meum.app import Runner
    return Runner(trigger=args.trigger, headless=headless,
                  should_stop=should_stop, deep_pages=args.catchup).run()


if __name__ == "__main__":
    sys.exit(main())
