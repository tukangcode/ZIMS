using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;
using System.Web.Script.Serialization;
using Map = System.Collections.Generic.Dictionary<string,object>;

internal sealed class ControlPanel : Form
{
    readonly string root, log;
    readonly string[] args, ids = {"lilith","luna","terra"};
    readonly EventWaitHandle signal;
    readonly System.Windows.Forms.Timer timer = new System.Windows.Forms.Timer();
    readonly Label state, stats, hint, note;
    readonly Button open, quit, logs;
    readonly Button[] actions = new Button[3];
    readonly Label[] lamps = new Label[3];
    readonly bool[] live = new bool[3];
    readonly ComboBox language = new ComboBox();
    readonly object logLock = new object();
    Process child;
    volatile string url;
    bool busy, ready, closing, autoOpen;
    DateTime started;
    int lang;
    internal Func<string,bool> Ask;
    string T(string row) { return row.Split('|')[lang]; }
    string StartText { get { return T("Start|Jalankan|Iniciar|启动|Запустить"); } }
    string StopText { get { return T("Stop|Hentikan|Detener|停止|Остановить"); } }
    string Confirm { get { return T("Stop ZIMS and all servers? Active jobs will be interrupted.|Hentikan ZIMS dan semua server? Proses yang berjalan akan terputus.|¿Cerrar ZIMS y todos los servidores? Se interrumpirán las tareas activas.|停止 ZIMS 及所有服务器？正在进行的任务将中断。|Завершить ZIMS и все серверы? Активные задачи будут прерваны."); } }
    Control Add(Control c,int x,int y,int w,int h)
    {
        c.SetBounds(x,y,w,h); Controls.Add(c); return c;
    }
    Label Line(string text,int x,int y,int w,int size)
    {
        return (Label)Add(new Label { Text=text, ForeColor=Color.WhiteSmoke,
            Font=new Font("Segoe UI",size,size>12?FontStyle.Bold:FontStyle.Regular),
            TextAlign=ContentAlignment.MiddleLeft,AutoEllipsis=true },x,y,w,34);
    }
    Button Btn(int x,int y,int w,Color color,Action fn)
    {
        Button b=(Button)Add(new Button { FlatStyle=FlatStyle.Flat,BackColor=color,
            ForeColor=Color.White,Cursor=Cursors.Hand,UseMnemonic=false },x,y,w,39);
        b.FlatAppearance.BorderSize=0;
        b.Click+=delegate { fn(); };
        return b;
    }
    public ControlPanel(string dir,string path,string[] argv,EventWaitHandle focus)
    {
        Ask=message => MessageBox.Show(this,message,Text,MessageBoxButtons.YesNo,
            MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)==DialogResult.Yes;
        root=dir; log=path; args=argv; signal=focus;
        Text="ZIMS  |  ZIM Maker Studio";
        Font=new Font("Segoe UI",10); BackColor=Color.FromArgb(22,21,42);
        ClientSize=new Size(594,452); FormBorderStyle=FormBorderStyle.FixedSingle;
        MaximizeBox=false; StartPosition=FormStartPosition.CenterScreen;
        Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        AutoScaleMode=AutoScaleMode.Dpi;
        Line("ZIMS   /   Control Hub",24,17,360,16);
        Add(language,411,21,157,30);
        language.DropDownStyle=ComboBoxStyle.DropDownList;
        language.Items.AddRange(new object[]{"English","Indonesia","Español","简体中文","Русский"});
        state=Line("",25,62,540,11);
        stats=Line("",25,96,545,11);
        stats.ForeColor=Color.LightSteelBlue;
        Color slate=Color.FromArgb(59,55,92);
        for(int i=0;i<3;i++)
        {
            int n=i,y=147+49*i;
            Line(new[]{"Lilith","Luna","Terra · Kiwix"}[i],26,y,169,11);
            lamps[i]=Line("",210,y,185,10);
            actions[i]=Btn(411,y,157,slate,delegate { ChangeService(n); });
        }
        note=Line("",25,292,545,10);
        note.ForeColor=Color.FromArgb(255,202,132);
        open=Btn(25,342,173,Color.FromArgb(101,77,191),delegate {
            if(child==null) Launch();
            else if(ready) Browse();
        });
        logs=Btn(208,342,120,slate,delegate { Process.Start("explorer.exe",Launcher.QuoteArg(Path.GetDirectoryName(log))); });
        quit=Btn(338,342,230,Color.FromArgb(184,43,68),Close);
        hint=Line("",25,397,552,9);
        hint.ForeColor=Color.LightSteelBlue;
        language.SelectedIndexChanged+=delegate {
            lang=language.SelectedIndex;
            try { File.WriteAllText(Path.Combine(root,"logs","panel-lang.txt"),lang.ToString()); } catch(IOException) {}
            Render();
        };
        int saved=0;
        string file=Path.Combine(root,"logs","panel-lang.txt");
        if(File.Exists(file)) int.TryParse(File.ReadAllText(file),out saved);
        language.SelectedIndex=saved>=0 && saved<5?saved:0;
        Shown+=delegate { Launch(); timer.Start(); };
        timer.Interval=1500;
        timer.Tick+=delegate {
            if(signal.WaitOne(0)) { WindowState=FormWindowState.Normal; Show(); Activate(); }
            Poll();
        };
        FormClosing+=OnClosing;
        FormClosed+=delegate { timer.Dispose(); if(child!=null)child.Dispose(); };
    }
    void Render()
    {
        open.Text=child==null?StartText+" ZIMS":T("Open Hub|Buka Hub|Abrir panel|打开控制台|Открыть панель");
        logs.Text=T("Logs|Log|Registros|日志|Журналы");
        quit.Text=T("Stop all & exit|Hentikan semua & keluar|Detener todo y salir|全部停止并退出|Остановить всё и выйти");
        hint.Text=T("Closing the browser leaves ZIMS running. Use the red button to exit.|Menutup browser tidak menghentikan ZIMS. Gunakan tombol merah untuk keluar.|Cerrar el navegador no detiene ZIMS. Usa el botón rojo para salir.|关闭浏览器不会停止 ZIMS。请点击红色按钮退出。|Закрытие браузера не остановит ZIMS. Для выхода нажмите красную кнопку.");
        open.Enabled=!closing && (child==null || ready);
        quit.Enabled=!closing;
        state.Text=closing?T("Stopping…|Menghentikan…|Deteniendo…|正在停止…|Остановка…"):
          ready?"●  "+url:child==null?T("Stopped|Berhenti|Detenido|已停止|Остановлено"):
          T("Connecting…|Menghubungkan…|Conectando…|正在连接…|Подключение…");
        state.ForeColor=ready?Color.Aquamarine:Color.Khaki;
        if(!ready) stats.Text="CPU   —          RAM   —          Disk   —";
        for(int i=0;i<3;i++)
        {
            actions[i].Enabled=ready && !busy && !closing;
            actions[i].Text=live[i]?StopText:StartText;
            lamps[i].Text=!ready?"—":live[i]?T("Running|Aktif|En ejecución|运行中|Работает"):T("Stopped|Berhenti|Detenido|已停止|Остановлено");
            lamps[i].ForeColor=live[i]?Color.Aquamarine:Color.LightSteelBlue;
        }
    }
    void Log(string line)
    {
        lock(logLock) try { File.AppendAllText(log,line+Environment.NewLine,Encoding.UTF8); } catch(IOException) {}
    }
    void Launch()
    {
        if(child!=null)return;
        url=null; note.Text=""; ready=false; started=DateTime.UtcNow;
        autoOpen=Array.IndexOf(args,"--no-browser")<0;
        var psi=new ProcessStartInfo(Path.Combine(root,"runtime","python.exe"),
            "-B -X utf8 zmk_main.py hub --no-browser") {
            WorkingDirectory=root, UseShellExecute=false, CreateNoWindow=true,
            RedirectStandardOutput=true,RedirectStandardError=true,
            StandardOutputEncoding=Encoding.UTF8,StandardErrorEncoding=Encoding.UTF8
        };
        foreach(string a in args) if(a!="--no-browser") psi.Arguments+=" "+Launcher.QuoteArg(a);
        psi.EnvironmentVariables["PYTHONIOENCODING"]="utf-8";
        var proc=new Process { StartInfo=psi };
        proc.OutputDataReceived+=delegate(object s,DataReceivedEventArgs e){
            if(e.Data==null)return;
            Log(e.Data);
            var m=Regex.Match(e.Data,@"^ZIM Maker Kit Hub v[0-9.]+ running on http://(?:127\.0\.0\.1|localhost):(\d+)/$");
            if(m.Success && proc==child) url="http://127.0.0.1:"+m.Groups[1].Value+"/";
        };
        proc.ErrorDataReceived+=delegate(object s,DataReceivedEventArgs e){if(e.Data!=null)Log(e.Data);};
        child=proc;
        Log(DateTime.Now.ToString("s")+"  Starting ZIMS");
        try { proc.Start(); proc.BeginOutputReadLine(); proc.BeginErrorReadLine(); }
        catch(Exception ex) { note.Text=ex.Message; if(!IsRunning(proc)){child=null;proc.Dispose();} }
        Render();
    }
    static bool IsRunning(Process proc)
    {
        try {return proc!=null && !proc.HasExited;} catch(InvalidOperationException){return false;}
    }
    void Browse()
    {
        try {Process.Start(new ProcessStartInfo(url){UseShellExecute=true});}
        catch(Exception ex){ note.Text=ex.Message; }
    }
    Map Request(string route,string body)
    {
        var req=(HttpWebRequest)WebRequest.Create(url+"api/hub/"+route);
        req.Proxy=null; req.AllowAutoRedirect=false; req.KeepAlive=false;
        req.Timeout=req.ReadWriteTimeout=body==null?3500:40000;
        if(body!=null)
        {
            req.Method="POST";req.ContentType="application/json";req.Headers["X-ZMK-Requested-With"]="1";
            byte[] data=Encoding.UTF8.GetBytes(body);req.ContentLength=data.Length;
            using(var stream=req.GetRequestStream())stream.Write(data,0,data.Length);
        }
        using(var response=req.GetResponse())
        using(var reader=new StreamReader(response.GetResponseStream()))
            return new JavaScriptSerializer().Deserialize<Map>(reader.ReadToEnd());
    }
    Map Health()
    {
        var h=Request("health",null);
        if(!IsRunning(child) || Convert.ToInt32(h["pid"])!=child.Id)throw new IOException("Hub PID mismatch");
        return h;
    }
    void Run(Func<Map> work,Action<Map> success,bool command)
    {
        if(command)busy=true;
        Render();
        ThreadPool.QueueUserWorkItem(delegate {
            Map result=null; Exception error=null;
            try {result=work();} catch(Exception ex){error=ex;}
            try {BeginInvoke((Action)delegate {
                if(command)busy=false; else polling=false;
                if(error!=null) {
                    if(!command) ready=false;
                    if(command || (DateTime.UtcNow-started).TotalSeconds>8)note.Text=error.Message;
                    if(command)closing=false;
                } else success(result);
                Render();
            });} catch(InvalidOperationException){}
        });
    }
    bool polling;
    void Poll()
    {
        if(child==null || busy || polling)return;
        if(child.HasExited)
        {
            int code=child.ExitCode;
            child.Dispose(); child=null; ready=false;
            if(code==0 || closing){Close();return;}
            note.Text="ZIMS • "+code+"   /   logs\\hub_launch.log";Render();return;
        }
        if(url==null || closing)return;
        polling=true;
        Run(Health,delegate(Map h){
            if(closing)return;
            if(!ready)note.Text="";
            ready=true;
            var services=(Map)h["services"];
            for(int i=0;i<3;i++)live[i]=(bool)services[ids[i]];
            stats.Text=String.Format("CPU  {0}%       RAM  {1}%       {2}  {3} GiB",h["cpu"],h["memory"],T("Free disk|Disk kosong|Disco libre|磁盘可用|Свободно"),h["free"]);
            if(autoOpen){autoOpen=false;Browse();}
        },false);
    }
    void ChangeService(int i)
    {
        if(busy || !ready)return;
        string action=live[i]?"stop":"start";
        if(live[i] && !Ask(StopText+" "+ids[i]+"?"))return;
        note.Text=actions[i].Text+" "+ids[i]+"…";
        Run(delegate {Health();return Request("service/"+action,"{\"id\":\""+ids[i]+"\"}");},
            delegate(Map r){note.Text=(bool)r["ok"]?"":Convert.ToString(r["error"]);Poll();},true);
    }
    void OnClosing(object sender,FormClosingEventArgs e)
    {
        if(!IsRunning(child))return;
        e.Cancel=true;
        if(closing)return;
        if(!Ask(Confirm) || !IsRunning(child))return;
        closing=true;
        Run(delegate {
            for(int i=0;i<60 && url==null && IsRunning(child);i++)Thread.Sleep(100);
            if(IsRunning(child)){Health();Request("shutdown","{\"stop_services\":true}");}
            if(!child.WaitForExit(20000))throw new IOException("Shutdown timeout");
            return null;
        },delegate(Map unused){Close();},true);
    }
}
