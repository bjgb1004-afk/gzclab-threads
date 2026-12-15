"""Self-check: run `python test_hotdeal.py`. 네트워크 없음, 프레임워크 없음."""

import datetime
import json
import os
import pathlib
import tempfile

import hotdeal
import publish

KST = hotdeal.KST
NOW = datetime.datetime(2026, 12, 13, 4, 0, tzinfo=datetime.timezone.utc)  # KST 13:00

os.environ["HOTDEAL_THREADS_TOKEN"] = "fake-hotdeal"
os.environ["HOTDEAL_USERNAME"] = "achoehot"


def run_once(items, account="achoehot", dry=False):
    tmp = pathlib.Path(tempfile.mkdtemp()) / "hotdeal.json"
    tmp.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    hotdeal.QUEUE = tmp

    calls = []
    publish.me = lambda token=None: {"username": account, "id": "1"}
    publish.publish = lambda text, reply_to=None, token=None, image_url=None: (
        calls.append((text, reply_to, token) + ((image_url,) if image_url else ())) or "pid-1")
    publish.telegram = lambda text: calls.append(("telegram", text, None))

    code = hotdeal.run_auto(NOW, dry=dry)
    return code, calls, json.loads(tmp.read_text(encoding="utf-8"))


# 맨 위 광고 표기, 그 아래 본문, 링크는 본문 안(댓글 아님)
code, calls, q = run_once([{"id": "hd-1", "status": "pending", "text": "에어팟 최저가 129,000원\n상세 설명",
                           "link": "https://x"}])
assert code == 0, code
body, reply_to, tok = calls[0]
assert body == f"{hotdeal.DISCLOSURE}\n\n에어팟 최저가 129,000원\n상세 설명\nhttps://x", body
assert tok == "fake-hotdeal", tok                                   # gzclab 토큰이 아니다
assert [c for c in calls[1:] if c[0] != "telegram"] == [], calls    # 링크 댓글 없음
# link_in=reply면 예전처럼 첫 댓글
code, calls, q = run_once([{"id": "hd-1r", "status": "pending", "text": "에어팟", "link": "https://x",
                           "link_in": "reply"}])
assert "https://x" not in calls[0][0], calls[0][0]
assert calls[1][:2] == (f"{hotdeal.REPLY_LEAD}\nhttps://x", "pid-1"), calls
assert q[0]["status"] == "published" and q[0]["post_id"] == "pid-1", q

# 광고 표기는 확정형이다. "받을 수 있" 같은 조건부가 들어가면 안 된다
assert "받을 수 있" not in hotdeal.DISCLOSURE, hotdeal.DISCLOSURE

# G마켓 링크면 맨 위가 큐레이터 지정 문장이다(일반 문구 대신). 쿠팡 링크에는 안 들어간다
GM = hotdeal.NOTICES["gmarket"]
code, calls, q = run_once([{"id": "hd-gm", "status": "pending", "text": "G마켓 특가",
                           "link": "https://link.gmarket.co.kr/abc"}])
assert calls[0][0] == f"{GM}\n\nG마켓 특가\nhttps://link.gmarket.co.kr/abc", calls[0][0]
code, calls, _ = run_once([{"id": "hd-cp", "status": "pending", "text": "쿠팡 특가",
                            "link": "https://link.coupang.com/abc"}])
assert GM not in calls[0][0], calls[0][0]

# 고지문을 직접 써둔 글에 두 번 붙이지 않는다
code, calls, _ = run_once([{"id": "hd-gm2", "status": "pending", "text": f"G마켓 특가\n\n{GM}",
                            "link": "https://link.gmarket.co.kr/abc"}])
assert calls[0][0].count(GM) == 1, calls[0][0]

# 어느 주소를 G마켓으로 볼지. 대소문자·주소 모양이 달라도 같게 본다
assert hotdeal.notice_for("https://ITEM.Gmarket.co.kr/x") == GM
assert hotdeal.notice_for("https://link.coupang.com/x") == ""
assert hotdeal.notice_for(None) == ""

# 중복 비교는 고지문을 뗀 본문으로 한다 — 발행본(고지문 붙음)과 큐 원문(없음)이 같아야 한다
code, calls, q = run_once([
    {"id": "hd-gm-old", "status": "published", "text": f"{hotdeal.DISCLOSURE}\n\nG마켓 특가\n\n{GM}",
     "link": "https://link.gmarket.co.kr/abc"},
    {"id": "hd-gm-new", "status": "pending", "text": "G마켓 특가", "link": "https://link.gmarket.co.kr/abc"},
])
assert [c for c in calls if c[0] != "telegram"] == [], calls
assert q[1]["status"] == "skipped", q

