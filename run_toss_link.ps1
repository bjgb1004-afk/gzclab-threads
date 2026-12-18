# (UTF-8 BOM으로 저장해야 Windows PowerShell 5.1이 한글을 안 깨뜨린다)
# 아최핫 토스 쉐어링크 발급 - 집 PC 작업 스케줄러용 (docs/achoihot-pc-setup.md 참고)
#
# 하는 일: 저장소를 최신으로 받고 → toss_link.py로 빈 link를 채우고 → hotdeal.json만 커밋·푸시.
# 토스 Open API는 등록한 IP에서만 받는다. 집 IP가 바뀌면 발급이 막히므로, 바뀐 걸 알아채면
# 텔레그램으로 새 IP를 알려 준다(어드민에 추가하면 된다).
#
# 키는 저장소 폴더의 .env 파일(커밋 안 됨)에서 읽는다:
#   TOSS_ACCESS_KEY=...
#   TOSS_SECRET_KEY=...
#   TOSS_PUBLISHER_ID=...
#   TELEGRAM_BOT_TOKEN=...
#   TELEGRAM_CHAT_ID=...

$ErrorActionPreference = "Continue"
$Repo = $PSScriptRoot
Set-Location $Repo
$Log = Join-Path $Repo "toss_link.log"
function Say($msg) { "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $msg" | Add-Content -Encoding utf8 $Log }

# .env 읽기 (KEY=VALUE, # 주석 무시)
$EnvFile = Join-Path $Repo ".env"
if (Test-Path $EnvFile) {
    Get-Content -Encoding utf8 $EnvFile | ForEach-Object {
        if ($_ -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)\s*$' -and $_ -notmatch '^\s*#') {
            [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2].Trim('"'), "Process")
        }
    }
}
$env:PYTHONIOENCODING = "utf-8"

function Telegram($text) {
    if (-not $env:TELEGRAM_BOT_TOKEN -or -not $env:TELEGRAM_CHAT_ID) { return }
    try {
        # Windows PowerShell 5.1은 폼 본문 한글을 깨뜨리므로 UTF-8 JSON 바이트로 보낸다
        $json = @{ chat_id = $env:TELEGRAM_CHAT_ID; text = $text } | ConvertTo-Json -Compress
        Invoke-RestMethod -Method Post -Uri "https://api.telegram.org/bot$($env:TELEGRAM_BOT_TOKEN)/sendMessage" `
            -ContentType "application/json; charset=utf-8" -Body ([Text.Encoding]::UTF8.GetBytes($json)) | Out-Null
    } catch { Say "telegram 실패: $_" }
}

# 집 IP가 바뀌었는지 확인 (바뀌면 토스 어드민에 새 IP를 추가해야 한다)
try {
    $ip = (Invoke-RestMethod -Uri "https://api.ipify.org" -TimeoutSec 15).ToString().Trim()
    $IpFile = Join-Path $Repo ".toss_ip"
    $old = if (Test-Path $IpFile) { (Get-Content $IpFile -Raw).Trim() } else { "" }
    if ($old -and $old -ne $ip) {
        Telegram "⚠️ 집 PC IP가 바뀌었어요: $old → $ip`n토스 쉐어링크 어드민 > 연동 > API 키에 새 IP를 추가해 주세요."
    }
    Set-Content -Encoding ascii $IpFile $ip
} catch { Say "IP 확인 실패: $_" }

git pull --rebase --autostash -q 2>&1 | ForEach-Object { Say "pull: $_" }
python toss_link.py 2>&1 | ForEach-Object { Say "toss: $_" }

git add hotdeal.json
git diff --cached --quiet
if ($LASTEXITCODE -ne 0) {
    git commit -q -m "chore: toss links (pc)"
    for ($i = 0; $i -lt 3; $i++) {
        git pull --rebase -q 2>&1 | Out-Null
        git push -q 2>&1 | ForEach-Object { Say "push: $_" }
        if ($LASTEXITCODE -eq 0) { Say "pushed"; break }
        Start-Sleep -Seconds 5
    }
}
