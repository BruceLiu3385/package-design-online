using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Diagnostics;
using System.IO;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace Chongwu.PrintConverter {
    static class Palette {
        public static readonly Color Ink = Color.FromArgb(36, 59, 49), Muted = Color.FromArgb(116, 131, 121);
        public static readonly Color Green = Color.FromArgb(49, 89, 65), Light = Color.FromArgb(235, 242, 232);
        public static readonly Color Border = Color.FromArgb(222, 230, 220), Canvas = Color.FromArgb(245, 247, 242);
        public static readonly Color Amber = Color.FromArgb(154, 104, 35), Red = Color.FromArgb(165, 68, 58);
        public static Font Font(float size, bool bold = false) { return new Font("Microsoft YaHei UI", size, bold ? FontStyle.Bold : FontStyle.Regular); }
        public static GraphicsPath Round(RectangleF r, float radius) {
            var p = new GraphicsPath(); float d = Math.Min(radius * 2, Math.Min(r.Width, r.Height));
            p.AddArc(r.X, r.Y, d, d, 180, 90); p.AddArc(r.Right - d, r.Y, d, d, 270, 90);
            p.AddArc(r.Right - d, r.Bottom - d, d, d, 0, 90); p.AddArc(r.X, r.Bottom - d, d, d, 90, 90); p.CloseFigure(); return p;
        }
    }
    sealed class Surface : Panel {
        public Color Fill = Color.White;
        public Color Line = Palette.Border;
        public int Radius = 16;
        public Surface() { SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw | ControlStyles.SupportsTransparentBackColor, true); BackColor = Color.Transparent; }
        protected override void OnPaint(PaintEventArgs e) {
            base.OnPaint(e); e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
            float scale = e.Graphics.DpiX / 96f;
            using (var shape = Palette.Round(new RectangleF(.5f, .5f, Width - 1, Height - 1), Radius * scale))
            using (var brush = new SolidBrush(Fill)) using (var pen = new Pen(Line)) { e.Graphics.FillPath(brush, shape); e.Graphics.DrawPath(pen, shape); }
        }
    }
    sealed class SoftButton : Button {
        public bool Primary;
        bool hover, down;
        public SoftButton() {
            FlatStyle = FlatStyle.Flat; FlatAppearance.BorderSize = 0; Cursor = Cursors.Hand;
            Font = Palette.Font(10, true); BackColor = Color.Transparent;
            SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.SupportsTransparentBackColor, true);
        }
        protected override void OnMouseEnter(EventArgs e) { hover = true; Invalidate(); base.OnMouseEnter(e); }
        protected override void OnMouseLeave(EventArgs e) { hover = down = false; Invalidate(); base.OnMouseLeave(e); }
        protected override void OnMouseDown(MouseEventArgs e) { down = true; Invalidate(); base.OnMouseDown(e); }
        protected override void OnMouseUp(MouseEventArgs e) { down = false; Invalidate(); base.OnMouseUp(e); }
        protected override void OnEnabledChanged(EventArgs e) { Invalidate(); base.OnEnabledChanged(e); }
        protected override void OnPaint(PaintEventArgs e) {
            e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
            Color fill = !Enabled ? Color.FromArgb(239, 242, 237) : Primary ? (down ? Palette.Ink : hover ? Color.FromArgb(64, 108, 80) : Palette.Green) : (hover ? Palette.Light : Color.White);
            Color ink = !Enabled ? Color.FromArgb(154, 165, 156) : Primary ? Color.White : Palette.Green;
            using (var shape = Palette.Round(new RectangleF(.5f, .5f, Width - 1, Height - 1), 9 * e.Graphics.DpiX / 96f))
            using (var brush = new SolidBrush(fill)) using (var pen = new Pen(Primary && Enabled ? fill : Palette.Border)) { e.Graphics.FillPath(brush, shape); e.Graphics.DrawPath(pen, shape); }
            TextRenderer.DrawText(e.Graphics, Text, Font, ClientRectangle, ink, TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.SingleLine);
            if (Focused && ShowFocusCues) ControlPaint.DrawFocusRectangle(e.Graphics, Rectangle.Inflate(ClientRectangle, -5, -5), ink, fill);
        }
    }
    sealed class BrandMark : Control {
        public BrandMark() { SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer, true); }
        protected override void OnPaint(PaintEventArgs e) {
            var g = e.Graphics; g.SmoothingMode = SmoothingMode.AntiAlias;
            using (var shape = Palette.Round(new RectangleF(0, 0, Width - 1, Height - 1), 13 * g.DpiX / 96f)) using (var b = new SolidBrush(Palette.Green)) g.FillPath(b, shape);
            float w = Width, h = Height;
            using (var p = new Pen(Color.FromArgb(225, 237, 218), 1.8f * g.DpiX / 96f)) {
                g.DrawPolygon(p, new[] { new PointF(w*.5f,h*.22f), new PointF(w*.77f,h*.37f), new PointF(w*.77f,h*.65f), new PointF(w*.5f,h*.81f), new PointF(w*.23f,h*.65f), new PointF(w*.23f,h*.37f) });
                g.DrawLines(p, new[] { new PointF(w*.23f,h*.37f), new PointF(w*.5f,h*.53f), new PointF(w*.77f,h*.37f) });
                g.DrawLine(p,w*.5f,h*.53f,w*.5f,h*.81f); g.DrawLine(p,w*.36f,h*.30f,w*.63f,h*.46f);
            }
        }
    }
    sealed class StatusBadge : Control {
        Color tone = Palette.Green;
        public Color Tone { get { return tone; } set { if (tone != value) { tone = value; Invalidate(); } } }
        public StatusBadge() { Font = Palette.Font(9, true); SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.SupportsTransparentBackColor, true); BackColor = Color.Transparent; }
        protected override void OnTextChanged(EventArgs e) { Invalidate(); base.OnTextChanged(e); }
        protected override void OnPaint(PaintEventArgs e) {
            var g = e.Graphics; float s = g.DpiX / 96f; g.SmoothingMode = SmoothingMode.AntiAlias;
            using (var b = new SolidBrush(Tone)) g.FillEllipse(b, 0, Height / 2f - 3 * s, 6 * s, 6 * s);
            TextRenderer.DrawText(g, Text, Font, new Rectangle((int)(14*s), 0, Width-(int)(14*s), Height), Tone, TextFormatFlags.Left | TextFormatFlags.VerticalCenter | TextFormatFlags.SingleLine);
        }
    }
    sealed class Workflow : Control {
        int stage;
        public int Stage { get { return stage; } set { if (stage != value) { stage = value; Invalidate(); } } }
        public Workflow() { SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, true); BackColor = Color.White; Font = Palette.Font(9); }
        protected override void OnPaint(PaintEventArgs e) {
            var g = e.Graphics; g.SmoothingMode = SmoothingMode.AntiAlias; float s = g.DpiX / 96f;
            string[] names = { "接收印刷稿", "原生 AI 保存", "校验并回传" };
            float slot = Width / 3f, diameter = 28*s;
            for (int i = 0; i < 3; i++) {
                float x = i*slot + 2*s, y = 8*s; bool live = stage == i+1, done = stage > i+1;
                Color ink = done || live ? Palette.Green : Palette.Muted;
                using (var b = new SolidBrush(done || live ? Palette.Light : Palette.Canvas)) g.FillEllipse(b,x,y,diameter,diameter);
                using (var f = Palette.Font(8.5f,true)) TextRenderer.DrawText(g,done ? "✓" : "0"+(i+1),f,new Rectangle((int)x,(int)y,(int)diameter,(int)diameter),ink,TextFormatFlags.HorizontalCenter|TextFormatFlags.VerticalCenter);
                TextRenderer.DrawText(g,names[i],Font,new Rectangle((int)(x+36*s),(int)y,(int)(slot-44*s),(int)diameter),ink,TextFormatFlags.Left|TextFormatFlags.VerticalCenter|TextFormatFlags.SingleLine);
                if (i < 2) using (var p = new Pen(Palette.Border)) { float end=(i+1)*slot-10*s; g.DrawLine(p,end-7*s,y+14*s,end,y+14*s); }
            }
        }
    }
    sealed class LogEntry {
        public string Time, Message;
        public bool Warning;
        public override string ToString() { return Time + "  " + Message; }
    }
    sealed class LogList : ListBox {
        public LogList() {
            DrawMode = DrawMode.OwnerDrawVariable; BorderStyle = BorderStyle.None; IntegralHeight = false;
            SelectionMode = SelectionMode.MultiExtended; Font = Palette.Font(9); BackColor = Color.White;
            AccessibleName = "运行记录";
        }
        protected override void OnMeasureItem(MeasureItemEventArgs e) {
            if (e.Index < 0 || e.Index >= Items.Count) return;
            var item = (LogEntry)Items[e.Index]; float s = e.Graphics.DpiX/96f;
            int width = Math.Max(80,ClientSize.Width-(int)(83*s));
            e.ItemHeight = Math.Max((int)(36*s),TextRenderer.MeasureText(e.Graphics,item.Message,Font,new Size(width,2000),TextFormatFlags.WordBreak|TextFormatFlags.NoPadding).Height+(int)(18*s));
        }
        protected override void OnDrawItem(DrawItemEventArgs e) {
            if (e.Index < 0 || e.Index >= Items.Count) return;
            var item = (LogEntry)Items[e.Index]; float s = e.Graphics.DpiX/96f;
            using (var b = new SolidBrush((e.State & DrawItemState.Selected) != 0 ? Palette.Light : Color.White)) e.Graphics.FillRectangle(b,e.Bounds);
            int top=e.Bounds.Top+(int)(9*s), inset=(int)(72*s);
            using (var font=Palette.Font(8)) TextRenderer.DrawText(e.Graphics,item.Time,font,new Rectangle(0,top,inset,e.Bounds.Height),Palette.Muted,TextFormatFlags.NoPadding);
            TextRenderer.DrawText(e.Graphics,item.Message,Font,new Rectangle(inset,top,Math.Max(80,ClientSize.Width-inset-(int)(10*s)),e.Bounds.Height-(int)(9*s)),item.Warning ? Palette.Red : Palette.Ink,TextFormatFlags.WordBreak|TextFormatFlags.NoPadding);
            using (var pen=new Pen(Palette.Canvas)) e.Graphics.DrawLine(pen,0,e.Bounds.Bottom-1,ClientSize.Width,e.Bounds.Bottom-1);
            e.DrawFocusRectangle();
        }
        protected override void OnResize(EventArgs e) { base.OnResize(e); if (Items.Count > 0) RefreshItems(); }
        protected override void OnKeyDown(KeyEventArgs e) {
            if (e.Control && e.KeyCode == Keys.C && SelectedItems.Count > 0) {
                var text = new System.Text.StringBuilder(); foreach (var item in SelectedItems) text.AppendLine(item.ToString());
                try { Clipboard.SetText(text.ToString()); } catch { } e.Handled = true;
            }
            base.OnKeyDown(e);
        }
        public void Append(string message, bool warning) {
            BeginUpdate();
            if (Items.Count >= 500) for (int i=0;i<100;i++) Items.RemoveAt(0);
            Items.Add(new LogEntry { Time=DateTime.Now.ToString("HH:mm:ss"), Message=message, Warning=warning });
            TopIndex = Items.Count-1; EndUpdate();
        }
    }
    sealed class MainWindow : Form {
        Config config;
        Worker worker;
        readonly TextBox origin = new TextBox(), device = new TextBox(), pairing = new TextBox();
        readonly LogList history = new LogList();
        readonly SoftButton pair = new SoftButton(), connect = new SoftButton { Primary = true };
        readonly Label headline = new Label(), description = new Label(), totals = new Label(), environment = new Label(), logCount = new Label(), empty = new Label();
        readonly StatusBadge state = new StatusBadge(), paired = new StatusBadge();
        readonly Workflow flow = new Workflow();
        readonly System.Windows.Forms.Timer timer = new System.Windows.Forms.Timer();
        bool pairingBusy, installed;
        int entries, completed;
        string alert = "";
        DateTime? lastSuccess;

        static Label TextLabel(string text, float size, bool bold, Color color) { return new Label { Text = text, Font = Palette.Font(size,bold), ForeColor = color, AutoSize = false, Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft, Margin = Padding.Empty }; }
        static TableLayoutPanel Grid(int columns, int rows) { var grid = new TableLayoutPanel { ColumnCount = columns, RowCount = rows, Dock = DockStyle.Fill, BackColor = Color.Transparent, Margin = Padding.Empty, Padding = Padding.Empty }; if (rows == 1) grid.RowStyles.Add(new RowStyle(SizeType.Percent,100)); return grid; }
        static void Row(TableLayoutPanel p, float height) { p.RowStyles.Add(new RowStyle(height < 0 ? SizeType.Percent : SizeType.Absolute, height < 0 ? 100 : height)); }
        static Surface Field(TextBox input, string name) {
            var box = new Surface { Dock = DockStyle.Fill, Radius = 8, Fill = Color.FromArgb(249,250,247), Padding = new Padding(12,10,12,7), Margin = new Padding(0,0,0,10) };
            input.BorderStyle = BorderStyle.None; input.Dock = DockStyle.Fill; input.Font = Palette.Font(9.5f); input.BackColor = box.Fill; input.ForeColor = Palette.Ink; input.AccessibleName = name;
            input.Enter += (s,e) => { box.Line = Palette.Green; box.Invalidate(); };
            input.Leave += (s,e) => { box.Line = Palette.Border; box.Invalidate(); };
            box.Controls.Add(input); return box;
        }
        public MainWindow(Config initial) {
            config = initial; Text = "崇伍 AI 印刷转换器 · 1.1.0"; ClientSize = new Size(1060,760); MinimumSize = new Size(980,620);
            AutoScaleDimensions = new SizeF(96,96); AutoScaleMode = AutoScaleMode.Dpi;
            StartPosition = FormStartPosition.CenterScreen; Font = Palette.Font(10); BackColor = Palette.Canvas; ForeColor = Palette.Ink;
            DoubleBuffered = true; Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            var viewport = new Panel { Dock = DockStyle.Fill, AutoScroll = true }; Controls.Add(viewport);
            var root = Grid(1,3); root.Dock = DockStyle.None; root.MinimumSize = new Size(944,740); root.Padding = new Padding(28,22,28,16); Row(root,88); Row(root,-1); Row(root,34); viewport.Controls.Add(root);
            Action resizeContent = () => root.Size = new Size(Math.Max(root.MinimumSize.Width,viewport.ClientSize.Width),Math.Max(root.MinimumSize.Height,viewport.ClientSize.Height));
            viewport.SizeChanged += (s,e) => resizeContent(); resizeContent();
            var header = Grid(3,1); header.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute,66)); header.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,100)); header.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute,126));
            header.Controls.Add(new BrandMark { Size = new Size(48,48), Margin = new Padding(0,8,0,0), Anchor = AnchorStyles.Top|AnchorStyles.Left },0,0);
            var brand = Grid(1,3); Row(brand,19); Row(brand,37); Row(brand,23);
            brand.Controls.Add(TextLabel("崇伍科技  /  PRINT STUDIO",8,false,Palette.Muted),0,0);
            brand.Controls.Add(TextLabel("AI 印刷转换器",22,true,Palette.Ink),0,1);
            brand.Controls.Add(TextLabel("让设计，成为可交付的印刷文件。",9,false,Palette.Muted),0,2); header.Controls.Add(brand,1,0);
            var version = TextLabel("WINDOWS  ·  1.1.0",8,false,Palette.Muted); version.TextAlign = ContentAlignment.TopRight; version.Padding = new Padding(0,12,0,0); header.Controls.Add(version,2,0); root.Controls.Add(header,0,0);

            var body = Grid(3,1); body.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute,300)); body.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute,20)); body.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,100)); root.Controls.Add(body,0,1);
            var settings = new Surface { Dock = DockStyle.Fill, Padding = new Padding(22,18,22,20), Margin = Padding.Empty }; body.Controls.Add(settings,0,0);
            var left = Grid(1,15); foreach (int h in new[] {28,22,26,20,45,20,45,20,45,32,38,-1,50,10,38}) Row(left,h); settings.Controls.Add(left);
            left.Controls.Add(TextLabel("设备连接",14,true,Palette.Ink),0,0);
            left.Controls.Add(TextLabel("连接这台电脑与线上工作台",8.5f,false,Palette.Muted),0,1);
            paired.Dock = DockStyle.Fill; left.Controls.Add(paired,0,2);
            left.Controls.Add(TextLabel("工作台地址",9,true,Palette.Ink),0,3); left.Controls.Add(Field(origin,"工作台地址"),0,4); origin.Text = config.Origin;
            left.Controls.Add(TextLabel("设备名称",9,true,Palette.Ink),0,5); left.Controls.Add(Field(device,"设备名称"),0,6); device.Text = config.Name;
            left.Controls.Add(TextLabel("一次性配对码",9,true,Palette.Ink),0,7); left.Controls.Add(Field(pairing,"一次性配对码"),0,8); pairing.UseSystemPasswordChar = true; pairing.MaxLength = 100;
            var hint = TextLabel("在网页「设置与连接」中生成配对码\n已配对的设备无需重复填写",8,false,Palette.Muted); hint.TextAlign = ContentAlignment.TopLeft; left.Controls.Add(hint,0,9);
            pair.Text = "配对设备"; pair.Dock = DockStyle.Fill; pair.Margin = Padding.Empty; pair.Click += async (s,e) => await Pair(); left.Controls.Add(pair,0,10);
            var ai = new Surface { Dock = DockStyle.Fill, Radius = 9, Fill = Palette.Canvas, Line = Palette.Canvas, Padding = new Padding(10,8,8,8), Margin = Padding.Empty };
            var aiGrid = Grid(2,1); aiGrid.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute,43)); aiGrid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,100));
            var aiIcon = TextLabel("Ai",15,true,Color.FromArgb(138,91,34)); aiGrid.Controls.Add(aiIcon,0,0);
            environment.Dock = DockStyle.Fill; environment.Font = Palette.Font(8.5f); environment.ForeColor = Palette.Muted; environment.TextAlign = ContentAlignment.MiddleLeft; aiGrid.Controls.Add(environment,1,0); ai.Controls.Add(aiGrid); left.Controls.Add(ai,0,12);
            var site = new SoftButton { Text = "打开线上工作台  ↗", Dock = DockStyle.Fill, Margin = Padding.Empty }; site.Click += (s,e) => OpenSite(); left.Controls.Add(site,0,14);

            var right = Grid(1,3); Row(right,258); Row(right,20); Row(right,-1); body.Controls.Add(right,2,0);
            var task = new Surface { Dock = DockStyle.Fill, Padding = new Padding(24,19,24,16), Margin = Padding.Empty }; right.Controls.Add(task,0,0);
            var taskGrid = Grid(1,6); foreach (int h in new[] {35,50,49,53,12,22}) Row(taskGrid,h); task.Controls.Add(taskGrid);
            var taskBar = Grid(2,1); taskBar.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,100)); taskBar.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute,120));
            state.Dock = DockStyle.Fill; taskBar.Controls.Add(state,0,0); connect.Dock = DockStyle.Fill; connect.Margin = Padding.Empty;
            connect.Click += async (s,e) => { if (worker != null) { worker.Stop(); RefreshState(); Log("当前任务完成后暂停接单。"); } else await RunWorker(); }; taskBar.Controls.Add(connect,1,0); taskGrid.Controls.Add(taskBar,0,0);
            headline.Dock = DockStyle.Fill; headline.Font = Palette.Font(21,true); headline.TextAlign = ContentAlignment.MiddleLeft; headline.Margin = Padding.Empty; taskGrid.Controls.Add(headline,0,1);
            description.Dock = DockStyle.Fill; description.Font = Palette.Font(9); description.ForeColor = Palette.Muted; description.Margin = Padding.Empty; description.TextAlign = ContentAlignment.TopLeft; taskGrid.Controls.Add(description,0,2);
            flow.Dock = DockStyle.Fill; flow.Margin = Padding.Empty; taskGrid.Controls.Add(flow,0,3);
            var line = new Panel { Dock = DockStyle.Top, Height = 1, BackColor = Palette.Border, Margin = new Padding(0,5,0,0) }; taskGrid.Controls.Add(line,0,4);
            totals.Font = Palette.Font(8.5f); totals.ForeColor = Palette.Muted; totals.Dock = DockStyle.Fill; totals.TextAlign = ContentAlignment.BottomLeft; totals.Margin = Padding.Empty; taskGrid.Controls.Add(totals,0,5);

            var logs = new Surface { Dock = DockStyle.Fill, Padding = new Padding(22,16,22,17), Margin = Padding.Empty }; right.Controls.Add(logs,0,2);
            var logGrid = Grid(1,3); Row(logGrid,34); Row(logGrid,20); Row(logGrid,-1); logs.Controls.Add(logGrid);
            var logBar = Grid(3,1); logBar.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute,99)); logBar.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,100)); logBar.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute,126));
            logBar.Controls.Add(TextLabel("运行记录",13,true,Palette.Ink),0,0); logCount.Dock = DockStyle.Fill; logCount.Font = Palette.Font(8); logCount.ForeColor = Palette.Muted; logCount.TextAlign = ContentAlignment.MiddleLeft; logBar.Controls.Add(logCount,1,0);
            var folder = new SoftButton { Text = "本机文件与日志  ↗", Dock = DockStyle.Fill, Font = Palette.Font(8), Margin = Padding.Empty }; folder.Click += (s,e) => Open(Config.Root); logBar.Controls.Add(folder,2,0); logGrid.Controls.Add(logBar,0,0);
            logGrid.Controls.Add(TextLabel("转换进度与连接状态会自动更新",8,false,Palette.Muted),0,1);
            var logArea = new Panel { Dock = DockStyle.Fill, BackColor = Color.White, Margin = new Padding(0,10,0,0) }; logGrid.Controls.Add(logArea,0,2);
            history.Dock = DockStyle.Fill;
            empty.Text = "等待第一条运行记录\n\n开始接单后，任务进度将显示在这里。"; empty.Dock = DockStyle.Fill; empty.TextAlign = ContentAlignment.MiddleCenter; empty.Font = Palette.Font(9); empty.ForeColor = Palette.Muted; logArea.Controls.Add(history); logArea.Controls.Add(empty); empty.BringToFront();
            var footer = TextLabel("保持 Windows 登录与 Illustrator 可用    ·    完成后自动回传，最新交付包在网页下载",8,false,Palette.Muted); footer.TextAlign = ContentAlignment.BottomLeft; root.Controls.Add(footer,0,2);
            origin.TabIndex = 0; device.TabIndex = 1; pairing.TabIndex = 2; pair.TabIndex = 3; connect.TabIndex = 4;
            timer.Interval = 500; timer.Tick += (s,e) => RefreshState(); timer.Start();
            Shown += (s,e) => { var area = Screen.FromControl(this).WorkingArea; if (Height > area.Height-24) Height = Math.Max(MinimumSize.Height,area.Height-24); installed = Illustrator.Installed; environment.Text = installed ? "Illustrator 已就绪\n在本机完成原生 AI 保存" : "未检测到 Illustrator\n请安装并登录后重新打开"; RefreshState(); };
            FormClosing += (s,e) => { if (worker != null) { worker.Stop(); e.Cancel = true; Log("正在停止接单，请等待当前任务结束后再关闭。"); } };
            FormClosed += (s,e) => { timer.Stop(); timer.Dispose(); };
            RefreshState();
        }
        void RefreshState() {
            bool running = worker != null, busy = running && worker.Busy;
            paired.Text = config.Token == "" ? "尚未配对" : "设备已配对"; paired.Tone = config.Token == "" ? Palette.Amber : Palette.Green;
            origin.Enabled = device.Enabled = pairing.Enabled = pair.Enabled = !running && !pairingBusy;
            pair.Text = pairingBusy ? "正在配对…" : config.Token == "" ? "配对设备" : "更新设备配对";
            connect.Enabled = !pairingBusy && config.Token != "" && (!running || !worker.StopRequested);
            connect.Text = !running ? "开始接单" : worker.StopRequested ? "正在暂停…" : "暂停接单";
            state.Tone = Palette.Green; flow.Stage = 0;
            if (pairingBusy) { state.Text = "设备配对中"; headline.Text = "正在建立安全连接"; description.Text = "正在验证配对码，请稍候。"; }
            else if (config.Token == "") { state.Text = "首次使用"; state.Tone = Palette.Amber; headline.Text = "连接你的工作台"; description.Text = "在左侧填入一次性配对码，然后开始接单。\n线上设计导出后，这台电脑会自动接收转换任务。"; }
            else if (!running) { state.Text = alert != "" ? "需要留意" : "接单已暂停"; if (alert != "") state.Tone = Palette.Amber; headline.Text = alert != "" ? "查看运行记录后重试" : "准备好，就开始接单"; description.Text = alert != "" ? alert : "点击「开始接单」，自动接收工作台的印刷文件。\n转换完成后，原生 AI 与检查报告会回传到对应项目。"; }
            else if (worker.StopRequested) { state.Text = "正在暂停"; state.Tone = Palette.Amber; headline.Text = busy ? "完成当前任务后暂停" : "正在结束连接"; description.Text = "已停止领取新任务，正在安全结束当前工作。"; }
            else if (busy) { state.Text = "正在处理任务"; headline.Text = worker.Phase.Contains("下载") ? "接收并校验印刷稿" : worker.Phase.Contains("回传") ? "回传原生 AI 文件" : "正在生成原生 AI"; description.Text = "任务版本  " + worker.JobVersion + "\n" + worker.Phase; flow.Stage = worker.Phase.Contains("下载") ? 1 : worker.Phase.Contains("回传") ? 3 : 2; }
            else if (!worker.Online) { state.Text = "正在连接"; state.Tone = Palette.Amber; headline.Text = "正在连接工作台"; description.Text = "正在检查连接与待办任务，连接恢复后会自动继续。"; }
            else { state.Text = "连接正常 · 自动接单中"; headline.Text = "正在等待新任务"; description.Text = "工作台导出的印刷文件会自动出现在这里。\n你可以继续在网页中设计，转换器会在后台处理。"; }
            int count = completed + (running ? worker.CompletedCount : 0);
            var recent = running && worker.LastSuccess.HasValue ? worker.LastSuccess : lastSuccess;
            totals.Text = "本次运行已完成  " + count + "  个任务" + (recent.HasValue ? "     ·     最近完成  " + recent.Value.ToString("HH:mm") : "     ·     原生 AI 自动回传");
            logCount.Text = entries == 0 ? "" : entries + " 条";
        }
        async Task Pair() {
            pairingBusy = true; alert = ""; RefreshState();
            try {
                var updated = new Config { Origin = Config.NormalizeOrigin(origin.Text), Name = device.Text.Trim() };
                if (updated.Name.Length < 1 || updated.Name.Length > 80 || pairing.Text.Trim().Length < 20) throw new Exception("请填写设备名称和网页生成的配对码。");
                using (var api = new Api(updated)) await api.Pair(pairing.Text);
                config = updated; pairing.Clear(); Log("配对成功，可以开始接单。设备凭证已安全保存。");
            } catch (Exception error) { alert = error.Message; Log("配对失败：" + error.Message); }
            finally { pairingBusy = false; RefreshState(); }
        }
        async Task RunWorker() {
            if (!installed) { alert = "请先安装并登录 Adobe Illustrator，然后重新打开转换器。"; Log(alert); RefreshState(); return; }
            alert = ""; worker = new Worker(config, Log); RefreshState();
            try { await worker.Run(); }
            catch (Exception error) { alert = error.Message; Log("已暂停：" + error.Message); }
            finally { completed += worker.CompletedCount; if (worker.LastSuccess.HasValue) lastSuccess = worker.LastSuccess; worker.Dispose(); worker = null; RefreshState(); }
        }
        void OpenSite() { try { Open(Config.NormalizeOrigin(origin.Text)); } catch (Exception error) { Log(error.Message); } }
        void Open(string value) { try { Process.Start(new ProcessStartInfo(value) { UseShellExecute = true }); } catch (Exception error) { Log(error.Message); } }
        void Log(string message) {
            if (IsDisposed) return;
            if (InvokeRequired) { BeginInvoke(new Action<string>(Log), message); return; }
            string raw = DateTime.Now.ToString("HH:mm:ss") + "  " + message + Environment.NewLine;
            Program.WriteLog(raw); entries++; empty.Visible = false;
            if (message.Contains("授权已失效") || message.Contains("请处理 Illustrator")) alert = message;
            string visible = message.Replace("WSS 已连接，等待服务器派发。", "实时通知已连接，等待新任务。").Replace("WSS 重连中，HTTPS 仍会检查待办任务。", "实时通知正在重连，仍会自动检查待办任务。");
            bool problem = message.Contains("失败") || message.Contains("失效") || message.Contains("未完成") || message.Contains("502");
            history.Append(visible,problem); RefreshState();
        }
    }
}
