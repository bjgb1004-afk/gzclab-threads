"""아최핫(핫딜·파트너스) 스레드 계정 발행. 큐 하나에서 한 번에 한 글.

gzclab과 공유하는 것: publish.api/publish/telegram. 컨테이너 전파 지연 재시도(4279009)와
에러 본문 보존이 거기 다 들어 있어서 다시 만들지 않는다. 계정마다 다른 것만 이 파일에 둔다.

  - 토큰: HOTDEAL_THREADS_TOKEN (gzclab의 THREADS_TOKEN과 완전히 별개)
  - 계정 확인: HOTDEAL_USERNAME. 토큰이 가리키는 계정이 이 이름이 아니면 발행하지 않는다.

글 틀(지비님 확정, 2026-12-15 "이대로 바꿔줘"):

    아빠 놀람·후회·질문 한 줄                    ← hook (최근 글과 같은 첫 줄이면 안 나감)
    바세린 립밤 평소 9,900원 → 5,900원 (40% 할인) ← name·usual·price, 숫자 대비는 이 한 번만
    ⏰ 오늘 밤 12시까지                          ← deadline. 확인된 종료 시각만, 모르면 줄 없음
    👉 https://toss.im/_m/...                   ← link, 본문 안
                                                 + 사진 1장(image)
    토스쇼핑 쉐어링크를 통해 수수료를 받습니다.   ← 맨 아래 고지문. G마켓이면 큐레이터 지정 문장

  - 고지문은 맨 아래 한 줄. 글 전체가 짧아(DEAL_MAX_LINES 줄 안) 더보기 없이 다 보이므로
    상품 소개 바로 옆에 보인다. 길어지면 고지문이 가릴 수 있어 그 글은 내지 않는다.
  - 안 써본 물건에 1인칭 체험담 후킹("써봤는데", "써보니" 등) 금지(지비님, 2026-12-16).
    아빠의 놀람·후회·질문은 되지만 사용 후기처럼 쓰면 뒷광고·허위 체험담이 된다. TRIED_WORDS가 들어간
    후킹은 그 글만 건너뛴다. 정말 써 본 물건이면 "tried": true를 적는다.
  - 할인율은 정가가 아니라 평소 실제 판매가 기준. 평소가 ≤ 할인가면 안 나간다.
  - 가짜 마감·매번 '오늘 마감'은 표시광고법 위반이라 지어내지 않는다. 마감이 지난 딜은 skipped.
  - 발행 시간: 하루 2번, 12:00·21:00(KST). 그 시각부터 WINDOW 안의 첫 실행에서 한 글만 나간다.
  - 섞기: 딜 3개가 나간 뒤에는 링크 없는 아빠 일상·질문 글(type "daily") 하나를 먼저 낸다.
  - 오픈톡: 공식 자동 게시가 없어, 딜이 나갈 때마다 같은 글을 텔레그램으로 보내 붙여 넣는다.

둘 중 하나라도 없으면(토큰·계정 이름) 아무 말 없이 건너뛴다 — gzclab만 돌려도 되게.

큐 파일 hotdeal.json은 리스트다.
  딜:  {"id": "hd-2026-12-16-vaseline",   겹치지 않는 이름
        "type": "deal",                   (기본값)
        "hook": "아… 어제 정가로 산 게 후회되네요",
        "name": "바세린 립밤 3개",          짧은 상품명
        "usual": 9900, "price": 5900,     평소 실제 판매가 / 할인가 (숫자)
        "deadline": "2026-12-17T00:00:00+09:00",   (선택) 확인된 종료 시각
        "image": "https://...jpg",        (선택) 공개 https 사진 주소
        "partner": "toss", "taca_id": 56322313,    toss_link.py가 link를 채운다
        "link": "",
        "at": "2026-12-16T00:00:00+09:00",          (선택) 이 시각 전엔 안 나감
        "opentalk": false,                (선택) false면 오픈톡 문구를 안 보냄
        "status": "pending"}              draft면 손대지 않는다(초안 보관용)
  일상: {"id": "hd-daily-...", "type": "daily", "text": "링크 없는 짧은 글", "status": "pending"}

손으로 확인: python hotdeal.py --dry     다음에 나갈 글만 보여준다(발행 안 함)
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
SLOTS = (12, 21)  # 발행 시각(KST 시). 지비님 확정 2026-12-15
WINDOW = datetime.timedelta(hours=3)  # 슬롯 시각부터 이만큼 안에서만 낸다(밀린 글을 새벽에 내지 않게)
DAILY_EVERY = 3  # 딜 이만큼 나가면 일상 글 하나
RECENT_HOOKS = 30  # 첫 줄 반복 검사에 보는 최근 발행 글 수
DEAL_MAX_LINES = 7  # 딜 글 최대 줄 수(빈 줄 빼고). 넘으면 맨 아래 고지문이 더보기에 가릴 수 있다

# 제공처별 고지문. "받을 수 있어요" 같은 조건부는 쓰지 않는다 — 실제로 받는 구조라 확정형으로.
# 공정위 추천·보증 심사지침이 요구하는 건 '경제적 대가를 받았다'는 사실까지다.
DISCLOSURE = "링크로 구매하면 수수료를 받습니다."
FEE_WORDS = ("수수료", "커미션", "파트너스", "대가")
DISCLOSURES = {
    # 2026-12-15 지비님 문구. 토스 가이드는 문장을 강제하지 않고 '링크 구매로 수수료를 받는다'는
    # 사실이 바로 보이면 된다(대가성 문구 표시하기, 같은 날 확인).
    "toss": "토스쇼핑 쉐어링크를 통해 수수료를 받습니다.",
}
# 제공처가 지정 문장을 요구하는 곳. 링크 주소에 키가 들어 있으면 고지문이 이 문장이 된다.
NOTICES = {
    # 2026-12-14 유저 확인: 큐레이터가 요구하는 지정 문장 그대로다. 임의로 다듬지 말 것.
    "gmarket": "이 포스팅은 G마켓 큐레이터 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받습니다.",
}
# 링크 주소로 제공처를 알아보는 표. partner를 안 적었을 때만 쓴다.
PARTNER_HOSTS = {
    "gmarket": ("gmarket",),
    "toss": ("toss.im/_m/", "toss.shopping"),
    "coupang": ("coupang",),
}
# 써 본 사람만 쓸 수 있는 말. 딜 찾기가 지어내기 쉬운 표현들이다.
TRIED_WORDS = ("써봤", "써 봤", "써보니", "써 보니", "써보면", "사용해보", "사용해 보", "먹어봤", "먹어 봤",
               "먹여봤", "먹여 봤", "먹여보니", "발라봤", "발라 봤", "입혀봤", "입혀 봤", "직접 써", "실사용", "후기")
URL = re.compile(r"https?://|www\.", re.I)


def kind(post):
    return post.get("type") or "deal"


def partner_of(post):
    """이 글의 제공처. partner를 적었으면 그것, 아니면 링크 주소로 알아본다."""
    if post.get("partner"):
        return post["partner"]
    low = (post.get("link") or "").lower()
    return next((k for k, hosts in PARTNER_HOSTS.items() if any(h in low for h in hosts)), "")


def notice_for(link):
    """이 링크에 요구되는 지정 고지문. 요구하는 곳이 아니면 빈 문자열."""
    low = (link or "").lower()
    return next((n for k, n in NOTICES.items() if k in low), "")


def disclosure_for(partner="", link=None):
    """맨 아래 넣을 고지문. G마켓 링크면 큐레이터 지정 문장, 토스면 지비님 짧은 문구."""
    return notice_for(link) or NOTICES.get(partner) or DISCLOSURES.get(partner, DISCLOSURE)


def needs_link(post):
    """제휴 딜인데 아직 링크가 없다. 링크 없이 나가면 수익이 0이라 기다린다."""
    return kind(post) == "deal" and bool(post.get("partner")) and not post.get("link")


def is_disclosure_line(line):
    """대가(수수료 등)를 말하는 줄인가. 표를 기준으로 삼지 않는다 — 표를 잘못 고쳐도 잡히게."""
    return any(w in line for w in FEE_WORDS)


def has_disclosure(text):
    """맨 아래 줄이 고지문인가. 글이 짧아 더보기 없이 다 보일 때만 의미가 있다(DEAL_MAX_LINES)."""
    lines = [l for l in text.strip().split("\n") if l.strip()]
    return bool(lines) and is_disclosure_line(lines[-1])


def one_line(s):
    return " ".join((s or "").split())


def price_line(post):
    """"바세린 립밤 평소 9,900원 → 5,900원 (40% 할인)"."""
    usual, price = int(post["usual"]), int(post["price"])
    if usual <= price:
        raise ValueError(f"평소가 {usual:,}원 ≤ 할인가 {price:,}원 — 할인 아님")
    pct = round((usual - price) * 100 / usual)
    return f"{one_line(post['name'])} 평소 {usual:,}원 → {price:,}원 ({pct}% 할인)"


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


def problem(post):
    """이 글을 낼 수 없는 이유. 낼 수 있으면 빈 문자열. 발행기를 멈추지 않고 그 글만 건너뛴다."""
    if kind(post) == "daily":
        text = (post.get("text") or "").strip()
        if not text:
            return "text 없음"
        if URL.search(text):
            return "일상 글에 링크가 들어 있음"
        return ""
    missing = [k for k in ("hook", "name", "usual", "price", "link") if not post.get(k)]
    if missing:
        return "필드 없음: " + ", ".join(missing)
    if "\n" in post["hook"].strip():
        return "hook은 한 줄이어야 함"
    if not post.get("tried") and any(w in post["hook"] for w in TRIED_WORDS):
        return "안 써본 물건에 체험담 후킹 — 놀람·후회·질문으로 바꿔 주세요"
    try:
        price_line(post)
    except (ValueError, TypeError) as e:
        return str(e)
    return ""


def build(post, now=None):
    """실제로 올릴 본문."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    if kind(post) == "daily":
        return post["text"].strip()
    lines = [one_line(post["hook"]), price_line(post), deadline_line(post, now),
             f"👉 {post['link'].strip()}"]
    head = "\n".join(l for l in lines if l)
    return f"{head}\n\n{disclosure_for(partner_of(post), post.get('link'))}"


