"""복권명당 "수학 분석" 5인 주간 시리즈. 월~금은 분석법 1개씩, 토요일은 명당 5게임.

  월 아르키메데스 / 화 피보나치 / 수 파스칼 / 목 오일러 / 금 가우시안 / 토 명당 5곳
  (2026-10-13 유저 결정: geniusGenerator 순서 그대로, 가우스 자리가 가우시안)

  월~금 글은 번호를 본문에 싣지 않는다 — 분석 과정(압축 방식·필터·검증 숫자, recipes.py)만
  숫자로 쓰고, 번호는 댓글 단 사람에게 auto_reply가 1게임씩 답으로 준다. 그 댓글 번호는
  auto_reply.py가 comment_picks.json에 기록한다.

  토 추첨 뒤: 댓글로 나간 번호를 분석법별로 모아 성적을 낸 결과 글(recipe_result) + 명당·
  분석법 각 글에 "이 글 채점" 답글 + 분석법별 누적 1위 횟수. "확률이 올라간다"류 표현은
  쓰지 않는다([[project_threads_copy_policy]]) — 다섯 방법 다 실측상 무작위와 차이 없다.

번호는 lotto_gen.py(천재들의 한수, geniusGenerator 포팅)가 아니라 recipes.py(수학 분석
탭, backtest recipes 포팅)가 만든다 — 서로 다른 앱 기능이니 혼동하지 말 것. 명당(토요일)만
예외로 lotto_gen.store_game을 그대로 쓴다.
글은 큐를 거치지 않고 바로 발행한다(시각이 정해진 시리즈라서). 발행한 글은 queue.json에
published로 기록해서 collect_insights와 auto_reply가 그대로 집어가게 한다.

실행: python lotto_picks.py auto            (cron이 부르는 것. 지금 시각에 맞는 일을 한다)
      python lotto_picks.py daily [--dry]   (오늘 번호 글)
      python lotto_picks.py result [--dry]  (직전 회차 채점)
      python lotto_picks.py stats [--dry]   (다음 회차 흐름 정리. 일요일 18시)
      python lotto_picks.py grade [--dry] [--draw 1245]  (흐름 정리 글 댓글 번호 채점. 일요일 10시)
      --now 2026-10-05T17:07:00+09:00      (시각 지정, 점검용)
      --draw 1244                           (result 회차 지정)
"""

import datetime
import itertools
import json
import pathlib
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import collections

import lotto_gen as g
import lotto_stats
import publish
import recipes

sys.stdout.reconfigure(encoding="utf-8")  # 윈도우 콘솔(cp949)에서 한글·기호 출력 깨짐 방지

HERE = pathlib.Path(__file__).parent
PICKS = HERE / "picks.json"
QUEUE = HERE / "queue.json"
REPLIES = HERE / "district_replies.json"

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat")
DAY_KO = {"mon": "월", "tue": "화", "wed": "수", "thu": "목", "fri": "금", "sat": "토"}
LETTERS = "ABCDE"
LIMIT = 500  # Threads 본문 글자 제한

# auto_reply.targets()가 "구 이름 남겨줘"가 든 글만 대상으로 잡는다. 빠지면 댓글에 답이 안 달린다.
# 접힘 뒤로 밀리면 안 보이므로(2026-09-26 참여 0 원인) 둘째 줄에 둔다.
# 예전 문구는 "그 동네 명당 번호 뽑아준다"였다. 시·군·구 1위가 1등 3~6회짜리인 동네가
# 대부분이라(2026-09-28 전국 집계) 그걸 근거로 번호를 만들어주는 건 과장이다. 약속도
# 빼고 auto_reply의 번호 한 줄도 뺐다. 실제로 가진 데이터(그 동네 TOP3)만 약속한다.
# 매일 같은 두 번째 줄이 7일 내내 반복되면 그게 제일 큰 봇 티다. 요일마다 돌려 쓴다.
ASKS = (
    "댓글에 구 이름 남겨줘. 그 동네 1등 많이 나온 집 바로 답으로 달아줌.",
    "우리 동네 명당 궁금하면 댓글에 구 이름 남겨줘. 바로 답 달아줌.",
    "댓글에 구 이름 남겨줘. 그 동네에서 1등 제일 많이 터진 집 찾아서 답 감.",
)
assert all("구 이름 남겨줘" in a for a in ASKS), "auto_reply가 대상에서 놓친다"

# 팔로우 유도. 지금까지 팔로워 235명 중 200명이 이 문구가 제목 바로 아래 있던 글
# 하나(9/28 월, 도달 32,012)에서 왔다. 전환 0.6%. 계정에서 유일하게 검증된 유입 경로라
# 맨 끝(접힘 뒤)이 아니라 제목 바로 아래에 둔다. 요일마다 돌려 쓴다 — mon이 0번이고
# 도달이 제일 큰 날이라, 실제로 200명을 데려온 "매일 번호가 온다" 약속을 0번에 둔다.
FOLLOWS = (
    "팔로우하면 수학천재들 번호가 매일 뜸.",
    "채점 결과 놓치기 싫으면 팔로우해두면 됨.",
    "누가 제일 많이 맞히는지 보려면 팔로우해두면 됨.",
    "매일 아침 7시에 올림. 팔로우하면 안 찾아와도 뜸.",
    "이 분석법들 매일 하나씩 올림. 이어서 볼 사람은 팔로우.",
)

# Play 링크를 직접 달면 미리보기에 구글플레이 기본 아이콘이 뜬다. 랜딩을 거치면
# 복권명당 아이콘이 뜨고 ?c= 값이 Play Console referrer로 넘어간다.
LINK = "https://gzclab.com/lottomap/?c=picks"
LINK_LEAD = "번호 사러 갈 때 근처에 1등 많이 나온 집 있는지는 여기서 보면 됨:"

# 당첨번호. 앱(scripts/ingest/fetchDrawHistory.ts)도 이 미러를 쓴다. 동행복권 옛 API는 막혔다.
MIRROR = "https://raw.githubusercontent.com/smok95/lotto/master/results/{}.json"

STORE_MIN_WINS = 10  # 토요일 명당 후보: 그 구 1위이면서 1등 10회 이상(47곳, 약 9주에 한 바퀴)
SAT_CUTOFF_HOUR = 20  # 토요일 20시 판매 마감. 그 뒤에 명당 번호를 올리면 살 수가 없다
# 번호 글 KST 발행 시각. 예전엔 cron이 이 시각을 정했지만 지금은 tick.py 루프가 5분마다
# 물어보므로, 시각 판단이 여기 있어야 한다. 없으면 자정 직후 첫 틱에 그날 글이 나간다.
PICK_TIME = (7, 7)  # 월~금 아침 7시(2026-10-14 유저 결정). 자정 직후(10-13~14)는 기대보다 도달이 낮았다 — 출근길 시간대로 옮겨 1~2주 비교한다
SAT_PICK_TIME = (7, 7)  # 토요일도 아침 7시. 20시 판매 마감 한참 전이라 명당 번호로는 문제 없다
RESULT_GIVE_UP = (6, 11)  # (일요일, 11시) KST 이후에도 당첨번호가 없으면 알린다


