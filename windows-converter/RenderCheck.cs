// Developer-only WinForms rendering check. Not compiled into the release EXE.
using System;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Reflection;
using System.Windows.Forms;
namespace Chongwu.PrintConverter {
    static class RenderCheck {
        static object Get(object value, string field) { return value.GetType().GetField(field,BindingFlags.Instance|BindingFlags.NonPublic).GetValue(value); }
        static void Set(object value, string field, object data) { value.GetType().GetField(field,BindingFlags.Instance|BindingFlags.NonPublic).SetValue(value,data); }
        static void Refresh(MainWindow form) { form.GetType().GetMethod("RefreshState",BindingFlags.Instance|BindingFlags.NonPublic).Invoke(form,null); form.PerformLayout(); Application.DoEvents(); }
        static void Save(MainWindow form, string folder, string name) {
            Refresh(form);
            using (var image = new Bitmap(form.Width,form.Height)) {
                form.DrawToBitmap(image,new Rectangle(Point.Empty,form.Size)); image.Save(Path.Combine(folder,name+".png"),ImageFormat.Png);
            }
            Check(form, name);
        }
        static void Check(Control node, string name) {
            foreach (Control child in node.Controls) {
                bool scrollable = node is ScrollableControl && ((ScrollableControl)node).AutoScroll;
                if (!scrollable && child.Visible && (child.Left < -2 || child.Top < -2 || child.Right > node.ClientSize.Width+2 || child.Bottom > node.ClientSize.Height+2))
                    throw new Exception(name+": clipped control "+child.GetType().Name+" "+child.Text+" "+child.Bounds+" parent "+node.ClientSize);
                Check(child,name);
            }
        }
        [STAThread] static int Main(string[] args) {
            try {
                Application.EnableVisualStyles(); Application.SetCompatibleTextRenderingDefault(false);
                string folder = Path.GetFullPath(args[0]); Directory.CreateDirectory(folder); Config.Root = folder;
                var config = new Config { Name = "DESIGN-STUDIO-01" };
                using (var form = new MainWindow(config)) {
                    form.Show(); Refresh(form); Save(form,folder,"01-unpaired");
                    config.Token = "ISOLATED-RENDER-ONLY"; Save(form,folder,"02-ready");
                    using (var worker = new Worker(config,delegate(string line){})) {
                        Set(form,"worker",worker); worker.Online = true; Save(form,folder,"03-waiting");
                        worker.Busy = true; worker.JobVersion = "20260918-153000-a24f18"; worker.Phase = "Illustrator 保存并重新打开检查";
                        var log = form.GetType().GetMethod("Log",BindingFlags.Instance|BindingFlags.NonPublic);
                        log.Invoke(form,new object[]{"WSS 已连接，等待服务器派发。"});
                        log.Invoke(form,new object[]{"领取 20260918-153000-a24f18 · a24f18c9"});
                        log.Invoke(form,new object[]{"Illustrator 保存并重新打开检查"});
                        Save(form,folder,"04-converting");
                        worker.Phase = "回传 AI 与检查报告"; Save(form,folder,"05-uploading");
                        worker.Busy = false; worker.CompletedCount = 3; worker.LastSuccess = DateTime.Now;
                        log.Invoke(form,new object[]{"完成：原生 AI 已验证。请在网页右侧「交付下载」下载最新包。"});
                        Save(form,folder,"06-completed");
                        form.Size = form.MinimumSize; Save(form,folder,"07-minimum-size");
                        form.ClientSize = new Size(1280,860); Save(form,folder,"08-large-size");
                        Set(form,"worker",null);
                    }
                    Set(form,"alert","设备授权已失效，请在网页生成新配对码。"); Save(form,folder,"09-attention");
                    form.Close();
                }
                File.WriteAllText(Path.Combine(folder,"render-result.txt"),"PASS: 9 rendered window states; no non-scrollable container clips its child controls. Compact windows allow vertical scrolling.");
                return 0;
            } catch (Exception error) { File.WriteAllText(Path.Combine(Path.GetFullPath(args[0]),"render-error.txt"),error.ToString()); return 1; }
        }
    }
}
