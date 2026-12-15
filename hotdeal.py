"""아최핫(핫딜·파트너스) 스레드 계정 발행. 큐 하나에서 한 번에 한 글, 링크는 첫 댓글로.

gzclab과 공유하는 것: publish.api/publish/telegram. 컨테이너 전파 지연 재시도(4279009)와
에러 본문 보존이 거기 다 들어 있어서 다시 만들지 않는다. 계정마다 다른 것만 이 파일에 둔다.

  - 토큰: HOTDEAL_THREADS_TOKEN (gzclab의 THREADS_TOKEN과 완전히 별개)
  - 계정 확인: HOTDEAL_USERNAME. 토큰이 가리키는 계정이 이 이름이 아니면 발행하지 않는다.
  - 광고 표기: 첫 줄에 '광고' + 수수료 문구를 자동으로 넣는다. 그래도 없으면 발행하지 않는다.
  - 제공처 고지문: 링크가 G마켓이면 큐레이터 지정 문장을 본문 끝에 넣는다(NOTICES 표).
  - 파트너스 링크: 본문에 넣지 않고 첫 댓글로 단다(앱 권한에 threads_manage_replies 필요).
  - 중복 방지: 같은 id·같은 본문·같은 링크가 이미 published면 건너뛰고 skipped로 적는다.

둘 중 하나라도 없으면(토큰·계정 이름) 아무 말 없이 건너뛴다 — gzclab만 돌려도 되게.

큐 파일 hotdeal.json은 리스트다. 항목 하나:
  {"id": "hd-2026-12-13-airpods",      겹치지 않는 이름. 중복 발행 판단의 1차 기준
   "at": "2026-12-13T12:07:00+09:00",  이 시각(KST) 이후 첫 실행에서 나간다. 없으면 바로
   "text": "본문...",                   광고 표기는 자동으로 붙으니 안 써도 된다
   "link": "https://link.coupang.com/...",
   "reply": "구매 링크:",               (선택) 첫 댓글 첫 줄. 없으면 기본 문구
   "partner": "toss",                  (선택) toss|gmarket|coupang. 있으면 링크가 생길 때까지 안 나간다
   "taca_id": 56322313,                (토스) 상품 주소 .../t/{숫자}. toss_link.py가 이걸로 link를 채운다
   "opentalk": "오픈톡용 짧은 글",       (선택) 발행 뒤 텔레그램으로 보내 준다. 오픈톡은 사람이 붙여 넣는다
   "status": "pending"}                draft면 손대지 않는다(초안 보관용)

손으로 확인: python hotdeal.py --dry     다음에 나갈 글과 첫 댓글만 보여준다(발행 안 함)
             python hotdeal.py --check   토큰이 어느 계정인지만 확인(발행 안 함)
"""

import datetime
import json
import os
import pathlib
import sys

import publish

KST = datetime.timezone(datetime.timedelta(hours=9))
QUEUE = pathlib.Path(__file__).with_name("hotdeal.json")
LIMIT = 500  # Threads 본문 상한. 넘기면 잘린 채 올라간다
# 표기는 첫 줄에 둔다. "광고"만 있고 대가 얘기가 없으면 표기로 보지 않는다 — 공정위
# 추천·보증 심사지침이 요구하는 건 '경제적 대가를 받았다'는 사실까지다.
# "받을 수 있어요" 같은 조건부는 쓰지 않는다. 실제로 받는 구조이므로 확정형으로 적는다.
DISCLOSURE = "광고 · 링크로 구매 시 수수료를 받아요."
FEE_WORDS = ("수수료", "커미션", "파트너스", "대가")
REPLY_LEAD = "구매 링크:"

# 제공처가 첫 줄 문구를 따로 정해 둔 곳. 없으면 위 DISCLOSURE.
# 토스: 쉐어링크 '대가성 문구 표시하기'의 짧은 문구 그대로(2026-12-15 공식 문서 확인).
DISCLOSURES = {
    "toss": "[광고] 토스쇼핑 쉐어링크 활동으로, 링크 구매 시 수수료를 지급받습니다.",
}
# 링크 주소로 제공처를 알아보는 표. partner를 안 적었을 때만 쓴다.
# 토스 단축 링크는 toss.im/_m/, 원본은 toss.shopping/t/ (공식 문서 예시).
PARTNER_HOSTS = {
    "gmarket": ("gmarket",),
    "toss": ("toss.im/_m/", "toss.shopping"),
    "coupang": ("coupang",),
}

