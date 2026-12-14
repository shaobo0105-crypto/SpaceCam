using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Http;
using System.Net.NetworkInformation;
using System.Net.Sockets;
using System.Reflection;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

[assembly: AssemblyTitle("SpaceCam")]
[assembly: AssemblyProduct("SpaceCam")]
[assembly: AssemblyDescription("SpaceCam desktop app")]
[assembly: AssemblyCompany("wanci")]
[assembly: AssemblyVersion("7.0.0.0")]
[assembly: AssemblyFileVersion("7.0.0.0")]
[assembly: AssemblyInformationalVersion("7.0")]

internal static class SpaceCamLauncher
{
    [STAThread]
    private static void Main()
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        try
        {
            string here = AppDomain.CurrentDomain.BaseDirectory;
            string root = new[] {here, Path.Combine(here, "SpaceCam")}
                .FirstOrDefault(path => File.Exists(Path.Combine(path, "scripts", "start.ps1")));
            if (root == null)
                throw new DirectoryNotFoundException("找不到 SpaceCam 项目。请将应用放在项目根目录或其上一级目录。");

            string sdk = Path.Combine(root, ".tools", "webview2-sdk-1.0.3650.58");
            string assemblies = Path.Combine(sdk, "lib", "net462");
            if (!File.Exists(Path.Combine(assemblies, "Microsoft.Web.WebView2.WinForms.dll")))
                throw new FileNotFoundException("缺少桌面组件，请运行 scripts/build-desktop.ps1。");
            AppDomain.CurrentDomain.AssemblyResolve += (sender, args) =>
            {
                string name = new AssemblyName(args.Name).Name;
                if (name != "Microsoft.Web.WebView2.Core" && name != "Microsoft.Web.WebView2.WinForms")
                    return null;
                return Assembly.LoadFrom(Path.Combine(assemblies, name + ".dll"));
            };
            Run(root, Path.Combine(sdk, "runtimes", "win-x64", "native"));
        }
        catch (Exception error)
        {
            MessageBox.Show(error.GetBaseException().Message, "SpaceCam", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }

    [System.Runtime.CompilerServices.MethodImpl(System.Runtime.CompilerServices.MethodImplOptions.NoInlining)]
    private static void Run(string root, string loader)
    {
        CoreWebView2Environment.SetLoaderDllFolderPath(loader);
        using (var icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath))
        using (var window = new SpaceCamWindow(root))
        {
            window.Icon = icon;
            Application.Run(window);
        }
    }
}

internal sealed class SpaceCamWindow : Form
{
    private static readonly Uri Local = new Uri("http://127.0.0.1:8765/");
    private static readonly Color Surface = Color.FromArgb(6, 6, 6);
    private readonly string root;
    private readonly string logs;
    private readonly WebView2 view;
    private readonly Label status;
    private readonly Button retry;
    private readonly FlowLayoutPanel toolbar;
    private FormWindowState previousWindowState;
    private readonly HttpClient probe = new HttpClient(new HttpClientHandler {UseProxy = false})
        { Timeout = TimeSpan.FromSeconds(2) };

    public SpaceCamWindow(string root)
    {
        this.root = root;
        logs = Path.Combine(root, ".tools", "desktop-logs");
        Text = "SpaceCam 7.0";
        MinimumSize = new Size(680, 500);
        ClientSize = new Size(Math.Min(1370, Screen.PrimaryScreen.WorkingArea.Width - 38),
            Math.Min(862, Screen.PrimaryScreen.WorkingArea.Height - 66));
        StartPosition = FormStartPosition.CenterScreen;
        Font = new Font("Microsoft YaHei UI", 9F);
        BackColor = Surface;
        ForeColor = Color.White;

        view = new WebView2 {Dock = DockStyle.Fill, DefaultBackgroundColor = Surface};
        status = new Label {Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleCenter,
            Text = "正在启动 SpaceCam 本地服务…", Padding = new Padding(24)};
        retry = new Button {Text = "重试", AutoSize = true, Visible = false, FlatStyle = FlatStyle.Flat};
        retry.Click += async (sender, args) => await ConnectAsync();
        toolbar = new FlowLayoutPanel {Dock = DockStyle.Top, Height = 47, Padding = new Padding(12, 9, 0, 0),
            WrapContents = false, BackColor = Surface};
        toolbar.Visible = false;
        toolbar.Controls.Add(retry);
        var content = new Panel {Dock = DockStyle.Fill};
        content.Controls.Add(view);
        content.Controls.Add(status);
        status.BringToFront();
        Controls.Add(content);
        Controls.Add(toolbar);
        Shown += async (sender, args) => await ConnectAsync();
    }

