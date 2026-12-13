"""아최핫 Threads 토큰을 받아서 GitHub 시크릿에 바로 넣는다. 토큰 값은 어디에도 안 남긴다.

토큰은 화면·로그·파일에 찍지 않는다. 받은 값은 메모리에만 두고 `gh secret set`의
표준입력으로 흘려보낸다(명령줄 인자로 주면 프로세스 목록에 보인다). 붙여넣는 입력도
가린다(getpass). 에러 본문을 찍을 때는 토큰처럼 보이는 긴 문자열을 마스킹한다.

앱 ID·시크릿은 key.txt에서 읽는다(gitignore 대상, git에 올라가지 않는다).

쓰는 법 — 둘 중 하나. 아최핫 계정으로 로그인하는 건 사람이 해야 한다.

  1) 토큰 생성기에서 받은 토큰을 넣기 (리디렉션 설정이 필요 없어 가장 안 막힌다)
       python setup_hotdeal_token.py --paste
     Meta 앱 대시보드 → Threads API → 설정 맨 아래 `사용자 토큰 생성기` →
     아최핫 줄의 생성 버튼 → 나온 토큰을 이 스크립트에 붙여넣는다(이미 장기 토큰이다).

  2) 인증 창(OAuth)으로 직접 받기 — 스코프를 골라야 할 때
       python setup_hotdeal_token.py --redirect https://gzclab.com/threads-callback
     브라우저가 열리면 아최핫으로 로그인하고 '허용'을 누른다. 주소창의 주소 전체를
     이 스크립트에 붙여넣으면 코드 → 단기 토큰 → 장기 토큰까지 교환한다.
     리디렉션 주소는 Meta 앱에 미리 등록돼 있어야 한다(없으면 error_code 4476001).

       python setup_hotdeal_token.py --selftest   네트워크 없이 파싱·마스킹만 점검
"""

import getpass
import json
import pathlib
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

GRAPH = "https://graph.threads.net"
AUTHORIZE = "https://threads.net/oauth/authorize"
KEY = pathlib.Path(__file__).with_name("key.txt")
# hotdeal.py가 쓰는 것만. 나중에 아최핫에도 자동답글·조회수 수집을 붙일 거면
# --scopes 로 threads_read_replies,threads_manage_insights 를 같이 받아두면 재인증이 없다.
SCOPES = "threads_basic,threads_content_publish,threads_manage_replies"
SECRET_TOKEN = "HOTDEAL_THREADS_TOKEN"
SECRET_USER = "HOTDEAL_USERNAME"


def mask(text):
    """에러 본문에 토큰이 섞여 나와도 화면에 남지 않게 긴 문자열을 가린다."""
    return re.sub(r"[A-Za-z0-9_\-]{40,}", "<가림>", str(text))


def app_keys():
    """key.txt에서 Threads 앱 ID와 앱 시크릿. 라벨 다음 줄이 값이다."""
    if not KEY.exists():
        sys.exit(f"{KEY.name} 없음 — Threads 앱 ID/시크릿을 찾을 수 없다")
    lines = [l.strip() for l in KEY.read_text(encoding="utf-8").splitlines()]
    out = {}
    for i, line in enumerate(lines):
        if "Threads" not in line:
            continue
        nxt = next((v for v in lines[i + 1:] if v), None)
        if "앱 ID" in line:
            out["id"] = nxt
        elif "시크릿" in line:
            out["secret"] = nxt
    if not (out.get("id") and out.get("secret")):
        sys.exit(f"{KEY.name}에서 Threads 앱 ID/시크릿을 못 찾았다 — 라벨 줄을 확인할 것")
    return out


def code_from(pasted):
    """붙여넣은 주소에서 code만 꺼낸다. 주소 전체든 코드만이든 받는다.

    Threads는 코드 끝에 `#_`를 붙여 돌려준다. 그대로 교환하면 거절된다.
    """
    pasted = pasted.strip().strip('"').strip("'")
    if not pasted:
        return None
    if "://" in pasted or "?" in pasted:
        # 주소를 붙여넣은 경우. code가 없으면(허용을 안 눌렀거나 거부한 경우) 주소
        # 전체를 코드로 착각해 교환을 시도하면 안 된다 — 없으면 없다고 한다.
        q = urllib.parse.urlparse(pasted)
        got = (urllib.parse.parse_qs(q.query).get("code", [None])[0]
               or urllib.parse.parse_qs(q.fragment).get("code", [None])[0])
        if not got:
            err = (urllib.parse.parse_qs(q.query).get("error_description")
                   or urllib.parse.parse_qs(q.query).get("error") or [None])[0]
            if err:
                print(f"인증이 거절됐습니다: {err}", file=sys.stderr)
            return None
        pasted = got
    return pasted.split("#")[0].strip() or None


def repo():
    url = subprocess.run(["git", "remote", "get-url", "origin"],
                         capture_output=True, text=True).stdout.strip()
    m = re.search(r"github\.com[:/](.+?)(?:\.git)?$", url)
    if not m:
        sys.exit("origin 저장소를 못 읽었다 — --repo 로 직접 지정할 것")
    return m.group(1)


def post(path, params):
    body = urllib.parse.urlencode(params).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(f"{GRAPH}/{path}", data=body), timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        sys.exit(f"{path} 실패 {e.code}: {mask(e.read().decode(errors='replace')[:400])}")


