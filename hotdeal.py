"""아최핫(핫딜·파트너스) 스레드 계정 발행. 큐 하나에서 한 번에 한 글, 링크는 첫 댓글로.

gzclab과 공유하는 것: publish.api/publish/telegram. 컨테이너 전파 지연 재시도(4279009)와
에러 본문 보존이 거기 다 들어 있어서 다시 만들지 않는다. 계정마다 다른 것만 이 파일에 둔다.

  - 토큰: HOTDEAL_THREADS_TOKEN (gzclab의 THREADS_TOKEN과 완전히 별개)
  - 계정 확인: HOTDEAL_USERNAME. 토큰이 가리키는 계정이 이 이름이 아니면 발행하지 않는다.
  - 글 틀(지비님, 2026-12-15): 고지문 한 줄 / 빈 줄 / 대화형 후킹(질문·공감) / 상품·가격 /
    링크 / 빈 줄 / 댓글 유도 질문. 500자 안. 보도자료식 스펙 나열 금지.
  - 고지문: 토스는 "토스쇼핑 쉐어링크를 통해 수수료를 받습니다."(지비님 문구, '[광고]' 없이),
    G마켓은 큐레이터 지정 문장, 나머지는 DISCLOSURE. 맨 위(1·2줄째)에 없으면 발행하지 않는다.
    토스 가이드는 정해진 문장을 강제하지 않고 '링크 구매 시 수수료' 사실만 바로 보이면 된다.
  - 링크: 본문 안에 넣는다. text에 {link}가 있으면 그 자리, 없으면 마지막 줄이 질문(?)일 때
    그 바로 위, 아니면 맨 끝. 예전처럼 첫 댓글로 달려면 "link_in": "reply".
  - 사진: "image"에 공개 https 사진 주소가 있으면 사진 한 장 붙인 글로 올린다.
  - 가격 줄: "usual"(평소 실제 판매가)과 "price"(할인가)를 숫자로 주면 "27,000원 → 19,900원 (26% 할인)"
    줄을 만든다. 할인율은 정가가 아니라 평소가 기준. {price} 자리가 있으면 거기, 없으면 링크처럼
    마지막 질문 줄 바로 위. "4천원 싸다"만으로는 얼마나 싼지 모른다(지비님) — 할인율을 꼭 같이.
  - 마감 줄: "deadline"(상품 페이지에서 확인한 실제 종료 시각, KST)이 있으면 가격 줄 아래에
    "⏰ 오늘 밤 12시까지" / "⏰ 내일 오전 10시까지" / "⏰ 12/17(수) 오전 10시까지".
    모르면 비워 두면 줄이 빠진다. 가짜 마감·매번 '오늘 마감' 반복은 표시광고법 위반이라 지어내지 않는다.
    발행 시각에 마감이 지났으면 올리지 않고 skipped로 적는다.
  - 중복 방지: 같은 id·같은 본문·같은 링크가 이미 published면 건너뛰고 skipped로 적는다.

둘 중 하나라도 없으면(토큰·계정 이름) 아무 말 없이 건너뛴다 — gzclab만 돌려도 되게.

큐 파일 hotdeal.json은 리스트다. 항목 하나:
  {"id": "hd-2026-12-13-airpods",      겹치지 않는 이름. 중복 발행 판단의 1차 기준
   "at": "2026-12-13T12:07:00+09:00",  이 시각(KST) 이후 첫 실행에서 나간다. 없으면 바로
   "text": "후킹\n상품...\n질문?",      고지문·가격 줄·링크는 자동으로 들어가니 안 써도 된다
   "link": "https://link.coupang.com/...",
   "reply": "구매 링크:",               (선택) 첫 댓글 첫 줄. 없으면 기본 문구
   "partner": "toss",                  (선택) toss|gmarket|coupang. 있으면 링크가 생길 때까지 안 나간다
   "taca_id": 56322313,                (토스) 상품 주소 .../t/{숫자}. toss_link.py가 이걸로 link를 채운다
   "opentalk": "오픈톡용 짧은 글",       (선택) 없으면 스레드 본문 그대로. false면 안 보낸다
   "status": "pending"}                draft면 손대지 않는다(초안 보관용)

손으로 확인: python hotdeal.py --dry     다음에 나갈 글과 첫 댓글만 보여준다(발행 안 함)
             python hotdeal.py --check   토큰이 어느 계정인지만 확인(발행 안 함)
"""

