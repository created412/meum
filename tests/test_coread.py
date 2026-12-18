# -*- coding: utf-8 -*-
"""
선생님이 브리티에서 직접 여신 쪽지를 메움이 함께 읽는지 검증.

  1. 정리가 지금 도는 중인지 — 정리가 스스로 연 쪽지 창은 건드리지 않는다
  2. 쪽지 한 건 저장 — 정리 실행과 같은 길 하나로 (app.store_note)
  3. 바로 확정하는 규칙 — 마감일이 있고 확신도가 높은 것만 (app.pick_auto)
  4. 열린 쪽지 ↔ 목록 줄 짝 맞추기 — 정확히 하나일 때만
  5. 함께 읽기 — 맞으면 저장하고 그 줄에 색이 붙고, 애매하면 손대지 않는다
  6. 브리티 화면 읽기 — 보이는 줄만 읽고, 보낸 쪽지함이면 읽지 않는다.
     쪽지 창은 다 뜰 때까지 기다린다.

잘못된 열쇠로 저장하면 정리가 그 쪽지를 영영 건너뛰거나(다른 줄의 열쇠),
할 일이 두 번 생긴다. 그래서 짝이 애매하면 저장하지 않고 정리에 맡긴다.

자료 폴더는 임시 폴더로 돌려 실제 기록은 건드리지 않는다. 이름·내용은 지어낸 것이다.
"""
import os
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

_TMP = tempfile.mkdtemp(prefix="meum_test_")
os.environ["LOCALAPPDATA"] = _TMP                  # 반드시 meum 을 부르기 전에
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from meum import app, config, coread                # noqa: E402
from meum import collector as C                     # noqa: E402
from meum import overlay as O                       # noqa: E402
from meum.collector import ListedNote, NoteDetail   # noqa: E402
from meum.extractor import RuleExtractor            # noqa: E402
from meum.state import State                        # noqa: E402

fails = []


def check(label, got, want):
    if got == want:
        print(f"  [OK  ] {label}")
    else:
        print(f"  [실패] {label}\n         받은 값 {got!r}\n         기대   {want!r}")
        fails.append(label)


RECV = datetime(2026, 12, 18, 9, 12)
TODAY = RECV.date()
SUBJECT = "2학년 명단 제출 요청"
BODY = "2학년 담임 선생님께서는 12월 19일(토)까지 학급별 명단을 제출해 주시기 바랍니다."


def row(preview, sender, when, date_text=None):
    """목록 한 줄. 오늘 온 쪽지는 시각('09:12'), 지난 쪽지는 날짜('12-11')로 뜬다."""
    return ListedNote(preview=preview, sender=sender,
                      date_text=date_text or when.strftime("%H:%M"),
                      has_attach=False, approx_dt=when, rect=(0, 0, 10, 10))


def detail(subject=SUBJECT, sender="김하늘", when=RECV, body=BODY):
    return NoteDetail(subject=subject, sender=sender, sender_org="○○고등학교",
                      received_at=when, body=body)


def count(table):
    st = State()
    try:
        return st.con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    finally:
        st.close()


# ---------------------------------------------------------------------------
print("\n1. 정리가 지금 도는 중인지")

st = State()
check("아무것도 안 돌면 아니다", st.run_in_progress(), False)
rid = st.start_run("watch", "2026-12-17T08:00:00")
check("정리가 돌고 있으면 그렇다", st.run_in_progress(), True)
st.finish_run(rid, "ok")
check("끝나면 아니다", st.run_in_progress(), False)
stale = (datetime.now() - timedelta(minutes=40)).isoformat(timespec="seconds")
st.con.execute("INSERT INTO runs(started_at,trigger,window_from,status) "
               "VALUES(?,?,?,'running')", (stale, "watch", stale))
st.con.commit()
check("40분 전에 멈춘 채 남은 기록은 무시한다(감시 정리는 15분이면 끊는다)",
      st.run_in_progress(), False)
st.close()


# ---------------------------------------------------------------------------
print("\n2. 쪽지 한 건 저장 (정리 실행과 같은 길)")

