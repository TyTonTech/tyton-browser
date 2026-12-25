# Shared by the check scripts: talks to a running browser through its DevTools port.
# Dot-source this from a script that sets $Port.

function Wait-For([scriptblock]$Condition, [int]$Seconds, [string]$What) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $value = & $Condition
            if ($value) { return $value }
        } catch { }
        Start-Sleep -Milliseconds 500
    }
    throw "Timed out after $Seconds s waiting for $What."
}

# The browser's open pages, or its toolbar.
function Get-Targets([bool]$Toolbar) {
    # The parentheses make Windows PowerShell 5.1 pass the targets on one by one.
    (Invoke-RestMethod -Uri "http://127.0.0.1:$Port/json/list" -TimeoutSec 5) |
        Where-Object { $_.type -eq 'page' -and $_.url.StartsWith('https://browser.localhost/') -eq $Toolbar }
}

function Get-Target([bool]$Toolbar) {
    Get-Targets $Toolbar | Select-Object -First 1
}

# Sends one DevTools command and returns its result.
function Invoke-Cdp([string]$Socket, [string]$Method, [hashtable]$Params = @{}) {
    $ws = New-Object System.Net.WebSockets.ClientWebSocket
    $cts = New-Object System.Threading.CancellationTokenSource
    $cts.CancelAfter(30000)
    try {
        $ws.ConnectAsync([Uri]$Socket, $cts.Token).GetAwaiter().GetResult()
        $request = @{ id = 1; method = $Method; params = $Params } | ConvertTo-Json -Depth 10 -Compress
        $bytes = [Text.Encoding]::UTF8.GetBytes($request)
        $ws.SendAsync([ArraySegment[byte]]::new($bytes), [Net.WebSockets.WebSocketMessageType]::Text, $true, $cts.Token).GetAwaiter().GetResult()
        $buffer = New-Object byte[] 65536
        while ($true) {
            $message = New-Object System.IO.MemoryStream
            do {
                $received = $ws.ReceiveAsync([ArraySegment[byte]]::new($buffer), $cts.Token).GetAwaiter().GetResult()
                $message.Write($buffer, 0, $received.Count)
            } while (-not $received.EndOfMessage)
            $reply = [Text.Encoding]::UTF8.GetString($message.ToArray()) | ConvertFrom-Json
            if ($reply.id -eq 1) {
                if ($reply.error) { throw "DevTools refused ${Method}: $($reply.error.message)" }
                return $reply.result
            }
        }
    } finally {
        if ($ws.State -eq [Net.WebSockets.WebSocketState]::Open) {
            $ws.CloseAsync([Net.WebSockets.WebSocketCloseStatus]::NormalClosure, '', [Threading.CancellationToken]::None).GetAwaiter().GetResult()
        }
        $ws.Dispose()
        $cts.Dispose()
    }
}

function Invoke-Js($Target, [string]$Expression) {
    $result = Invoke-Cdp $Target.webSocketDebuggerUrl 'Runtime.evaluate' @{
        expression = $Expression; returnByValue = $true; awaitPromise = $true
    }
    if ($result.exceptionDetails) { throw "Script failed: $($result.exceptionDetails.text)" }
    $result.result.value
}
