# -*- coding: utf-8 -*-
"""
브리티 받은 쪽지함 위에 얹는 마감 색 검증.

  1. 남은 날 → 색과 표시 글자 (지난 것, 4일 넘게 남은 것은 칠하지 않는다)
  2. 기록에서 쪽지마다 남은 날 읽기 (완료 · GOE · 날짜 없음은 빼고 가장 급한 것)
  3. 한 줄 그림 — 글자와 얼굴 그림 자리는 칠하지 않는다
  4. '내일' 같은 표시는 글자와 겹치지 않는 빈자리에만 놓는다
  5. 목록 전체 그림 — 위아래로 걸친 줄은 보이는 만큼만
  6. 목록 줄 읽기 — 수집기와 똑같은 열쇠를 만든다 (다르면 색이 영영 안 붙는다)
  7. 브리티 창 위에 겹쳐 따라다니기 — 화면 밖에 띄운 가짜 브리티로 본다
  8. 패널의 '브리티에 색 표시' 스위치 (처음엔 켜짐, 시연 모드에선 안 칠함)

색을 글자 위에 덮으면 글자가 흐려진다는 지적을 받았다(2026-12-17). 그래서 3번은
'칠하는 곳'보다 '칠하지 않는 곳'을 더 꼼꼼히 본다.

자료 폴더는 임시 폴더로 돌려 실제 기록은 건드리지 않는다. 이름·내용은 지어낸 것이다.
"""
import os
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

_TMP = tempfile.mkdtemp(prefix="meum_test_")
os.environ["LOCALAPPDATA"] = _TMP                  # 반드시 meum 을 부르기 전에
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from meum import config                            # noqa: E402
from meum import collector as C                    # noqa: E402
from meum import overlay as O                      # noqa: E402
from meum.state import State                       # noqa: E402

fails = []


def check(label, got, want):
    if got == want:
        print(f"  [OK  ] {label}")
    else:
        print(f"  [실패] {label}\n         받은 값 {got!r}\n         기대   {want!r}")
        fails.append(label)


def truthy(label, cond, detail=""):
    print(f"  [{'OK  ' if cond else '실패'}] {label}" + (f"  ({detail})" if detail and not cond else ""))
    if not cond:
        fails.append(label)


# ---------------------------------------------------------------------------
print("\n1. 남은 날 → 색과 표시")

check("오늘 마감은 빨강", O.color_of(0), O.RED)
check("내일 마감은 빨강", O.color_of(1), O.RED)
check("2일 남으면 노랑", O.color_of(2), O.YELLOW)
check("3일 남으면 노랑", O.color_of(3), O.YELLOW)
check("4일 넘게 남으면 칠하지 않는다", O.color_of(4), None)
check("날짜가 지나면 칠하지 않는다", O.color_of(-1), None)
check("표시 글자", [O.label_of(n) for n in range(4)], ["오늘", "내일", "2일 남음", "3일 남음"])


# ---------------------------------------------------------------------------
print("\n2. 기록에서 쪽지마다 남은 날 읽기")

TODAY = date(2026, 12, 18)
st = State()
_n = 0


def note(key, source="brity"):
    global _n
    _n += 1
    msg = f"msg-{_n}"
    st.upsert_message({"source": source, "msg_id": msg, "list_key": key, "thread_key": "t",
                       "subject": "안내", "sender": "김하늘", "sender_org": "",
                       "received_at": "2026-12-15T09:00:00", "body_latest": "", "body_raw": "",
                       "attachments": "", "processed_at": "2026-12-15T09:10:00"})
    return msg


def task(msg, due, status="pending", kind="deadline", source="brity"):
    tid = st.add_task({"msg_id": msg, "source": source, "thread_key": "t", "title": "할 일",
                       "detail": "", "due_at": due, "due_kind": kind, "requester": "",
                       "category": "", "confidence": 0.9, "status": status, "warn": "",
                       "created_at": "2026-12-15T09:10:00"})
    return tid


def at(days, hour=17):
    return (datetime.combine(TODAY, datetime.min.time())
            + timedelta(days=days, hours=hour)).isoformat(timespec="minutes")


