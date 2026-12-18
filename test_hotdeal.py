"""Self-check: run `python test_hotdeal.py`. 네트워크 없음, 프레임워크 없음."""

import datetime
import json
import os
import pathlib
import tempfile

import hotdeal
import publish

KST = hotdeal.KST
NOW = datetime.datetime(2026, 12, 13, 4, 0, tzinfo=datetime.timezone.utc)  # KST 13:00, 12시 슬롯 열림
TOSS = hotdeal.DISCLOSURES["toss"]
GM = hotdeal.NOTICES["gmarket"]

os.environ["HOTDEAL_THREADS_TOKEN"] = "fake-hotdeal"
os.environ["HOTDEAL_USERNAME"] = "achoehot"


def run_once(items, account="achoehot", dry=False, now=NOW):
    tmp = pathlib.Path(tempfile.mkdtemp()) / "hotdeal.json"
    tmp.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    hotdeal.QUEUE = tmp

    calls = []
    publish.me = lambda token=None: {"username": account, "id": "1"}
    publish.publish = lambda text, reply_to=None, token=None, image_url=None: (
        calls.append((text, reply_to, token) + ((image_url,) if image_url else ())) or "pid-1")
    publish.telegram = lambda text: calls.append(("telegram", text, None))

    code = hotdeal.run_auto(now, dry=dry)
    return code, calls, json.loads(tmp.read_text(encoding="utf-8"))


def posts(calls):
    return [c for c in calls if c[0] != "telegram"]


def tg(calls):
    return [c[1] for c in calls if c[0] == "telegram"]


def deal(id_, **kw):
    d = {"id": id_, "status": "pending", "partner": "toss", "hook": "아… 어제 정가로 샀는데요",
         "name": "바세린 립밤 3개", "usual": 9900, "price": 5900, "link": "https://toss.im/_m/" + id_}
    d.update(kw)
    return d


# 지비님 틀: 후킹 / 상품 평소가 → 할인가 (할인율) / ⏰ 마감 / 👉 링크 / (빈 줄) / 맨 아래 고지문. 사진 1장
code, calls, q = run_once([deal("v", deadline="2026-12-14T00:00:00+09:00", image="https://static.toss.im/x.jpg")])
want = ("아… 어제 정가로 샀는데요\n바세린 립밤 3개 평소 9,900원 → 5,900원 (40% 할인)\n"
        "⏰ 오늘 밤 12시까지\n👉 https://toss.im/_m/v\n\n" + TOSS)
assert posts(calls)[0][0] == want, posts(calls)[0][0]
assert posts(calls)[0][2] == "fake-hotdeal"                       # gzclab 토큰이 아니다
assert posts(calls)[0][3] == "https://static.toss.im/x.jpg"       # 사진 1장
assert len(posts(calls)) == 1                                     # 링크 댓글 없음, 한 번에 한 글
assert q[0]["status"] == "published" and q[0]["post_id"] == "pid-1", q
# 오픈톡 텔레그램: 안내 한 통 + 같은 틀 본문 한 통
i = next(n for n, t in enumerate(tg(calls)) if t.startswith("💬 오픈톡에 붙여 넣기"))
assert tg(calls)[i + 1] == want, tg(calls)
assert TOSS == "토스쇼핑 쉐어링크를 통해 수수료를 받습니다."
assert hotdeal.has_disclosure(want)
# 마감을 모르면 줄이 빠진다
code, calls, _ = run_once([deal("n")])
assert "⏰" not in posts(calls)[0][0], posts(calls)
# opentalk false면 오픈톡 문구를 안 보낸다
code, calls, _ = run_once([deal("o", opentalk=False)])
assert not any("오픈톡" in t for t in tg(calls)), calls

# 고지문은 확정형이다. 조건부("받을 수 있") 금지
for d in (hotdeal.DISCLOSURE, TOSS, GM):
    assert "받을 수 있" not in d, d

# G마켓 링크면 맨 아래가 큐레이터 지정 문장이다. 쿠팡에는 안 들어간다
code, calls, _ = run_once([deal("g", partner="gmarket", link="https://link.gmarket.co.kr/abc")])
assert posts(calls)[0][0].endswith("\n\n" + GM), posts(calls)
code, calls, _ = run_once([deal("c", partner="", link="https://link.coupang.com/abc")])
assert GM not in posts(calls)[0][0] and posts(calls)[0][0].endswith(hotdeal.DISCLOSURE), posts(calls)
assert hotdeal.notice_for("https://ITEM.Gmarket.co.kr/x") == GM
assert hotdeal.notice_for(None) == ""
assert hotdeal.partner_of({"link": "https://toss.im/_m/abc"}) == "toss"

