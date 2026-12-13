"""5분마다 한 번 도는 단일 진입점. 무엇을 할지는 cron이 아니라 이 파일이 시각을 보고 정한다.

GitHub Actions의 schedule은 이 저장소에서 하루 2~7번만 떴다(9/25~9/30 실측, 예상 144번).
그래서 번호 글이 17:07 예정인데 23:16~01:43에 나갔고, 자동답글은 댓글의 15%만 답했다.
cron 횟수를 늘려도 같은 비율로 씹히므로, 워크플로 하나가 5시간 루프를 돌며 이걸 부른다.

각 단계는 원래 멱등이다(queue.json의 published_at, picks.json, 답글은 conversation 조회).
한 단계가 죽어도 나머지는 돌아야 하므로 단계마다 예외를 잡는다.
"""

import datetime
import json
import os
import pathlib
import sys

import app_features
import auto_reply
import band_picks
import collect_insights
import gen_draw_post
import gen_posts
import hangul_promo
import hotdeal
import lotto_picks
import midweek
import publish
import site_promo
import spitto
import weekly_check
from publish import telegram

KST = datetime.timezone(datetime.timedelta(hours=9))
QUEUE = pathlib.Path(__file__).with_name("queue.json")
# publish.py의 슬롯(am/pm/night)이 실제로 나가야 하는 KST 시각. :07은 정각 혼잡 회피.
# 아침 슬롯은 9:07이다 — 7:07은 번호 글(lotto_picks.PICK_TIME)과 같은 틱에 걸려서 같은
# 계정에서 두 글이 몇 분 차로 나갔다(2026-10-14 번호 글을 7시로 옮기며 비킴). 9시도
# publish.current_slot()의 am(10시 전)이라 아침 지역 글은 그대로 아침에 나간다.
# 2026-11-08 유저 결정: 잡담 글(auto 점심·밤)은 내보내지 않는다. 남는 슬롯은 아침 지역 글 하나.
# (반응 하위권: auto 조회 중간값 396 · 좋아요 2.4 · 댓글 1.1 — 지역 TOP5는 797)
SLOTS = ((9, 7),)


def due_slot_start(queue, now):
    """지금 발행해야 하면 그 슬롯의 시작 시각, 아니면 None.

    '그 슬롯이 시작된 뒤로 발행 기록이 없다'가 기준이다. 슬롯을 통째로 놓친 날은
    지난 슬롯을 소급해서 올리지 않고 가장 최근 슬롯 하나만 본다 — 밀린 걸 몰아서
    올리면 같은 포맷이 연달아 나간다.
    """
    local = now.astimezone(KST)
    passed = [s for s in SLOTS if (local.hour, local.minute) >= s]
    if not passed:
        return None
    h, m = passed[-1]
    start = local.replace(hour=h, minute=m, second=0, microsecond=0)
    for p in queue:
        # picks(07:07)·band(토 10:07)·spitto(16:07) 글은 제 시각에 따로 나간다. 그게 슬롯
        # 발행을 대신하면 그날 슬롯 글 하나가 조용히 사라진다. miss-는 폐지했지만 큐에 남은
        # 과거 글이 슬롯 발행을 막으면 안 되므로 계속 걸러낸다.
        if p["id"].startswith(("picks-", "band-", "miss-", "spitto-", "winner-")) or not p.get("published_at"):
            continue
        if datetime.datetime.fromisoformat(p["published_at"]) >= start:
            return None
    return start


def weekly_draw_due(queue, now):
    """토 23시~일 12시(KST) 사이에 그 주 1등 배출점 글이 아직 큐에 없으면 True.

    추첨 직후엔 동행복권 API가 비어 있어 한 번에 안 들어온다. 창 안에서 5분마다 다시
    묻되, 한 번 들어오면 여기서 걸러져 API를 더 부르지 않는다.
    """
    local = now.astimezone(KST)
    wd = local.weekday()
    if not ((wd == 5 and local.hour >= 23) or (wd == 6 and local.hour < 12)):
        return False
    return not any(p["id"] == f"draw-{gen_draw_post.latest_draw(local.date())}" for p in queue)


