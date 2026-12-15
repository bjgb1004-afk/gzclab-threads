# 집 PC 설정 지시서 — 아최핫 토스 링크 자동 발급 (2026-12-15)

집 PC(C:\Users\pc\Desktop\ideabox\gzclab-threads)에서 30분마다 `run_toss_link.ps1`이 돌아
hotdeal.json의 토스 글에 쉐어링크를 채우고 푸시한다. 발행은 지금처럼 GitHub Actions(tick.yml)가 한다.

## 0. 먼저 지비님이 하는 것

- 토스 쉐어링크 가입 승인(영업일 2일) 뒤 활동 채널 등록(스레드 @superdad.hotdeal, 오픈톡).
- 쉐어링크 어드민(sharelink.toss.im) > 연동 > API 키 발급 > "API 연동 키 만들기".
  출발지 IP에 아래 1번에서 나온 집 IP를 넣는다. Access Key, Secret Key, 회원 연동 ID를 받는다.

## 1. PC 세션(Claude Code)이 할 일

1. 저장소 폴더에서 이 브랜치를 받는다: `git fetch origin achoihot-automation` → PR #1 내용 확인.
   main 병합은 지비님 확인 뒤에만.
2. 집 IP 확인: `(Invoke-RestMethod https://api.ipify.org)` → 지비님께 알려 어드민에 등록하게 한다.
3. `.env`(이미 .gitignore에 있음)에 다음을 추가하도록 지비님께 안내한다. 키 값은 지비님이 직접 붙여 넣는다:
   ```
   TOSS_ACCESS_KEY=
   TOSS_SECRET_KEY=
   TOSS_PUBLISHER_ID=
   TELEGRAM_BOT_TOKEN=
   TELEGRAM_CHAT_ID=
   ```
   텔레그램 두 값은 GitHub 시크릿과 같은 값이다(시크릿은 읽을 수 없으니 지비님이 가진 원본을 쓴다).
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