task(note("k-today"), at(0))
m = note("k-two")
task(m, at(3), status="approved")
task(m, at(1))
task(note("k-event"), at(2), kind="event")
task(note("k-done"), at(1), status="done")
task(note("k-ignored"), at(1), status="ignored")
task(note("k-past"), at(-1))
task(note("k-far"), at(5))
m = note("k-mixed")
task(m, at(-2))
task(m, at(2))
task(note("goe-1", source="goe"), at(0), source="goe")
task(note("k-none"), None)
task(note("k-allday"), (TODAY + timedelta(days=1)).isoformat())
st.close()

got = O.days_left(config.STATE_PATH, TODAY)
check("쪽지마다 남은 날", got, {"k-today": 0, "k-two": 1, "k-event": 2, "k-mixed": 2, "k-allday": 1})
truthy("할 일이 여럿이면 가장 급한 것 (3일 · 1일 → 1일)", got.get("k-two") == 1)
truthy("회의·연수 같은 행사 날짜도 칠한다", "k-event" in got)
truthy("완료한 일은 칠하지 않는다", "k-done" not in got)
truthy("지난 일은 빼고 남은 것 중 가장 급한 것", got.get("k-mixed") == 2)
truthy("GOE 쪽지는 브리티 목록에 없으니 넣지 않는다", "goe-1" not in got)

missing = Path(_TMP) / "없는 기록.db"
check("기록이 없으면 빈 것", O.days_left(missing, TODAY), {})
truthy("기록이 없을 때 새로 만들지 않는다 (읽기만 한다)", not missing.exists())


# ---------------------------------------------------------------------------
print("\n3. 한 줄 그림 — 글자와 얼굴 그림 자리는 칠하지 않는다")

W, H = 400, 64
PIC = (12, 12, 52, 52)                 # 얼굴 그림 (줄 왼쪽 위 기준)
TEXTS = [(64, 10, 300, 30),            # 제목 (윗줄)
         (64, 36, 110, 54),            # 보낸 사람 (아랫줄)
         (340, 36, 388, 54)]           # 날짜 (아랫줄 오른쪽)


def alpha_max(img, box):
    return img.getchannel("A").crop(box).getextrema()[1]


img = O.card(W, H, O.RED, PIC, 64, 1.0)
check("줄 크기 그대로", img.size, (W, H))
for i, t in enumerate(TEXTS):
    check(f"글자 {i + 1} 자리는 투명", alpha_max(img, t), 0)


def inner(w, h, column, rim):
    """글자 칸에서 테두리(둥근 모서리 포함)를 뺀 안쪽 — 두 직사각형으로 나눠 본다."""
    return [(column, rim, w - 10, h - rim), (column, 10, w - rim, h - 10)]


check("글자 칸 전체가 투명 (테두리 안쪽)", [alpha_max(img, b) for b in inner(W, H, 60, 3)], [0, 0])
check("얼굴 그림은 비운다", alpha_max(img, (18, 18, 46, 46)), 0)
a = img.getpixel((6, 32))
check("왼쪽 칸은 진하게 칠한다", (a[:3], a[3] > 200), (O.PAINT[O.RED], True))
truthy("얼굴 그림과 글자 칸 사이도 칠한다", img.getpixel((57, 32))[3] > 0)
truthy("테두리는 글자 칸 위아래까지 두른다",
       img.getpixel((200, 0))[3] > 0 and img.getpixel((200, H - 1))[3] > 0)
check("노랑도 같은 모양", O.card(W, H, O.YELLOW, PIC, 64, 1.0).getpixel((6, 32))[:3],
      O.PAINT[O.YELLOW])
check("얼굴 그림이 없는 줄도 글자 칸은 투명",
      [alpha_max(O.card(W, H, O.RED, None, 64, 1.0), b) for b in inner(W, H, 60, 3)], [0, 0])