def get(path, params):
    qs = urllib.parse.urlencode(params)
    try:
        with urllib.request.urlopen(f"{GRAPH}/{path}?{qs}", timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        sys.exit(f"{path} 실패 {e.code}: {mask(e.read().decode(errors='replace')[:400])}")


def oauth_token(redirect, scopes):
    """인증 창 → 코드 → 단기 토큰 → 장기 토큰. 토큰은 돌려주기만 하고 찍지 않는다."""
    keys = app_keys()
    url = f"{AUTHORIZE}?" + urllib.parse.urlencode({
        "client_id": keys["id"], "redirect_uri": redirect,
        "scope": scopes, "response_type": "code"})
    print("브라우저를 엽니다. ① 아최핫 계정으로 로그인 ② '허용' 클릭")
    print("열리지 않으면 이 주소를 직접 열 것:\n" + url + "\n")
    webbrowser.open(url)
    print("'허용'을 누르면 주소창이 " + redirect + "?code=... 로 바뀝니다.")
    print("그 주소를 전체 복사해서 아래에 붙여넣으세요(화면에 아무것도 보이지 않는 게 정상):")
    code = code_from(getpass.getpass("주소 붙여넣기: "))
    if not code:
        sys.exit("코드를 못 읽었다 — 주소에 code=... 가 있는지 확인할 것")
    short = post("oauth/access_token", {
        "client_id": keys["id"], "client_secret": keys["secret"],
        "grant_type": "authorization_code", "redirect_uri": redirect, "code": code})
    if "access_token" not in short:
        sys.exit(f"단기 토큰 교환 실패: {mask(json.dumps(short, ensure_ascii=False))}")
    long = get("access_token", {"grant_type": "th_exchange_token",
                                "client_secret": keys["secret"],
                                "access_token": short["access_token"]})
    if "access_token" not in long:
        sys.exit(f"장기 토큰 교환 실패: {mask(json.dumps(long, ensure_ascii=False))}")
    return long["access_token"], long.get("expires_in")


def set_secret(name, value, target):
    """값은 표준입력으로만 넘긴다 — 명령줄에 쓰면 프로세스 목록에 보인다."""
    r = subprocess.run(["gh", "secret", "set", name, "--repo", target],
                       input=value.encode(), capture_output=True)
    if r.returncode != 0:
        sys.exit(f"{name} 등록 실패: {mask(r.stderr.decode(errors='replace'))}")
    print(f"  ✅ {name} 등록됨")


def selftest():
    assert code_from("https://gzclab.com/cb?code=ABC123#_") == "ABC123"
    assert code_from("https://gzclab.com/cb?code=ABC123&state=x") == "ABC123"
    assert code_from("  ABC123#_  ") == "ABC123"
    assert code_from('"https://gzclab.com/cb?code=A#_"') == "A"
    assert code_from("") is None
    assert code_from("https://gzclab.com/cb?error=access_denied") is None
    assert mask("err THAAZB0B" + "x" * 50) == "err <가림>"
    assert mask("code 10: permission") == "code 10: permission"
    print("selftest ok")


def main(argv):
    if "--selftest" in argv:
        selftest()
        return 0

    target = argv[argv.index("--repo") + 1] if "--repo" in argv else repo()
    want = argv[argv.index("--handle") + 1].lstrip("@") if "--handle" in argv else None
    scopes = argv[argv.index("--scopes") + 1] if "--scopes" in argv else SCOPES
    print(f"대상 저장소: {target}")

    if "--paste" in argv:
        print("토큰 생성기에서 받은 아최핫 토큰을 붙여넣으세요(화면에 안 보이는 게 정상):")
        token, expires = getpass.getpass("토큰 붙여넣기: ").strip(), None
        if not token:
            sys.exit("토큰이 비었다")
    elif "--redirect" in argv:
        token, expires = oauth_token(argv[argv.index("--redirect") + 1], scopes)
    else:
        sys.exit(__doc__)

    # 이 토큰이 정말 아최핫인지 확인한다. gzclab 토큰을 잘못 넣으면 여기서 걸린다.
    who = get("v1.0/me", {"fields": "id,username", "access_token": token})
    user = who.get("username")
    if not user:
        sys.exit(f"계정을 확인할 수 없다: {mask(json.dumps(who, ensure_ascii=False))}")
    if want and user != want:
        sys.exit(f"계정 불일치: 토큰은 @{user}, 기대한 계정은 @{want} — 등록하지 않았다")
    print(f"\n이 토큰의 계정: @{user}")
    if expires:
        print(f"만료: 약 {int(expires) // 86400}일 뒤 (일요일마다 자동 갱신됨)")
    if not want and input(f"@{user} 로 등록합니다. 맞으면 y: ").strip().lower() != "y":
        sys.exit("취소했다 — 아무것도 등록하지 않았다")

    set_secret(SECRET_TOKEN, token, target)
    set_secret(SECRET_USER, user, target)
    print(f"\n끝났습니다. 다음 5분 틱부터 아최핫 단계가 돕니다(hotdeal.json이 전부 draft면 아무것도 안 올라감).")
    print(f"확인: gh secret list --repo {target}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
