# Installs, prints and uninstalls on a real Windows. GitHub runs it after every push.
# Do not run it on a PC where Cloud Printing is in use: it removes the program at the end.
param([Parameter(Mandatory)][string]$Installer)
$ErrorActionPreference = 'Stop'

function Check([string]$What, [bool]$Ok) {
    if (-not $Ok) { throw "Failed: $What" }
    Write-Host "ok  $What"
}

function Install {
    $process = Start-Process $Installer '/S /SERVER=http://localhost:1' -Wait -PassThru
    Check "installer ends with 0, not $($process.ExitCode)" ($process.ExitCode -eq 0)
}

$exe = "$env:ProgramFiles\Cloud Printing\CloudPrinting.exe"
$data = "$env:ProgramData\CloudPrinting"

Install
Start-Service CloudPrinting
Start-Sleep 3
Check 'service runs' ((Get-Service CloudPrinting).Status -eq 'Running')
$account = (Get-CimInstance Win32_Service -Filter "Name='CloudPrinting'").StartName
Check "service has its own account: $account" ($account -eq 'NT SERVICE\CloudPrinting')
Check 'service writes its log' ((Get-Content "$data\logs\*.txt" -Raw) -match 'Not paired yet')
$others = (Get-Acl $data).Access.IdentityReference.Value |
    Where-Object { $_ -notin 'NT AUTHORITY\SYSTEM', 'BUILTIN\Administrators', 'NT SERVICE\CloudPrinting' }
Check "only Windows, administrators and the service can open the data: $others" (-not $others)

& "$PSScriptRoot\test-printer.ps1"
$printer = 'Cloud test printer'
$folder = "$env:SystemDrive\CloudPrintingTest"
$result = "$folder\printed.pdf"
$pdf = @'
%PDF-1.4
1 0 obj <</Type/Catalog/Pages 2 0 R>> endobj
2 0 obj <</Type/Pages/Kids[3 0 R 3 0 R 3 0 R]/Count 3>> endobj
3 0 obj <</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents 4 0 R>> endobj
4 0 obj <</Length 23>> stream
1 0 0 rg 90 90 99 99 re f
endstream endobj
trailer <</Root 1 0 R>>
%%EOF
'@
[IO.File]::WriteAllText("$folder\in.pdf", $pdf)
$request = @{
    printer = $printer; document = 'smoke'; file = "$folder\in.pdf"
    settings = @{ copies = 1; pages_per_sheet = 2; paper_size = 'A4'; color = $true }
}
[IO.File]::WriteAllText("$folder\request.json", (ConvertTo-Json $request))

function Wait-Result([string]$What) {
    for ($i = 0; $i -lt 30 -and -not ((Test-Path $result) -and (Get-Item $result).Length -gt 500 -and -not (Get-PrintJob -PrinterName $printer)); $i++) { Start-Sleep 1 }
    Get-PrintJob -PrinterName $printer | Format-List Id, UserName, JobStatus, PagesPrinted, Size | Out-String | Write-Host
    Check $What ((Test-Path $result) -and (Get-Item $result).Length -gt 500)
    Remove-Item $result
}

$lines = & $exe print "$folder\request.json" | Out-String
Check "three pages fill two sides: $lines" ($lines -match '(?s)started \d+\s+page\s+page\s+done')
Wait-Result 'Windows printed it'

# The same with an account like that of the service, while nobody is signed in to it. This is
# not a real service, so Windows reports a failed start, but it prints before that.
$command = 'cmd.exe /c ""{0}" print "{1}\request.json" > "{1}\service.txt" 2>&1"' -f $exe, $folder
$null = New-Service CloudPrintingSmoke -BinaryPathName $command
sc.exe config CloudPrintingSmoke obj= 'NT SERVICE\CloudPrintingSmoke'
sc.exe start CloudPrintingSmoke
Get-Content "$folder\service.txt"
Wait-Result 'a service account can print'
sc.exe delete CloudPrintingSmoke

Install # an update while the service runs
Check 'update keeps the service' ([bool](Get-Service CloudPrinting))

Start-Process "$env:ProgramFiles\Cloud Printing\Uninstall.exe" '/S' -Wait
for ($i = 0; $i -lt 30 -and (Test-Path $exe); $i++) { Start-Sleep 1 }
Check 'uninstall removes the program' (-not (Test-Path $exe))
Check 'uninstall removes the service' (-not (Get-Service CloudPrinting -ErrorAction SilentlyContinue))
& "$PSScriptRoot\test-printer.ps1" -Remove
Check 'test printer is removed' (-not (Get-Printer -Name $printer -ErrorAction SilentlyContinue))
exit 0 # sc.exe above leaves its own exit code behind