big = O.card(W * 5 // 4, H * 5 // 4, O.RED, tuple(v * 5 // 4 for v in PIC), 80, 1.25)
check("화면 배율 125% 에서도 글자 칸은 투명",
      [alpha_max(big, b) for b in inner(W * 5 // 4, H * 5 // 4, 75, 4)], [0, 0])


# ---------------------------------------------------------------------------
print("\n4. '내일' 같은 표시는 빈자리에만")

t = O.tag("내일", O.RED, 1.0)
check("표시 높이", t.height, 16)
ink = sum(1 for x in range(t.width) for y in range(t.height)
          if t.getpixel((x, y)) == O.LABEL_INK[O.RED] + (255,))
truthy("표시 안에 글자가 있다", ink > 10, f"글자 점 {ink}개")

spot = O.tag_spot((40, 16), W, TEXTS, 1.0)
truthy("보낸 사람 이름 뒤에 자리가 있다", spot is not None)
if spot:
    x, y = spot
    truthy("이름 바로 뒤 (8점 띄움)", 110 < x <= 120, f"x={x}")
    check("이름 줄 가운데 높이", y, 37)
    box = (x, y, x + 40, y + 16)
    overlap = [i + 1 for i, (l, tp, r, b) in enumerate(TEXTS)
               if l < box[2] and box[0] < r and tp < box[3] and box[1] < b]
    check("어느 글자와도 겹치지 않는다", overlap, [])
check("자리가 모자라면 그리지 않는다 (글자를 가리느니 안 그린다)",
      O.tag_spot((240, 16), W, TEXTS, 1.0), None)
check("한 줄짜리 줄이면 그리지 않는다",
      O.tag_spot((40, 16), W, [(64, 10, 200, 30), (210, 10, 260, 30), (340, 10, 388, 30)], 1.0), None)
check("글자가 하나뿐이면 그리지 않는다", O.tag_spot((40, 16), W, TEXTS[:1], 1.0), None)
# 아랫줄 아래에 셋째 줄(미리보기 등)이 있어도 보낸 사람은 둘째 줄에서 찾는다
three = TEXTS + [(64, 58, 380, 70)]
spot3 = O.tag_spot((40, 16), W, three, 1.0)
check("셋째 줄이 있어도 둘째 줄 이름 뒤에 놓는다", spot3 and spot3[1], 37)


# ---------------------------------------------------------------------------
print("\n5. 목록 전체 그림")

VIEW = (100, 200, 500, 400)            # 목록이 보이는 자리 (화면 좌표)


def row(top, left):
    return ((100, top, 500, top + 64), left, PIC, TEXTS)


img = O.compose(VIEW, [row(180, 0),    # 위로 20점 걸친 줄
                       row(244, 2),
                       row(308, 5),    # 칠하지 않을 줄
                       row(372, 1)],   # 아래로 걸친 줄 (28점만 보임)
                1.0)
check("목록 크기 그대로", img.size, (400, 200))
check("위로 걸친 줄은 보이는 만큼 빨강", img.getpixel((6, 10))[:3], O.PAINT[O.RED])
check("노랑 줄", img.getpixel((6, 76))[:3], O.PAINT[O.YELLOW])
check("4일 넘게 남은 줄은 그대로", img.getpixel((6, 140))[3], 0)
check("아래로 걸친 줄도 보이는 만큼 빨강", img.getpixel((6, 186))[:3], O.PAINT[O.RED])
check("노랑 줄의 글자 자리는 투명", [alpha_max(img, (l, t + 44, r, b + 44)) for l, t, r, b in TEXTS],
      [0, 0, 0])
truthy("남은 날 표시가 이름 뒤에 붙는다", img.getpixel((118 + 20, 44 + 45))[3] > 200)
check("칠할 줄이 없으면 빈 그림", O.compose(VIEW, [row(244, 9)], 1.0).getbbox(), None)
check("글자 자리를 못 찾은 줄은 칠하지 않는다 (어디가 글자인지 모르면 덮지 않는다)",
      O.compose(VIEW, [((100, 244, 500, 308), 0, PIC, [])], 1.0).getbbox(), None)
check("목록 밖 줄은 건너뛴다", O.compose(VIEW, [row(500, 0)], 1.0).getbbox(), None)


# ---------------------------------------------------------------------------
print("\n6. 목록 줄 읽기 — 수집기와 같은 열쇠")


class El:
    """UI Automation 이 한꺼번에 넘겨주는(캐시된) 부품 하나."""

    def __init__(self, kind, name, rect, kids=()):
        self.CachedControlType = kind
        self.CachedName = name
        self.CachedBoundingRectangle = SimpleNamespace(
            left=rect[0], top=rect[1], right=rect[2], bottom=rect[3])
        self.kids = list(kids)

    def GetCachedChildren(self):
        if not self.kids:
            return None
        return SimpleNamespace(Length=len(self.kids), GetElement=lambda i: self.kids[i])


GROUP = 50026
item = El(O.ITEM, "공문 회신 요청, 김하늘, 12월 16일", (100, 244, 500, 308), [
    El(GROUP, "", (100, 244, 500, 308), [
        El(O.IMAGE, "김하늘", (112, 256, 152, 296)),
        El(GROUP, "", (164, 254, 488, 298), [
            El(O.TEXT, "공문 회신 요청", (164, 254, 400, 274)),
            El(O.TEXT, "김하늘", (164, 280, 210, 298)),
            El(O.TEXT, "", (220, 280, 220, 298)),          # 안 보이는 빈 글자
            El(O.TEXT, "12-16", (440, 280, 488, 298)),
        ]),
    ]),
])
parse = C.BrityCollector({}, None)._parse_list_item
rect, key, pic, texts = O.read_row(item, parse, {})
want_key = C.ListedNote(preview="공문 회신 요청", sender="김하늘", date_text="12-16",
                        has_attach=False, approx_dt=C.parse_list_date("12-16"),
                        rect=(0, 0, 0, 0)).list_key
check("줄 자리", rect, (100, 244, 500, 308))
check("수집기가 기록에 남기는 열쇠와 같다", key, want_key)
check("얼굴 그림 자리 (줄 기준)", pic, (12, 12, 52, 52))
check("글자 자리들 (줄 기준, 안 보이는 글자는 뺀다)", texts,
      [(64, 10, 300, 30), (64, 36, 110, 54), (340, 36, 388, 54)])
cache = {}
O.read_row(item, parse, cache)
O.read_row(item, lambda el: (_ for _ in ()).throw(AssertionError("다시 해석함")), cache)
check("같은 줄은 두 번 해석하지 않는다", list(cache.values()), [want_key])


# ---------------------------------------------------------------------------
print("\n7. 브리티 창 위에 겹쳐 따라다니기 (화면 밖에 띄운 가짜 브리티로)")

import ctypes                                      # noqa: E402
import subprocess                                  # noqa: E402
import time                                        # noqa: E402

import win32con                                    # noqa: E402
import win32gui                                    # noqa: E402

ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))

# 다른 프로세스에 가짜 브리티를 띄운다. 화면 밖(-4000, -3000)이라 보이지 않고
# 작업 표시줄에도 안 뜬다. 명령을 받으면 '쪽지' 창이나 다른 창을 더 띄운다.
HOST = r"""
import ctypes, queue, sys, threading, time, win32con, win32gui
ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
wc = win32gui.WNDCLASS(); wc.lpszClassName = "Chrome_WidgetWin_1"; wc.lpfnWndProc = {}
win32gui.RegisterClass(wc)
def make(title, x):
    h = win32gui.CreateWindowEx(win32con.WS_EX_TOOLWINDOW, "Chrome_WidgetWin_1", title,
                                win32con.WS_POPUP, x, -3000, 500, 700, 0, 0, 0, None)
    win32gui.ShowWindow(h, win32con.SW_SHOWNOACTIVATE)
    return h
main = make("Brity Messenger", -4000)
print(main, flush=True)
q = queue.Queue()
def listen():
    for line in sys.stdin:
        q.put(line.strip())
    q.put("quit")                  # 시험이 먼저 끝나 통로가 닫히면 함께 끝낸다
threading.Thread(target=listen, daemon=True).start()
while True:
    win32gui.PumpWaitingMessages()
    try:
        cmd = q.get(timeout=0.01)
    except queue.Empty:
        continue
    if cmd == "note":
        print(make("쪽지", -3000), flush=True)
    elif cmd == "other":
        print(make("다른 창", -2400), flush=True)
    elif cmd == "churn":            # 화면 속 부품이 생겼다 사라졌다 — 대화가 오갈 때처럼
        for _ in range(30):
            c = win32gui.CreateWindowEx(0, "Static", "", win32con.WS_CHILD | win32con.WS_VISIBLE,
                                        0, 0, 10, 10, main, 0, 0, None)
            win32gui.PumpWaitingMessages()
            win32gui.DestroyWindow(c)
            time.sleep(0.05)
        print(0, flush=True)
    elif cmd == "quit":
        break
"""
proc = subprocess.Popen([sys.executable, "-c", HOST], stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                        text=True, encoding="utf-8")
host = int(proc.stdout.readline())


def ask(cmd):
    proc.stdin.write(cmd + "\n")
    proc.stdin.flush()
    return int(proc.stdout.readline())


def until(cond, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end:
        try:
            got = cond()
        except Exception:
            got = None
        if got:
            return got
        time.sleep(0.02)
    return None


KEYS = ["k-red", "k-yellow", "k-plain"]


class FakeNotes:
    """
    목록 읽기를 흉내 낸다. 줄 자리는 가짜 브리티 창 자리를 따라간다.

    screen 이 "notes" 가 아니면(대화 화면 따위) 목록을 붙들지 못한다.
    붙어 보기는 진짜로는 한 번에 30밀리초쯤 들어서, 몇 번 했는지 센다.
    """

    def __init__(self):
        self.hwnd = None
        self.sent = False
        self.screen = "notes"
        self.tries = 0

    def attach(self, cands):
        self.tries += 1
        if self.screen != "notes" or not cands:
            return False
        self.hwnd = cands[0]
        return True

    def reset(self):
        self.hwnd = None

    def read(self):
        if self.screen != "notes":
            raise LookupError("목록이 사라짐")
        l, t, r, b = win32gui.GetWindowRect(self.hwnd)
        view = (l + 70, t + 100, r - 10, b - 10)
        rows = [((view[0], view[1] + 64 * i, view[2], view[1] + 64 * i + 64), k, PIC, TEXTS)
                for i, k in enumerate(KEYS)]
        return view, ([] if self.sent else rows)


def view_now():
    l, t, r, b = win32gui.GetWindowRect(host)
    return (l + 70, t + 100, r - 10, b - 10)


days = {"k-red": 1, "k-yellow": 3}
opened = []
fake = FakeNotes()
painter = O.Painter(lambda: dict(days), notes=fake,
                    hosts=lambda: [host] if win32gui.IsWindowVisible(host) else [],
                    on_note_opened=lambda note_hwnd, main: opened.append((note_hwnd, main)))
shown = lambda: painter.layer_hwnd and win32gui.IsWindowVisible(painter.layer_hwnd)
hidden = lambda: painter.layer_hwnd and not win32gui.IsWindowVisible(painter.layer_hwnd)
try:
    painter.start()
    truthy("색 창이 뜬다", until(shown))
    lay = painter.layer_hwnd
    check("목록 자리에 꼭 맞게", win32gui.GetWindowRect(lay), view_now())
    check("브리티 바로 위에 놓인다", win32gui.GetWindow(host, win32con.GW_HWNDPREV), lay)
    want = (win32con.WS_EX_LAYERED | win32con.WS_EX_TRANSPARENT
            | win32con.WS_EX_NOACTIVATE | win32con.WS_EX_TOOLWINDOW)
    check("클릭이 그대로 통과하고 포커스·작업 표시줄과 무관",
          win32gui.GetWindowLong(lay, win32con.GWL_EXSTYLE) & want, want)
    img = painter.last_image
    check("1일 남은 줄은 빨강", img.getpixel((6, 32))[:3], O.PAINT[O.RED])
    check("3일 남은 줄은 노랑", img.getpixel((6, 96))[:3], O.PAINT[O.YELLOW])
    check("기록에 없는 줄은 그대로", img.getpixel((6, 160))[3], 0)

    flags = win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE
    win32gui.SetWindowPos(host, 0, -3900, -2950, 0, 0, flags | win32con.SWP_NOSIZE)
    truthy("브리티를 옮기면 색도 바로 따라 옮긴다",       # 2초마다 하는 점검보다 빨리
           until(lambda: win32gui.GetWindowRect(lay) == view_now(), timeout=1.0))
    win32gui.SetWindowPos(host, 0, 0, 0, 600, 640, flags | win32con.SWP_NOMOVE)
    truthy("크기를 바꾸면 다시 읽어 맞춘다",
           until(lambda: win32gui.GetWindowRect(lay) == view_now()))

    win32gui.ShowWindow(host, win32con.SW_SHOWMINNOACTIVE)
    truthy("브리티를 내리면 색도 숨는다", until(hidden))
    win32gui.ShowWindow(host, win32con.SW_SHOWNOACTIVATE)
    truthy("다시 올리면 색도 돌아온다", until(shown))

    fake.sent = True
    painter.poke()
    truthy("보낸 쪽지함을 보면 칠하지 않는다", until(hidden))
    fake.sent = False
    painter.poke()
    truthy("받은 쪽지함으로 돌아오면 다시 칠한다", until(shown))

    days.clear()
    painter.poke()
    truthy("메움에서 모두 완료하면 색이 사라진다", until(hidden))
    days["k-red"] = 0
    painter.poke()
    truthy("할 일이 다시 생기면 칠한다", until(shown))

    fake.tries = 0
    fake.screen = "chat"
    painter.poke()
    truthy("쪽지함을 떠나면(대화 화면 등) 색을 감춘다", until(hidden))
    truthy("떠난 직후 한 번은 다시 찾아본다", until(lambda: fake.tries >= 1))
    n = fake.tries
    time.sleep(1.5)
    check("쪽지함이 아니면 자주 찾아보지 않는다", fake.tries, n)
    ask("churn")
    time.sleep(0.2)
    check("대화 화면에서 신호가 쏟아져도 찾아보지 않는다", fake.tries, n)

    win32gui.ShowWindow(host, win32con.SW_SHOWMINNOACTIVE)
    time.sleep(0.3)
    n = fake.tries
    win32gui.ShowWindow(host, win32con.SW_SHOWNOACTIVATE)
    truthy("브리티를 다시 올리면 곧 찾아본다", until(lambda: fake.tries > n, timeout=1.5))

    time.sleep(1.5)
    n = fake.tries
    painter.clicked(-6000, -6000)
    time.sleep(0.8)
    check("브리티 밖을 누르면 그대로", fake.tries, n)
    fake.screen = "notes"
    l, t, r, b = win32gui.GetWindowRect(host)
    painter.clicked((l + r) // 2, (t + b) // 2)
    truthy("브리티 안을 누르면(쪽지 메뉴 등) 곧 다시 찾아 칠한다", until(shown, timeout=1.5))

    note = ask("note")
    truthy("브리티에 쪽지 창이 뜨면 알린다", until(lambda: any(d == note for d, _ in opened)))
    check("알릴 때 본창도 함께 넘긴다", [m for d, m in opened if d == note], [host])
    other = ask("other")
    time.sleep(0.6)
    check("쪽지 창이 아닌 창은 알리지 않는다", [d for d, _ in opened if d == other], [])

    win32gui.ShowWindow(host, win32con.SW_HIDE)
    truthy("브리티를 트레이로 숨기면 색도 숨는다", until(hidden))
    win32gui.ShowWindow(host, win32con.SW_SHOWNOACTIVATE)
    truthy("다시 꺼내면 색도 돌아온다", until(shown))

    check("멈추면 스레드가 끝난다", painter.stop(), True)
    check("색 창도 없어진다", bool(win32gui.IsWindow(lay)), False)

    painter.start()
    truthy("다시 켜면 다시 칠한다", until(shown))
    win32gui.SetWindowPos(host, 0, -3950, -3000, 0, 0, flags | win32con.SWP_NOSIZE)
    truthy("다시 켠 뒤에도 브리티를 바로 따라 옮긴다",
           until(lambda: win32gui.GetWindowRect(painter.layer_hwnd) == view_now(), timeout=1.0))
    check("다시 멈춘다", painter.stop(), True)

    # 접근성 장치는 한 프로그램 안에서 두 스레드가 처음에 동시에 만들면 늦은 쪽이
    # 실패한다(E_FAIL). 정리·함께 읽기 스레드와 색칠 스레드가 겹치면 실제로 난다.
    # 다시 만들면 되므로, 색칠이 그 한 번에 멈춰 버리면 안 된다.
    from _ctypes import COMError
    real_notelist, made = O.NoteList, []

    def flaky():
        made.append(1)
        if len(made) <= 2:
            raise COMError(-2147467259, "겹쳐 만들 때의 실패를 흉내", (None,) * 5)
        return fake

    O.NoteList = flaky
    again = O.Painter(lambda: dict(days),
                      hosts=lambda: [host] if win32gui.IsWindowVisible(host) else [])
    try:
        again.start()
        truthy("목록 읽기 준비가 처음에 실패해도 다시 시도해 칠한다",
               until(lambda: again.layer_hwnd and win32gui.IsWindowVisible(again.layer_hwnd)))
        check("되면 더 만들지 않는다", len(made), 3)
    finally:
        O.NoteList = real_notelist
        again.stop()
finally:
    painter.stop()
    try:
        proc.stdin.write("quit\n")
        proc.stdin.flush()
        proc.wait(timeout=3)
    except Exception:
        proc.kill()


# ---------------------------------------------------------------------------
print("\n8. 패널의 '브리티에 색 표시' 스위치")

check("처음에는 켜져 있다", config.DEFAULTS.get("overlay_enabled"), True)
base = dict(config.DEFAULTS)
check("기본 설정이면 칠한다", O.wanted(base, environ={}), True)
check("스위치를 끄면 칠하지 않는다", O.wanted({**base, "overlay_enabled": False}, environ={}), False)
check("브리티를 읽지 않게 해 두셨으면 칠하지 않는다",
      O.wanted({**base, "sources": ["goe"]}, environ={}), False)
check("시연 모드에서는 진짜 브리티에 칠하지 않는다",
      O.wanted(base, environ={"MEUM_DEMO": "1"}), False)


class FakePainter:
    made = 0

    def __init__(self):
        FakePainter.made += 1
        self.log = []

    def start(self):
        self.log.append("start")

    def stop(self):
        self.log.append("stop")
        return True

    def poke(self):
        self.log.append("poke")


sw = O.Switch(config.load(), FakePainter, environ={})
check("패널이 켜지면 칠하기 시작", sw.painter.log, ["start"])
sw.changed()
check("메움 기록이 바뀌면 다시 칠한다", sw.painter.log[-1], "poke")
sw.set(False)
check("끄면 멈춘다", sw.painter.log[-1], "stop")
check("끈 것은 설정에 남는다", config.load()["overlay_enabled"], False)
n = len(sw.painter.log)
sw.changed()
check("꺼져 있으면 다시 칠하지 않는다", len(sw.painter.log), n)
sw.set(True)
check("다시 켜면 다시 시작", sw.painter.log[-1], "start")
check("켠 것도 설정에 남는다", config.load()["overlay_enabled"], True)
check("칠하는 일꾼은 하나만 만든다", FakePainter.made, 1)
sw.close()
check("패널을 닫으면 멈춘다", sw.painter.log[-1], "stop")
demo = O.Switch(config.load(), FakePainter, environ={"MEUM_DEMO": "1"})
check("시연 모드에서는 아예 만들지 않는다", (demo.painter, FakePainter.made), (None, 1))

# 색 표시·함께 읽기의 문제 기록은 진단에 쓰인다. 패널을 켜고 정리를 한 번도
# 돌리기 전에 난 문제(접근성 장치 실패 등)도 로그 파일에 남아야 한다.
from meum import widget as W                       # noqa: E402

W.Widget._colors_log(None, "색 표시: 시험 한 줄")
logs = list(Path(config.LOG_DIR).glob("*.log"))
check("정리를 돌리기 전에도 색 표시 기록이 로그 파일에 남는다",
      any("색 표시: 시험 한 줄" in f.read_text(encoding="utf-8") for f in logs), True)


# ---------------------------------------------------------------------------
print("\n" + "=" * 58)
if fails:
    print(f"실패 {len(fails)}건: {', '.join(fails)}")
    sys.exit(1)
print("전부 통과")
