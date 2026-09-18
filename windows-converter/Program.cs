using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Net.WebSockets;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;

[assembly: AssemblyTitle("崇伍 AI 印刷转换器")]
[assembly: AssemblyDescription("Independent Windows Illustrator conversion worker")]
[assembly: AssemblyVersion("1.1.0.0")]
[assembly: AssemblyFileVersion("1.1.0.0")]

namespace Chongwu.PrintConverter {
    static class Json {
        public static string Write(object value) { return new JavaScriptSerializer { MaxJsonLength = 200000 }.Serialize(value); }
        public static Dictionary<string, object> Read(string value) { return new JavaScriptSerializer { MaxJsonLength = 200000 }.Deserialize<Dictionary<string, object>>(value); }
        public static string Text(Dictionary<string, object> value, string key) { return value.ContainsKey(key) && value[key] != null ? Convert.ToString(value[key], CultureInfo.InvariantCulture) : ""; }
    }
    sealed class Config {
        public string Origin = "https://154.39.79.69", Name = Environment.MachineName, Token = "", DeviceId = "";
        public static string Root;
        public static string NormalizeOrigin(string value) {
            Uri uri;
            if (!Uri.TryCreate(value.Trim(), UriKind.Absolute, out uri) || uri.Scheme != "https" || uri.AbsolutePath != "/" || uri.UserInfo != "" || uri.Query != "" || uri.Fragment != "")
                throw new Exception("服务器地址必须是完整 HTTPS 域名或 IP，不含路径、用户名或参数。");
            return uri.GetLeftPart(UriPartial.Authority);
        }
        public void Save() {
            Directory.CreateDirectory(Root);
            var value = Json.Write(new { origin = Origin, name = Name, token = Token, device_id = DeviceId });
            var encrypted = ProtectedData.Protect(Encoding.UTF8.GetBytes(value), null, DataProtectionScope.CurrentUser);
            var file = Path.Combine(Root, "connection.bin");
            File.WriteAllBytes(file + ".tmp", encrypted);
            if (File.Exists(file)) File.Replace(file + ".tmp", file, null); else File.Move(file + ".tmp", file);
        }
        public static Config Load() {
            var config = new Config();
            var file = Path.Combine(Root, "connection.bin");
            if (!File.Exists(file)) return config;
            var value = Json.Read(Encoding.UTF8.GetString(ProtectedData.Unprotect(File.ReadAllBytes(file), null, DataProtectionScope.CurrentUser)));
            config.Origin = NormalizeOrigin(Json.Text(value, "origin")); config.Name = Json.Text(value, "name");
            config.Token = Json.Text(value, "token"); config.DeviceId = Json.Text(value, "device_id");
            return config;
        }
    }
    sealed class ApiError : Exception {
        public int Status;
        public ApiError(int status, string message) : base(message) { Status = status; }
    }
    sealed class Api : IDisposable {
        public readonly Config Config;
        readonly HttpClient http;
        public Api(Config config) {
            Config = config;
            http = new HttpClient(new HttpClientHandler { AllowAutoRedirect = false });
            http.Timeout = TimeSpan.FromMinutes(3);
            http.BaseAddress = new Uri(config.Origin + "/api/worker/v1/");
        }
        public async Task<HttpResponseMessage> Send(string method, string path, HttpContent content = null, string lease = null, Dictionary<string, string> extra = null) {
            var request = new HttpRequestMessage(new HttpMethod(method), path); request.Content = content;
            if (Config.Token != "") request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", Config.Token);
            if (lease != null) request.Headers.Add("X-Job-Lease", lease);
            if (extra != null) foreach (var pair in extra) request.Headers.Add(pair.Key, pair.Value);
            HttpResponseMessage response;
            try { response = await http.SendAsync(request, HttpCompletionOption.ResponseHeadersRead); }
            finally { request.Dispose(); }
            if (!response.IsSuccessStatusCode) {
                string detail = "服务器返回 " + (int)response.StatusCode;
                try { detail = Json.Text(Json.Read(await response.Content.ReadAsStringAsync()), "detail"); } catch { }
                var status = (int)response.StatusCode; response.Dispose(); throw new ApiError(status, detail);
            }
            return response;
        }
        public async Task<Dictionary<string, object>> Post(string path, object value, string lease = null) {
            using (var body = new StringContent(Json.Write(value), Encoding.UTF8, "application/json"))
            using (var response = await Send("POST", path, body, lease)) return Json.Read(await response.Content.ReadAsStringAsync());
        }
        public async Task Pair(string code) {
            var result = await Post("pair", new { code = code.Trim(), name = Config.Name });
            Config.Token = Json.Text(result, "token"); Config.DeviceId = Json.Text(result, "device_id"); Config.Save();
        }
        public async Task Download(string path, string lease, string file, long expected) {
            if (expected < 1 || expected > 50 * 1024 * 1024) throw new Exception("输入文件大小不符合限制。");
            using (var response = await Send("GET", path, null, lease))
            using (var input = await response.Content.ReadAsStreamAsync())
            using (var output = File.Create(file)) {
                var buffer = new byte[65536]; long total = 0; int count;
                while ((count = await input.ReadAsync(buffer, 0, buffer.Length)) > 0) {
                    total += count; if (total > expected) throw new Exception("输入文件大小与服务器清单不一致。");
                    await output.WriteAsync(buffer, 0, count);
                }
                if (total != expected) throw new Exception("输入文件未下载完整。");
            }
        }
        public void Dispose() { http.Dispose(); }
    }
    // Illustrator is an STA COM application. Its busy responses are retried safely.
    [ComImport, Guid("00000016-0000-0000-C000-000000000046"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IMessageFilter {
        [PreserveSig] int HandleInComingCall(int type, IntPtr caller, int tick, IntPtr info);
        [PreserveSig] int RetryRejectedCall(IntPtr callee, int tick, int reject);
        [PreserveSig] int MessagePending(IntPtr callee, int tick, int pending);
    }
    sealed class MessageFilter : IMessageFilter {
        public int HandleInComingCall(int type, IntPtr caller, int tick, IntPtr info) { return 0; }
        public int RetryRejectedCall(IntPtr callee, int tick, int reject) { return reject == 2 && tick < 60000 ? 500 : -1; }
        public int MessagePending(IntPtr callee, int tick, int pending) { return 2; }
        [DllImport("ole32.dll")] internal static extern int CoRegisterMessageFilter(IMessageFilter filter, out IMessageFilter old);
    }
    static class Illustrator {
        public static bool Installed { get { return Type.GetTypeFromProgID("Illustrator.Application") != null; } }
        public static string Hash(string file) {
            using (var stream = File.OpenRead(file)) using (var hash = SHA256.Create()) return BitConverter.ToString(hash.ComputeHash(stream)).Replace("-", "").ToLowerInvariant();
        }
        public static Task<Dictionary<string, object>> ConvertFile(string input, string output, double width, double height, string sha) {
            var completion = new TaskCompletionSource<Dictionary<string, object>>();
            var thread = new Thread(() => {
                object application = null; IMessageFilter old = null;
                using (var gate = new Mutex(false, "Local\\Chongwu.AIPrintConverter.Illustrator")) {
                    bool locked = false;
                    try {
                        try { locked = gate.WaitOne(0); } catch (AbandonedMutexException) { locked = true; }
                        if (!locked) throw new Exception("另一台转换器进程正在使用 Illustrator，请稍后重试。");
                        if (width <= 0 || height <= 0 || width > 1300 || height > 1300 || double.IsNaN(width) || double.IsNaN(height)) throw new Exception("非法画板尺寸。");
                        if (Hash(input) != sha) throw new Exception("源文件 SHA-256 不一致。");
                        var type = Type.GetTypeFromProgID("Illustrator.Application");
                        if (type == null) throw new Exception("未找到 Illustrator。请先安装、登录并启动一次 Illustrator。");
                        MessageFilter.CoRegisterMessageFilter(new MessageFilter(), out old);
                        application = Activator.CreateInstance(type);
                        string script;
                        using (var stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("illustrator.jsx"))
                        using (var reader = new StreamReader(stream, Encoding.UTF8)) script = reader.ReadToEnd();
                        var args = Json.Write(new { input = Path.GetFullPath(input), output = Path.GetFullPath(output), width_mm = width, height_mm = height, source_sha256 = sha });
                        dynamic ai = application;
                        string result = ai.DoJavaScript("var workerArgs = " + args + ";\n" + script);
                        var report = Json.Read(result);
                        if (!report.ContainsKey("ok") || !Convert.ToBoolean(report["ok"])) throw new Exception("Illustrator 检查失败：" + Json.Text(report, "error"));
                        if (!File.Exists(output) || new FileInfo(output).Length < 1024) throw new Exception("Illustrator 未生成有效文件。");
                        completion.SetResult(report);
                    } catch (Exception error) { completion.SetException(error); }
                    finally {
                        if (application != null && Marshal.IsComObject(application)) Marshal.ReleaseComObject(application);
                        IMessageFilter ignored; MessageFilter.CoRegisterMessageFilter(old, out ignored);
                        if (locked) gate.ReleaseMutex();
                    }
                }
            });
            thread.Name = "AI Print Converter - Illustrator"; thread.IsBackground = true; thread.SetApartmentState(ApartmentState.STA); thread.Start();
            return completion.Task;
        }
    }
    sealed class Worker : IDisposable {
        readonly Api api;
        readonly Action<string> log;
        readonly SemaphoreSlim wake = new SemaphoreSlim(0, 1);
        readonly CancellationTokenSource cancel = new CancellationTokenSource();
        public bool StopRequested, Busy, NeedsAttention, OneJob;
        public int MaxJobs;
        public string Phase = "等待任务";
        public bool Online;
        public string JobVersion = "";
        public int CompletedCount;
        public DateTime? LastSuccess;
        public Worker(Config config, Action<string> logger) { api = new Api(config); log = logger; }
        public void Stop() { StopRequested = true; cancel.Cancel(); }
        async Task Notifications() {
            while (!cancel.IsCancellationRequested) {
                try {
                    using (var socket = new ClientWebSocket()) {
                        socket.Options.SetRequestHeader("Authorization", "Bearer " + api.Config.Token);
                        socket.Options.KeepAliveInterval = TimeSpan.FromSeconds(15);
                        var uri = new UriBuilder(api.Config.Origin + "/api/worker/v1/events"); uri.Scheme = "wss";
                        await socket.ConnectAsync(uri.Uri, cancel.Token);
                        log("WSS 已连接，等待服务器派发。");
                        var buffer = new byte[4096];
                        while (socket.State == WebSocketState.Open && !cancel.IsCancellationRequested) {
                            var received = await socket.ReceiveAsync(new ArraySegment<byte>(buffer), cancel.Token);
                            if (received.MessageType == WebSocketMessageType.Close) break;
                            if (received.EndOfMessage && wake.CurrentCount == 0) wake.Release();
                        }
                    }
                } catch (OperationCanceledException) { break; }
                catch { if (!cancel.IsCancellationRequested) log("WSS 重连中，HTTPS 仍会检查待办任务。"); }
                try { await Task.Delay(10000, cancel.Token); } catch (OperationCanceledException) { break; }
            }
        }
        public async Task Run() {
            var notifications = Notifications();
            int completed = 0;
            try {
                while (!StopRequested && !NeedsAttention) {
                    bool delay = false;
                    try {
                        bool found = await Once();
                        if (found && (++completed >= MaxJobs && MaxJobs > 0 || OneJob)) break;
                        if (!found && !StopRequested) await wake.WaitAsync(TimeSpan.FromSeconds(20), cancel.Token);
                    } catch (OperationCanceledException) { break; }
                    catch (ApiError error) {
                        Online = false;
                        log(error.Message);
                        if (error.Status == 401) { log("设备授权已失效，请在网页生成新配对码。"); break; }
                        delay = true;
                    } catch (Exception error) { Online = false; log("连接暂不可用：" + error.Message); delay = true; }
                    if (delay && !StopRequested && !NeedsAttention) await Delay();
                }
            } finally { cancel.Cancel(); }
            await notifications; log(NeedsAttention ? "已暂停接单，请处理 Illustrator 后重新连接。" : "接单已暂停。");
        }
        async Task Delay() { try { await Task.Delay(15000, cancel.Token); } catch (OperationCanceledException) { } }
        public async Task<bool> Once() {
            var value = await api.Post("claim", new { });
            Online = true;
            if (value["job"] == null) return false;
            var job = (Dictionary<string, object>)value["job"];
            string id = Json.Text(job, "id"), lease = Json.Text(job, "lease"), sha = Json.Text(job, "source_sha256");
            Guid parsed;
            if (!Guid.TryParseExact(id, "D", out parsed) || !System.Text.RegularExpressions.Regex.IsMatch(sha, "^[a-f0-9]{64}$") || lease.Length < 20) throw new Exception("服务器任务格式无效。");
            string endpoint = "jobs/" + id + "/";
            string folder = Path.Combine(Config.Root, "jobs", id + "-" + Guid.NewGuid().ToString("N").Substring(0, 8));
            Directory.CreateDirectory(folder);
            string input = Path.Combine(folder, "source.pdf"), output = Path.Combine(folder, "native-print.ai");
            JobVersion = Json.Text(job, "version");
            Busy = true; Phase = "下载并校验印刷稿"; log("领取 " + JobVersion + " · " + id.Substring(0, 8));
            var heartbeatCancel = new CancellationTokenSource();
            var heartbeat = Heartbeat(endpoint, lease, heartbeatCancel.Token);
            bool leaseLost = false;
            Exception failure = null;
            try {
                await api.Download(endpoint + "source", lease, input, Convert.ToInt64(job["source_bytes"]));
                if (Illustrator.Hash(input) != sha) throw new Exception("下载校验失败，未调用 Illustrator。");
                Phase = "Illustrator 保存并重新打开检查"; log(Phase);
                var conversion = Illustrator.ConvertFile(input, output, Convert.ToDouble(job["width_mm"]), Convert.ToDouble(job["height_mm"]), sha);
                if (await Task.WhenAny(conversion, Task.Delay(TimeSpan.FromMinutes(10))) != conversion) {
                    NeedsAttention = true;
                    throw new Exception("Illustrator 超过 10 分钟未响应。已暂停新任务，请检查 Illustrator 对话框或登录状态。");
                }
                var inspection = await conversion;
                File.WriteAllText(Path.Combine(folder, "illustrator-report.json"), Json.Write(inspection), new UTF8Encoding(false));
                Phase = "回传 AI 与检查报告"; log(Phase);
                var hash = Illustrator.Hash(output);
                if (new FileInfo(output).Length > 50 * 1024 * 1024) throw new Exception("生成的 AI 超过 50 MB，需拆分设计后重试。");
                // Keep the completed file during transient upload failures; retries are idempotent.
                for (int attempt = 0; ; attempt++) {
                    try {
                        using (var stream = File.OpenRead(output))
                        using (var content = new StreamContent(stream)) {
                            content.Headers.ContentType = new MediaTypeHeaderValue("application/octet-stream");
                            var extra = new Dictionary<string, string> {
                                {"X-File-Sha256", hash}, {"X-Illustrator-Report", Convert.ToBase64String(Encoding.UTF8.GetBytes(Json.Write(inspection)))}
                            };
                            using (var response = await api.Send("POST", endpoint + "result", content, lease, extra)) {
                                File.WriteAllText(Path.Combine(folder, "receipt.json"), await response.Content.ReadAsStringAsync(), new UTF8Encoding(false));
                            }
                        }
                        break;
                    } catch (ApiError error) {
                        if (error.Status == 409 || error.Status == 401) leaseLost = true;
                        if (error.Status < 500 || attempt >= 4) throw;
                    } catch (HttpRequestException) { if (attempt >= 4) throw; }
                    catch (TaskCanceledException) { if (attempt >= 4) throw; }
                    log("回传中断，已保留本地 AI，稍后自动重试。"); await Task.Delay(10000);
                }
                CompletedCount++; LastSuccess = DateTime.Now;
                log("完成：原生 AI 已验证。请在网页右侧「交付下载」下载最新包。"); Phase = "等待任务";
            } catch (Exception error) {
                failure = error;
                log("任务未完成：" + error.Message);
                File.WriteAllText(Path.Combine(folder, "error.txt"), error.Message, new UTF8Encoding(false));
            } finally {
                heartbeatCancel.Cancel();
            }
            await heartbeat; heartbeatCancel.Dispose(); Busy = false;
            if (failure != null) {
                if (!leaseLost) try { await api.Post(endpoint + "fail", new { error = failure.Message.Length > 500 ? failure.Message.Substring(0, 500) : failure.Message }, lease); } catch { }
                throw failure;
            }
            return true;
        }
        async Task Heartbeat(string endpoint, string lease, CancellationToken token) {
            while (!token.IsCancellationRequested) {
                try { var reply = await api.Post(endpoint + "progress", new { phase = Phase }, lease); if (Json.Text(reply, "status") == "completed") return; }
                catch (ApiError error) {
                    if (token.IsCancellationRequested) return;
                    if (error.Status == 401) { StopRequested = true; log("设备授权已失效，请重新配对。"); return; }
                    // A job lease ending does not revoke the paired device.
                    if (error.Status == 409) { log("本次任务租约已结束，将根据回传结果继续检查待办任务。"); return; }
                }
                catch { }
                try { await Task.Delay(15000, token); } catch (OperationCanceledException) { return; }
            }
        }
        public void Dispose() { cancel.Cancel(); api.Dispose(); cancel.Dispose(); wake.Dispose(); }
    }
    static class Program {
        static readonly object logLock = new object();
        internal static void WriteLog(string line) {
            lock (logLock) try {
                var file = Path.Combine(Config.Root, "converter.log");
                if (File.Exists(file) && new FileInfo(file).Length > 4000000) File.WriteAllText(file, "Log rotated\r\n");
                File.AppendAllText(file, line, new UTF8Encoding(false));
            } catch { }
        }
        [STAThread] static int Main(string[] args) {
            ServicePointManager.SecurityProtocol = SecurityProtocolType.Tls12;
            Config.Root = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Chongwu.AIPrintConverter");
            var list = new List<string>(args); int data = list.IndexOf("--data");
            if (data >= 0 && list.Count > data + 1) { Config.Root = Path.GetFullPath(list[data + 1]); list.RemoveRange(data, 2); }
            Directory.CreateDirectory(Config.Root);
            try {
                if (list.Count > 0) return Command(list).GetAwaiter().GetResult();
                using (var single = new Mutex(false, "Local\\Chongwu.AIPrintConverter.Application")) {
                    bool locked; try { locked = single.WaitOne(0); } catch (AbandonedMutexException) { locked = true; }
                    if (!locked) { MessageBox.Show("转换器已经运行。", "AI 印刷转换器"); return 0; }
                    Application.EnableVisualStyles(); Application.SetCompatibleTextRenderingDefault(false);
                    Application.Run(new MainWindow(Config.Load())); single.ReleaseMutex();
                }
                return 0;
            } catch (Exception error) {
                WriteLog(error.Message + Environment.NewLine);
                if (list.Count > 0) Console.Error.WriteLine(error.Message); else MessageBox.Show(error.Message, "AI 印刷转换器", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return 1;
            }
        }
        static async Task<int> Command(List<string> args) {
            Action<string> log = value => { Console.WriteLine(value); WriteLog(value + Environment.NewLine); };
            if (args[0] == "--pair" && args.Count == 3) {
                var config = new Config { Origin = Config.NormalizeOrigin(args[1]), Name = args[2] };
                using (var api = new Api(config)) await api.Pair(Console.ReadLine());
                log("PAIRED " + config.DeviceId); return 0;
            }
            if (args[0] == "--once" && args.Count == 1) {
                using (var worker = new Worker(Config.Load(), log)) return await worker.Once() ? 0 : 2;
            }
            if (args[0] == "--accept-one" && args.Count == 1) {
                using (var worker = new Worker(Config.Load(), log)) { worker.OneJob = true; await worker.Run(); return worker.NeedsAttention ? 1 : 0; }
            }
            if (args[0] == "--accept-count" && args.Count == 2) {
                int count = int.Parse(args[1]); if (count < 1 || count > 20) throw new Exception("Invalid acceptance job count.");
                using (var worker = new Worker(Config.Load(), log)) { worker.MaxJobs = count; await worker.Run(); return worker.NeedsAttention || worker.StopRequested ? 1 : 0; }
            }
            if (args[0] == "--convert-local" && args.Count == 5) {
                var report = await Illustrator.ConvertFile(args[1], args[2], double.Parse(args[3], CultureInfo.InvariantCulture), double.Parse(args[4], CultureInfo.InvariantCulture), Illustrator.Hash(args[1]));
                File.WriteAllText(Path.ChangeExtension(args[2], ".report.json"), Json.Write(report), new UTF8Encoding(false));
                log("CONVERTED_AND_REOPENED " + Json.Text(report, "illustrator_version")); return 0;
            }
            throw new Exception("Unsupported command line. Use the graphical application to pair and connect.");
        }
    }
}
