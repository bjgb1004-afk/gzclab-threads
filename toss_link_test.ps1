& {
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$f = Get-ChildItem ([Environment]::GetFolderPath('Desktop')) -Recurse -Depth 3 -Filter toss_keys.txt -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $f) { Write-Host "바탕화면에서 toss_keys.txt를 못 찾았어요"; return }
$ok = '^[A-Za-z0-9_\-\.\+/=]{8,}$'
$k = @{}; $label = $null; $rest = @()
foreach ($l in (Get-Content $f.FullName -Encoding UTF8)) {
  $l = $l.Trim(); if (-not $l) { continue }
  $v = $null
  if ($l -match 'publisher|회원|연동') { $label = 'pub' } elseif ($l -match 'secret|시크릿') { $label = 'sk' } elseif ($l -match 'access|엑세스|액세스') { $label = 'ak' } else { $v = $l }
  if (-not $v) {
    $c = @(($l -split '\s+')[-1]); if ($l -match '[:：=]') { $c += ($l -split '[:：=]', 2)[1].Trim() }
    $v = $c | Where-Object { $_ -match $ok -and $_ -notmatch 'publisher|secret|access' } | Select-Object -First 1
  }
  if (-not $v -or $v -notmatch $ok) { continue }
  if ($label -and -not $k[$label]) { $k[$label] = $v; $label = $null } else { $rest += $v }
}
foreach ($v in $rest) {
  if (-not $k['pub'] -and $v -match '^[0-9a-fA-F]{8}-([0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$') { $k['pub'] = $v }
  elseif (-not $k['ak']) { $k['ak'] = $v } elseif (-not $k['sk']) { $k['sk'] = $v }
}
if (-not ($k['ak'] -and $k['sk'] -and $k['pub'])) { Write-Host ("키 3개를 다 못 읽었어요. 읽은 것: " + ((@('ak','sk','pub') | Where-Object { $k[$_] }) -join ', ')); return }
try {
  $t = Invoke-RestMethod -Method Post -Uri 'https://oauth2.cert.toss.im/token' -ContentType 'application/x-www-form-urlencoded' -Body @{ grant_type = 'client_credentials'; client_id = $k['ak']; client_secret = $k['sk']; scope = 'sharelink:read sharelink:write' }
  $body = @{ landingType = 'PRODUCT'; tacaId = 56322313; publisherId = $k['pub'] } | ConvertTo-Json
  $r = Invoke-RestMethod -Method Post -Uri 'https://sharelink.toss.im/openapi/links' -Headers @{ Authorization = "Bearer $($t.access_token)" } -ContentType 'application/json' -Body $body
  if ($r.resultType -eq 'SUCCESS') { Write-Host "성공: $($r.success.shortUrl)" } else { Write-Host "실패: $($r.error | ConvertTo-Json -Compress)" }
} catch {
  $m = "$($_.Exception.Message) $($_.ErrorDetails.Message)"
  if ($m -match 'ACCESS_DENIED') { Write-Host "실패: 이 PC의 IP가 토스 어드민 API 키에 등록돼 있지 않아요" } else { Write-Host "오류: $m" }
}
}