def first_line(text):
    return next((l.strip() for l in (text or "").split("\n") if l.strip() and not is_disclosure_line(l)), "")


def norm(s):
    return re.sub(r"[\s\W_]+", "", s or "")


def published(queue):
    """나간 글, 오래된 것부터."""
    out = [p for p in queue if p.get("status") == "published"]
    return sorted(out, key=lambda p: p.get("published_at") or "")


def repeated_hook(queue, post):
    """최근 글과 첫 줄이 같으면 그 글의 id."""
    mine = norm(post["hook"] if kind(post) == "deal" else first_line(post["text"]))
    for p in reversed(published(queue)[-RECENT_HOOKS:]):
        if mine and mine == norm(p.get("hook") or first_line(p.get("text"))):
            return p.get("id")
    return None


def seen(queue, post):
    """이미 나간 글과 같으면 그 글의 id. 같은 id, 딜은 같은 링크·같은 가격, 일상 글은 같은 본문."""
    for p in queue:
        if p is post or p.get("status") != "published":
            continue
        if p.get("id") == post.get("id"):
            return p["id"]
        if kind(post) == "deal" and post.get("link") and p.get("link") == post["link"] \
                and str(p.get("price")) == str(post.get("price")):
            return p.get("id")
        if kind(post) == "daily" and kind(p) == "daily" and norm(p.get("text")) == norm(post.get("text")):
            return p.get("id")
    return None


