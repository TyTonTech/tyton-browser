<#
.SYNOPSIS
    Checks that a video's frames are shown in the right order.

.DESCRIPTION
    Plays a clip from a tiny website on this computer and compares each frame shown with what
    ffmpeg decodes. Reports frames that went backwards, dropped frames and the decoder used.
    Uses a throwaway data folder, never the real profile, and only closes what it started.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File tools\check-video.ps1 -Clip movie.mkv
#>
param(
    [Parameter(Mandatory)][string]$Clip,
    [string]$Exe,
    # Set for Chrome, which takes its data folder and settings on the command line.
    [switch]$Chrome,
    # Extra settings for the engine, to try something out without building.
    [string]$EngineArguments = '',
    [string]$Ffmpeg = 'ffmpeg',
    [int]$Seconds = 25,
    [int]$Port = 9233
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'devtools.ps1')
if (-not $Exe) { $Exe = Join-Path $PSScriptRoot '..\target\release\tyton-browser.exe' }
$Exe = (Resolve-Path $Exe).Path
$Clip = (Resolve-Path $Clip).Path
$data = Join-Path $env:TEMP ('pb-video-check-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Path $data | Out-Null

Add-Type -TypeDefinition @'
using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;

// Serves the page, the clip (with ranges, like a media server) and the reference frames.
public class ClipSite {
    readonly TcpListener listener = new TcpListener(IPAddress.Loopback, 0);
    readonly string page, clip, frames;
    public readonly string Address;

    public ClipSite(string page, string clip, string frames) {
        this.page = page; this.clip = clip; this.frames = frames;
        listener.Start();
        Address = "http://127.0.0.1:" + ((IPEndPoint)listener.LocalEndpoint).Port + "/";
        Run(delegate { while (true) { TcpClient client = listener.AcceptTcpClient(); Run(delegate { Serve(client); }); } });
    }

    public void Stop() { listener.Stop(); }

    static void Run(ThreadStart work) {
        Thread thread = new Thread(delegate() { try { work(); } catch { } });
        thread.IsBackground = true;
        thread.Start();
    }

    void Serve(TcpClient client) {
        using (client)
        using (NetworkStream stream = client.GetStream()) {
            StreamReader reader = new StreamReader(stream, Encoding.ASCII);
            string request = reader.ReadLine();
            if (string.IsNullOrEmpty(request)) return;
            string range = null;
            for (string line = reader.ReadLine(); !string.IsNullOrEmpty(line); line = reader.ReadLine())
                if (line.StartsWith("Range: bytes=", StringComparison.OrdinalIgnoreCase)) range = line.Substring(13).Trim();
            string path = request.Split(' ')[1].Split('?')[0];
            string file = path == "/" ? page : path == "/clip" ? clip : path == "/frames" ? frames : null;
            if (file == null) { Send(stream, "HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"); return; }
            string type = path == "/" ? "text/html; charset=utf-8" : path == "/clip" ? "video/x-matroska" : "application/octet-stream";
            using (FileStream source = new FileStream(file, FileMode.Open, FileAccess.Read, FileShare.ReadWrite)) {
                long first = 0, last = source.Length - 1;
                if (range != null) {
                    string[] ends = range.Split('-');
                    first = long.Parse(ends[0]);
                    if (ends[1].Length > 0) last = Math.Min(last, long.Parse(ends[1]));
                }
                Send(stream, (range == null ? "HTTP/1.1 200 OK" : "HTTP/1.1 206 Partial Content\r\nContent-Range: bytes " + first + "-" + last + "/" + source.Length) +
                    "\r\nAccept-Ranges: bytes\r\nContent-Type: " + type + "\r\nContent-Length: " + (last - first + 1) + "\r\nConnection: close\r\n\r\n");
                source.Position = first;
                byte[] buffer = new byte[65536];
                for (long left = last - first + 1; left > 0; ) {
                    int read = source.Read(buffer, 0, (int)Math.Min(left, buffer.Length));
                    if (read == 0) return;
                    stream.Write(buffer, 0, read);
                    left -= read;
                }
            }
        }
    }

    static void Send(Stream stream, string text) {
        byte[] bytes = Encoding.ASCII.GetBytes(text);
        stream.Write(bytes, 0, bytes.Length);
    }
}
'@

# What the engine says about its decoder. It repeats this for videos that are already playing.
function Get-Decoder([string]$Socket) {
    $ws = New-Object System.Net.WebSockets.ClientWebSocket
    $cts = New-Object System.Threading.CancellationTokenSource
    $cts.CancelAfter(4000)
    $found = @{}
    try {
        $ws.ConnectAsync([Uri]$Socket, $cts.Token).GetAwaiter().GetResult()
        $bytes = [Text.Encoding]::UTF8.GetBytes('{"id":1,"method":"Media.enable"}')
        $ws.SendAsync([ArraySegment[byte]]::new($bytes), [Net.WebSockets.WebSocketMessageType]::Text, $true, $cts.Token).GetAwaiter().GetResult()
        $buffer = New-Object byte[] 65536
        while ($true) {
            $message = New-Object System.IO.MemoryStream
            do {
                $received = $ws.ReceiveAsync([ArraySegment[byte]]::new($buffer), $cts.Token).GetAwaiter().GetResult()
                $message.Write($buffer, 0, $received.Count)
            } while (-not $received.EndOfMessage)
            $reply = [Text.Encoding]::UTF8.GetString($message.ToArray()) | ConvertFrom-Json
            if ($reply.method -eq 'Media.playerPropertiesChanged') {
                foreach ($property in $reply.params.properties) {
                    if ($property.name -match 'VideoDecoder|VideoTracks') { $found[$property.name] = $property.value }
                }
            }
        }
    } catch { } finally { $ws.Dispose(); $cts.Dispose() }
    $found
}

$frames = Join-Path $data 'frames.gray'
& $Ffmpeg -v error -y -i $Clip -map 0:v:0 -vf 'scale=64:36:flags=area,format=gray' -fps_mode passthrough -f rawvideo $frames
if ($LASTEXITCODE -ne 0) { throw 'ffmpeg could not decode the clip.' }
$site = New-Object ClipSite (Join-Path $PSScriptRoot 'check-video.html'), $Clip, $frames
$url = "$($site.Address)?seconds=$Seconds"
$engine = "--remote-debugging-port=$Port $EngineArguments".Trim()
$app = $null
try {
    if ($Chrome) {
        $app = Start-Process $Exe "--user-data-dir=`"$data\Chrome`" --no-first-run --no-default-browser-check $engine $url" -PassThru
    } else {
        $env:TYTON_BROWSER_DATA = $data
        $env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS = $engine
        $app = Start-Process $Exe $url -PassThru
    }
    $page = Wait-For { Get-Targets $false | Where-Object { $_.url.StartsWith($site.Address) } | Select-Object -First 1 } 30 'the page'
    Start-Sleep -Seconds 5
    $decoder = Get-Decoder $page.webSocketDebuggerUrl
    $json = Wait-For { Invoke-Js $page 'window.result ? JSON.stringify(window.result) : null' } ($Seconds + 60) 'the result'
    $result = $json | ConvertFrom-Json
    $result | Add-Member decoder $decoder
    $result | ConvertTo-Json -Depth 5
    if ($result.error -or -not $result.shown -or $result.steppedBack -or $result.timeWentBack) { 'FAIL'; exit 1 }
    'PASS'
} finally {
    $site.Stop()
    Remove-Item Env:TYTON_BROWSER_DATA, Env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS -ErrorAction SilentlyContinue
    if ($app) {
        [void]$app.CloseMainWindow()
        if (-not $app.WaitForExit(10000)) { Stop-Process -Id $app.Id -Force }
        Start-Sleep -Seconds 2
    }
    Remove-Item $data -Recurse -Force -ErrorAction SilentlyContinue
}