st = State()
ex = RuleExtractor(dict(config.DEFAULTS))
n1 = row(SUBJECT, "김하늘", RECV)
items = app.store_note(st, ex, n1, detail())
m = st.con.execute("SELECT * FROM messages WHERE msg_id=?", (detail().msg_id,)).fetchone()
check("본문을 읽었으면 쪽지 번호는 본문 기준", m is not None, True)
check("목록 열쇠는 그 줄의 것", m and m["list_key"], n1.list_key)
check("할 일이 뽑혀 '승인 대기'로 들어간다",
      [(i["due_at"], i["status"]) for i in items], [("2026-12-19T17:00", "pending")])
check("할 일마다 번호가 붙는다", all(i.get("task_id") for i in items), True)
n2 = row("주간 행사 안내", "박바다", RECV - timedelta(days=1), "12-17")
app.store_note(st, ex, n2, None)
m2 = st.con.execute("SELECT * FROM messages WHERE list_key=?", (n2.list_key,)).fetchone()
check("본문을 못 읽었으면 미리보기로 — 쪽지 번호는 목록 열쇠", m2 and m2["msg_id"], n2.list_key)
st.close()


# ---------------------------------------------------------------------------
print("\n3. 바로 확정하는 규칙")

its = [{"due_at": "2026-12-19T17:00", "confidence": 0.97},
       {"due_at": None, "confidence": 0.99},
       {"due_at": "2026-12-21T15:00", "confidence": 0.6}]
check("마감일이 있고 확신도가 높은 것만", app.pick_auto(dict(config.DEFAULTS), its), [its[0]])


# ---------------------------------------------------------------------------
print("\n4. 열린 쪽지 ↔ 목록 줄 짝 맞추기")

rows = [row(SUBJECT, "김하늘", RECV),
        row("다른 안내", "김하늘", RECV - timedelta(hours=1)),
        row(SUBJECT, "박바다", RECV),
        row(SUBJECT, "김하늘", RECV - timedelta(days=7), "12-11")]
check("보낸 사람·날짜·제목이 다 맞는 줄", coread.match(detail(), rows), rows[0])
check("같은 줄이 둘이면 고르지 않는다",
      coread.match(detail(), rows + [row(SUBJECT, "김하늘", RECV)]), None)
check("맞는 줄이 없으면 고르지 않는다", coread.match(detail(sender="최구름"), rows), None)
twice = [row(SUBJECT, "김하늘", RECV), row(SUBJECT, "김하늘", RECV.replace(hour=14, minute=5))]
check("오늘 같은 제목이 두 번 왔으면 시각으로 가린다", coread.match(detail(), twice), twice[0])
week = [row(SUBJECT, "김하늘", RECV - timedelta(days=7), "12-11"),
        row(SUBJECT, "김하늘", RECV - timedelta(days=14), "12-04")]
check("지난 쪽지는 날짜로 가린다",
      coread.match(detail(when=RECV - timedelta(days=7)), week), week[0])
long_subj = SUBJECT + " (학년부 회의 결과 반영, 금요일 오후까지 꼭 부탁드립니다)"
check("긴 제목도 앞부분이 맞으면",
      coread.match(detail(subject=long_subj), [row(long_subj, "김하늘", RECV)]) is not None, True)
check("제목을 못 읽었으면 고르지 않는다", coread.match(detail(subject=""), rows), None)


# ---------------------------------------------------------------------------
print("\n5. 함께 읽기")

st = State()
for t in ("tasks", "messages", "runs"):
    st.con.execute(f"DELETE FROM {t}")
st.con.commit()
st.set_meta("last_run_at", "2026-12-17T08:00:00")    # 정리 구간 시작점을 고정한다
st.close()

synced = []
CFG = dict(config.DEFAULTS)


def go(d, rs):
    return coread.handle(111, 222, CFG, read_detail=lambda h: d, read_rows=lambda h: rs,
                         sync=lambda cfg, approved, items: synced.append(
                             [i["task_id"] for i in approved]))


rows = [row(SUBJECT, "김하늘", RECV), row("다른 안내", "박바다", RECV - timedelta(hours=2))]
check("새 쪽지면 저장하고 새 할 일 수를 돌려준다", go(detail(), rows), 1)
st = State()
m = st.con.execute("SELECT list_key FROM messages WHERE msg_id=?", (detail().msg_id,)).fetchone()
st.close()
check("목록 열쇠는 짝 맞춘 줄의 것", m and m["list_key"], rows[0].list_key)
check("그래서 그 줄에 색이 붙는다 (내일 마감 → 빨강)",
      O.color_of(O.days_left(config.STATE_PATH, TODAY).get(rows[0].list_key)), O.RED)
