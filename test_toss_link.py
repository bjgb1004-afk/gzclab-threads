"""Self-check: run `python test_toss_link.py`. 네트워크 없음."""

import json
import os
import pathlib
import tempfile

import hotdeal
import toss_link

os.environ.update(TOSS_ACCESS_KEY="ak", TOSS_SECRET_KEY="sk", TOSS_PUBLISHER_ID="pub-uuid")


def run_once(items, responses):
    tmp = pathlib.Path(tempfile.mkdtemp()) / "hotdeal.json"
    tmp.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    hotdeal.QUEUE = tmp
    sent, notes = [], []

    def fake_post(url, data, headers):
        sent.append((url, data))
        return responses.pop(0)

    toss_link._post = fake_post
    toss_link.telegram = notes.append
    code = toss_link.run()
    return code, sent, notes, json.loads(tmp.read_text(encoding="utf-8"))


TOKEN = {"access_token": "t", "expires_in": 31535999}
OK = {"resultType": "SUCCESS", "success": {"tacaItemId": 99, "shortUrl": "https://toss.im/_m/abc"}}

# 상품 주소의 /t/숫자로 링크를 발급해 link를 채우고, 옵션 ID를 고정해 둔다
code, sent, notes, q = run_once(
    [{"id": "a", "status": "pending", "partner": "toss", "product_url": "https://toss.shopping/t/56322313"}],
    [TOKEN, OK])
assert code == 0
body = json.loads(sent[1][1])
assert body == {"landingType": "PRODUCT", "publisherId": "pub-uuid", "tacaId": 56322313}, body
assert q[0]["link"] == "https://toss.im/_m/abc" and q[0]["taca_item_id"] == 99, q
assert "발급 1개" in notes[0], notes
# 토큰 요청은 client_credentials + 키
assert b"grant_type=client_credentials" in sent[0][1] and b"client_id=ak" in sent[0][1], sent[0]

# 링크가 이미 있거나, 토스가 아니거나, published면 건드리지 않는다(토큰도 안 받는다)
code, sent, notes, q = run_once([
    {"id": "b", "status": "pending", "partner": "toss", "taca_id": 1, "link": "https://x"},
    {"id": "c", "status": "pending", "partner": "gmarket"},
    {"id": "d", "status": "published", "partner": "toss", "taca_id": 1},
], [])
assert sent == [] and notes == [], (sent, notes)

# 실패하면 link_error를 적고 알린다. 다음 실행은 같은 글을 다시 부르지 않는다
FAIL = {"resultType": "FAIL", "error": {"errorCode": "SHARELINK_OPENAPI_ACCESS_DENIED"}}
code, sent, notes, q = run_once([{"id": "e", "status": "draft", "partner": "toss", "taca_id": 5}], [TOKEN, FAIL])
assert code == 1 and "ACCESS_DENIED" in q[0]["link_error"] and "실패" in notes[0], (code, q, notes)
code, sent, notes, q = run_once(q, [])
assert sent == [], sent

# 상품 ID가 없으면 발급을 부르지 않고 실패로 적는다
code, sent, notes, q = run_once([{"id": "f", "status": "pending", "partner": "toss"}], [TOKEN])
assert len(sent) == 1 and "상품 ID 없음" in q[0]["link_error"], (sent, q)

print("ok")
