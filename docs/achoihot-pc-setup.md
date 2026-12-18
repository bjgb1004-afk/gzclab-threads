# 집 PC 설정 지시서 — 아최핫 토스 링크 자동 발급 (2026-12-15)

집 PC(C:\Users\pc\Desktop\ideabox\gzclab-threads)에서 30분마다 `run_toss_link.ps1`이 돌아
hotdeal.json의 토스 글에 쉐어링크를 채우고 푸시한다. 발행은 지금처럼 GitHub Actions(tick.yml)가 한다.

## 0. 지비님이 이미 한 것 (2026-12-15)

- 토스 쉐어링크 가입, 어드민(sharelink.toss.im) > 연동 > API 키 발급까지 마침.
  Access Key, Secret Key, 회원 연동 ID 3개를 받아 집 PC 바탕화면 아이디어박스 폴더에
  `toss_keys.txt`로 저장함(저장소 밖). 키 발급 때 넣은 출발지 IP는 집 PC에서 확인한 공인 IP.
- 남은 것: 활동 채널 등록(스레드 @superdad.hotdeal, 오픈톡)이 안 됐으면 어드민에서 지비님이 한다.

## 1. PC 세션(Claude Code)이 할 일

1. 저장소 폴더에서 이 브랜치를 받는다: `git fetch origin achoihot-automation` → PR #1 내용 확인.
   main 병합은 지비님 확인 뒤에만.
2. 집 IP 확인: `(Invoke-RestMethod https://api.ipify.org)` → 지비님이 키 발급 때 넣은 IP와 같은지 지비님께 확인.
   다르면 어드민 API 키의 출발지 IP에 지비님이 추가한다. 이 저장소는 공개라 IP를 파일에 적지 않는다.
3. 키 옮기기: 바탕화면 아이디어박스 폴더의 `toss_keys.txt`를 읽어(위치가 다르면
   `Get-ChildItem $HOME\Desktop -Recurse -Filter toss_keys.txt`로 찾기) 세 값을 저장소의 `.env`에 넣는다
   (`.env`는 .gitignore에 있음). 값은 화면·로그·커밋·채팅 어디에도 출력하지 않는다.
   ```
   TOSS_ACCESS_KEY=      # 엑세스 키
   TOSS_SECRET_KEY=      # 시크릿 키
   TOSS_PUBLISHER_ID=    # 회원 연동 아이디
   TELEGRAM_BOT_TOKEN=
   TELEGRAM_CHAT_ID=
   ```
   파일 안 이름표가 달라 어느 값인지 헷갈리면 값은 보이지 않게 하고 이름표만 지비님께 물어본다.
   텔레그램 두 값은 gzclab 알림에 이미 쓰는 GitHub 시크릿 TELEGRAM_BOT_TOKEN·TELEGRAM_CHAT_ID와 같은 봇이다
   (지비님 확인 2026-12-15: gzclab 알림이 온 적 있음 → 새 봇 만들지 않는다). 시크릿은 읽을 수 없으니,
   PC에 이미 있는 `.env`나 다른 파일에 TELEGRAM_ 이름이 있는지 이름만 찾아보고(값 출력 금지) 있으면 그 값을 옮긴다.
   없으면 이 두 줄은 비워 둔다 — 토스 링크 발급 실패 알림만 안 갈 뿐, 발행 알림·오픈톡 문구는 GitHub에서 그대로 온다.
   4번 확인이 성공하면 `toss_keys.txt`를 지울지 지비님께 묻는다(지우는 건 지비님 확인 뒤).
4. 연결 확인(발급 안 함): `python toss_link.py --check` → `{"resultType": "SUCCESS", ...}` 이면 IP·키 정상.
5. 작업 스케줄러 등록(30분마다, 로그인 상태에서 실행):
   ```powershell
   $dir = "C:\Users\pc\Desktop\ideabox\gzclab-threads"
   $act = New-ScheduledTaskAction -Execute "powershell.exe" `
     -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$dir\run_toss_link.ps1`"" `
     -WorkingDirectory $dir
   $trg = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 30)
   $set = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
   Register-ScheduledTask -TaskName "AchoihotTossLink" -Action $act -Trigger $trg -Settings $set
   ```
   작업 스케줄러 등록은 PC 설정 변경이라 지비님 확인 뒤에 한다.
6. 시험: hotdeal.json에 `status: "draft"`, `partner: "toss"`, `taca_id`가 있는 항목 하나를 넣고
   `powershell -File run_toss_link.ps1` → link가 채워지고 텔레그램 "토스 링크 발급 1개"가 오는지 본다.
   draft라 발행은 안 된다. `toss_link.log`에 기록이 남는다.

## 2. 주의

- PC가 꺼져 있으면 링크가 안 채워지고, 발행 시각이 지나면 텔레그램 "링크 없어 대기 중"이 온다.
  PC를 켜면 30분 안에 채워지고 다음 발행 루프에서 나간다.
- 집 IP가 바뀌면 스크립트가 텔레그램으로 새 IP를 알린다 → 어드민에 추가.
- 발급 실패한 글은 `link_error`가 적히고 다시 시도하지 않는다. 원인을 고친 뒤 그 줄을 지우면 다시 시도한다.