check("확신도 높은 할 일은 정리 때처럼 바로 확정해 달력으로", len(synced), 1)
check("같은 쪽지를 다시 열면 아무것도 안 한다", go(detail(), rows), 0)
check("할 일이 두 번 생기지 않는다", count("tasks"), 1)

other = detail(subject="다른 안내", sender="박바다", when=RECV - timedelta(hours=2),
               body="첨부한 계획서를 12월 22일까지 검토해 주세요.")
st = State()
rid = st.start_run("watch", "2026-12-17T08:00:00")
st.close()
check("정리가 도는 중이면 손대지 않는다 (정리가 연 쪽지 창)", go(other, rows), 0)
st = State()
st.finish_run(rid, "ok")
st.close()
check("짝이 둘이면 저장하지 않는다", go(other, rows + [rows[1]]), 0)
check("보낸 쪽지함이면(목록 없음) 저장하지 않는다", go(other, None), 0)
check("쪽지 창을 다 못 읽었으면(제목 없음) 저장하지 않는다",
      go(detail(subject="", sender="박바다", when=RECV - timedelta(hours=2)), rows), 0)
check("쪽지 창을 못 읽었으면 그대로", go(None, rows), 0)
old = detail(subject="지난달 협의회 안내", when=datetime(2026, 11, 2, 10, 0))
check("정리 구간보다 오래된 쪽지는 넣지 않는다",
      go(old, [row("지난달 협의회 안내", "김하늘", datetime(2026, 11, 2), "11-02")]), 0)
check("여기까지 쪽지는 처음 것 하나만", count("messages"), 1)

st = State()
app.store_note(st, RuleExtractor(CFG), rows[1], None)   # 예전에 미리보기로만 정리된 쪽지
st.close()
check("그 줄이 이미 정리돼 있으면 넣지 않는다", go(other, rows), 0)
check("쪽지는 둘", count("messages"), 2)

ev = detail(subject="교직원 연수 안내", sender="최구름",
            body="교직원 연수가 12월 21일(월) 15시에 시청각실에서 있습니다.")
evrow = row("교직원 연수 안내", "최구름", RECV)
before = len(synced)
check("행사 쪽지도 저장한다", go(ev, [evrow]), 1)
check("확신도가 낮으면 확정하지 않고 '승인 대기'로 둔다", len(synced), before)
check("행사 날짜도 같은 색 규칙 (3일 남음 → 노랑)",
      O.color_of(O.days_left(config.STATE_PATH, TODAY).get(evrow.list_key)), O.YELLOW)

# 달력에 넣는 것은 정리와 같은 길(Runner._sync)을 그대로 쓴다 — 여기서는 이 컴퓨터 안의 ics
when = RECV - timedelta(minutes=30)
real = detail(subject="1학년 상담 일지 제출", sender="정노을", when=when,
              body="1학년 담임 선생님께서는 상담 일지를 12월 19일(토)까지 제출해 주시기 바랍니다.")
n = coread.handle(111, 222, CFG, read_detail=lambda h: real,
                  read_rows=lambda h: [row("1학년 상담 일지 제출", "정노을", when)])
check("달력 넣기를 따로 주지 않아도 저장한다", n, 1)
st = State()
t = st.con.execute("SELECT task_id, status FROM tasks WHERE msg_id=?", (real.msg_id,)).fetchone()
link = st.get_link(t["task_id"]) if t else None
st.close()
check("정리 때처럼 확정된다", t and t["status"], "approved")
check("달력(이 컴퓨터의 ics)에 넣고 그 연결을 남긴다", bool(link and link["event_id"]), True)

# 쪽지 창이 뜬 순간에 색칠 쪽이 아직 본창을 붙들지 못했으면(막 켰을 때 등)
# 본창을 넘겨받지 못한다. 그때는 함께 읽기가 보이는 브리티 본창을 찾는다.
when2 = RECV - timedelta(minutes=50)
d2 = detail(subject="방과후 강사 명단 회신", sender="한여름", when=when2,
            body="방과후 강사 명단을 12월 22일(화)까지 회신해 주십시오.")
asked = []


