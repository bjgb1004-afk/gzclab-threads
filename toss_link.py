"""아최핫 토스 쉐어링크 자동 발급. hotdeal.json에서 partner=toss인데 link가 빈 글을 찾아 채운다.

토스 쉐어링크 Open API(sharelink-docs.toss.im, 2026-12-15 확인)를 쓴다. 공식 API라서
큐레이터 사이트를 긁는 방식과 달리 계정 제재 걱정이 없다.

  - 키: 쉐어링크 어드민(sharelink.toss.im) > 연동 > API 키 발급. 심사 없음.
    TOSS_ACCESS_KEY, TOSS_SECRET_KEY, TOSS_PUBLISHER_ID(회원 연동 ID)
  - 출발지 IP 등록 필수. 등록 안 된 IP에서 부르면 SHARELINK_OPENAPI_ACCESS_DENIED.
    GitHub Actions 러너는 IP가 매번 바뀌어서 여기서는 못 돈다 → 고정 IP가 있는 곳
    (집 PC 작업 스케줄러, 또는 고정 IP 서버의 self-hosted 러너)에서 돌린다.
  - 상품 지정: taca_id(상품 주소 .../t/{숫자}) 또는 taca_item_id. 같은 상품을 다시 요청하면
    토스가 기존 링크를 돌려준다(새 발급 한도도 안 깎임).
  - 상품 조회 API(베스트·하루특가)는 토스가 인증한 크리에이터만 쓸 수 있어 여기선 안 쓴다.

손으로 확인: python toss_link.py --check   토큰 받고 health만 부른다(링크 발급 안 함)
             python toss_link.py --dry     채울 글 목록만 보여준다
"""

import json
import os
import pathlib
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

import hotdeal

TOKEN_URL = "https://oauth2.cert.toss.im/token"
API = "https://sharelink.toss.im/openapi"
SCOPE = "sharelink:read sharelink:write"


def telegram(text):
    import publish  # publish는 Threads 토큰 없이도 import된다
    publish.telegram(text)


def _post(url, data, headers):
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code} {url}: {e.read().decode('utf-8', 'replace')[:300]}")


def _get(url, headers):
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def token():
    """client_credentials 토큰. 유효기간이 1년이라 호출마다 받지만 실행당 한 번만 받는다."""
    body = urllib.parse.urlencode({
        "grant_type": "client_credentials",
        "client_id": os.environ["TOSS_ACCESS_KEY"],
        "client_secret": os.environ["TOSS_SECRET_KEY"],
        "scope": SCOPE,
    }).encode()
    res = _post(TOKEN_URL, body, {"Content-Type": "application/x-www-form-urlencoded"})
    if "access_token" not in res:
        raise RuntimeError(f"토스 토큰 발급 실패: {res}")
    return res["access_token"]


def taca_ids(post):
    """글에서 상품 ID를 꺼낸다. taca_item_id가 우선, 없으면 taca_id나 상품 주소의 /t/숫자."""
    if post.get("taca_item_id"):
        return {"tacaItemId": int(post["taca_item_id"])}
    if post.get("taca_id"):
        return {"tacaId": int(post["taca_id"])}
    m = re.search(r"/t/(\d+)", post.get("product_url") or "")
    if m:
        return {"tacaId": int(m.group(1))}
    return None


def issue(tok, ids):
    """링크 하나 발급. 성공하면 (shortUrl, tacaItemId)."""
    payload = {"landingType": "PRODUCT", "publisherId": os.environ["TOSS_PUBLISHER_ID"], **ids}
    res = _post(f"{API}/links", json.dumps(payload).encode(),
                {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"})
    if res.get("resultType") != "SUCCESS":
        err = res.get("error") or {}
        raise RuntimeError(err.get("errorCode") or err.get("reason") or json.dumps(res, ensure_ascii=False))
    ok = res["success"]
    return ok["shortUrl"], ok.get("tacaItemId")


def targets(queue):
    """링크를 채워야 하는 글. 초안(draft)도 미리 채워 둔다 — 발행은 hotdeal.py가 status를 본다."""
    return [p for p in queue
            if p.get("partner") == "toss" and not p.get("link")
            and p.get("status") in ("pending", "draft") and not p.get("link_error")]


def run(dry=False):
    if not hotdeal.QUEUE.exists():
        return 0
    queue = json.loads(hotdeal.QUEUE.read_text(encoding="utf-8"))
    todo = targets(queue)
    if not todo:
        return 0
    if dry:
        for p in todo:
            print(p["id"], taca_ids(p) or "(상품 ID 없음)")
        return 0
    for key in ("TOSS_ACCESS_KEY", "TOSS_SECRET_KEY", "TOSS_PUBLISHER_ID"):
        if not os.environ.get(key):
            print(f"토스: {key} 없음 — 건너뜀", file=sys.stderr)
            return 0

    tok = token()
    done, failed = [], []
    for p in todo:
        ids = taca_ids(p)
        try:
            if not ids:
                raise RuntimeError("상품 ID 없음(taca_id 또는 product_url 필요)")
            p["link"], item = issue(tok, ids)
            if item:
                p["taca_item_id"] = item  # 다음부터 같은 옵션으로 요청하게 고정
            done.append(p["id"])
        except Exception as e:
            # 같은 오류로 매번 알림이 오지 않게 표시해 둔다. 고친 뒤 link_error를 지우면 다시 시도.
            p["link_error"] = str(e)[:200]
            failed.append(f"{p['id']}: {p['link_error']}")
        hotdeal.save(queue)

    if done:
        telegram(f"🔗 토스 링크 발급 {len(done)}개: {', '.join(done)}")
    if failed:
        telegram("❌ 토스 링크 발급 실패\n" + "\n".join(failed))
    return 1 if failed and not done else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if "--check" in sys.argv:
        t = token()
        print(json.dumps(_get(f"{API}/health", {"Authorization": f"Bearer {t}"}), ensure_ascii=False))
        sys.exit(0)
    sys.exit(run(dry="--dry" in sys.argv))
