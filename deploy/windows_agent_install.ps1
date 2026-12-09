param(
    [Parameter(Mandatory = $true)]
    [string]$SourceAgent
)

$ErrorActionPreference = 'Stop'
$TaskName = 'Shengjian Windows Service Agent'
$InstallRoot = Join-Path $env:ProgramData 'Shengjian'
$AgentFile = Join-Path $InstallRoot 'windows_agent.py'
$TokenFile = Join-Path $InstallRoot 'agent.token'
$LogFile = Join-Path $InstallRoot 'agent.log'

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    $sourceTemp = Join-Path $env:TEMP 'shengjian-windows-agent.py'
    Copy-Item -LiteralPath $SourceAgent -Destination $sourceTemp -Force
    $arguments = @(
        '-NoProfile',
        '-ExecutionPolicy', 'Bypass',
        '-File', ('"{0}"' -f $PSCommandPath),
        '-SourceAgent', ('"{0}"' -f $sourceTemp)
    )
    $elevated = Start-Process -FilePath 'powershell.exe' -Verb RunAs -Wait -PassThru -ArgumentList $arguments
    exit $elevated.ExitCode
}

if (-not (Test-Path -LiteralPath $SourceAgent)) {
    throw "Agent source file not found: $SourceAgent"
}
$python = (Get-Command python.exe -ErrorAction Stop).Source
New-Item -ItemType Directory -Path $InstallRoot -Force | Out-Null
Copy-Item -LiteralPath $SourceAgent -Destination $AgentFile -Force

if (-not (Test-Path -LiteralPath $TokenFile)) {
    $token = ([Guid]::NewGuid().ToString('N') + [Guid]::NewGuid().ToString('N'))
    Set-Content -LiteralPath $TokenFile -Value $token -NoNewline -Encoding ascii
}
Set-Content -LiteralPath $LogFile -Value '' -Encoding utf8

$arguments = @(
    ('"{0}"' -f $AgentFile),
    '--host', '127.0.0.1',
    '--port', '8012',
    '--token-file', ('"{0}"' -f $TokenFile),
    '--log-file', ('"{0}"' -f $LogFile)
) -join ' '

$action = New-ScheduledTaskAction -Execute $python -Argument $arguments -WorkingDirectory $InstallRoot
$trigger = New-ScheduledTaskTrigger -AtStartup
$taskPrincipal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$task = New-ScheduledTask -Action $action -Trigger $trigger -Principal $taskPrincipal -Settings $settings -Description 'Shengjian local Windows service discovery and control agent'
Register-ScheduledTask -TaskName $TaskName -InputObject $task -Force | Out-Null
Start-ScheduledTask -TaskName $TaskName

Write-Output 'Windows Agent 已安装并启动。'
