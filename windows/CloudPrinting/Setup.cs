using System.ComponentModel;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.ServiceProcess;

namespace CloudPrinting;

/// <summary>
/// The only part a person ever sees: connects this PC to an account, once.
/// `setup [--server https://...] [--console]`
/// </summary>
internal static class Setup
{
    public static int Run(string[] args)
    {
        var console = args.Contains("--console");
        var at = Array.IndexOf(args, "--server");
        var server = at >= 0 && at + 1 < args.Length ? args[at + 1] : null;

        if (OperatingSystem.IsWindows() && !Environment.IsPrivilegedProcess)
            return RunAsAdministrator(args);

        ISetupScreen screen = console ? new ConsoleScreen() : new WindowScreen();
        try
        {
            var data = DataFolder.Default;
            server ??= data.ReadSettings()?.Server
                ?? throw new InvalidOperationException("The server address is missing. Run the installer again.");
            using var http = new HttpClient();
            var connected = PairAsync(data, new Api(http, server, data.ReadSecret), server, screen).GetAwaiter().GetResult();
            if (!connected) return 1;
            if (OperatingSystem.IsWindows()) RestartService();
            screen.Done("This PC is connected",
                "Your printers now appear on the website. Turn on the ones you want to use there.\n\n"
                + "Nothing more is needed on this PC. Printing works in the background, also after a restart.");
            return 0;
        }
        catch (HttpRequestException)
        {
            screen.Failed("The server cannot be reached. Check the internet connection and try again.");
        }
        catch (Exception e)
        {
            screen.Failed(e.Message);
        }
        return 1;
    }

    /// <summary>False when the person closed the window.</summary>
    internal static async Task<bool> PairAsync(DataFolder data, Api api, string server, ISetupScreen screen)
    {
        // An update, or setup started again: keep the connection when it still works.
        if (data.ReadSecret() is not null && data.ReadSettings()?.Server == server)
        {
            try
            {
                await api.TokenAsync(null, default);
                return true;
            }
            catch (ApiException e) when (e.PcRemoved)
            {
            }
        }

        while (true)
        {
            var pairing = await api.StartPairingAsync(
                new(Environment.MachineName, AppInfo.Version, Environment.OSVersion.VersionString), default);
            using var closed = new CancellationTokenSource();
            var approval = WaitForApprovalAsync(api, pairing, closed.Token);
            if (!screen.ShowCode(pairing.UserCode, pairing.ApproveUrl, approval))
            {
                closed.Cancel();
                return false;
            }
            var answer = await approval;
            if (answer is null) continue; // the code became too old: show a new one

            data.WriteSettings(new(server));
            data.WriteSecret(answer.AgentSecret!);
            // The first use of the secret tells the server that it arrived.
            await api.GetTokenAsync(new("secret", AgentSecret: answer.AgentSecret), default);
            return true;
        }
    }

    private static async Task<TokenAnswer?> WaitForApprovalAsync(Api api, PairingStarted pairing, CancellationToken stop)
    {
        while (true)
        {
            await Task.Delay(TimeSpan.FromSeconds(pairing.PollSeconds), stop);
            try
            {
                return await api.GetTokenAsync(new("pairing", DeviceCode: pairing.DeviceCode), stop);
            }
            catch (ApiException e) when (e.Code == "pairing_pending")
            {
            }
            catch (ApiException e) when (e.Code == "pairing_expired")
            {
                return null;
            }
            catch (HttpRequestException)
            {
                // A short interruption. The code stays valid.
            }
        }
    }

    private static int RunAsAdministrator(string[] args)
    {
        try
        {
            using var process = Process.Start(new ProcessStartInfo(Environment.ProcessPath!)
            {
                Arguments = string.Join(' ', args.Prepend("setup").Select(a => $"\"{a}\"")),
                UseShellExecute = true,
                Verb = "runas",
            })!;
            process.WaitForExit();
            return process.ExitCode;
        }
        catch (Win32Exception)
        {
            return 1; // the person pressed No
        }
    }

    [System.Runtime.Versioning.SupportedOSPlatform("windows")]
    private static void RestartService()
    {
        using var service = new ServiceController(AppInfo.ServiceName);
        if (service.Status != ServiceControllerStatus.Stopped)
        {
            if (service.Status != ServiceControllerStatus.StopPending) service.Stop();
            service.WaitForStatus(ServiceControllerStatus.Stopped, TimeSpan.FromSeconds(40));
        }
        service.Start();
        service.WaitForStatus(ServiceControllerStatus.Running, TimeSpan.FromSeconds(30));
    }
}

