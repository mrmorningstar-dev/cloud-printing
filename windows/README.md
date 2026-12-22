# Cloud Printing for Windows

The program for the PC that the printers are connected to. You install it once. Then it runs as a
background service, also when nobody is signed in, and starts again with Windows.

It works with every printer that is installed in Windows and prints without asking questions.
Printers that only write a file or open a window, such as "Microsoft Print to PDF", are left out.
Printers shared from another PC that were added for one user only are not visible to a service:
install the program on that other PC, or add the printer by its network address.

## Build the installer

Needs the [.NET 10 SDK](https://dotnet.microsoft.com/download) and [NSIS 3](https://nsis.sourceforge.io).

```sh
sh build.sh https://address-of-your-backend    # makes dist/CloudPrintingSetup.exe
dotnet test CloudPrinting.Tests
```

The installer is not signed yet, so Windows shows a SmartScreen warning.

## Try it without the website

```powershell
powershell -ExecutionPolicy Bypass -File tools\try-it.ps1 -Server https://address-of-your-backend
```

No printer on this PC? `tools\test-printer.ps1` adds one that saves its pages as a PDF file.

## How it works

`CloudPrinting.exe` has three modes: `setup` connects the PC to an account, `service` runs in the
background, and `print` is a separate process for each document, because printer drivers and damaged
files can crash or hang.

| File | Purpose |
|---|---|
| `AgentService.cs` | Sends the printer list, keeps the live connection, asks for jobs |
| `JobRunner.cs` | Takes one job from download to result |
| `JobStore.cs` | A small file for each started job, so that a crash never prints twice |
| `Printing/Layout.cs` | Scale, pages per sheet, orientation, copies |
| `Printing/PrintProcess.cs` | Draws the PDF on the printer with PDFium |
| `Printing/PrinterMessages.cs` | Turns the errors that Windows reports into text for the user |
| `Setup.cs` | The window with the code |

The service runs as `NT SERVICE\CloudPrinting`, an account with few rights. Its files are in
`C:\ProgramData\CloudPrinting`, readable only by Windows, administrators and the service. The logs
there contain no document names.

## When something does not work

- Read the newest file in `C:\ProgramData\CloudPrinting\logs` (as administrator).
- "Not paired" or "disconnected" in the log: open **Cloud Printing setup** in the Start menu.
- A printer is missing on the website: check that it is listed in Windows under Printers & scanners.
