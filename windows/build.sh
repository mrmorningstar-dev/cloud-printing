#!/bin/sh
# Builds dist/CloudPrintingSetup.exe. Works on Linux, macOS and Windows (Git Bash).
# Needs the .NET 10 SDK and NSIS 3.
#   sh build.sh https://api.example.com
set -eu
cd "$(dirname "$0")"
server=${1:?"Usage: sh build.sh https://address-of-your-backend"}
version=$(sed -n 's:.*<Version>\(.*\)</Version>.*:\1:p' CloudPrinting/CloudPrinting.csproj)

dotnet publish CloudPrinting -c Release -r win-x64 -o dist/files
cp installer/THIRD-PARTY.txt dist/files/
makensis -V2 -DVERSION="$version" -DSERVER="$server" \
  -DFILES="$PWD/dist/files" -DOUTPUT="$PWD/dist/CloudPrintingSetup.exe" installer/installer.nsi
echo "Ready: windows/dist/CloudPrintingSetup.exe (version $version, server $server)"
