# -*- coding: utf-8 -*-
"""
브리티 '본창'을 제대로 고르고, 쪽지 화면으로 옮겨 가는지 검증.

브리티는 화면 구성이 예고 없이 바뀐다. 2026-12-17 에 보니 본창의 표식들이 더
깊은 곳에 있고 단추 이름도 '쪽지' 가 아니라 '쪽지 메뉴' 여서, 메움이 멀쩡히 떠
있는 브리티를 못 찾고 있었다.

여기서 잘못 고르면 쪽지를 통째로 놓치거나(본창을 못 알아봄), 쪽지 창·알림 창을
붙잡고 헤맨다(엉뚱한 창을 본창으로 착각). 실제 브리티 없이 확인하려고,
진짜 창에서 뽑은 뼈대(깊이 · 부품 종류 · 고정 이름)로 가짜 화면을 만든다.
"""
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import win32con
import win32gui

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from meum import collector as C   # noqa: E402

fails = []


def check(label, got, want):
    if got == want:
        print(f"  [OK  ] {label}")
    else:
        print(f"  [실패] {label}\n         받은 값 {got!r}\n         기대   {want!r}")
        fails.append(label)


# ---------------------------------------------------------------------------
# 가짜 화면
# ---------------------------------------------------------------------------
class Node:
    """UI Automation 부품 하나. 수집기가 읽는 속성만 실제와 같은 이름으로 갖춘다."""

    def __init__(self, kind="Group", name="", selected=False, rect=(0, 0, 10, 10)):
        self.ControlTypeName = kind + "Control"
        self.Name = name
        self.selected = selected
        self.BoundingRectangle = SimpleNamespace(
            left=rect[0], top=rect[1], right=rect[2], bottom=rect[3])
        self.children = []

    def GetChildren(self):
        return self.children

    def GetSelectionItemPattern(self):
        return SimpleNamespace(IsSelected=self.selected)


def screen(*parts):
    """(깊이, 종류, 이름[, 추가 속성]) 목록을 나무 모양으로 잇는다. 빈 층은 그룹으로 채운다."""
    root = Node("Pane")
    path = [root]                      # path[d] 의 자식이 깊이 d
    for depth, kind, name, *more in parts:
        del path[depth + 1:]
        while len(path) <= depth:
            filler = Node()
            path[-1].children.append(filler)
            path.append(filler)
        node = Node(kind, name, **(more[0] if more else {}))
        path[-1].children.append(node)
        path.append(node)
    return root


# 2.1.98.11 (2026-12-17 실측). 제목 줄의 '알림 끄기·항상 위'가 본창에도 있다.
NAV = [(15, "Button", "연락처 메뉴", {"rect": (10, 55, 70, 115)}),
       (15, "Button", "대화 메뉴", {"rect": (10, 115, 70, 175)}),
       (15, "Button", "쪽지 메뉴", {"rect": (10, 175, 70, 235)}),
       (15, "Button", "더보기", {"rect": (10, 355, 70, 415)})]
TITLE_BAR = [(14, "Button", "알림 끄기"), (14, "Button", "항상 위"),
             (14, "Button", "최소화"), (14, "Button", "최대화"), (14, "Button", "닫기")]


def note_tabs(selected="받은 쪽지함"):
    return [(18, "TabItem", "받은 쪽지함", {"selected": selected == "받은 쪽지함",
                                      "rect": (105, 105, 195, 150)}),
            (18, "TabItem", "읽지 않음", {"selected": selected == "읽지 않음"}),
            (18, "TabItem", "보낸 쪽지함", {"selected": selected == "보낸 쪽지함"})]


NEW_NOTES = screen(*NAV, *TITLE_BAR, (14, "Group", "쪽지"), *note_tabs(),
                   (15, "List", "쪽지"), (17, "ListItem", "공문 안내, 홍길동, 12월 16일"))
NEW_CHAT = screen(*NAV, *TITLE_BAR, (14, "Text", "대화"), (17, "TabItem", "전체"))
NEW_SENT = screen(*NAV, *TITLE_BAR, *note_tabs("보낸 쪽지함"), (15, "List", "쪽지"))

# 단추 이름이 또 바뀐 경우. 쪽지 화면의 탭만으로도 알아봐야 한다.
RENAMED = screen((15, "Button", "메시지함 메뉴"), *TITLE_BAR, *note_tabs(), (15, "List", "쪽지"))

# 쪽지를 열면 뜨는 창. 본창보다 크다(1148x845 대 505x809).
# 첨부가 있는 쪽지는 재 보지 못했다. 목록까지 들어 있는 나쁜 경우를 가정해 둔다.
NOTE_POPUP = screen((11, "Button", "항상 위"), (11, "Button", "닫기"),
                    (13, "Button", "답장"), (13, "Button", "전체 답장"), (13, "Button", "삭제"))
NOTE_POPUP_FILES = screen((11, "Button", "항상 위"), (11, "Button", "닫기"),
                          (12, "List", "첨부파일"), (13, "Button", "답장"))

# 예전 브리티. 다른 컴퓨터에는 남아 있을 수 있으므로 계속 알아봐야 한다.
# 이 컴퓨터에는 없어 재지 못했고, 그때의 판정 규칙이 보던 표식으로 만들었다.
OLD_MAIN = screen((6, "Group", "GNB"), (8, "Button", "대화"),
                  (8, "Button", "쪽지", {"rect": (0, 100, 60, 160)}))
