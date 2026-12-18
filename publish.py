"""Publish one queued post to Threads, then drop a short lead line + its link in the first reply.

Queue lives in queue.json. Each run takes the oldest pending item, publishes it,
marks it published, and commits the file back (the workflow does the commit).
"""

import datetime
import json
import os
import pathlib
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://graph.threads.net/v1.0"
# 댓글에 링크만 던지면 광고로 읽힌다. 한 마디 붙이고 링크를 단다.
# 매번 같은 문구면 그것도 봇 티가 나서 발행 순서대로 돌려 쓴다.
REPLY_LINES = (
    "글에 5곳만 썼는데 나머지는 여기 다 있음:",
    "집 근처 어디가 많이 나왔는지는 이걸로 보는 게 빠름:",
    "전국 판매점 1등 횟수 지도에 다 찍어놨음. 가까운 순으로 나옴:",
    "동네 이름 몰라도 켜면 내 위치부터 보여줌:",
)
QUEUE = pathlib.Path(__file__).with_name("queue.json")


def api(path, params):
    body = urllib.parse.urlencode(params).encode()
    req = urllib.request.Request(f"{API}/{path}", data=body, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        # 에러 본문은 한 번만 읽을 수 있다. 호출부에서 읽어 텔레그램으로만 보내면
        # Actions 로그에는 "HTTP Error 400: Bad Request"만 남고 이유가 사라진다.
        raise RuntimeError(f"{path} {e.code}: {e.read().decode(errors='replace')[:400]}") from None


def get(path, params):
    qs = urllib.parse.urlencode(params)
    try:
        with urllib.request.urlopen(f"{API}/{path}?{qs}", timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{path} {e.code}: {e.read().decode(errors='replace')[:400]}") from None


def me(token=None):
    """토큰이 어느 계정에 붙었는지. `python publish.py --check` (토큰 값은 찍지 않는다)"""
    return get("me", {"fields": "id,username", "access_token": token or TOKEN})


def assert_account(expected, token=None):
    """토큰의 계정이 expected가 아니면 발행 전에 멈춘다.

    계정이 둘(gzclab·아최핫)이면 시크릿을 바꿔 넣는 사고가 언젠가 난다. 핫딜·광고 글이
    gzclab에 올라가면 지울 수는 있어도 본 사람은 되돌릴 수 없다 — 그래서 올리기 전에 묻는다.
    """
    got = (me(token) or {}).get("username")
    want = expected.lstrip("@")
    if got != want:
        raise RuntimeError(f"계정 불일치: 토큰은 @{got}, 기대한 계정은 @{want} — 발행 중단")
    return got


def publish(text, reply_to=None, token=None, image_url=None):
    """token을 주면 그 계정으로 올린다(아최핫). 안 주면 모듈 TOKEN = gzclab.
    image_url(공개 https 주소)을 주면 사진 한 장 붙인 글로 올린다(Threads IMAGE)."""
    tok = token or TOKEN
    params = {"media_type": "TEXT", "text": text, "access_token": tok}
    if image_url:
        params.update(media_type="IMAGE", image_url=image_url)
    if reply_to:
        params["reply_to_id"] = reply_to
    container = api("me/threads", params)["id"]
    # 만든 컨테이너가 발행 엔드포인트까지 퍼지기 전에 발행하면 "Media Not Found"(4279009)로 죽는다.
    # 2026-09-25 파주 링크답글, 2026-09-26 화성 본문이 이걸로 날아갔다. 컨테이너 status는
    # 즉시 FINISHED로 나오므로(직접 확인) status 폴링으로는 안 걸러진다 — 기다리고 재시도한다.
    for wait in (5, 20, 40):
        time.sleep(wait)
        try:
            return api("me/threads_publish", {"creation_id": container, "access_token": tok})["id"]
        except RuntimeError as e:
            if "4279009" not in str(e):
                raise
            last = e
    raise last


# 링크 답글은 하루 2개만(2026-11-06 유저 결정). 글마다 같은 주소 링크를 다니 프로필 답글 탭에
# 링크가 5~6개 줄줄이 붙어 광고 계정처럼 보였다. 링크를 누를 이유가 분명한 글만 남긴다:
#   winner-  1등 번호 되짚어보기 → 앱 '놓친 당첨금'으로 바로 이어진다
#   hangul-  한글폭탄 → 플레이스토어 설치 (hangul_promo가 직접 단다)
LINK_REPLY_PREFIXES = ("winner-", "hangul-", "kstock-", "golmok-", "jobapp-", "hjone-")  # site_promo: 2026-11-23 유저 요청(링크는 첫 댓글)


def link_ok(post_key):
    return post_key.startswith(LINK_REPLY_PREFIXES)


def link_reply(post_key, text, reply_to):
    """허용된 글에만 링크 답글을 단다. 단 답글 id, 안 달았으면 None."""
    if not link_ok(post_key):
        return None
    return publish(text, reply_to=reply_to)


def telegram(text):
    if not (os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID")):
        return
    body = urllib.parse.urlencode(
        {"chat_id": os.environ["TELEGRAM_CHAT_ID"], "text": text}
    ).encode()
    url = f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/sendMessage"
    try:
        urllib.request.urlopen(urllib.request.Request(url, data=body), timeout=30).read()
    except Exception as e:  # notification failure must not fail the run
        print(f"telegram failed: {e}", file=sys.stderr)


def current_slot():
    """KST 기준 아침/점심/저녁. 지역 시리즈만 아침에 나가게 해서 같은 포맷 연속을 막는다."""
    hour = (datetime.datetime.now(datetime.timezone.utc).hour + 9) % 24
    return "am" if hour < 10 else "pm" if hour < 16 else "night"


def main():
    # 선택 안전장치: THREADS_USERNAME을 넣어두면 THREADS_TOKEN이 gzclab 것이 아닐 때 멈춘다.
    # 안 넣으면 확인하지 않는다(기존 동작 그대로).
    if os.environ.get("THREADS_USERNAME"):
        assert_account(os.environ["THREADS_USERNAME"])
    queue = json.loads(QUEUE.read_text(encoding="utf-8"))
    # 잡담 글(auto/talk)은 더 내보내지 않는다(2026-11-08 유저 결정). 큐에 남은 재고도 고르지 않는다.
    pending = [p for p in queue if p.get("status") == "pending"
               and not p["id"].startswith(("auto-", "talk-"))]
    if not pending:
        telegram("⚠️ 스레드 큐가 비었습니다. 다음 글이 발행되지 않습니다.")
        return 1

    slot = current_slot()
    # 슬롯 글이 떨어졌을 때 그냥 맨 앞을 집으면 TOP5가 하루 세 번 나간다(큐 앞쪽이 전부
    # TOP5라서). 같은 종류 연속이 제일 빨리 질리게 만드니, 직전 발행과 종류가 다른 걸 집는다.
    # 큐 순서 != 발행 순서(새 글이 앞에 붙는다). 직전 발행은 시각으로만 알 수 있다.
    done = [p for p in queue if p.get("published_at")]
    last = max(done, key=lambda p: p["published_at"])["id"].split("-")[0] if done else None
    post = next(
        (p for p in pending if p.get("slot") == slot),
        next((p for p in pending if p["id"].split("-")[0] != last), pending[0]),
    )
    published_count = sum(1 for p in queue if p.get("status") == "published")
    try:
        post_id = publish(post["text"])
    except Exception as e:
        print(e, file=sys.stderr)
        telegram(f"❌ 스레드 발행 실패\n{post['id']}\n{e}")
        raise

    # 본문 성공을 먼저 기록한다. 답글에서 죽었을 때 pending으로 남기면
    # 다음 실행이 이미 올라간 글을 또 올린다.
    post["status"] = "published"
    post["post_id"] = post_id
    post["published_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    QUEUE.write_text(json.dumps(queue, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if post.get("link") and link_ok(post["id"]):
        lead = post.get("reply") or REPLY_LINES[published_count % len(REPLY_LINES)]
        try:
            publish(f"{lead}\n{post['link']}", reply_to=post_id)
        except Exception as e:
            print(e, file=sys.stderr)
            telegram(f"⚠️ 본문은 올랐는데 링크 답글 실패\n{post['id']}\n{e}")

    left = len(pending) - 1
    msg = f"✅ 스레드 발행됨 ({post['id']})\nhttps://www.threads.net/@gzclab\n남은 큐: {left}개"
    if left <= 3:
        msg += "\n⚠️ 큐 부족 — 다음 세션에서 채울 것"
    telegram(msg)
    return 0


if __name__ == "__main__":
    TOKEN = os.environ.get("THREADS_TOKEN")
    if not TOKEN:
        print("THREADS_TOKEN 미설정 — 발급 전까지 아무것도 하지 않음", file=sys.stderr)
        sys.exit(0)
    if "--check" in sys.argv:
        print(json.dumps(me(), ensure_ascii=False))
        sys.exit(0)
    sys.exit(main())
