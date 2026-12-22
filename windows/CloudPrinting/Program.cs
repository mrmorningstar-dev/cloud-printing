using CloudPrinting;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;

switch (args)
{
    case ["service"]:
        var data = DataFolder.Default;
        var builder = Host.CreateEmptyApplicationBuilder(null);
        builder.Services.AddWindowsService(options => options.ServiceName = AppInfo.ServiceName);
        builder.Services.Configure<HostOptions>(options => options.ShutdownTimeout = TimeSpan.FromSeconds(25));
        builder.Logging.ClearProviders().AddProvider(new FileLog(data.Logs)).SetMinimumLevel(LogLevel.Information);
        builder.Services.AddSingleton(data);
        builder.Services.AddSingleton<IPrinting, WindowsPrinting>();
        builder.Services.AddHostedService<AgentService>();
        await builder.Build().RunAsync();
        return 0;

    case ["print", var requestFile]:
        return PrintProcess.Run(requestFile);

    case [] or ["setup", ..]:
        return Setup.Run(args.Skip(1).ToArray());

    default:
        return 2;
}