import datetime
import json
import re
import os
import pathlib
import sys

import publish

KST = datetime.timezone(datetime.timedelta(hours=9))
QUEUE = pathlib.Path(__file__).with_name("hotdeal.json")
LIMIT = 500  # Threads 본문 상한. 넘기면 잘린 채 올라간다
# 표기는 맨 위에 둔다. "광고"만 있고 대가 얘기가 없으면 표기로 보지 않는다 — 공정위
# 추천·보증 심사지침이 요구하는 건 '경제적 대가를 받았다'는 사실까지다.
# "받을 수 있어요" 같은 조건부는 쓰지 않는다. 실제로 받는 구조이므로 확정형으로 적는다.
DISCLOSURE = "광고 · 링크로 구매 시 수수료를 받아요."
FEE_WORDS = ("수수료", "커미션", "파트너스", "대가")
REPLY_LEAD = "구매 링크:"

# 제공처가 고지 문구를 따로 정해 둔 곳. 없으면 위 DISCLOSURE.
# 토스: 쉐어링크 '대가성 문구 표시하기'의 짧은 문구 그대로(2026-12-15 공식 문서 확인).
DISCLOSURES = {
    # 2026-12-15 지비님 문구. '[광고]'·긴 권장 문장 대신 짧게. 토스 가이드는 문장을 강제하지 않고
    # '링크 구매로 수수료를 받는다'는 사실이 바로 보이면 된다(대가성 문구 표시하기, 같은 날 확인).
    "toss": "토스쇼핑 쉐어링크를 통해 수수료를 받습니다.",
}
# 링크 주소로 제공처를 알아보는 표. partner를 안 적었을 때만 쓴다.
# 토스 단축 링크는 toss.im/_m/, 원본은 toss.shopping/t/ (공식 문서 예시).
PARTNER_HOSTS = {
    "gmarket": ("gmarket",),
    "toss": ("toss.im/_m/", "toss.shopping"),
    "coupang": ("coupang",),
}

# 제공처가 지정 문장을 요구하는 곳. 링크 주소에 키가 들어 있으면 맨 위 고지문이 이 문장이 된다.
# G마켓 큐레이터는 지정 문장을 요구한다.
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


def is_disclosure_line(line):
    """이 한 줄이 광고 표기인가. '광고'와 대가 언급이 둘 다 있거나, 제공처 지정 문장이면 인정한다."""
    line = line.strip()
    return (("광고" in line and any(w in line for w in FEE_WORDS))
            or any(n in line for n in (*NOTICES.values(), *DISCLOSURES.values())))


def has_disclosure(text):
    """1·2줄째(빈 줄 빼고) 안에 광고 표기가 있는가. 더 아래는 '더 보기'에 가려질 수 있어 안 친다."""
    lines = [l for l in text.strip().split("\n") if l.strip()][:2]
    return any(is_disclosure_line(l) for l in lines)


def disclosure_for(partner="", link=None):
    """이 글 맨 위에 넣을 고지문. G마켓 링크면 큐레이터 지정 문장, 토스면 토스 짧은 문구."""
    return notice_for(link) or NOTICES.get(partner) or DISCLOSURES.get(partner, DISCLOSURE)


def compose(text, disclosure):
    """고지문 한 줄 / 빈 줄 / 본문(후킹부터)."""
    return f"{disclosure}\n\n{text.strip()}"


def with_disclosure(text, link=None, partner=""):
    """맨 위에 고지문을 넣는다. 이미 1·2줄째에 있으면 그대로 둔다.
    G마켓 지정 문장이 위에 없으면(예전 방식 글) 끝에라도 붙여 빠지지 않게 한다."""
    text = text.strip()
    if not has_disclosure(text):
        text = compose(text, disclosure_for(partner, link))
    notice = notice_for(link)
    if notice and notice not in text:
        text = f"{text}\n\n{notice}"
    return text