    [System.Runtime.InteropServices.DllImport("dwmapi.dll")]
    private static extern int DwmSetWindowAttribute(IntPtr hwnd, int attribute, ref int value, int size);

    protected override void OnHandleCreated(EventArgs e)
    {
        base.OnHandleCreated(e);
        int dark = 1, black = 0x060606;
        if (DwmSetWindowAttribute(Handle, 20, ref dark, sizeof(int)) != 0)
            DwmSetWindowAttribute(Handle, 19, ref dark, sizeof(int));
        DwmSetWindowAttribute(Handle, 35, ref black, sizeof(int));
        DwmSetWindowAttribute(Handle, 34, ref black, sizeof(int));
    }

    private string Addresses()
    {
        var found = NetworkInterface.GetAllNetworkInterfaces()
            .Where(adapter => adapter.OperationalStatus == OperationalStatus.Up &&
                (adapter.NetworkInterfaceType == NetworkInterfaceType.Wireless80211 || adapter.NetworkInterfaceType == NetworkInterfaceType.Ethernet))
            .OrderByDescending(adapter => adapter.NetworkInterfaceType == NetworkInterfaceType.Wireless80211)
            .SelectMany(adapter => adapter.GetIPProperties().UnicastAddresses)
            .Select(entry => entry.Address)
            .Where(address => address.AddressFamily == AddressFamily.InterNetwork && IsPrivate(address))
            .Select(address => "http://" + address + ":" + Local.Port).Distinct().ToArray();
        return String.Join("|",found);
    }

    private static bool IsPrivate(IPAddress address)
    {
        byte[] parts = address.GetAddressBytes();
        return parts[0] == 10 || (parts[0] == 172 && parts[1] >= 16 && parts[1] <= 31) ||
            (parts[0] == 192 && parts[1] == 168);
    }

    private async Task<bool> IsReadyAsync()
    {
        try
        {
            string description = await probe.GetStringAsync(new Uri(Local, "openapi.json"));
            if (description.IndexOf("\"title\":\"SpaceCam\"", StringComparison.Ordinal) < 0) return false;
            if (!description.Contains("\"version\":\"7.0\""))
                throw new InvalidOperationException("检测到其他版本的 SpaceCam 服务。请在任务完成后重启电脑。");
            string expected = Path.Combine(root, "config", "install-id.txt");
            string id = File.Exists(expected) ? File.ReadAllText(expected).Trim() : "workspace";
            string system = await probe.GetStringAsync(new Uri(Local, "api/system"));
            if (!system.Contains("\"instance\":\"" + id + "\""))
                throw new InvalidOperationException("另一个 SpaceCam 目录已在使用端口 8765。请先退出另一个版本。");
            return true;
        }
        catch (HttpRequestException) { return false; }
        catch (OperationCanceledException) { return false; }
    }