def slot_start(now):
    """지금 열린 발행 시각(KST). 없으면 None."""
    local = now.astimezone(KST)
    for day in (local.date(), local.date() - datetime.timedelta(days=1)):
        for h in sorted(SLOTS, reverse=True):
            start = datetime.datetime(day.year, day.month, day.day, h, tzinfo=KST)
            if start <= local:
                return start if local - start < WINDOW else None
    return None


def slot_used(queue, start):
    return any(p.get("published_at") and kst(p["published_at"]) >= start for p in published(queue))


def ready(queue, now, type_):
    """지금 낼 수 있는 type_ 글들, 일찍 잡힌 것부터. at이 없으면 바로 나가도 되는 글."""
    local = now.astimezone(KST)
    out = []
    for p in queue:
        if p.get("status") != "pending" or kind(p) != type_ or needs_link(p) or expired(p, now):
            continue
        when = kst(p["at"]) if p.get("at") else None
        if when and when > local:
            continue
        out.append((when or datetime.datetime.min.replace(tzinfo=KST), p))
    return [p for _, p in sorted(out, key=lambda t: t[0])]


def deals_since_daily(queue):
    n = 0
    for p in reversed(published(queue)):
        if kind(p) == "daily":
            break
        n += 1
    return n


def pick(queue, now):
    """이번 슬롯에 낼 글 하나. 딜 3개 뒤엔 일상 글이 먼저, 딜이 없으면 일상 글이라도."""
    deals, dailies = ready(queue, now, "deal"), ready(queue, now, "daily")
    if dailies and (deals_since_daily(queue) >= DAILY_EVERY or not deals):
        return dailies[0]
    return deals[0] if deals else None