internal interface ISetupScreen
{
    /// <summary>Show the code until the task ends. False when the person cancelled.</summary>
    bool ShowCode(string code, string approveUrl, Task approved);
    void Done(string title, string text);
    void Failed(string text);
}

/// <summary>For tests and for administrators who install many PCs from a script.</summary>
internal sealed class ConsoleScreen : ISetupScreen
{
    private readonly StreamWriter _output = new(Console.OpenStandardOutput()) { AutoFlush = true };

    public bool ShowCode(string code, string approveUrl, Task approved)
    {
        _output.WriteLine($"code {code} {approveUrl}");
        approved.Wait();
        return true;
    }

    public void Done(string title, string text) => _output.WriteLine($"done {title}");

    public void Failed(string text) => _output.WriteLine($"error {text}");
}

/// <summary>The standard Windows dialog, so the program needs no window toolkit.</summary>
internal sealed unsafe partial class WindowScreen : ISetupScreen
{
    private const int OpenWebsite = 100, Close = 2;
    private static string _url = "";
    private static Task _approved = Task.CompletedTask;

    public bool ShowCode(string code, string approveUrl, Task approved)
    {
        (_url, _approved) = (approveUrl, approved);
        fixed (char* button = "Open the website")
        {
            var open = new Button { Id = OpenWebsite, Text = (nint)button };
            const int timer = 0x800, cancel = 0x8, marquee = 0x400;
            Show($"Your code: {code}",
                "Sign in on the website, choose \"Add a printer PC\" and check that the same code is shown. "
                + "Then press Approve.\n\nThis window continues by itself.",
                timer | cancel | marquee, commonButtons: 0x8, information: true, &open, 1, &OnEvent);
        }
        return approved.IsCompleted;
    }

    public void Done(string title, string text) => Show(title, text, 0x8, 0x1, information: true, null, 0, null);

    public void Failed(string text) => Show("Setup did not finish", text, 0x8, 0x20, information: false, null, 0, null);

    [UnmanagedCallersOnly]
    private static int OnEvent(nint window, uint message, nint wParam, nint lParam, nint data)
    {
        const uint created = 0, clicked = 2, timer = 4;
        const uint clickButton = 0x400 + 102, startMarquee = 0x400 + 107;
        switch (message)
        {
            case created:
                SendMessage(window, startMarquee, 1, 0);
                break;
            case timer when _approved.IsCompleted:
                SendMessage(window, clickButton, Close, 0);
                break;
            case clicked when wParam == OpenWebsite:
                try
                {
                    using var _ = Process.Start(new ProcessStartInfo(_url) { UseShellExecute = true });
                }
                catch (Win32Exception)
                {
                    // No browser. The code can also be entered on another device.
                }
                return 1; // keep the window open
        }
        return 0;
    }

    private static void Show(
        string title, string text, uint flags, uint commonButtons, bool information, Button* buttons, uint count,
        delegate* unmanaged<nint, uint, nint, nint, nint, int> onEvent)
    {
        fixed (char* window = AppInfo.Name + " setup", main = title, content = text)
        {
            var config = new Config
            {
                Size = (uint)sizeof(Config),
                Flags = flags,
                CommonButtons = commonButtons,
                WindowTitle = (nint)window,
                MainIcon = information ? 65533 : 65535,
                MainInstruction = (nint)main,
                Content = (nint)content,
                ButtonCount = count,
                Buttons = (nint)buttons,
                Callback = (nint)onEvent,
            };
            Marshal.ThrowExceptionForHR(TaskDialogIndirect(config, out _, 0, 0));
        }
    }

    [StructLayout(LayoutKind.Sequential, Pack = 1)]
    private struct Button
    {
        public int Id;
        public nint Text;
    }

    [StructLayout(LayoutKind.Sequential, Pack = 1)]
    private struct Config
    {
        public uint Size;
        public nint Parent, Instance;
        public uint Flags, CommonButtons;
        public nint WindowTitle, MainIcon, MainInstruction, Content;
        public uint ButtonCount;
        public nint Buttons;
        public int DefaultButton;
        public uint RadioCount;
        public nint RadioButtons;
        public int DefaultRadio;
        public nint Verification, Expanded, ExpandedControl, CollapsedControl, FooterIcon, Footer, Callback, Data;
        public uint Width;
    }

    [LibraryImport("comctl32.dll")]
    private static partial int TaskDialogIndirect(in Config config, out int button, nint radio, nint verified);

    [LibraryImport("user32.dll", EntryPoint = "SendMessageW")]
    private static partial nint SendMessage(nint window, uint message, nint wParam, nint lParam);
}