# 글에 이미 표기를 직접 썼으면 두 번 붙이지 않는다
code, calls, _ = run_once([{"id": "hd-2", "status": "pending",
                            "text": "광고 · 수수료를 받습니다\n\n본문"}])
assert calls[0][0].count("광고") == 1, calls[0][0]

# 표기가 깨지면(표기 문구를 잘못 고친 경우) 발행하지 않는다
orig = hotdeal.DISCLOSURE
hotdeal.DISCLOSURE = "협찬 아님"
try:
    run_once([{"id": "hd-3", "status": "pending", "text": "본문"}])
    raise AssertionError("광고 표기 없이 발행되면 안 된다")
except RuntimeError as e:
    assert "광고 표기 없음" in str(e), e
hotdeal.DISCLOSURE = orig

# 토큰이 다른 계정(gzclab)이면 멈춘다 — 핫딜 글이 gzclab에 올라가지 않게
try:
    run_once([{"id": "hd-4", "status": "pending", "text": "본문"}], account="gzclab")
    raise AssertionError("계정이 달라도 발행되면 안 된다")
except RuntimeError as e:
    assert "계정 불일치" in str(e), e

# 중복: 같은 본문·링크가 이미 published면 올리지 않고 skipped로 적는다
code, calls, q = run_once([
    {"id": "hd-old", "status": "published", "text": f"{hotdeal.DISCLOSURE}\n\n에어팟", "link": "https://x"},
    {"id": "hd-new", "status": "pending", "text": "에어팟", "link": "https://x"},
])
assert [c for c in calls if c[0] != "telegram"] == [], calls
assert q[1]["status"] == "skipped" and "중복" in q[1]["skipped_reason"], q

# 중복: id가 같으면 본문이 달라도 올리지 않는다
code, calls, q = run_once([
    {"id": "hd-same", "status": "published", "text": "먼저 나간 글"},
    {"id": "hd-same", "status": "pending", "text": "다른 본문"},
])
assert q[1]["status"] == "skipped", q

# 발행 시각 전이면 아무것도 하지 않는다. draft도 건드리지 않는다
code, calls, q = run_once([
    {"id": "hd-later", "status": "pending", "at": "2026-12-13T23:00:00+09:00", "text": "나중"},
    {"id": "hd-draft", "status": "draft", "text": "초안"},
])
assert [c for c in calls if c[0] != "telegram"] == [], calls
assert q[0]["status"] == "pending" and q[1]["status"] == "draft", q

# 시각이 지난 글 중 at이 가장 이른 것부터. 한 번에 한 글만
code, calls, q = run_once([
    {"id": "hd-b", "status": "pending", "at": "2026-12-13T11:00:00+09:00", "text": "두번째"},
    {"id": "hd-a", "status": "pending", "at": "2026-12-13T09:00:00+09:00", "text": "첫번째"},
])
assert "첫번째" in calls[0][0], calls
assert q[0]["status"] == "pending", q

# --dry: 토큰이 있어도 아무것도 올리지 않는다
code, calls, q = run_once([{"id": "hd-d", "status": "pending", "text": "본문", "link": "https://x"}], dry=True)
assert [c for c in calls if c[0] != "telegram"] == [], calls
assert q[0]["status"] == "pending", q

# 저장소에 들어 있는 hotdeal.json은 그대로 두면 아무것도 발행하지 않는다(전부 draft)
real = json.loads(pathlib.Path(__file__).with_name("hotdeal.json").read_text(encoding="utf-8"))
assert hotdeal.due(real, NOW) is None, "예시 글이 발행 대상이 되면 안 된다"

# 토스 글은 첫 줄이 토스 지정 짧은 문구다
TOSS = hotdeal.DISCLOSURES["toss"]
code, calls, q = run_once([{"id": "hd-toss", "status": "pending", "partner": "toss",
                            "text": "물티슈 특가", "link": "https://toss.im/_m/abc"}])