# 제공처가 글 안에 따로 넣으라고 요구하는 고지문. 링크 주소에 키가 들어 있으면 본문 끝에 붙인다.
# 쿠팡 파트너스는 첫 줄 DISCLOSURE로 충분하지만, G마켓 큐레이터는 지정 문장을 요구한다.
# 문구를 고칠 일이 생기면 여기만 고치면 된다 — 본문 생성·중복 비교·발행 전 검사가 전부 이 표를 본다.
NOTICES = {
    # 2026-12-14 유저 확인: 큐레이터가 요구하는 지정 문장 그대로다. 임의로 다듬지 말 것.
    "gmarket": "이 포스팅은 G마켓 큐레이터 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받습니다.",
}


def partner_of(post):
    """이 글의 제공처. partner를 적었으면 그것, 아니면 링크 주소로 알아본다."""
    if post.get("partner"):
        return post["partner"]
    low = (post.get("link") or "").lower()
    return next((k for k, hosts in PARTNER_HOSTS.items() if any(h in low for h in hosts)), "")


def notice_for(link):
    """이 링크에 요구되는 고지문. 요구하는 곳이 아니면 빈 문자열."""
    low = (link or "").lower()
    return next((n for k, n in NOTICES.items() if k in low), "")


def needs_link(post):
    """제휴 글인데 아직 링크가 없다. 링크 없이 나가면 수익이 0이라 기다린다."""
    return bool(post.get("partner")) and not post.get("link")


def has_disclosure(text):
    """첫 줄이 광고 표기인가. '광고'와 대가 언급이 둘 다 있어야 인정한다."""
    first = text.strip().split("\n", 1)[0]
    return "광고" in first and any(w in first for w in FEE_WORDS)


def with_disclosure(text, link=None, partner=""):
    """첫 줄에 광고 표기를, 끝에 제공처 고지문을 붙인다. 이미 있으면 두 번 붙이지 않는다."""
    text = text.strip()
    if not has_disclosure(text):
        text = f"{DISCLOSURES.get(partner, DISCLOSURE)}\n\n{text}"
    notice = notice_for(link)
    if notice and notice not in text:
        text = f"{text}\n\n{notice}"
    return text


def body(text):
    """광고 표기·고지문을 뗀 본문. 중복 비교용 — 발행본과 큐의 원문을 같게 본다."""
    text = text.strip()
    if has_disclosure(text):
        text = text.split("\n", 1)[1] if "\n" in text else ""
    for notice in NOTICES.values():
        text = text.replace(notice, "")
    return text.strip()


def seen(queue, post):
    """이미 나간 글과 같으면 그 글의 id. id가 같거나, 본문·링크 조합이 같으면 중복."""
    key = (body(post.get("text", "")), post.get("link") or "")
    for p in queue:
        if p is post or p.get("status") != "published":
            continue
        if p.get("id") == post.get("id") or (body(p.get("text", "")), p.get("link") or "") == key:
            return p.get("id")
    return None


def due(queue, now):
    """지금 나가야 하는 글 하나. at이 지난 pending 중 at이 가장 이른 것.

    at이 없는 글은 '바로 나가도 되는 글'로 보고 가장 먼저 집는다.
    """
    local = now.astimezone(KST)
    ready = []
    for p in queue:
        if p.get("status") != "pending" or needs_link(p):
            continue
        when = None
        if p.get("at"):
            when = datetime.datetime.fromisoformat(p["at"])
            if when.tzinfo is None:  # 시간대를 안 적었으면 KST로 읽는다
                when = when.replace(tzinfo=KST)
            if when > local:
                continue
        ready.append((when or datetime.datetime.min.replace(tzinfo=KST), p))
    ready.sort(key=lambda t: t[0])
    return ready[0][1] if ready else None