def place(text, line, key):
    """본문 안에 한 줄을 넣는다. {key} 자리 → 마지막 질문 줄 바로 위 → 맨 끝."""
    mark = "{" + key + "}"
    if not line:
        return "\n".join(l for l in text.split("\n") if l.strip() != mark).replace(mark, "").strip()
    if mark in text:
        return text.replace(mark, line)
    head, _, last = text.rpartition("\n")
    if head and last.strip().endswith("?"):
        return f"{head.rstrip()}\n{line}\n\n{last.strip()}"
    return f"{text}\n{line}"


def place_link(text, link):
    return place(text, link, "link")


def price_line(post):
    """"27,000원 → 19,900원 (26% 할인)". 평소가·할인가가 없으면 빈 문자열.
    평소가가 할인가보다 싸거나 같으면 잘못 적은 것이라 멈춘다(0%·마이너스 할인 글 방지)."""
    usual, price = post.get("usual"), post.get("price")
    if not (usual and price):
        return ""
    usual, price = int(usual), int(price)
    if usual <= price:
        raise RuntimeError(f"평소가 {usual} ≤ 할인가 {price} — 할인 아님 ({post.get('id')})")
    pct = round((usual - price) * 100 / usual)
    return f"{usual:,}원 → {price:,}원 ({pct}% 할인)"


def kst(value):
    """ISO 시각 문자열 → KST datetime. 시간대를 안 적었으면 KST로 읽는다."""
    t = datetime.datetime.fromisoformat(value)
    return (t if t.tzinfo else t.replace(tzinfo=KST)).astimezone(KST)


def expired(post, now):
    return bool(post.get("deadline")) and kst(post["deadline"]) <= now.astimezone(KST)


def deadline_line(post, now):
    """"⏰ 오늘 밤 12시까지" 같은 줄. deadline이 없으면 빈 문자열."""
    if not post.get("deadline"):
        return ""
    end, today = kst(post["deadline"]), now.astimezone(KST).date()
    if end.hour == 0 and end.minute == 0:   # 자정 마감은 전날 '밤 12시'로 읽는 게 자연스럽다
        day, clock = end.date() - datetime.timedelta(days=1), "밤 12시"
    else:
        h = end.hour
        part = "새벽" if h < 6 else "오전" if h < 12 else "오후" if h < 18 else "저녁" if h < 21 else "밤"
        h12 = h if h <= 12 else h - 12
        clock = f"{part} {h12}시" + (f" {end.minute}분" if end.minute else "")
        day = end.date()
    gap = (day - today).days
    if gap == 0:
        when = "오늘"
    elif gap == 1:
        when = "내일"
    else:
        when = f"{day.month}/{day.day}({'월화수목금토일'[day.weekday()]})"
    return f"⏰ {when} {clock}까지"


