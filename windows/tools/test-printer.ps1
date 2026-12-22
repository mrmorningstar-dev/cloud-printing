<#
For a PC without a printer: adds "Cloud test printer", which saves what it prints as
C:\CloudPrintingTest\printed.pdf. Each print replaces the file. Run it as administrator:

    powershell -ExecutionPolicy Bypass -File test-printer.ps1
    powershell -ExecutionPolicy Bypass -File test-printer.ps1 -Remove
#>
param([switch]$Remove)
$ErrorActionPreference = 'Stop'

$name = 'Cloud test printer'
$folder = "$env:SystemDrive\CloudPrintingTest"
$file = "$folder\printed.pdf"

$me = New-Object Security.Principal.WindowsPrincipal ([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host 'Please open PowerShell with "Run as administrator" and try again.' -ForegroundColor Red
    exit 1
}

if ($Remove) {
    if (Get-Printer -Name $name -ErrorAction SilentlyContinue) { Remove-Printer -Name $name }
    # Windows needs a moment to let go of the port after the printer is gone.
    for ($i = 0; $i -lt 10 -and (Get-PrinterPort -Name $file -ErrorAction SilentlyContinue); $i++) {
        if ($i) { Start-Sleep 1 }
        Remove-PrinterPort -Name $file -ErrorAction SilentlyContinue
    }
    if (Get-PrinterPort -Name $file -ErrorAction SilentlyContinue) {
        Write-Host "Windows still holds the unused port $file. It does no harm; run this again later to remove it."
    }
    Write-Host "Removed. The folder $folder stays."
    exit
}

$null = New-Item -ItemType Directory -Force $folder
# Windows writes the file in the name of the program that prints, so services may write here.
icacls $folder /grant '*S-1-5-6:(OI)(CI)M' | Out-Null
if ($LASTEXITCODE) { throw 'Could not allow the service to write in the folder.' }
if (-not (Get-PrinterPort -Name $file -ErrorAction SilentlyContinue)) { Add-PrinterPort -Name $file }
if (-not (Get-Printer -Name $name -ErrorAction SilentlyContinue)) {
    Add-Printer -Name $name -DriverName 'Microsoft Print To PDF' -PortName $file
}
Write-Host "Ready. '$name' saves its pages as $file" -ForegroundColor Green