assert calls[0][0] == f"{TOSS}\n\n물티슈 특가\nhttps://toss.im/_m/abc", calls[0][0]
assert TOSS == "토스쇼핑 쉐어링크를 통해 수수료를 받습니다."
assert hotdeal.has_disclosure(TOSS)
# 링크 주소만으로도 토스로 알아본다
assert hotdeal.partner_of({"link": "https://toss.im/_m/abc"}) == "toss"

# 제휴 글인데 링크가 아직 없으면 시각이 지나도 나가지 않고, 텔레그램으로 한 번만 알린다
items = [{"id": "hd-nolink", "status": "pending", "partner": "toss", "taca_id": 1,
          "at": "2026-12-13T09:00:00+09:00", "text": "링크 기다림"}]
code, calls, q = run_once(items)
assert [c for c in calls if c[0] != "telegram"] == [], calls
assert any("링크 없어 대기" in c[1] for c in calls if c[0] == "telegram"), calls
assert q[0]["status"] == "pending" and q[0]["link_alerted"] is True, q
code, calls, q = run_once(q)
assert calls == [], calls   # 두 번째부터는 조용히 기다린다
# 링크 없는 글이 앞에 있어도 뒤의 준비된 글은 나간다
code, calls, q = run_once(items + [{"id": "hd-ready", "status": "pending", "text": "준비됨",
                                    "at": "2026-12-13T10:00:00+09:00", "link": "https://x"}])
posts = [c for c in calls if c[0] != "telegram"]
assert "준비됨" in posts[0][0], calls

# 발행되면 오픈톡에 붙여 넣을 글이 텔레그램으로 온다: 안내 한 통 + 복사용 본문 한 통
code, calls, q = run_once([{"id": "hd-ot", "status": "pending", "partner": "toss",
                            "text": "본문", "opentalk": "기저귀 특가 떴어요", "link": "https://toss.im/_m/z"}])
tg = [c[1] for c in calls if c[0] == "telegram"]
i = next(n for n, t in enumerate(tg) if t.startswith("💬 오픈톡에 붙여 넣기"))
assert tg[i + 1] == f"{TOSS}\n\n기저귀 특가 떴어요\nhttps://toss.im/_m/z", tg
# opentalk를 안 적어도 스레드 본문으로 보낸다(가격 줄 포함). false면 안 보낸다
code, calls, q = run_once([{"id": "hd-ot2", "status": "pending", "partner": "toss", "usual": 10000, "price": 7000,
                            "text": "기저귀 또 사야죠?\n○○ 기저귀\n어디서 사세요?", "link": "https://toss.im/_m/y"}])
tg = [c[1] for c in calls if c[0] == "telegram"]
assert tg[-1] == (f"{TOSS}\n\n기저귀 또 사야죠?\n○○ 기저귀\n10,000원 → 7,000원 (30% 할인)\n"
                  "https://toss.im/_m/y\n\n어디서 사세요?"), tg
code, calls, q = run_once([{"id": "hd-ot3", "status": "pending", "text": "x", "link": "https://x", "opentalk": False}])
assert not any("오픈톡" in c[1] for c in calls if c[0] == "telegram"), calls

print("ok")

# 예전 방식(첫 줄 고지문)으로 나간 글과도 중복으로 알아본다
assert hotdeal.body(f"{hotdeal.DISCLOSURE}\n\n에어팟\n상세") == hotdeal.body("에어팟\n\n상세")
# 고지문이 3줄째 아래로 밀려 있으면 표기로 치지 않는다('더 보기'에 가려질 수 있음)
assert not hotdeal.has_disclosure(f"후킹\n둘째 줄\n{hotdeal.DISCLOSURE}")
assert hotdeal.has_disclosure(f"{GM}\n\n후킹")
# 오픈톡 글도 같은 틀(링크는 첫 댓글 설정이어도 오픈톡에선 본문 안)
m = hotdeal.opentalk_text({"partner": "toss", "text": "x", "opentalk": "물티슈 50% 할인\n오늘만",
                           "link": "https://toss.im/_m/a", "link_in": "reply"})
assert m == f"{TOSS}\n\n물티슈 50% 할인\n오늘만\nhttps://toss.im/_m/a", m
# 지비님 틀: 고지문 / 후킹 / 상품·가격 / 링크 / 질문. 사진이 있으면 같이 올라간다
code, calls, q = run_once([{"id": "hd-full", "status": "pending", "partner": "toss",
    "text": "애 키우면 물티슈 한 달에 몇 박스 쓰세요?\n\n○○ 물티슈 100매 20팩\n19,900원 (평소 27,000원)\n\n다들 어디서 사세요?",
    "link": "https://toss.im/_m/abc", "image": "https://static.toss.im/x.jpg"}])