def instagram(now):
    """인스타 평일 2건. 릴스 영상을 만들어 GitHub Release 애셋으로 올리고 발행까지 한 틱에 끝낸다.

    cards.py가 PIL을 쓰므로(릴스 자막 렌더링에도 쓰임) 여기서 늦게 import한다 — 인스타 쪽
    의존성이 없는 러너에서 스레드 파이프라인까지 멈추면 안 된다.
    """
    try:
        import instagram_publish as ip
    except ImportError as e:
        # Pillow 없는 러너. 스레드는 멀쩡하니 조용히 넘어간다(5분마다 알림이 오면 안 된다).
        print(f"instagram 건너뜀: {e}", file=sys.stderr)
        return

    ip.TOKEN = os.environ["IG_TOKEN"]
    # IG_USER_ID는 없어도 된다. 없으면 토큰에서 직접 받아온다.
    ip.IG_USER_ID = os.environ.get("IG_USER_ID")
    ip.GH_TOKEN = os.environ["GITHUB_TOKEN"]
    ip.run_auto(now)
    # 성적을 거둔다(24시간 지난 글만, 글당 한 번). 발행이 실패해도 이건 돌아야 하므로
    # 같은 try 안에 두지 않는다 — 48건을 올리는 동안 측정이 0건이었던 게 이걸 안 해서다.
    # '오늘의 1게임' 릴스 댓글에 번호 답글. 권한이 없으면 한 번 알리고 그날은 멈춘다(ig_comments).
    try:
        import ig_comments
        st = ip.load_state()
        ip.save_state(ig_comments.run(st, now, ip.TOKEN, telegram))
    except Exception as e:
        print(f"인스타 댓글 답글 실패: {e}", file=sys.stderr)
    try:
        import collect_ig_insights as ci
        ci.main(ip.TOKEN, now)
    except Exception as e:
        print(f"인스타 인사이트 수집 실패: {e}", file=sys.stderr)


