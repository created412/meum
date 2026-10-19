# -*- coding: utf-8 -*-
"""
날짜 해석 보강 · 직접 넣는 할 일 · 지우기 안전장치 회귀 시험.

자료 폴더를 임시 폴더로 돌려 실제 기록은 건드리지 않는다.
"""
import os
import sys
import tempfile
from datetime import date, datetime, time
from pathlib import Path

_TMP = tempfile.mkdtemp(prefix="meum_test_")
os.environ["LOCALAPPDATA"] = _TMP                  # 반드시 meum 을 부르기 전에
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from meum import config                            # noqa: E402
from meum.extractor import RuleExtractor           # noqa: E402
from meum import entry, uninstall                  # noqa: E402
from meum.state import State                       # noqa: E402

FAILS = []


def check(label, cond):
    print(f"  [{'OK  ' if cond else 'FAIL'}] {label}")
    if not cond:
        FAILS.append(label)


def part_dates():
    print("1. 날짜 해석 (2026-10-19 월요일에 받은 쪽지)")
    ex = RuleExtractor(dict(config.DEFAULTS))
    recv = datetime(2026, 10, 19, 10, 0)

    def due(body):
        ts = ex.extract(subject="안내", body=body, sender="가상", sender_org="",
                        received_at=recv)
        return ts[0].due_at if ts else None

    check("'보내주세요' 의 '내주' 를 다음 주로 읽지 않는다",
          due("자료 보내주시면 감사하겠습니다.") is None)
    check("요일만 쓴 '금요일까지' = 이번 주 금요일",
          due("금요일까지 보내주세요.") == "2026-10-23T17:00")
    check("오늘이 그 요일이면 오늘 ('월요일까지')",
          due("월요일까지 회신 부탁드립니다.") == "2026-10-19T17:00")
    check("'목요일 3시' 는 오후 3시",
          due("목요일 3시까지 제출") == "2026-10-22T15:00")
    check("'8시 30분' 은 아침 그대로",
          due("내일 8시 30분까지 등교 지도 부탁드립니다.") == "2026-10-20T08:30")
    check("진짜 '내주 화요일' 은 다음 주",
          due("내주 화요일까지 제출 바랍니다.") == "2026-10-27T17:00")
    check("'이번주 금요일' 그대로",
          due("이번주 금요일까지 제출 부탁드립니다.") == "2026-10-23T17:00")


def part_parse_when():
    print("\n2. 직접 입력 — 날짜 칸 읽기 (기준 10/19 월)")
    base = date(2026, 10, 19)
    check("'금요일' → 10/23 종일", entry.parse_when("금요일", base) == (date(2026, 10, 23), None))
    check("'내일 3시' → 10/20 15:00",
          entry.parse_when("내일 3시", base) == (date(2026, 10, 20), time(15, 0)))
    check("'10/30' → 10/30", entry.parse_when("10/30", base)[0] == date(2026, 10, 30))
    check("'다음 주 화요일 14:00' → 10/27 14:00",
          entry.parse_when("다음 주 화요일 14:00", base) == (date(2026, 10, 27), time(14, 0)))
    check("시각만 '4시' → 고른 날 16:00",
          entry.parse_when("4시", base) == (base, time(16, 0)))
    check("빈칸 → 고른 날", entry.parse_when("", base) == (base, None))
    check("엉뚱한 글자 → 날짜 없음", entry.parse_when("아무거나", base)[0] is None)


def part_save():
    print("\n3. 직접 넣은 할 일 저장·고치기·지우기")
    d = date.today()
    entry.save({"kind": "task", "text": "학부모 상담 일지 정리", "day": d,
                "time": time(15, 0)})
    entry.save({"kind": "memo", "text": "체육복 챙기기", "day": d, "time": None})
    st = State()
    rows = [dict(r) for r in st.tasks_between(d.isoformat(), d.isoformat())]
    mine = [r for r in rows if r["source"] == "manual"]
    memos = [dict(r) for r in st.memos_between(d.isoformat(), d.isoformat())]
    st.close()
    check("할 일로 저장되고 달력 조회에 나온다", len(mine) == 1)
    check("마감 시각이 그대로", mine and mine[0]["due_at"] == f"{d.isoformat()}T15:00")
    check("확정 상태(미확정 표시 없음)", mine and mine[0]["status"] == "approved")
    check("메모는 메모로 저장", any(m["text"] == "체육복 챙기기" for m in memos))

    t = mine[0]
    entry.edit(t, {"text": "상담 일지 정리 (수정)", "day": d, "time": None})
    st = State()
    r = dict(st.con.execute("SELECT * FROM tasks WHERE task_id=?", (t["task_id"],)).fetchone())
    st.close()
    check("고치기 반영 (제목·종일)", r["title"] == "상담 일지 정리 (수정)" and r["due_at"] == d.isoformat())
    entry.edit(t, {"delete": True})
    st = State()
    gone = st.con.execute("SELECT COUNT(*) FROM tasks WHERE task_id=?", (t["task_id"],)).fetchone()[0]
    st.close()
    check("지우기 반영", gone == 0)


def part_uninstall_guard():
    print("\n4. 지우기 — 엉뚱한 폴더를 지우지 않는다")
    base = Path(tempfile.mkdtemp(prefix="meum_un_"))
    good = base / "메움"
    (good / "_internal").mkdir(parents=True)
    (good / "메움.exe").write_bytes(b"x")
    no_internal = base / "가짜1"
    no_internal.mkdir()
    (no_internal / "메움.exe").write_bytes(b"x")
    check("메움 설치본 모양이면 지운다", uninstall._safe_to_delete(good))
    check("_internal 이 없으면 안 지운다", not uninstall._safe_to_delete(no_internal))
    check("집 폴더는 안 지운다", not uninstall._safe_to_delete(Path.home()))
    check("드라이브 맨 위는 안 지운다", not uninstall._safe_to_delete(Path("C:\\")))


def main():
    part_dates()
    part_parse_when()
    part_save()
    part_uninstall_guard()
    print()
    if FAILS:
        print("실패:", FAILS)
        sys.exit(1)
    print("전부 통과")


if __name__ == "__main__":
    main()