def save(queue):
    QUEUE.write_text(json.dumps(queue, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def check(queue, post, now):
    """(본문, 못 내는 이유). 이유가 빈 문자열이면 낼 수 있다."""
    reason = problem(post)
    if reason:
        return "", reason
    dup = seen(queue, post)
    if dup:
        return "", f"이미 나간 글과 같음: {dup}"
    rep = repeated_hook(queue, post)
    if rep:
        return "", f"첫 줄이 최근 글({rep})과 같음 — 첫 줄을 바꿔 다시 넣어 주세요"
    text = build(post, now)
    if len(text) > LIMIT:
        return text, f"본문 {len(text)}자 — {LIMIT}자 초과"
    if kind(post) == "deal" and len([l for l in text.split("\n") if l.strip()]) > DEAL_MAX_LINES:
        return text, f"딜 글이 {DEAL_MAX_LINES}줄을 넘어 고지문이 더보기에 가릴 수 있음"
    return text, ""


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

    start = slot_start(now)
    if dry and start is None:
        print("지금은 발행 시간이 아님(12시·21시부터 3시간). 다음에 나갈 글:")
    elif not dry and (start is None or slot_used(queue, start)):
        return 0

    # 문제 있는 글은 건너뛰고 다음 글을 본다. 한 글 때문에 발행이 통째로 멈추지 않게.
    while True:
        post = pick(queue, now)
        if not post:
            return 0
        text, reason = check(queue, post, now)
        if not reason:
            break
        if dry:
            print(f"!! {post.get('id')} 못 나감 — {reason}")
            return 0
        post["status"] = "skipped"
        post["skipped_reason"] = reason
        save(queue)
        publish.telegram(f"⏭️ 아최핫 글 건너뜀 ({post.get('id')})\n{reason}")

    # 마지막 방어선. 고지문 표를 잘못 고쳤으면 여기서 멈춘다.
    if kind(post) == "deal":
        if not has_disclosure(text):
            raise RuntimeError(f"고지문 없음 — 발행 중단 ({post['id']})")
        notice = notice_for(post.get("link"))
        if notice and notice not in text:
            raise RuntimeError(f"제공처 고지문 없음 — 발행 중단 ({post['id']})")

    if dry:
        print(f"== {post['id']} ({kind(post)})  {len(text)}자  사진: {post.get('image') or '없음'}\n{text}")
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

    post["status"] = "published"
    post["text"] = text
    post["post_id"] = pid
    post["published_at"] = now.astimezone(datetime.timezone.utc).isoformat(timespec="seconds")
    save(queue)

    left = sum(1 for p in queue if p.get("status") == "pending")
    publish.telegram(f"🛒 아최핫 발행됨 ({post['id']})\n남은 큐: {left}개")
    # 오픈톡은 공식 자동 게시 방법이 없다(카카오 데브톡 답변, 매크로는 운영정책상 계정 제한 위험).
    # 그래서 딜 글이 나갈 때마다 같은 글을 텔레그램으로 보낸다(지비님 결정, 2026-12-15).
    # 안내와 본문을 두 메시지로 나눈다 — 본문 메시지만 길게 눌러 복사하면 그대로 붙여 넣을 수 있게.
    if kind(post) == "deal" and post.get("opentalk") is not False:
        publish.telegram(f"💬 오픈톡에 붙여 넣기 ({post['id']}) — 바로 아래 메시지를 길게 눌러 복사")
        publish.telegram(text)
    return 0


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
        if p.get("at") and kst(p["at"]) > local:
            continue
        p["link_alerted"] = True
        changed = True
        publish.telegram(f"⏸️ 아최핫 링크 없어 대기 중 ({p['id']}, {p.get('partner')})\n"
                         f"링크가 채워지면 다음 발행 시간에 나가요.")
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