def grade_preview_once(now, draw_no=1249):
    out = pathlib.Path(__file__).with_name("reports") / f"grade-{draw_no}-preview.json"
    local = now.astimezone(KST)
    if out.exists() or not (datetime.datetime(2026, 11, 7, 21, 30, tzinfo=KST) <= local
                            < datetime.datetime(2026, 11, 8, 10, 0, tzinfo=KST)):
        return
    r = lotto_picks.grade_preview(draw_no)
    if not r:
        return
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(r, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = [f"🔎 {draw_no}회 댓글 번호 미리 채점(글은 안 올림)"]
    for k, label in (("stats", "흐름 정리"), ("mid", "중간 점검")):
        if k in r:
            lines.append(f"{label}: {r[k]['games']}게임 · 당첨 {r[k]['ranks'] or '없음'}")
    telegram("\n".join(lines))


def step(name, fn):
    try:
        fn()
    except Exception as e:
        print(f"{name}: {e}", file=sys.stderr)
        telegram(f"⚠️ tick {name} 실패\n{e}")


def main():
    now = datetime.datetime.now(datetime.timezone.utc)
    queue = json.loads(QUEUE.read_text(encoding="utf-8"))

    # 큐가 비었을 때 publish를 부르면 5분마다 "큐 비었음" 알림이 온다. 큐가 3개
    # 남았을 때 publish가 미리 경고하므로, 여기선 조용히 건너뛴다.
    if any(p.get("status") == "pending" and not p["id"].startswith(("auto-", "talk-")) for p in queue) \
            and due_slot_start(queue, now):
        step("publish", publish.main)
    if weekly_draw_due(queue, now):
        step("draw", lambda: gen_draw_post.main([]))
    step("picks", lambda: lotto_picks.run_auto(now, dry=False))
    # 수요일 18:07 번호 중간 점검(조회수 하락 대응 실험). 밤 슬롯 글을 대신한다.
    step("midweek", lambda: midweek.run_auto(now, dry=False))
    # 한글폭탄 개발 일지(화·목 18:07, 11/3~11/26). 댓글은 사람이 직접 단다.
    step("hangul", lambda: hangul_promo.run_auto(now, dry=False))
    # 복권명당 기능 소개(11/15~11/28 매일 12:07, 잡담 글을 끈 자리).
    step("features", lambda: app_features.run_auto(now, dry=False))
    # 다른 서비스 홍보(11/23~12/6): 20:07 케이스탁 · 21:07 골목 놀이터 · 22:07 직장비교.
    step("site_promo", lambda: site_promo.run_auto(now, dry=False))
    step("hangul_comments", lambda: hangul_promo.collect(now, publish.TOKEN))
    # 토 10:07 번호대 분석. 하루 한 번, 그 뒤 4시간은 답글.
    step("band", lambda: band_picks.run_auto(now, dry=False))
    # 큐가 마르면 지난 회차 데이터로 pm/night 글을 찍어 채운다. 손으로 쓴 글이 남아 있으면
    # 아무것도 하지 않는다.
    # 잡담 글을 끈 뒤로는 큐를 채우지 않는다(2026-11-08). gen_posts.top_up이 pm/night 글을 만들던 자리.
    # 아침 지역 글은 손으로 쓴 것이 전부라 다 나가면 맨 앞부터 다시 돌린다.
    step("recycle", gen_posts.recycle)
    # 인스타. 토큰이 없으면 아무 말 없이 건너뛴다 — 스레드만 돌려도 되게.
    if os.environ.get("IG_TOKEN"):
        step("instagram", lambda: instagram(now))
    # 스피또(즉석복권). 복권명당 앱이 Supabase에 쌓아둔 spitto_rounds를 읽는다 — 동행복권을
    # 여기서 또 긁지 않는다(앱 쪽 sync-spitto.yml이 하루 3회 받아오고, 과거 연속 조회로 IP
    # 차단을 당한 적이 있다). 자격정보가 없으면 아무 말 없이 건너뛴다.
    if os.environ.get("SUPABASE_URL") and os.environ.get("SUPABASE_ANON_KEY"):
        step("spitto", lambda: spitto.run_auto(now, dry=False))
    # 아최핫(핫딜·파트너스) 계정. 토큰/계정 이름이 없으면 아무 말 없이 건너뛴다 —
    # gzclab만 돌려도 되게. 발행 전에 토큰 계정을 확인하므로 gzclab에 올라갈 길이 없다.
    if os.environ.get("HOTDEAL_THREADS_TOKEN"):
        step("hotdeal", lambda: hotdeal.run_auto(now, dry=False))
    step("reply", auto_reply.main)
    step("insights", collect_insights.main)
    # 1회용(2026-11-07 유저 질문): 1249회 흐름 정리·중간 점검 댓글 번호 미리 채점. 글은 올리지 않는다.
    step("grade_preview", lambda: grade_preview_once(now))
    # 조회수 하락 대응 실험(11/4~11/10)의 점검 리포트. 2026-11-12 09:07 KST 이후 한 번만 나간다.
    step("weekly_check", lambda: weekly_check.run(now))
    return 0


if __name__ == "__main__":
    token = os.environ.get("THREADS_TOKEN")
    if not token:
        print("THREADS_TOKEN 미설정 — 아무것도 하지 않음", file=sys.stderr)
        sys.exit(0)
    # 세 모듈 모두 토큰을 __main__에서만 넣는다. import해서 쓸 때는 직접 넣어야 한다.
    publish.TOKEN = token
    collect_insights.TOKEN = token
    sys.exit(main())