# 고지문 표를 잘못 고쳐 맨 아래 줄이 고지문이 아니게 되면 발행하지 않는다
orig = dict(hotdeal.DISCLOSURES)
hotdeal.DISCLOSURES["toss"] = "협찬 아님"
try:
    run_once([deal("bad-disc")])
    raise AssertionError("고지문 없이 발행되면 안 된다")
except RuntimeError as e:
    assert "고지문 없음" in str(e), e
hotdeal.DISCLOSURES.update(orig)

# 토큰이 다른 계정(gzclab)이면 멈춘다
try:
    run_once([deal("acct")], account="gzclab")
    raise AssertionError("계정이 달라도 발행되면 안 된다")
except RuntimeError as e:
    assert "계정 불일치" in str(e), e

# 필드가 빠졌거나 할인이 아니면 그 글만 건너뛰고(텔레그램 알림) 다음 글이 나간다
code, calls, q = run_once([deal("miss", hook=""), deal("same", usual=5900), deal("ok")])
assert [p["status"] for p in q] == ["skipped", "skipped", "published"], q
assert "필드 없음: hook" in q[0]["skipped_reason"] and "할인 아님" in q[1]["skipped_reason"], q
assert sum("건너뜀" in t for t in tg(calls)) == 2, calls
# hook이 두 줄이면 안 된다
assert hotdeal.problem(deal("x", hook="한 줄\n두 줄")) == "hook은 한 줄이어야 함"

# 안 써본 물건에 1인칭 체험담 후킹 금지. 정말 써 봤으면 tried: true
assert "체험담" in hotdeal.problem(deal("x", hook="저도 써봤는데 진짜 좋아요"))
assert "체험담" in hotdeal.problem(deal("x", hook="애한테 먹여 봤더니 잘 먹네요"))
assert hotdeal.problem(deal("x", hook="저도 써봤는데 진짜 좋아요", tried=True)) == ""
assert hotdeal.problem(deal("x", hook="이 가격 실화인가요?")) == ""

# 첫 줄 반복 금지: 최근 글과 같은 첫 줄이면(띄어쓰기·문장부호 달라도) 막는다
old = deal("old", status="published", published_at="2026-12-12T03:00:00+00:00", link="https://toss.im/_m/1")
code, calls, q = run_once([old, deal("new", hook="아, 어제 정가로 샀는데요!!", link="https://toss.im/_m/2")])
assert posts(calls) == [] and q[1]["status"] == "skipped" and "첫 줄" in q[1]["skipped_reason"], q

# 중복: 같은 링크·같은 가격 / 같은 id는 안 나간다. 가격이 바뀌면 같은 링크라도 나간다
code, calls, q = run_once([dict(old, hook="다른 후킹"), deal("dup", link="https://toss.im/_m/1")])
assert posts(calls) == [] and "이미 나간" in q[1]["skipped_reason"], q
code, calls, q = run_once([dict(old, hook="다른 후킹"), deal("cheaper", link="https://toss.im/_m/1", price=4900)])
assert len(posts(calls)) == 1, calls
code, calls, q = run_once([dict(old, hook="다른 후킹"), deal("old", hook="또 다른")])
assert posts(calls) == [] and q[1]["status"] == "skipped", q

# 발행 시간: 12:00·21:00(KST)부터 3시간 안에서만, 슬롯마다 한 글
for hh, ok in ((11, False), (12, True), (14, True), (15, False), (20, False), (21, True), (23, True)):
    t = datetime.datetime(2026, 12, 13, hh, 30, tzinfo=KST)
    _, calls, _ = run_once([deal("t")], now=t)
    assert bool(posts(calls)) == ok, (hh, calls)
_, calls, _ = run_once([deal("t")], now=datetime.datetime(2026, 12, 14, 0, 30, tzinfo=KST))   # 21시+3h30m
assert not posts(calls)
# 같은 슬롯에 이미 한 글 나갔으면 다음 글은 기다린다. 앞 슬롯에 나간 건 상관없다
done = deal("done", status="published", hook="x", link="https://toss.im/_m/d",
            published_at="2026-12-13T03:05:00+00:00")   # KST 12:05
_, calls, q = run_once([done, deal("wait")])
assert not posts(calls) and q[1]["status"] == "pending", q
_, calls, _ = run_once([dict(done, published_at="2026-12-12T12:05:00+00:00"), deal("go")])   # 어제 21시 슬롯
assert posts(calls), calls