    private Process StartServer()
    {
        if ((!File.Exists(Path.Combine(root, ".venv", "Scripts", "python.exe")) &&
             !File.Exists(Path.Combine(root, ".runtime", "python.exe"))) ||
            !File.Exists(Path.Combine(root, "frontend", "dist", "index.html")))
            throw new FileNotFoundException("本地环境尚未安装。请先运行 scripts/install.ps1。");
        string script = Path.Combine(root, "scripts", "start.ps1");
        var info = new ProcessStartInfo(Path.Combine(Environment.SystemDirectory, "WindowsPowerShell", "v1.0", "powershell.exe"))
        {
            Arguments = "-NoLogo -NoProfile -ExecutionPolicy Bypass -File \"" + script + "\" -LogDirectory \"" + logs + "\"",
            WorkingDirectory = root,
            UseShellExecute = false,
            CreateNoWindow = true
        };
        return Process.Start(info);
    }

    private async Task ConnectAsync()
    {
        toolbar.Visible = false;
        retry.Visible = false;
        status.Visible = true;
        status.Text = "正在连接本地重建服务…";
        Process started = null;
        try
        {
            if (!await IsReadyAsync())
            {
                started = StartServer();
                var wait = Stopwatch.StartNew();
                while (!await IsReadyAsync())
                {
                    if (started.HasExited || wait.Elapsed.TotalSeconds >= 35)
                        throw new InvalidOperationException("本地服务未能在 8765 端口启动。\r\n日志目录：" + logs);
                    await Task.Delay(500);
                }
            }
            if (IsDisposed) return;
            if (view.CoreWebView2 == null)
            {
                string profile = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "SpaceCam", "WebView2");
                await view.EnsureCoreWebView2Async(await CoreWebView2Environment.CreateAsync(null, profile));
                view.CoreWebView2.Settings.IsStatusBarEnabled = false;
                view.CoreWebView2.WebMessageReceived += (sender,args) =>
                {
                    if (!IsLocal(args.Source) || args.WebMessageAsJson != "\"addresses\"") return;
                    try { view.CoreWebView2.PostWebMessageAsString(Addresses()); }
                    catch (NetworkInformationException) { view.CoreWebView2.PostWebMessageAsString(""); }
                };
                using (var gfx = CreateGraphics())
                    view.ZoomFactor = Math.Max(.72, Math.Min(1.0, ClientSize.Width / 1210.0 / (gfx.DpiX / 96.0)));
                view.CoreWebView2.NavigationStarting += (sender, args) => args.Cancel = !IsLocal(args.Uri);
                view.CoreWebView2.NewWindowRequested += (sender, args) =>
                {
                    args.Handled = true;
                    if (IsLocal(args.Uri)) view.CoreWebView2.Navigate(args.Uri);
                };
                view.CoreWebView2.NavigationCompleted += (sender, args) =>
                {
                    status.Visible = !args.IsSuccess;
                    if (!args.IsSuccess) ShowFailure("无法打开本地界面。请检查服务后重试。");
                };
                view.CoreWebView2.ContainsFullScreenElementChanged += (sender, args) =>
                {
                    bool fullscreen = view.CoreWebView2.ContainsFullScreenElement;
                    if (fullscreen) previousWindowState = WindowState;
                    FormBorderStyle = fullscreen ? FormBorderStyle.None : FormBorderStyle.Sizable;
                    WindowState = fullscreen ? FormWindowState.Maximized : previousWindowState;
                };
            }
            view.CoreWebView2.Navigate(Local.AbsoluteUri);
        }
        catch (WebView2RuntimeNotFoundException) { ShowFailure("找不到 Microsoft Edge WebView2 Runtime，请安装运行时后重试。"); }
        catch (Exception error) { ShowFailure(error.GetBaseException().Message); }
        finally { if (started != null) started.Dispose(); }
    }

    private static bool IsLocal(string url)
    {
        Uri target;
        return Uri.TryCreate(url, UriKind.Absolute, out target) && target.Scheme == Local.Scheme &&
            target.Host == Local.Host && target.Port == Local.Port;
    }

    private void ShowFailure(string message)
    {
        if (IsDisposed) return;
        status.Text = message;
        status.Visible = true;
        toolbar.Visible = true;
        retry.Visible = true;
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing) probe.Dispose();
        base.Dispose(disposing);
    }
}