def rows_of(h):
    asked.append(h)
    return [row("방과후 강사 명단 회신", "한여름", when2)] if h == 333 else None


check("본창을 넘겨받지 못하면 브리티 본창을 찾아 그 목록과 맞춘다",
      coread.handle(111, None, CFG, read_detail=lambda h: d2, read_rows=rows_of,
                    find_main=lambda: 333, sync=lambda *a: None), 1)
check("찾은 본창의 목록을 읽었다", asked, [333])
d3 = detail(subject="방과후 출석부 회신", sender="한여름", when=when2,
            body="방과후 출석부를 12월 23일(수)까지 회신해 주십시오.")
check("본창을 못 찾으면 넣지 않는다",
      coread.handle(111, None, CFG, read_detail=lambda h: d3, read_rows=rows_of,
                    find_main=lambda: None, sync=lambda *a: None), 0)


# ---------------------------------------------------------------------------
print("\n6. 브리티 화면 읽기")


class Node:
    """UI Automation 부품 하나. 수집기가 읽는 속성만 실제와 같은 이름으로 갖춘다."""

    def __init__(self, kind="Group", name="", selected=False, rect=(0, 0, 10, 10), kids=()):
        self.ControlTypeName = kind + "Control"
        self.Name = name
        self.selected = selected
        self.BoundingRectangle = SimpleNamespace(
            left=rect[0], top=rect[1], right=rect[2], bottom=rect[3])
        self.children = list(kids)

    def GetChildren(self):
        return self.children

    def GetSelectionItemPattern(self):
        return SimpleNamespace(IsSelected=self.selected)


def item(subject, sender, when, top):
    return Node("ListItem", f"{subject}, {sender}, {when}", rect=(80, top, 400, top + 64),
                kids=[Node("Image", sender, rect=(92, top + 12, 132, top + 52)),
                      Node("Text", subject, rect=(144, top + 10, 380, top + 30)),
                      Node("Text", sender, rect=(144, top + 36, 190, top + 54)),
                      Node("Text", when, rect=(340, top + 36, 388, top + 54))])


def brity(sent_selected=False, with_list=True):
    tabs = Node("Tab", kids=[Node("TabItem", "받은 쪽지함", selected=not sent_selected),
                             Node("TabItem", "보낸 쪽지함", selected=sent_selected)])
    lst = Node("List", kids=[Node(kids=[item(SUBJECT, "김하늘", "12-16", 100)]),
                             Node(kids=[item("다른 안내", "박바다", "12-15", 164)])])
    return Node("Pane", kids=[Node(kids=[Node("Button", "쪽지 메뉴")]),
                              Node(kids=[tabs] + ([lst] if with_list else []))])


got = coread.visible_rows(1, control_from=lambda h: brity())
check("보이는 줄을 읽는다", [(r.sender, r.preview) for r in got or []],
      [("김하늘", SUBJECT), ("박바다", "다른 안내")])
check("열쇠는 수집기와 같은 방식", got and got[0].list_key,
      ListedNote(preview=SUBJECT, sender="김하늘", date_text="12-16", has_attach=False,
                 approx_dt=C.parse_list_date("12-16"), rect=(0, 0, 0, 0)).list_key)
check("보낸 쪽지함이면 읽지 않는다", coread.visible_rows(1, control_from=lambda h: brity(True)), None)
check("목록이 없으면 None", coread.visible_rows(1, control_from=lambda h: brity(with_list=False)),
      None)
check("창을 못 읽으면 None", coread.visible_rows(1, control_from=lambda h: None), None)

seq = iter([None, detail(body=""), detail(), detail()])
got = coread.read_detail_stable(1, read=lambda h: next(seq, detail()), wait=0, gap=0, timeout=2)
check("다 뜰 때까지 기다렸다가, 두 번 똑같이 읽히면 그것", got and got.msg_id, detail().msg_id)
flip = iter([detail(body=f"글 {i}") for i in range(10_000)])
check("계속 바뀌기만 하면 포기한다",
      coread.read_detail_stable(1, read=lambda h: next(flip), wait=0, gap=0.01, timeout=0.3), None)


# ---------------------------------------------------------------------------
print("\n" + "=" * 58)
if fails:
    print(f"실패 {len(fails)}건: {', '.join(fails)}")
    sys.exit(1)
print("전부 통과")