LOGIN = screen((12, "Button", "로그인"))     # 2026-12-17 실측. 딱 12단계라 경계에 걸린다
ALERT = screen((7, "Button", "알림 끄기"), (7, "Button", "항상 위"))
STRANGER = screen((15, "List", "파일"), (17, "ListItem", "자료.hwp"))

C.wake_accessibility = lambda hwnd: None
C.auto = SimpleNamespace(ControlFromHandle=lambda shown: shown)
C.time = SimpleNamespace(sleep=lambda sec: None)


# ---------------------------------------------------------------------------
print("\n1. 이 창이 본창인가")

check("지금 브리티 · 쪽지 화면", C.window_is_app(NEW_NOTES), True)
check("지금 브리티 · 대화 화면 (쪽지 목록이 안 보여도 본창이다)", C.window_is_app(NEW_CHAT), True)
check("지금 브리티 · 단추 이름이 또 바뀌어도 쪽지 탭으로 알아본다", C.window_is_app(RENAMED), True)
check("예전 브리티", C.window_is_app(OLD_MAIN), True)
check("로그인 화면 (로그인하라는 안내를 띄우려면 알아봐야 한다)", C.window_is_app(LOGIN), True)
check("알림 창은 본창이 아니다", C.window_is_app(ALERT), False)
check("열어 둔 쪽지 창은 본창이 아니다", C.window_is_app(NOTE_POPUP), False)
check("첨부 목록이 있는 쪽지 창도 본창이 아니다", C.window_is_app(NOTE_POPUP_FILES), False)
check("아무 목록이나 있다고 본창으로 보지 않는다", C.window_is_app(STRANGER), False)


# ---------------------------------------------------------------------------
print("\n2. 창 후보 모으기 — 최소화해 둔 브리티도 빠뜨리지 않는가")

# 최소화하면 윈도우가 창 크기를 아주 작게(실측 199x34) 알려 준다. 그 성질이
# 시험 대상이므로 여기서는 진짜 창을 만든다. 보이게 하지 않아 화면에는 안 뜬다.
for cls in (C.WIDGET_CLASS, C.RENDER_CLASS):
    wc = win32gui.WNDCLASS()
    wc.lpszClassName = cls
    wc.lpfnWndProc = {}
    win32gui.RegisterClass(wc)


def window(width, height, style=0):
    h = win32gui.CreateWindow(C.WIDGET_CLASS, "Brity Messenger",
                              win32con.WS_OVERLAPPEDWINDOW | style,
                              50, 50, width, height, 0, 0, 0, None)
    win32gui.CreateWindow(C.RENDER_CLASS, "", win32con.WS_CHILD, 0, 0, 10, 10, h, 0, 0, None)
    return h


minimized = window(505, 809, win32con.WS_MINIMIZE)
tooltip = window(150, 60)
C.brity_pids = lambda: {os.getpid()}
cands = {h: area for h, _title, _vis, area in C.brity_windows()}

check("시험용 창이 정말 최소화 상태다", bool(win32gui.IsIconic(minimized)), True)
check("최소화해 둔 본창도 후보에 든다 (넓이는 펼쳤을 때 기준)", cands.get(minimized), 505 * 809)
check("풍선 도움말처럼 작은 창은 거른다", tooltip in cands, False)


# ---------------------------------------------------------------------------
print("\n3. 여러 창 가운데 본창 고르기")

# 메움은 큰 창부터 본다. 쪽지 창이 본창보다 크므로 먼저 걸린다.
C.brity_windows = lambda: [(NOTE_POPUP_FILES, "쪽지", True, 1148 * 845),
                           (NEW_NOTES, "Brity Messenger", True, 505 * 809)]
check("더 큰 쪽지 창이 떠 있어도 본창을 고른다", C.find_app_window() is NEW_NOTES, True)

C.brity_windows = lambda: [(NOTE_POPUP_FILES, "쪽지", True, 1148 * 845),
                           (ALERT, "Brity Messenger", True, 400 * 300)]
check("본창이 없으면 아무 창이나 붙잡지 않는다", C.find_app_window(), None)


# ---------------------------------------------------------------------------
print("\n4. 받은 쪽지함으로 옮겨 가기")


def presses(shown):
    """_ensure_note_tab 이 누른 자리들"""
    col = C.BrityCollector({}, None)
    col.hwnd = shown
    spots = []
    col._click = lambda x, y, **kw: spots.append((x, y)) or True
    col._ensure_note_tab()
    return spots


check("지금 브리티 · 대화 화면이면 '쪽지 메뉴'를 누른다", presses(NEW_CHAT), [(40, 205)])
check("예전 브리티면 '쪽지'를 누른다", presses(OLD_MAIN), [(30, 130)])
check("보낸 쪽지함이면 '받은 쪽지함' 탭만 누른다", presses(NEW_SENT), [(150, 127)])
check("이미 받은 쪽지함이면 아무것도 누르지 않는다", presses(NEW_NOTES), [])


# ---------------------------------------------------------------------------
print("\n" + "=" * 58)
if fails:
    print(f"실패 {len(fails)}건: {', '.join(fails)}")
    sys.exit(1)
print("전부 통과")