# 섞기: 딜 3개 나간 뒤엔 링크 없는 일상 글이 먼저. 그 전엔 딜
def pub(i, kind="deal"):
    p = deal(f"p{i}", status="published", hook=f"후킹{i}", link=f"https://toss.im/_m/p{i}",
             published_at=f"2026-12-1{i}T03:00:00+00:00")
    if kind == "daily":
        p = {"id": f"p{i}", "type": "daily", "status": "published", "text": f"일상{i}",
             "published_at": f"2026-12-1{i}T03:00:00+00:00"}
    return p
daily = {"id": "d1", "type": "daily", "status": "pending", "text": "애들 재우고 이제 앉았어요. 다들 몇 시에 자요?"}
_, calls, q = run_once([pub(0, "daily"), pub(1), pub(2), deal("next"), daily])
assert "바세린" in posts(calls)[0][0], calls               # 딜 2개 뒤 → 딜
_, calls, q = run_once([pub(0), pub(1), pub(2), deal("next"), daily])
assert posts(calls)[0][0] == daily["text"], calls          # 딜 3개 뒤 → 일상
assert not any("오픈톡" in t for t in tg(calls)), calls     # 일상 글은 오픈톡에 안 보냄
_, calls, _ = run_once([daily])
assert posts(calls)[0][0] == daily["text"], calls          # 딜이 없으면 일상 글이라도
# 일상 글에 링크가 있으면 안 나간다
_, calls, q = run_once([dict(daily, text="여기 보세요 https://x")])
assert not posts(calls) and "링크" in q[0]["skipped_reason"], q

# 제휴 글인데 링크가 아직 없으면 나가지 않고 텔레그램으로 한 번만 알린다. 뒤의 준비된 글은 나간다
items = [deal("nolink", link="", taca_id=1, at="2026-12-13T09:00:00+09:00")]
_, calls, q = run_once(items)
assert not posts(calls) and any("링크 없어 대기" in t for t in tg(calls)), calls
assert q[0]["status"] == "pending" and q[0]["link_alerted"] is True, q
_, calls, q = run_once(q)
assert calls == [], calls
_, calls, _ = run_once(items + [deal("ready")])
assert "toss.im/_m/ready" in posts(calls)[0][0], calls

# 마감: 줄 표현, 지난 딜은 skipped
def dl(v): return hotdeal.deadline_line({"deadline": v}, NOW)
assert dl("2026-12-14T00:00:00+09:00") == "⏰ 오늘 밤 12시까지"
assert dl("2026-12-13T18:00:00+09:00") == "⏰ 오늘 저녁 6시까지"
assert dl("2026-12-14T10:00:00+09:00") == "⏰ 내일 오전 10시까지"
assert dl("2026-12-17T10:30:00+09:00") == "⏰ 12/17(목) 오전 10시 30분까지"
assert dl("2026-12-17T22:00:00") == "⏰ 12/17(목) 밤 10시까지"   # 시간대 없으면 KST
_, calls, q = run_once([deal("gone", deadline="2026-12-13T09:00:00+09:00")])
assert not posts(calls) and q[0]["skipped_reason"] == "마감 지남", q

# at 전이면 안 나가고, draft는 건드리지 않는다. at이 이른 것부터
_, calls, q = run_once([deal("later", at="2026-12-13T23:00:00+09:00"), deal("dr", status="draft")])
assert not posts(calls) and q[0]["status"] == "pending" and q[1]["status"] == "draft", q
_, calls, q = run_once([deal("b", at="2026-12-13T11:00:00+09:00", hook="둘째"),
                        deal("a", at="2026-12-13T09:00:00+09:00", hook="첫째")])
assert posts(calls)[0][0].startswith("첫째"), calls

# 딜 글이 길어 고지문이 더보기에 가릴 수 있으면 안 나간다(이름에 줄바꿈이 들어가도 한 줄로 편다)
assert "\n" not in hotdeal.price_line(deal("x", name="긴\n이름"))
assert len(hotdeal.build(deal("x"), NOW).split("\n")) <= hotdeal.DEAL_MAX_LINES + 1

# --dry: 아무것도 올리지 않고 큐도 그대로
_, calls, q = run_once([deal("dry")], dry=True)
assert calls == [] and q[0]["status"] == "pending", calls

# 저장소의 hotdeal.json(예시)은 발행 대상이 아니다
real = json.loads(pathlib.Path(__file__).with_name("hotdeal.json").read_text(encoding="utf-8"))
assert hotdeal.pick(real, NOW) is None, "예시 글이 발행 대상이 되면 안 된다"
for p in real:
    if p.get("type", "deal") == "deal":
        assert hotdeal.problem(dict(p, link="https://toss.im/_m/x")) == "", p

print("ok")
