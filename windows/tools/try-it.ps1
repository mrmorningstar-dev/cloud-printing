<#
Try the whole chain while the website does not exist yet: account, printer PC, printing.

    powershell -ExecutionPolicy Bypass -File try-it.ps1 -Server https://address-of-your-backend
#>
param([Parameter(Mandatory)][string]$Server)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
$Server = $Server.TrimEnd('/')
$web = New-Object Microsoft.PowerShell.Commands.WebRequestSession

function Call([string]$Method, [string]$Path, $Body, [hashtable]$Headers = @{}) {
    $request = @{
        Method = $Method; Uri = "$Server/v1$Path"; WebSession = $web; UseBasicParsing = $true
        Headers = $Headers + @{ Origin = $Server }
    }
    if ($null -ne $Body) {
        $request.Body = [Text.Encoding]::UTF8.GetBytes((ConvertTo-Json $Body -Depth 5))
        $request.ContentType = 'application/json'
    }
    try { Invoke-RestMethod @request }
    catch {
        # The server explains what is wrong. Show that instead of only a number.
        $text = "$($_.ErrorDetails.Message)"
        if (-not $text -and $_.Exception.Response -is [Net.HttpWebResponse]) {
            $text = (New-Object IO.StreamReader $_.Exception.Response.GetResponseStream()).ReadToEnd()
        }
        try { $reason = (ConvertFrom-Json $text).error.message } catch { $reason = $null }
        if ($reason) { throw $reason } else { throw }
    }
}

function Read-Password {
    $secure = Read-Host 'Password (at least 10 characters)' -AsSecureString
    (New-Object Net.NetworkCredential '', $secure).Password
}

function New-Account {
    $email = Read-Host 'Email'
    $name = Read-Host 'Your name'
    $null = Call Post '/auth/register' @{ email = $email; password = (Read-Password); name = $name }
    Write-Host 'Your server now has a confirmation link. If email is not set up, run this on the server:'
    Write-Host "  docker compose logs api | grep 'verify-email?token=' | tail -1" -ForegroundColor Cyan
    $link = Read-Host 'Paste the link here'
    $null = Call Post '/auth/verify-email' @{ token = ($link.Trim() -replace '^.*token=', '') }
    Write-Host 'Account confirmed. Now sign in.' -ForegroundColor Green
}

function Enter-Account {
    $email = Read-Host 'Email'
    $null = Call Post '/auth/login' @{ email = $email; password = (Read-Password) }
    Write-Host 'Signed in.' -ForegroundColor Green
}

function Approve-Pc {
    $code = (Read-Host 'Code shown by Cloud Printing setup').Trim()
    $null = Call Post "/pairings/$code/approve"
    Write-Host 'Approved. The setup window continues by itself.' -ForegroundColor Green
}

function Get-Printers { @(Call Get '/printers' | ForEach-Object { $_ }) }

function Select-Printer {
    $printers = Get-Printers
    if (-not $printers) { throw 'No printers yet. Approve a printer PC first and wait a few seconds.' }
    for ($i = 0; $i -lt $printers.Count; $i++) {
        $p = $printers[$i]
        $state = if (-not $p.enabled) { 'turned off' } elseif (-not $p.online) { 'PC offline' } else { "$($p.status) $($p.status_message)" }
        Write-Host "  $($i + 1). $($p.name)  [$state]"
    }
    $printers[[int](Read-Host 'Printer number') - 1]
}

function Enable-Printer {
    $printer = Select-Printer
    $null = Call Patch "/printers/$($printer.id)" @{ enabled = $true }
    Write-Host "$($printer.name) is turned on." -ForegroundColor Green
}

function Read-Choice([string]$Question, [string]$Default) {
    $answer = Read-Host "$Question [$Default]"
    if ($answer) { $answer } else { $Default }
}

function Send-File {
    $printer = Select-Printer
    $file = Get-Item -LiteralPath (Read-Host 'File (PDF, JPG or PNG)').Trim('"', ' ')
    $type = @{ '.pdf' = 'application/pdf'; '.jpg' = 'image/jpeg'; '.jpeg' = 'image/jpeg'; '.png' = 'image/png' }[$file.Extension.ToLower()]
    if (-not $type) { throw 'Only PDF, JPG and PNG files can be printed.' }
    $settings = @{
        copies = [int](Read-Choice 'Copies' '1')
        pages_per_sheet = [int](Read-Choice 'Pages per sheet (1, 2, 4, 6, 9, 16)' '1')
        scale = Read-Choice 'Scale (shrink, fit, actual, custom)' 'shrink'
    }
    if ($settings.scale -eq 'custom') { $settings.scale_percent = [int](Read-Choice 'Percent' '100') }
    if ($printer.capabilities.color) { $settings.color = (Read-Choice 'Colour (y/n)' 'n') -eq 'y' }
    if ($printer.capabilities.duplex -and (Read-Choice 'Both sides (y/n)' 'n') -eq 'y') { $settings.duplex = 'long_edge' }

    $answer = Call Post '/jobs' @{
        printer_id = $printer.id; filename = $file.Name; content_type = $type; size_bytes = $file.Length; settings = $settings
    } @{ 'Idempotency-Key' = [guid]::NewGuid().ToString() }
    $null = Invoke-WebRequest -Method Put -Uri $answer.upload.url -InFile $file.FullName -ContentType $type -UseBasicParsing
    $null = Call Post "/jobs/$($answer.job.id)/uploaded"

    Write-Host 'Sent. Press Ctrl+C to stop watching; the job continues.'
    $shown = ''
    do {
        Start-Sleep -Milliseconds 700
        $job = Call Get "/jobs/$($answer.job.id)"
        $line = "  $($job.state) $($job.message)"
        if ($line -ne $shown) { Write-Host $line; $shown = $line }
    } while ($job.state -notin 'completed', 'failed', 'rejected', 'cancelled', 'expired', 'needs_attention')
}

function Stop-Job {
    $jobs = @((Call Get '/jobs').jobs | Where-Object { $_.can_cancel })
    if (-not $jobs) { throw 'There is no job that can be cancelled.' }
    foreach ($job in $jobs) {
        if ((Read-Choice "Cancel $($job.filename), $($job.state) (y/n)" 'n') -eq 'y') { $null = Call Post "/jobs/$($job.id)/cancel" }
    }
}

while ($true) {
    Write-Host "`n1 Create account   2 Sign in   3 Approve printer PC   4 Turn on a printer   5 Print a file   6 Cancel a job   0 Exit"
    try {
        switch (Read-Host 'Choose') {
            '1' { New-Account }
            '2' { Enter-Account }
            '3' { Approve-Pc }
            '4' { Enable-Printer }
            '5' { Send-File }
            '6' { Stop-Job }
            '0' { exit }
        }
    }
    catch { Write-Host "Not possible: $_" -ForegroundColor Red }
}