# ---------- 저장 ----------

def load(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def utc_iso():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def record_in_queue(entry_id, text, post_id, draw_no, reply_mode=None, genius=None):
    """collect_insights(조회수 수집)와 auto_reply(댓글 답글)가 이 글을 보게 한다."""
    queue = load(QUEUE, [])
    if any(p["id"] == entry_id for p in queue):
        return
    extra = {k: v for k, v in (("reply_mode", reply_mode), ("genius", genius)) if v}
    queue.append({
        **extra,
        "id": entry_id,
        "status": "published",
        "slot": "picks",
        "draw": draw_no,
        "text": text,
        "post_id": post_id,
        "published_at": utc_iso(),
    })
    save(QUEUE, queue)


# ---------- 명당 ----------

_TOP1 = re.compile(r"^1\. (.+?)(?: \((.+?)\))? — 1등 (\d+)회$", re.M)


def top_stores():
    """구별 1위 판매점 중 1등 STORE_MIN_WINS회 이상, 많은 순."""
    out = []
    for district, body in load(REPLIES, {}).items():
        m = _TOP1.search(body)
        if m and int(m.group(3)) >= STORE_MIN_WINS:
            out.append({"district": district, "name": m.group(1), "wins": int(m.group(3))})
    out.sort(key=lambda s: (-s["wins"], s["district"]))
    return out


def weekly_stores(draw_no, stores):
    """회차마다 5곳씩 돌아간다. 같은 회차면 언제 돌려도 같은 5곳."""
    if len(stores) < 5:
        raise RuntimeError(f"명당 후보가 {len(stores)}곳뿐 — district_replies.json 확인")
    start = (draw_no * 5) % len(stores)
    return [stores[(start + i) % len(stores)] for i in range(5)]


# ---------- 글 ----------

# 복권명당 앱 "수학 분석" 탭(recipes.py가 포팅한 것)을 월~금에 쓴다. 다섯 레시피 모두 번호를
# 본문에 싣지 않는다 — 분석 과정(압축 방식·필터·검증 숫자)만 숫자로 보여주고, 번호는 댓글 단
# 사람에게 1게임씩 답으로 준다(auto_reply.compose_combo). 1246회 흐름 정리 글이 숫자·분석법
# 만으로 반응이 제일 좋았던 게 근거다. "확률이 올라간다"류 표현은 쓰지 않는다([[project_threads_copy_policy]]).
COMBO_ASK = "댓글 남기면 네 닉네임으로 {draw}회 번호 1게임 뽑아서 답 달아줌."
BACKTEST_ROUNDS = 300


def _candidates_line(candidates):
    return " ".join(f"{n:02d}" for n in sorted(candidates))


WEIGHT_LABEL = {
    "total": "전체출현", "recent": "최근{w}회출현", "gap": "미출현기간", "sector": "구간균형",
    "fib": "피보나치근접", "mod_balance": "나머지그룹균형", "totient": "서로소비율φ(n)/n",
}
FILTER_TEXT = {
    "archimedes": "합 100~175·홀짝/저고 2:4~4:2·3연속X",
    "fibonacci": "간격 5개 중 3개↑가 피보나치수·합 100~175·3연속X",
    "euler": "합 100~175·3연속X",
    "gaussian": "합 평균138±1표준편차(109~167)·3연속X",
    "pascal": "홀짝/저고 2:4~4:2·합 100~175",
}


def _filter_stats(recipe, candidates, history):
    """후보 15개로 만들 수 있는 6개 조합 중 필터 통과 수 / 역대 당첨번호 중 필터 통과 비율."""
    combos = list(itertools.combinations(sorted(candidates), recipes.PICK_COUNT))
    passed = sum(1 for c in combos if recipes.passes_filters(c, **recipe["filters"]))
    past = sum(1 for _, nums in history if recipes.passes_filters(nums, **recipe["filters"]))
    return len(combos), passed, round(100 * past / len(history))


def _group_counts(candidates, group_of, groups):
    counts = [0] * groups
    for n in candidates:
        counts[group_of(n)] += 1
    return "·".join(str(c) for c in counts)


def _recipe_body(recipe_id, draw_no, history):
    """레시피별 본문 가운데 줄들 — 점수 구성 → 상위 번호 → 구간 배분 → 15개 → 조합 필터 순."""
    recipe = recipes.RECIPES_BY_ID[recipe_id]
    if recipe_id == "pascal":
        shape = recipes.count_combinations_by_shape(**recipe["filters"])
        shape33 = recipes.count_combinations_by_shape(odd_even={(3, 3)})
        total = recipes.total_combinations()
        _, _, past = _filter_stats(recipe, range(1, 16), history)
        return [
            "45개 번호는 그대로 두고 조합의 '모양'만 거른다 — 조합론엔 \"어느 번호가 유망한가\"의 답이 없음",
            f"거르는 기준: {FILTER_TEXT['pascal']}",
            f"전체 {total:,}가지 중 통과 {shape:,}개({100 * shape / total:.1f}%) — 홀짝 3:3만 보면 {shape33:,}개",
            f"역대 당첨번호 {len(history):,}회 중 {past}%가 이 모양을 통과",
        ]

    candidates, scores = recipes.analyze(recipe, history)
    top3 = sorted(scores, key=lambda n: (-scores[n], n))[:3]
    top3_text = "·".join(f"{n}번" for n in top3)
    if recipe_id == "gaussian":
        score_line = "번호별 출현횟수가 기대치에서 몇 표준편차(z) 벗어났는지 재서 0에 가까운 순"
    else:
        parts = sorted(recipe["weights"].items(), key=lambda kv: -kv[1])
        score_line = "점수 = " + "·".join(
            WEIGHT_LABEL[k].format(w=recipe["recent_window"]) + f"{round(v * 100)}" for k, v in parts) + "(%)"
    if recipe.get("mod_group_cap") is not None:
        spread = f"5로 나눈 나머지 그룹당 최대 {recipe['mod_group_cap']}개 → 그룹별 {_group_counts(candidates, lambda n: n % 5, 5)}"
    else:
        spread = f"6구간당 최대 {recipe['sector_cap']}개 → 구간별 {_group_counts(candidates, recipes.sector_index_of, 6)}"
    combos, passed, past = _filter_stats(recipe, candidates, history)
    lines = [
        score_line,
        f"점수 상위 {top3_text} / {spread}",
        f"이번 주 {len(candidates)}개: {_candidates_line(candidates)}",
        f"6개 조합 필터: {FILTER_TEXT[recipe_id]}",
        f"{len(candidates)}개로 만든 {combos:,}조합 중 {passed:,}개 통과 · 역대 당첨번호는 {past}%가 통과",
    ]
    if recipe_id == "gaussian":
        sd = recipes.sum_distribution_stats(history, recipe["filters"]["sum_range"])
        lines.append(f"합계 실측({sd['n']:,}회): 평균{sd['mean']:.1f}·표준편차{sd['std']:.1f}, 밴드 안 {100 * sd['within_ratio']:.0f}%(이론 68%)")
    return lines


def build_recipe_post(recipe_id, day, draw_no, history):
    """다섯 레시피 공통 포맷. 번호는 본문에 없다 — 댓글 1게임으로만 나간다."""
    idx = DAYS.index(day)
    name = recipes.KOREAN_NAME[recipe_id]
    head = [
        f"[{draw_no}회] {recipes.LABEL[recipe_id]}: {name}",
        COMBO_ASK.format(draw=draw_no),  # 접힘 앞(둘째 줄) — 1244주 화·수 댓글 20·30개 구조
        FOLLOWS[idx % len(FOLLOWS)],
        "",
        *_recipe_body(recipe_id, draw_no, history),
    ]
    foot = ["", "토요일 밤에 댓글로 나간 번호까지 모아서 분석법별 성적 올림. 도움 됐으면 리포스트."]
    text = "\n".join(head + foot)
    assert len(text) <= LIMIT, f"{recipe_id} 글 {len(text)}자"
    return text, [], {"kind": "method", "genius": recipe_id}


def build_store_post(draw_no):
    stores = weekly_stores(draw_no, top_stores())
    games = []
    rows = []
    for i, s in enumerate(stores):
        game = g.store_game(s["name"], draw_no, exclude={g.combo_key(x) for x in games})
        games.append(game)
        # '남구'·'중구'는 여러 도시에 있어서 시도까지 붙인다.
        rows.append(f"{LETTERS[i]}  {g.fmt(game)}\n    {s['name']} ({s['district']}, 1등 {s['wins']}회)")
    lines = [
        f"[{draw_no}회] 토요일은 명당 번호",
        "월~금 천재 5명 vs 오늘 명당. 결과 보려면 팔로우.",
        ASKS[draw_no % len(ASKS)],
        "",
        f"1등 {STORE_MIN_WINS}회 이상 터진 명당 5곳, 그 집 이름으로 하나씩 뽑은 5게임",
        *rows,
        "",
        "오늘 20시 판매 마감. 추첨 끝나면 이번 주 올린 번호 전부 채점해서 올림.",
    ]
    meta = {"kind": "store", "stores": [s["name"] for s in stores]}
    return "\n".join(lines), games, meta


def build_daily(draw_no, day, history=None):
    if day == "sat":
        text, games, meta = build_store_post(draw_no)
    else:
        recipe_id = recipes.ORDER[DAYS.index(day)]
        text, games, meta = build_recipe_post(recipe_id, day, draw_no, history)
    assert len(text) <= LIMIT, f"{day} 글 {len(text)}자 — {LIMIT}자 초과"
    return text, games, meta


# ---------- 채점 ----------

def rank_of(game, numbers, bonus):
    hit = len(set(game) & set(numbers))
    if hit == 6:
        return 1
    if hit == 5:
        return 2 if bonus in game else 3
    return {4: 4, 3: 5}.get(hit)


def score(games, numbers, bonus):
    hits = [len(set(x) & set(numbers)) for x in games]
    ranks = [r for r in (rank_of(x, numbers, bonus) for x in games) if r]
    best = max(hits)
    return {
        "best": best,
        "best_game": LETTERS[hits.index(best)],
        "ranks": sorted(ranks),
        "total": sum(hits),
    }


def summary(sc):
    s = f"최고 {sc['best']}개"
    if sc["ranks"]:
        best_rank = sc["ranks"][0]
        s += f" · {best_rank}등" + (f" 외 {len(sc['ranks']) - 1}게임" if len(sc["ranks"]) > 1 else "")
    return s


# ---------- 분석법 랭킹(2026-10-13: 로또흐름분석 글처럼 "댓글 → 그 댓글의 당첨"으로 순위를
# 매긴다. 월~금 글은 번호를 안 싣기 때문에, 몸통 5게임이 아니라 auto_reply가 댓글마다 준
# 번호(comment_picks.json)를 모아서 분석법별 성적을 낸다. ----------

COMMENT_PICKS = HERE / "comment_picks.json"


def recipe_result(draw_no, numbers, bonus):
    """그 회차에 댓글로 나간 번호를 분석법별로 집계. {recipe_id: {entries, ranked, best, total_hits}}."""
    by_recipe = {}
    for p in load(COMMENT_PICKS, []):
        if p["draw"] != draw_no:
            continue
        r = by_recipe.setdefault(p["recipe"], {"entries": 0, "ranked": 0, "best": 0, "total_hits": 0})
        hits = len(set(p["numbers"]) & set(numbers))
        r["entries"] += 1
        r["best"] = max(r["best"], hits)
        r["total_hits"] += hits
        if rank_of(p["numbers"], numbers, bonus):
            r["ranked"] += 1
    return by_recipe


def recipe_winners(by_recipe):
    """등수권 댓글 수 → 총 일치 수. 다 같으면 공동 1위. 댓글이 하나도 없으면 빈 리스트."""
    if not by_recipe:
        return []
    key = lambda rid: (by_recipe[rid]["ranked"], by_recipe[rid]["total_hits"])
    top = max(key(rid) for rid in by_recipe)
    return sorted((rid for rid in by_recipe if key(rid) == top), key=lambda rid: recipes.ORDER.index(rid))


def recipe_standings(picks):
    wins = {}
    for week in picks.values():
        for rid in week.get("recipe_result", {}).get("winners", []):
            wins[rid] = wins.get(rid, 0) + 1
    return sorted(wins.items(), key=lambda kv: (-kv[1], kv[0]))


# 결과 글은 이 시리즈에서 유일하게 예측이 아니라 검증이다. 사람들은 예측보다 결과를 보므로
# 후킹 문장과 댓글 질문을 월~금 발행 글이 아니라 이 글에 몰아준다(2026-10-14 유저 결정).
# 첫 줄은 당첨번호가 아니라 그 주 성적 중 가장 구체적인 숫자다 — 번호는 둘째 블록으로 내린다.
# 질문은 요일이 아니라 회차로 돌린다(결과 글은 주 1회라 매번 다른 질문이 나간다).
RESULT_QUESTIONS = (
    "너는 이번 주 몇 개 맞았어? 댓글에 적어줘.",
    "다음 주는 다섯 분석법 중 어디에 걸래? 댓글에 하나만 적어줘.",
    "이번 주 번호 받아간 사람 결과 어땠어? 댓글에 적어줘.",
    "이 채점 글, 매주 올리는 게 나아? 댓글에 적어줘.",
)


def _result_hook(by_recipe, store_score):
    """첫 줄. 그 주 숫자에서 나온 사실만 쓴다 — 없는 성과를 쓰면 다음 주 숫자가 반박한다."""
    total = sum(r["entries"] for r in by_recipe.values())
    ranked = sum(r["ranked"] for r in by_recipe.values())
    bests = [r["best"] for r in by_recipe.values()]
    if store_score:
        bests.append(store_score["best"])
    best = max(bests) if bests else 0
    if ranked:
        return f"댓글로 나간 번호 {total}개 중 {ranked}개가 등수권에 들었습니다."
    if total and best >= 4:
        return f"댓글 번호 {total}개, 당첨은 없고 제일 가까운 게 {best}개 일치였습니다."
    if total:
        return f"댓글 번호 {total}개 전부 등수권 밖이었습니다. 맞은 것만 골라 올리지 않습니다."
    if store_score:
        return f"이번 주는 명당 5게임만 채점했습니다. 최고 {store_score['best']}개 일치."
    return "이번 주는 채점할 번호가 없었습니다."


def build_result_post(draw_no, numbers, bonus, store_score, by_recipe, table, weeks):
    # 이 글은 추첨 직후(토 21시~일)에만 나가므로 댓글 번호가 향하는 회차는 draw_no 다음이다.
    next_draw = draw_no + 1
    win_ids = recipe_winners(by_recipe)

    def compose(with_table=True, with_breakdown=True):
        lines = [
            f"[{draw_no}회 채점] " + _result_hook(by_recipe, store_score),
            COMBO_ASK.format(draw=next_draw),  # 접힘 앞 둘째 줄 — 댓글이 여기서 터진다
            "",
            f"당첨번호 {g.fmt(numbers)} + 보너스 {bonus:02d}",
        ]
        if store_score:
            lines.append(f"토요일 명당 5게임  {summary(store_score)}")
        if by_recipe:
            lines.append("")
            if with_breakdown:
                for rid in recipes.ORDER:
                    if rid in by_recipe:
                        r = by_recipe[rid]
                        lines.append(
                            f"{recipes.KOREAN_NAME[rid]}  {r['entries']}명 중 {r['ranked']}명 등수권·최고{r['best']}개")
            win_names = " · ".join(recipes.KOREAN_NAME[rid] for rid in win_ids)
            lines.append(f"이번 주 1위: {win_names}" + (" (공동)" if len(win_ids) > 1 else ""))
            # 1회차 표본은 거칠다(5게임이면 회차당 기대 적중 0.8개) — "1위니까 다음 주도 X"로
            # 읽히면 안 된다. 순위는 매주 뒤집히고 확률은 안 바뀐다는 걸 같은 글에 못 박는다.
            lines.append("순위는 회차마다 뒤집힘 — 어느 분석법도 확률을 바꾸진 않음.")
        else:
            lines.append("이번 주는 분석법 댓글 번호가 없어서 분석법 순위는 없음")
        if table and with_table:
            lines.append("누적 1위: " + " · ".join(f"{recipes.KOREAN_NAME[rid]} {n}" for rid, n in table))
        # 댓글 질문은 맨 끝이 아니라 맺음말 바로 앞 — 접힘을 연 사람이 마지막으로 보는 줄.
        lines += ["", RESULT_QUESTIONS[draw_no % len(RESULT_QUESTIONS)],
                  f"기록 {weeks}주째. 팔로우하면 매주 이 채점 글이 뜸."]
        return "\n".join(lines)

    # 분석법이 다섯 개 다 걸린 주엔 전체 포맷이 500자를 넘을 수 있다. 덜 중요한 줄부터 뺀다.
    for kw in ({}, {"with_table": False}, {"with_table": False, "with_breakdown": False}):
        text = compose(**kw)
        if len(text) <= LIMIT:
            return text, win_ids
    raise AssertionError(f"결과 글 {len(text)}자 — {LIMIT}자 초과")


def day_reply(draw_no, sc):
    """토요일 명당 글의 자체 채점 답글(명당은 몸통 5게임을 그대로 유지한다)."""
    if sc["ranks"]:
        won = " · ".join(f"{r}등" for r in sc["ranks"])
        return f"{draw_no}회 채점: 이 글에서 {won} 나옴! 최고 {sc['best']}개 일치({sc['best_game']}게임)"
    return f"{draw_no}회 채점: 최고 {sc['best']}개 일치({sc['best_game']}게임). 당첨은 없음. 다음 주에 다시."


def recipe_reply(draw_no, recipe_id, by_recipe):
    """월~금 분석법 글에 다는 답글. 댓글로 나간 번호들의 성적이다(그 글의 몸통 게임이 아니다)."""
    r = by_recipe.get(recipe_id)
    if not r or not r["entries"]:
        return f"{draw_no}회 채점: 이 글 댓글로 나간 번호가 없어서 집계할 게 없음"
    if r["ranked"]:
        return f"{draw_no}회 채점: 댓글 {r['entries']}명 중 {r['ranked']}명 등수권! 최고 {r['best']}개 일치"
    return f"{draw_no}회 채점: 댓글 {r['entries']}명, 최고 {r['best']}개 일치. 등수권은 없음"


def fetch_winning(draw_no):
    """(번호 6개, 보너스). 아직 안 올라왔으면 None."""
    req = urllib.request.Request(MIRROR.format(draw_no), headers={"User-Agent": "gzclab-threads"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            d = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise
    if d.get("draw_no") != draw_no or len(d.get("numbers", [])) != 6:
        return None
    return sorted(d["numbers"]), d["bonus_no"]


# ---------- 실행 ----------

def kst(now):
    return now.astimezone(g.KST)


def history_or_none(dry=False):
    """레시피 분석에 쓸 전체 당첨 이력. 미러가 죽으면 None — 월~금 글은 번호 없이는 못 쓴다."""
    try:
        draws = lotto_stats.fetch_all()
        return sorted(draws.items())
    except Exception as e:
        print(f"미러 조회 실패: {e}", file=sys.stderr)
        if not dry:
            publish.telegram(f"⚠️ 번호 글용 당첨 이력 조회 실패 — 이번 틱은 건너뜀\n{e}")
        return None


def run_daily(now, dry):
    local = kst(now)
    wd = local.weekday()  # 0=월 … 6=일
    if wd == 6:
        print("일요일 — 번호 글 없음")
        return 0
    day = DAYS[wd]
    if day == "sat" and local.hour >= SAT_CUTOFF_HOUR:
        print("토요일 판매 마감 뒤 — 명당 번호 글 건너뜀")
        return 0
    draw_no = g.upcoming_draw_no(now)
    history = None
    if day != "sat":
        history = history_or_none(dry)
        if history is None:
            return 1
    text, games, meta = build_daily(draw_no, day, history)

    if dry:
        print(text)
        print(f"--- {len(text)}자")
        return 0

    picks = load(PICKS, {})
    entry = picks.setdefault(str(draw_no), {"days": {}})["days"].get(day)
    if entry and entry.get("post_id"):
        print(f"{draw_no}회 {day} 이미 발행됨 — 아무것도 하지 않음")
        return 0

    try:
        post_id = publish.publish(text)
    except Exception as e:
        print(e, file=sys.stderr)
        publish.telegram(f"❌ 천재 번호 글 발행 실패 ({draw_no}회 {DAY_KO[day]})\n{e}")
        raise

    # 본문 성공을 먼저 기록한다. 링크 답글에서 죽어도 다음 실행이 본문을 또 올리지 않게.
    picks[str(draw_no)]["days"][day] = {**meta, "games": games, "post_id": post_id, "posted_at": utc_iso()}
    save(PICKS, picks)
    combo = meta["kind"] == "method"  # 번호가 본문에 없는 글은 댓글 답글로만 나간다
    record_in_queue(f"picks-{draw_no}-{day}", text, post_id, draw_no,
                    reply_mode="combo" if combo else None,
                    genius=meta["genius"] if combo else None)

    # 예전엔 토요일에만 링크를 달았다. 그 결과 도달 1·3위 글(9/28 월 32,012, 9/30 수
    # 12,987)에 클릭할 링크가 하나도 없었다. 링크 답글이 도달을 죽이지 않는 건
    # 9/28 김포 글(22,158, 링크 답글 있음)로 확인됐다. 매일 단다.
    try:
        publish.link_reply(f"picks-{draw_no}-{day}", f"{LINK_LEAD}\n{LINK}", post_id)
    except Exception as e:
        print(e, file=sys.stderr)
        publish.telegram(f"⚠️ 번호 글은 올랐는데 링크 답글 실패\n{e}")

    publish.telegram(f"✅ {draw_no}회 {DAY_KO[day]}요일 번호 글 발행됨\nhttps://www.threads.net/@gzclab")
    return 0


def run_result(now, dry, draw_no=None):
    draw_no = draw_no or g.upcoming_draw_no(now) - 1
    picks = load(PICKS, {})
    week = picks.get(str(draw_no))
    if not week or not week.get("days"):
        print(f"{draw_no}회 글이 하나도 없음 — 채점할 것 없음")
        return 0
    store = week["days"].get("sat")
    store = store if store and store.get("post_id") else None
    # 월~금(분석법) 글은 몸통에 게임이 없다 — 채점은 댓글로 나간 번호(comment_picks.json)로 한다.
    method_days = {d: week["days"][d] for d in DAYS[:5] if week["days"].get(d, {}).get("post_id")}
    if not store and not method_days:
        print(f"{draw_no}회 글이 하나도 없음 — 채점할 것 없음")
        return 0

    if not week.get("result"):
        got = fetch_winning(draw_no)
        if not got:
            local = kst(now)
            late = (local.weekday(), local.hour) >= RESULT_GIVE_UP
            print(f"{draw_no}회 당첨번호 아직 없음", file=sys.stderr)
            if late and not dry:
                publish.telegram(f"❌ {draw_no}회 당첨번호를 못 받아 결과 글을 못 올렸습니다. 미러({MIRROR.format(draw_no)}) 확인.")
                return 1
            return 0
        week["result"] = {"numbers": got[0], "bonus": got[1]}
        if not dry:
            save(PICKS, picks)

    numbers, bonus = week["result"]["numbers"], week["result"]["bonus"]
    if store:
        store.setdefault("score", score(store["games"], numbers, bonus))
    by_recipe = recipe_result(draw_no, numbers, bonus)

    if not week["result"].get("post_id"):
        # 이번 주 1위도 누적 집계(recipe_standings)에 바로 반영해야 글에 쓸 숫자가 맞는다.
        win_ids = recipe_winners(by_recipe)
        week["recipe_result"] = {"winners": win_ids}
        weeks = sum(1 for w in picks.values() if w.get("result", {}).get("post_id")) + 1
        text, _ = build_result_post(
            draw_no, numbers, bonus, store.get("score") if store else None,
            by_recipe, recipe_standings(picks), weeks)

        if dry:
            print(text)
            print(f"--- {len(text)}자")
            if store:
                print(f"[sat 답글] {day_reply(draw_no, store['score'])}")
            for d in method_days:
                print(f"[{d} 답글] {recipe_reply(draw_no, recipes.ORDER[DAYS.index(d)], by_recipe)}")
            return 0

        try:
            post_id = publish.publish(text)
        except Exception as e:
            print(e, file=sys.stderr)
            publish.telegram(f"❌ {draw_no}회 결과 글 발행 실패\n{e}")
            raise
        week["result"].update({"post_id": post_id, "posted_at": utc_iso()})
        save(PICKS, picks)
        # reply_mode=combo: 결과 글에 댓글 질문을 몰아줬으니(2026-10-14) 지역을 말하지 않은
        # 댓글에도 다음 회차 번호 1게임을 답으로 단다. genius는 넣지 않는다 — 이 글 댓글
        # 번호는 특정 분석법 것이 아니라서 분석법 성적 집계에 섞이면 안 된다.
        record_in_queue(f"picks-{draw_no}-result", text, post_id, draw_no, reply_mode="combo")
        try:
            publish.link_reply(f"picks-{draw_no}-result", f"{LINK_LEAD}\n{LINK}", post_id)
        except Exception as e:
            print(e, file=sys.stderr)
        win_label = " · ".join(recipes.KOREAN_NAME[r] for r in win_ids) or "없음(댓글 번호 없음)"
        publish.telegram(f"🏁 {draw_no}회 결과 글 발행됨. 분석법 1위: {win_label}")

    if dry:
        return 0
    # 명당·분석법 글에 채점 답글. 중간에 죽어도 다음 실행이 빠진 것만 채운다.
    if store and not store.get("result_reply_id"):
        try:
            store["result_reply_id"] = publish.publish(day_reply(draw_no, store["score"]), reply_to=store["post_id"])
            save(PICKS, picks)
        except Exception as e:
            print(e, file=sys.stderr)
            publish.telegram(f"⚠️ {draw_no}회 토 글 채점 답글 실패\n{e}")
    for day, entry in method_days.items():
        if entry.get("result_reply_id"):
            continue
        try:
            msg = recipe_reply(draw_no, recipes.ORDER[DAYS.index(day)], by_recipe)
            entry["result_reply_id"] = publish.publish(msg, reply_to=entry["post_id"])
            save(PICKS, picks)
        except Exception as e:
            print(e, file=sys.stderr)
            publish.telegram(f"⚠️ {draw_no}회 {DAY_KO[day]} 글 채점 답글 실패\n{e}")
    return 0


# ---------- 흐름 정리 글 댓글 번호 채점 글 ----------
# 흐름 정리 글(일요일 저녁) 댓글로 나간 번호를 그 회차 추첨 뒤 한 번 채점해서 올린다. 같은 글에
# "댓글 남기면 번호 1게임" 구조(combo)를 붙여 다음 회차 홍보를 겸한다. 채점만 올린 글(result)은
# 도달이 300~900이었고 댓글 구조 글만 댓글이 터졌다. 번호는 분석법이 아니라 닉네임 시드 무작위
# 조합(lotto_gen.store_game)이다 — 글에 분석법 성적처럼 쓰지 않는다. 닉네임은 앞만 남기고 가린다.
GRADE_HOUR = 10  # 일요일 10시(KST) 이후, 직전 회차 흐름 정리 글 댓글 번호를 채점
GRADE_ONE_OFF = {1245: datetime.datetime(2026, 10, 14, 1, 0, tzinfo=g.KST)}  # 이번 주분만 새벽 1시
_REPLY_NUMS = re.compile(r"((?:\d{2}[ ,·]+){5}\d{2})")


def conversation_all(media_id, token):
    """글의 댓글 전체(페이지를 끝까지 따라간다). auto_reply.conversation은 첫 페이지만 본다."""
    url = (f"{publish.API}/{media_id}/conversation?fields=id,text,username&limit=100"
           f"&access_token={urllib.parse.quote(token)}")
    items = []
    for _ in range(30):
        with urllib.request.urlopen(url, timeout=30) as r:
            j = json.load(r)
        items += j.get("data", [])
        url = j.get("paging", {}).get("next")
        if not url:
            break
    return items


def comment_entries(items, me="gzclab"):
    """내 답글에서 {"name","numbers","reply_id"}를 읽는다.

    reply_id가 필요한 이유: 당첨된 사람에게 "너 몇 등이야"를 알려주려면 그 사람 자리에
    답글을 달아야 한다. 내 답글에 다시 답글을 달면 그 사람 알림으로 간다(그 사람 댓글
    아래 묶이기 때문). 원래 댓글 id는 내 답글 쪽에서 알 수 없다.
    """
    out = []
    for i in items:
        if i.get("username") != me or not i.get("text"):
            continue
        m = _REPLY_NUMS.search(i["text"])
        if not m:
            continue
        nums = sorted(int(x) for x in re.findall(r"\d{2}", m.group(1)))
        if len(nums) == 6:
            out.append({"name": i["text"].split("아 ")[0],
                        "numbers": nums,
                        "reply_id": i.get("id")})
    return out


def comment_games(items, me="gzclab"):
    """(닉네임, 번호 6개) 목록. 채점·집계는 이것만 쓴다."""
    return [(e["name"], e["numbers"]) for e in comment_entries(items, me)]


def mask_name(name):
    return (name[:3] if len(name) > 4 else name[:1]) + "***"


# ---------- 누적 당첨 실적 ----------
# 왜 기록하나 (2026-10-26 유저 지적): 댓글로 번호를 받아간 사람 중 실제로 당첨된 사람이
# 있다(1245회 4등 1명·5등 6명, 1246회 5등 1명, 1247회 5등 2명). 그런데 그 사실이 회차별
# 채점 글(조회 672~745)에만 있고, 조회가 수천~1만 나오는 흐름 정리 글에는 한 줄도 없었다.
# 실적을 picks.json에 모아 두고 흐름 정리 글에 한 줄로 얹는다.
#
# 쓸 수 있는 주장의 한계: 번호는 닉네임 시드 무작위 조합이다(lotto_gen.store_game).
# "이 번호가 잘 맞는다"는 거짓이고, 쓸 수 있는 건 "받아간 사람 중 당첨된 사람이 있다"는
# 사실뿐이다. 그래서 전체 게임 수를 반드시 같이 쓰고(비율을 숨기지 않는다), 5등이
# 5천원이라는 것도 밝힌다. 과장하면 다음 주 숫자가 반박한다.
RANK_PRIZE = {5: "5천원", 4: "5만원"}  # 1~3등은 금액이 회차마다 달라 쓰지 않는다


def save_grade_result(draw_no, games, winners):
    """회차별 채점 결과를 picks.json에 남긴다. {games: 68, ranks: {"5": 2}}"""
    picks = load(PICKS, {})
    entry = picks.setdefault(str(draw_no), {"days": {}}).setdefault("stats", {})
    entry["grade_result"] = {
        "games": len(games),
        "ranks": {str(r): len(v) for r, v in sorted(winners.items())},
    }
    save(PICKS, picks)


def win_totals(picks=None):
    """누적 실적. {"draws": 3, "games": 332, "ranks": {4: 1, 5: 9}}"""
    picks = load(PICKS, {}) if picks is None else picks
    draws = games = 0
    ranks = {}
    for week in picks.values():
        gr = (week.get("stats") or {}).get("grade_result")
        if not gr:
            continue
        draws += 1
        games += gr.get("games", 0)
        for r, n in (gr.get("ranks") or {}).items():
            ranks[int(r)] = ranks.get(int(r), 0) + n
    return {"draws": draws, "games": games, "ranks": ranks}


def win_line(picks=None):
    """흐름 정리 글에 얹는 누적 실적 한 줄. 아직 당첨이 없으면 None(없는 성과를 쓰지 않는다).

    문구 기준 (2026-10-26 유저 결정): 굳이 깎아내리지 않는다. "무작위 조합임" 같은
    군더더기 설명과 상금 액수는 빼고, 당첨 사실과 받는 방법만 세게 쓴다.

    다만 **전체 게임 수는 반드시 남긴다.** 이걸 빼면 "10명 당첨"만 남아서 로또에 실제 돈을
    쓰는 사람이 당첨률을 몇 배로 오해한다. 그 오해는 결국 계정 신뢰로 되돌아온다.
    그리고 확률이 올라간다는 식의 표현은 쓰지 않는다 — 번호는 닉네임 시드 조합이고
    실측상 무작위와 차이가 없다([[project_threads_copy_policy]]).
    """
    t = win_totals(picks)
    ranks = t["ranks"]
    if not ranks or not t["games"]:
        return None
    total = sum(ranks.values())
    detail = "\u00b7".join(f"{r}\ub4f1 {n}\uba85" for r, n in sorted(ranks.items()))
    return (f"\uc9c0\uae08\uae4c\uc9c0 \uc774 \uae00 \ub313\uae00\ub85c \ub098\uac04 \ubc88\ud638 {t['games']}\uac8c\uc784 \uc911 "
            f"{total}\uba85 \ub2f9\ucca8({detail}). \ub2c9\ub124\uc784\ub9cc \uc8fc\uba74 \ub2e4\uc74c \ud68c\ucc28 \ubc88\ud638 \ubf51\uc544\uc90c.")


def grade_hook(draw_no, games, winners):
    """채점 글 첫 줄. 당첨이 있으면 그걸 먼저 말한다 — 묻혀 있던 게 이것이다.

    예전 첫 줄은 "1245회 흐름 정리 댓글로 나간 번호 181게임 채점 결과"였다. 정산 보고서처럼
    읽히고, 바로 아래 "0개 67명"이 먼저 나와서 대부분 꽝이라는 인상만 남았다(조회 745).
    """
    if not winners:
        return f"{draw_no}회 흐름 정리 글 댓글 {len(games)}게임은 전부 꽝이었습니다. 숨기지 않고 올립니다. (다른 글 댓글 번호는 결과 글에서 따로 채점)"
    best = min(winners)
    n = len(winners[best])
    who = f"{best}등 {n}명" if n > 1 else f"{best}등"
    return f"스레드 댓글로 받아간 번호에서 {who} 나왔습니다. ({draw_no}회, {len(games)}게임 중)"


def grade_winners(games, win, bonus):
    """{등수: [(닉네임, 번호, 일치수), ...]}. run_grade도 실적 기록에 같은 집계를 쓴다."""
    winners = collections.defaultdict(list)
    for name, nums in games:
        rank = rank_of(nums, win, bonus)
        if rank:
            winners[rank].append((name, nums, len(set(nums) & set(win))))
    return winners


def build_grade_post(draw_no, next_draw, games, win, bonus):
    dist = collections.Counter(len(set(nums) & set(win)) for _, nums in games)
    winners = grade_winners(games, win, bonus)
    ranks = " · ".join(f"{r}등 {len(winners[r])}게임" for r in sorted(winners)) or "당첨(5등 이상) 없음"
    if winners and not any(r in winners for r in (1, 2, 3)):
        ranks += " (1~3등은 없음)"

    def compose(with_names=True, with_dist=True):
        lines = [
            grade_hook(draw_no, games, winners),
            COMBO_ASK.format(draw=next_draw),
            "",
            ranks,
            f"당첨번호 {g.fmt(win)}",
        ]
        # 당첨자를 일치 분포보다 먼저 쓴다. 분포를 앞에 두면 "0개 67명"이 첫인상이 된다.
        if with_names and winners:
            lines.append("")
            for r in sorted(winners):
                if r <= 4:
                    for name, nums, hit in winners[r]:
                        lines.append(f"{r}등: {mask_name(name)}님 ({g.fmt(nums)}, {hit}개 일치)")
                else:
                    lines.append(f"{r}등: " + ", ".join(mask_name(n) for n, _, _ in winners[r]))
        if with_dist:
            lines += ["", "일치 개수별", " · ".join(f"{h}개 {dist[h]}" for h in sorted(dist))]
        lines += ["", "맞은 것만 골라 올린 거 아님. 나간 번호 전부 채점함."]
        return "\n".join(lines)

    for kw in ({}, {"with_dist": False}, {"with_names": False}, {"with_names": False, "with_dist": False}):
        text = compose(**kw)
        if len(text) <= LIMIT:
            return text
    raise AssertionError("채점 글이 500자를 넘음")


# ---------- 당첨자 본인에게 알리기 ----------
# 왜 (2026-10-26 유저 요청): 당첨된 사람 댓글이 아직 그 글에 그대로 있다. 등수를 알려주면
# 본인이 반응하고, 그 반응이 묶여 있는 글을 다시 띄운다. 채점 글 하나보다 이게 싸고 세다.
#
# 수령 방법을 같이 쓴다 — 5등 5천원·4등 5만원은 판매점에서 바로 받고, 1~3등은 농협은행에서
# 신분증을 내야 한다. 지급 기한은 지급개시일로부터 1년이다. 당첨된 걸 모르고 넘기면
# 알려준 의미가 없다.
WINNER_REPLY_CAP = 20  # 안전장치. 파싱이 틀어져 수백 건이 나가는 일을 막는다


def winner_reply(name, draw_no, rank, hits):
    """당첨자 한 명에게 보낼 답글."""
    prize = RANK_PRIZE.get(rank)
    if rank >= 4:
        how = f"{prize} — 복권 판매점에서 바로 받을 수 있어."
    else:
        how = "당첨금은 농협은행에서 신분증 내고 받으면 돼."
    return (f"{name}아 {draw_no}회 네 번호 채점했어. {hits}개 맞아서 {rank}등이야!\n"
            f"{how} 지급 기한은 1년이니까 꼭 받아가.")


def reply_to_winners(draw_no, entries, numbers, bonus):
    """당첨된 댓글 작성자에게 각각 답글. 이미 보낸 사람은 건너뛴다(회차당 한 번씩만)."""
    picks = load(PICKS, {})
    stats = picks.setdefault(str(draw_no), {"days": {}}).setdefault("stats", {})
    done = set(stats.get("winner_replies") or [])
    sent = 0
    for e in entries:
        if sent >= WINNER_REPLY_CAP:
            print(f"당첨자 답글 상한 {WINNER_REPLY_CAP}건 도달", file=sys.stderr)
            break
        rid = e.get("reply_id")
        if not rid or rid in done:
            continue
        rank = rank_of(e["numbers"], numbers, bonus)
        if not rank:
            continue
        hits = len(set(e["numbers"]) & set(numbers))
        try:
            publish.publish(winner_reply(e["name"], draw_no, rank, hits), reply_to=rid)
        except Exception as ex:
            # 한 명 실패가 나머지를 막으면 안 된다. 기록에 안 넣으니 다음 실행이 다시 시도한다.
            print(ex, file=sys.stderr)
            publish.telegram(f"⚠️ {draw_no}회 당첨자 답글 실패 ({e['name']})\n{ex}")
            continue
        done.add(rid)
        sent += 1
        # 한 건마다 저장한다. 중간에 죽어도 이미 보낸 사람에게 두 번 가지 않는다.
        stats["winner_replies"] = sorted(done)
        save(PICKS, picks)
    if sent:
        publish.telegram(f"🎉 {draw_no}회 당첨자 {sent}명에게 답글 보냄")
    return sent


def run_grade(now, dry, draw_no):
    """draw_no회 흐름 정리 글 댓글 번호를 채점해서 올린다. 회차당 한 번."""
    queue = load(QUEUE, [])
    src = next((p for p in queue if p["id"] == f"picks-{draw_no}-stats" and p.get("post_id")), None)
    if not src:
        print(f"{draw_no}회 흐름 정리 글 기록 없음 — 채점 글 건너뜀")
        return 0
    if load(PICKS, {}).get(str(draw_no), {}).get("stats", {}).get("grade_post_id"):
        return 0
    win = fetch_winning(draw_no)
    if not win:
        print(f"{draw_no}회 당첨번호가 아직 미러에 없음")
        return 0
    numbers, bonus = win
    entries = comment_entries(conversation_all(src["post_id"], publish.TOKEN))
    games = [(e["name"], e["numbers"]) for e in entries]
    if not games:
        print(f"{draw_no}회 흐름 정리 글에서 읽은 번호가 없음")
        return 0
    text = build_grade_post(draw_no, g.upcoming_draw_no(now), games, numbers, bonus)
    if dry:
        print(text)
        print(f"--- {len(text)}자")
        return 0
    try:
        post_id = publish.publish(text)
    except Exception as e:
        print(e, file=sys.stderr)
        publish.telegram(f"❌ {draw_no}회 흐름 정리 댓글 채점 글 발행 실패\n{e}")
        raise
    picks = load(PICKS, {})
    picks.setdefault(str(draw_no), {"days": {}}).setdefault("stats", {})["grade_post_id"] = post_id
    save(PICKS, picks)
    # 누적 실적에 더한다. 이 숫자가 흐름 정리 글의 사회적 증거 한 줄이 된다.
    save_grade_result(draw_no, games, grade_winners(games, numbers, bonus))
    record_in_queue(f"picks-{draw_no}-grade", text, post_id, g.upcoming_draw_no(now), reply_mode="combo")
    publish.telegram(f"📊 {draw_no}회 흐름 정리 댓글 채점 글 발행됨")
    # 채점 글이 올라간 뒤에 당첨자 본인에게 알린다. 여기서 죽어도 채점 글은 이미 남아 있고,
    # 보낸 사람은 기록되므로 다음 실행이 빠진 사람만 채운다.
    try:
        reply_to_winners(draw_no, entries, numbers, bonus)
    except Exception as e:
        print(e, file=sys.stderr)
        publish.telegram(f"⚠️ {draw_no}회 당첨자 답글 단계 실패\n{e}")
    return 0


def grade_preview(draw_no, posts=("stats", "mid")):
    """채점 글을 올리지 않고 숫자만 본다(유저 질문용). {글: {games, ranks, winners}}.

    흐름 정리 글(stats)과 수요일 중간 점검(mid) 댓글에 내가 단 번호를 읽어 당첨번호와 맞춘다.
    """
    win = fetch_winning(draw_no)
    if not win:
        return None
    numbers, bonus = win
    queue = load(QUEUE, [])
    out = {"draw": draw_no, "numbers": numbers, "bonus": bonus}
    for kind in posts:
        src = next((p for p in queue if p["id"] == f"picks-{draw_no}-{kind}" and p.get("post_id")), None)
        if not src:
            continue
        games = comment_games(conversation_all(src["post_id"], publish.TOKEN))
        w = grade_winners(games, numbers, bonus)
        out[kind] = {
            "games": len(games),
            "ranks": {str(r): len(v) for r, v in sorted(w.items())},
            "match_dist": {str(k): v for k, v in sorted(collections.Counter(
                len(set(n) & set(numbers)) for _, n in games).items())},
            "winners": [{"rank": r, "name": mask_name(n), "numbers": nums} for r, v in sorted(w.items())
                        for n, nums, _ in v],
        }
    return out


STATS_HOUR = 18  # 일요일 18시 이후 흐름 정리 글
STATS_GIVE_UP_HOUR = 20  # 이때도 지난 회차 번호가 미러에 없으면 알린다


def run_stats(now, dry):
    """다음 회차 흐름 정리 글. 지난 회차까지의 실제 당첨번호로 매주 새로 계산한다."""
    draw_no = g.upcoming_draw_no(now)
    picks = load(PICKS, {})
    if picks.get(str(draw_no), {}).get("stats", {}).get("post_id"):
        print(f"{draw_no}회 흐름 글 이미 발행됨 — 아무것도 하지 않음")
        return 0
    draws = lotto_stats.fetch_all()
    if draw_no - 1 not in draws:
        print(f"{draw_no - 1}회 번호가 아직 미러에 없음", file=sys.stderr)
        if not dry and kst(now).hour >= STATS_GIVE_UP_HOUR:
            publish.telegram(f"❌ {draw_no - 1}회 번호가 미러에 없어 흐름 정리 글을 못 올렸습니다.")
            return 1
        return 0
    # 누적 당첨 실적을 한 줄 얹는다. 회차별 채점 글은 조회가 672~745인데 이 글은 수천~1만이라,
    # 실적이 사람들 눈에 닿는 곳은 여기다(2026-10-26).
    text = lotto_stats.build_post(lotto_stats.analyze(draws, draw_no - 1), extra=win_line())
    if dry:
        print(text)
        print(f"--- {len(text)}자")
        return 0
    try:
        post_id = publish.publish(text)
    except Exception as e:
        print(e, file=sys.stderr)
        publish.telegram(f"❌ {draw_no}회 흐름 정리 글 발행 실패\n{e}")
        raise
    picks = load(PICKS, {})  # 채점이 같은 실행에서 파일을 바꿨을 수 있다
    picks.setdefault(str(draw_no), {"days": {}})["stats"] = {"post_id": post_id, "posted_at": utc_iso()}
    save(PICKS, picks)
    # reply_mode=combo: 지역 이름이 없어도 댓글마다 조합 1게임을 답으로 단다.
    record_in_queue(f"picks-{draw_no}-stats", text, post_id, draw_no, reply_mode="combo")
    publish.telegram(f"📈 {draw_no}회 흐름 정리 글 발행됨")
    return 0


def run_auto(now, dry):
    """cron 한 개로 돌린다. 월~토 낮엔 번호 글, 토 21시 이후~일요일엔 채점."""
    local = kst(now)
    wd = local.weekday()
    code = 0
    pick_time = SAT_PICK_TIME if wd == 5 else PICK_TIME
    if wd <= 5 and (local.hour, local.minute) >= pick_time and (wd <= 4 or local.hour < SAT_CUTOFF_HOUR):
        code |= run_daily(now, dry)
    if (wd == 5 and local.hour >= 21) or wd == 6:
        code |= run_result(now, dry)
    if wd == 6 and local.hour >= STATS_HOUR:
        code |= run_stats(now, dry)
    if wd == 6 and local.hour >= GRADE_HOUR:
        code |= run_grade(now, dry, g.upcoming_draw_no(now) - 1)
    for d, when in GRADE_ONE_OFF.items():
        if local >= when:
            code |= run_grade(now, dry, d)
    return code


def main(argv):
    mode = argv[0] if argv and not argv[0].startswith("--") else "auto"
    dry = "--dry" in argv
    now = datetime.datetime.now(datetime.timezone.utc)
    if "--now" in argv:
        now = datetime.datetime.fromisoformat(argv[argv.index("--now") + 1])
    draw = int(argv[argv.index("--draw") + 1]) if "--draw" in argv else None

    if mode == "daily":
        return run_daily(now, dry)
    if mode == "result":
        return run_result(now, dry, draw)
    if mode == "stats":
        return run_stats(now, dry)
    if mode == "grade":
        return run_grade(now, dry, draw or g.upcoming_draw_no(now) - 1)
    if mode == "auto":
        return run_auto(now, dry)
    print(__doc__)
    return 2


if __name__ == "__main__":
    import os

    token = os.environ.get("THREADS_TOKEN")
    if not token and "--dry" not in sys.argv:
        print("THREADS_TOKEN 미설정 — 아무것도 하지 않음", file=sys.stderr)
        sys.exit(0)
    publish.TOKEN = token
    sys.exit(main(sys.argv[1:]))