assert calls[0][0] == (TOSS + "\n\n애 키우면 물티슈 한 달에 몇 박스 쓰세요?"
    "\n\n○○ 물티슈 100매 20팩\n19,900원 (평소 27,000원)\nhttps://toss.im/_m/abc\n\n다들 어디서 사세요?"), calls[0][0]
assert calls[0][3] == "https://static.toss.im/x.jpg", calls[0]
# {link} 자리 지정
assert hotdeal.place_link("a\n{link}\nb", "L") == "a\nL\nb"
# 링크가 본문에 들어간 발행본과 원문도 중복으로 알아본다
assert hotdeal.body(calls[0][0]) == hotdeal.body(q[0]["text"]), (hotdeal.body(calls[0][0]),)
# 가격 줄: 평소가 → 할인가 (할인율). 할인율은 평소가 기준, 반올림
code, calls, q = run_once([{"id": "hd-price", "status": "pending", "partner": "toss",
    "text": "물티슈 또 떨어졌죠?\n○○ 물티슈 100매 20팩\n어디서 사세요?",
    "usual": 27000, "price": 19900, "link": "https://toss.im/_m/p"}])
assert calls[0][0] == (TOSS + "\n\n물티슈 또 떨어졌죠?\n○○ 물티슈 100매 20팩\n"
    "27,000원 → 19,900원 (26% 할인)\nhttps://toss.im/_m/p\n\n어디서 사세요?"), calls[0][0]
assert hotdeal.body(calls[0][0]) == hotdeal.body(q[0]["text"])
# 평소가가 할인가보다 싸면(잘못 적음) 발행하지 않는다
try:
    run_once([{"id": "hd-bad", "status": "pending", "text": "x", "usual": 1000, "price": 1000}])
    raise AssertionError("할인 아닌 글이 나가면 안 된다")
except RuntimeError as e:
    assert "할인 아님" in str(e), e
# 마감 줄: 가격 줄 바로 아래. NOW = 2026-12-13 낮(KST) 기준
import datetime as _dt
def dl(v): return hotdeal.deadline_line({"deadline": v}, NOW)
assert dl("2026-12-14T00:00:00+09:00") == "⏰ 오늘 밤 12시까지", dl("2026-12-14T00:00:00+09:00")
assert dl("2026-12-13T18:00:00+09:00") == "⏰ 오늘 저녁 6시까지"
assert dl("2026-12-14T10:00:00+09:00") == "⏰ 내일 오전 10시까지"
assert dl("2026-12-17T10:30:00+09:00") == "⏰ 12/17(목) 오전 10시 30분까지", dl("2026-12-17T10:30:00+09:00")
assert dl("2026-12-17T22:00:00") == "⏰ 12/17(목) 밤 10시까지"   # 시간대 없으면 KST
assert hotdeal.deadline_line({}, NOW) == ""
code, calls, q = run_once([{"id": "hd-dl", "status": "pending", "partner": "toss", "usual": 10000, "price": 7000,
    "deadline": "2026-12-14T00:00:00+09:00", "text": "기저귀 또 사야죠?\n○○ 기저귀\n어디서 사세요?",
    "link": "https://toss.im/_m/d"}])
want = (f"{TOSS}\n\n기저귀 또 사야죠?\n○○ 기저귀\n10,000원 → 7,000원 (30% 할인)\n⏰ 오늘 밤 12시까지\n"
        "https://toss.im/_m/d\n\n어디서 사세요?")
assert calls[0][0] == want, calls[0][0]
assert [c[1] for c in calls if c[0] == "telegram"][-1] == want          # 오픈톡 글에도 같은 줄
assert hotdeal.body(calls[0][0]) == hotdeal.body(q[0]["text"])
# 마감이 지났으면 올리지 않고 skipped
code, calls, q = run_once([{"id": "hd-old-dl", "status": "pending", "text": "x", "link": "https://x",
                            "deadline": "2026-12-13T09:00:00+09:00"}])
assert [c for c in calls if c[0] != "telegram"] == [], calls
assert q[0]["status"] == "skipped" and q[0]["skipped_reason"] == "마감 지남", q
assert any("마감 지난" in c[1] for c in calls if c[0] == "telegram"), calls
print("test_hotdeal 추가 검사 통과")