def build(post, now=None):
    """실제로 올릴 본문. 고지문 맨 위, 가격 줄·마감 줄, 링크는 본문 안(link_in이 reply면 빼고)."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    text = with_disclosure(post["text"], post.get("link"), partner_of(post))
    text = place(text, price_line(post), "price")
    text = place(text, deadline_line(post, now), "deadline")
    inline = post.get("link") if post.get("link_in") != "reply" else None
    return place_link(text, inline)


def body(text):
    """광고 표기·고지문을 뗀 본문. 중복 비교용 — 발행본과 큐의 원문을 같게 본다.
    줄 바꿈 차이는 무시한다(빈 줄을 빼고 비교)."""
    lines = [l.strip() for l in text.strip().split("\n") if l.strip()]
    lines = [l for i, l in enumerate(lines)
             if not (i < 2 and is_disclosure_line(l)) and not l.startswith("http")
             and l not in ("{link}", "{price}", "{deadline}") and not l.startswith("⏰ ")
             and not re.fullmatch(r"[\d,]+원 → [\d,]+원 \(\d+% 할인\)", l)]
    out = "\n".join(lines)
    for notice in NOTICES.values():
        out = out.replace(notice, "")
    return "\n".join(l for l in out.split("\n") if l.strip())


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
        if p.get("status") != "pending" or needs_link(p) or expired(p, now):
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
        skip_expired(queue, now)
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

    text = build(post, now)
    # 마지막 방어선. DISCLOSURE를 잘못 고쳤거나 본문이 비어 표기가 깨졌으면 여기서 멈춘다.
    if not has_disclosure(text):
        raise RuntimeError(f"광고 표기 없음 — 발행 중단 ({post['id']})")
    # 제공처가 요구하는 고지문도 같은 기준으로 막는다. 빠지면 제휴 자격 문제가 된다.
    notice = notice_for(post.get("link"))
    if notice and notice not in text:
        raise RuntimeError(f"제공처 고지문 없음 — 발행 중단 ({post['id']})")
    if len(text) > LIMIT:
        raise RuntimeError(f"본문 {len(text)}자 — Threads 상한 {LIMIT}자 초과 ({post['id']})")

    reply_link = post.get("link") if post.get("link_in") == "reply" else None
    if dry:
        print(f"== {post['id']}  {len(text)}자  사진: {post.get('image') or '없음'}\n{text}")
        if reply_link:
            print(f"-- 첫 댓글\n{post.get('reply') or REPLY_LEAD}\n{reply_link}")
        return 0

    # 올리기 전에 토큰이 아최핫인지 묻는다. gzclab 토큰이 들어와 있으면 여기서 멈춘다.
    publish.assert_account(account, token)
    try:
        if post.get("image"):
            pid = publish.publish(text, token=token, image_url=post["image"])
        else:
            pid = publish.publish(text, token=token)
    except Exception as e:
        print(e, file=sys.stderr)
        publish.telegram(f"❌ 아최핫 발행 실패\n{post['id']}\n{e}")
        raise

    # 오픈톡 글은 원문으로 만든다. 아래에서 text를 발행본으로 바꾸면 가격 줄·링크가 두 번 들어간다.
    paste = opentalk_text(post, now) if post.get("opentalk") is not False else None

    # 본문 성공을 먼저 적는다. 댓글에서 죽었을 때 pending으로 남기면 다음 실행이 또 올린다.
    post["status"] = "published"
    post["text"] = text
    post["post_id"] = pid
    post["published_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    save(queue)

    if reply_link:
        lead = post.get("reply") or REPLY_LEAD
        try:
            publish.publish(f"{lead}\n{reply_link}", reply_to=pid, token=token)
        except Exception as e:
            print(e, file=sys.stderr)
            publish.telegram(f"⚠️ 아최핫 본문은 올랐는데 링크 댓글 실패\n{post['id']}\n{e}\n"
                             f"(앱 권한 threads_manage_replies 확인)")

    left = sum(1 for p in queue if p.get("status") == "pending")
    publish.telegram(f"🛒 아최핫 발행됨 ({post['id']})\n남은 큐: {left}개")
    # 오픈톡은 공식 자동 게시 방법이 없다(카카오 데브톡 답변, 매크로는 운영정책상 계정 제한 위험).
    # 그래서 딜 글이 나갈 때마다 붙여 넣을 글을 텔레그램으로 보낸다(지비님 결정, 2026-12-15).
    # 안내와 본문을 두 메시지로 나눈다 — 본문 메시지만 길게 눌러 복사하면 그대로 붙여 넣을 수 있게.
    if paste:
        publish.telegram(f"💬 오픈톡에 붙여 넣기 ({post['id']}) — 바로 아래 메시지를 길게 눌러 복사")
        publish.telegram(paste)
    return 0


def opentalk_text(post, now=None):
    """오픈톡에 그대로 붙여 넣을 한 덩어리. 고지문 맨 위·가격 줄·링크까지 스레드 글과 같은 틀.
    opentalk가 따로 있으면 그 글로, 없으면 스레드 본문으로 만든다. 링크는 늘 본문 안."""
    base = post.get("opentalk") if isinstance(post.get("opentalk"), str) and post["opentalk"].strip() else post["text"]
    return build({**post, "text": base, "link_in": None}, now)


def skip_expired(queue, now):
    """마감이 지난 대기 글은 올리지 않고 skipped로 적는다. 끝난 딜을 올리면 거짓 광고가 된다."""
    gone = [p for p in queue if p.get("status") == "pending" and expired(p, now)]
    for p in gone:
        p["status"] = "skipped"
        p["skipped_reason"] = "마감 지남"
    if gone:
        save(queue)
        publish.telegram("⏭️ 아최핫 마감 지난 딜 건너뜀: " + ", ".join(p["id"] for p in gone))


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
