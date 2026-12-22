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

# A printer that writes to a file without asking.
$folder = "$env:SystemDrive\cloud-printing-smoke-test" # the spooler does not know the short names in TEMP
$null = New-Item -ItemType Directory $folder
$result = "$folder\result.pdf"
Add-PrinterPort -Name $result
Add-Printer -Name 'Smoke test' -DriverName 'Microsoft Print To PDF' -PortName $result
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
    printer = 'Smoke test'; document = 'smoke'; file = "$folder\in.pdf"
    settings = @{ copies = 1; pages_per_sheet = 2; paper_size = 'A4'; color = $true }
}
[IO.File]::WriteAllText("$folder\request.json", (ConvertTo-Json $request))
$lines = & $exe print "$folder\request.json" | Out-String
Write-Host $lines
Check 'three pages fill two sides' ($lines -match '(?s)started \d+\s+page\s+page\s+done')
for ($i = 0; $i -lt 30 -and (Get-PrintJob -PrinterName 'Smoke test'); $i++) { Start-Sleep 1 }
Get-PrintJob -PrinterName 'Smoke test' | Format-List Id, JobStatus, PagesPrinted, TotalPages, Size
Get-ChildItem $folder | Format-Table Name, Length
Check 'Windows printed it' ((Test-Path $result) -and (Get-Item $result).Length -gt 500)

Install # an update while the service runs
Check 'update keeps the service' ([bool](Get-Service CloudPrinting))

Start-Process "$env:ProgramFiles\Cloud Printing\Uninstall.exe" '/S' -Wait
for ($i = 0; $i -lt 30 -and (Test-Path $exe); $i++) { Start-Sleep 1 }
Check 'uninstall removes the program' (-not (Test-Path $exe))
Check 'uninstall removes the service' (-not (Get-Service CloudPrinting -ErrorAction SilentlyContinue))