def save(queue):
    QUEUE.write_text(json.dumps(queue, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def run_auto(now, dry=False):
    token = os.environ.get("HOTDEAL_THREADS_TOKEN")
    account = os.environ.get("HOTDEAL_USERNAME")
    if not dry and not (token and account):
        # 계정 이름이 없으면 어느 계정에 올라갈지 확인할 방법이 없다 → 올리지 않는다.
        print("아최핫: HOTDEAL_THREADS_TOKEN/HOTDEAL_USERNAME 없음 — 건너뜀", file=sys.stderr)
        return 0
    if not QUEUE.exists():
        return 0
    queue = json.loads(QUEUE.read_text(encoding="utf-8"))
    if not dry:
        warn_missing_links(queue, now)
    post = due(queue, now)
    if not post:
        return 0

    dup = seen(queue, post)
    if dup:
        post["status"] = "skipped"
        post["skipped_reason"] = f"중복: {dup}"
        save(queue)
        publish.telegram(f"⏭️ 아최핫 중복 글 건너뜀 ({post['id']} = 이미 나간 {dup})")
        return 0

    text = with_disclosure(post["text"], post.get("link"), partner_of(post))
    # 마지막 방어선. DISCLOSURE를 잘못 고쳤거나 본문이 비어 표기가 깨졌으면 여기서 멈춘다.
    if not has_disclosure(text):
        raise RuntimeError(f"광고 표기 없음 — 발행 중단 ({post['id']})")
    # 제공처가 요구하는 고지문도 같은 기준으로 막는다. 빠지면 제휴 자격 문제가 된다.
    notice = notice_for(post.get("link"))
    if notice and notice not in text:
        raise RuntimeError(f"제공처 고지문 없음 — 발행 중단 ({post['id']})")
    if len(text) > LIMIT:
        raise RuntimeError(f"본문 {len(text)}자 — Threads 상한 {LIMIT}자 초과 ({post['id']})")

    if dry:
        print(f"== {post['id']}  {len(text)}자\n{text}\n"
              f"-- 첫 댓글\n{post.get('reply') or REPLY_LEAD}\n{post.get('link') or '(링크 없음)'}")
        return 0

    # 올리기 전에 토큰이 아최핫인지 묻는다. gzclab 토큰이 들어와 있으면 여기서 멈춘다.
    publish.assert_account(account, token)
    try:
        pid = publish.publish(text, token=token)
    except Exception as e:
        print(e, file=sys.stderr)
        publish.telegram(f"❌ 아최핫 발행 실패\n{post['id']}\n{e}")
        raise

    # 본문 성공을 먼저 적는다. 댓글에서 죽었을 때 pending으로 남기면 다음 실행이 또 올린다.
    post["status"] = "published"
    post["text"] = text
    post["post_id"] = pid
    post["published_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    save(queue)

    if post.get("link"):
        lead = post.get("reply") or REPLY_LEAD
        try:
            publish.publish(f"{lead}\n{post['link']}", reply_to=pid, token=token)
        except Exception as e:
            print(e, file=sys.stderr)
            publish.telegram(f"⚠️ 아최핫 본문은 올랐는데 링크 댓글 실패\n{post['id']}\n{e}\n"
                             f"(앱 권한 threads_manage_replies 확인)")

    left = sum(1 for p in queue if p.get("status") == "pending")
    publish.telegram(f"🛒 아최핫 발행됨 ({post['id']})\n남은 큐: {left}개")
    if post.get("opentalk"):
        publish.telegram(opentalk_message(post))
    return 0


def opentalk_message(post):
    """오픈톡에 그대로 붙여 넣을 글. 카카오 오픈톡은 공식 자동 게시 방법이 없어 사람이 붙인다."""
    first = DISCLOSURES.get(partner_of(post), DISCLOSURE)
    lines = [first, "", post["opentalk"].strip()]
    if post.get("link"):
        lines += ["", post["link"]]
    return "💬 오픈톡에 붙여 넣기 (아래 전부 복사)\n\n" + "\n".join(lines)


def warn_missing_links(queue, now):
    """시각이 지났는데 링크가 없어 못 나가는 글을 한 번만 알린다."""
    local = now.astimezone(KST)
    changed = False
    for p in queue:
        if p.get("status") != "pending" or not needs_link(p) or p.get("link_alerted"):
            continue
        if p.get("at"):
            when = datetime.datetime.fromisoformat(p["at"])
            if when.tzinfo is None:
                when = when.replace(tzinfo=KST)
            if when > local:
                continue
        p["link_alerted"] = True
        changed = True
        publish.telegram(f"⏸️ 아최핫 링크 없어 대기 중 ({p['id']}, {p.get('partner')})\n"
                         f"링크가 채워지면 다음 실행에서 나가요.")
    if changed:
        save(queue)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if "--check" in sys.argv:
        tok = os.environ.get("HOTDEAL_THREADS_TOKEN")
        if not tok:
            print("HOTDEAL_THREADS_TOKEN 없음", file=sys.stderr)
            sys.exit(1)
        print(json.dumps(publish.me(tok), ensure_ascii=False))
        sys.exit(0)
    sys.exit(run_auto(datetime.datetime.now(datetime.timezone.utc), dry="--dry" in sys.argv))
