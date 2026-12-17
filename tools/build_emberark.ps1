param(
    [string]$NativeDir = $env:HS_MESSAGE_NATIVE_DIR,
    [string]$OutputRoot = 'dist-emberark',
    [string]$ConfigPath = '',
    [string]$GameManagedDir = ''
)

$ErrorActionPreference = 'Stop'
$taskRoot = Split-Path $PSScriptRoot -Parent
Set-Location $taskRoot
$taskPython = Join-Path $taskRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath 'cards.json')) {
    & $taskPython tools/fetch_cards.py
    if ($LASTEXITCODE -ne 0) { throw 'Card metadata download failed' }
}
if ($NativeDir) { foreach ($taskFile in @('csystem.dll','hs.dll','interception.dll','inject-util.exe')) {
    if (-not (Test-Path -LiteralPath (Join-Path $NativeDir $taskFile))) {
        throw "Provide -NativeDir with the locally installed input dependency: $taskFile"
    }
} }
if ($ConfigPath -and -not (Test-Path -LiteralPath $ConfigPath)) { throw 'ConfigPath does not exist' }
$taskOutputRoot = [IO.Path]::GetFullPath((Join-Path $taskRoot $OutputRoot))
$taskOutput = Join-Path $taskOutputRoot 'EmberArk'
& (Join-Path $PSScriptRoot 'build_ui_reader.ps1') -GameManagedDir $GameManagedDir -UseInstalledGameReferences:([bool]$GameManagedDir)
if ($LASTEXITCODE -ne 0) { throw 'Native component build failed' }
if ($taskOutput -eq (Join-Path $taskRoot 'dist\HSLegendArriver')) { throw 'Choose a separate output directory' }
& $taskPython -m PyInstaller --noconfirm --distpath $taskOutputRoot EmberArk.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed: $LASTEXITCODE" }
foreach ($taskFile in @('cards.json','LICENSE','THIRD_PARTY_NOTICES.md','README.md')) {
    Copy-Item -LiteralPath $taskFile -Destination (Join-Path $taskOutput $taskFile) -Force
}
Copy-Item -LiteralPath 'assets' -Destination $taskOutput -Recurse -Force
$taskUiOutput=Join-Path $taskOutput 'ui'
New-Item -ItemType Directory -Path $taskUiOutput -Force | Out-Null
foreach ($taskFile in @('EmberArk.InputBridge.v5.dll','EmberArk.SessionTools.v30.dll','EmberArk.UiRead.v060.dll')) {
    Copy-Item -LiteralPath (Join-Path 'ui' $taskFile) -Destination $taskUiOutput -Force
}
$taskNativeOutput = Join-Path $taskOutput 'native'
New-Item -ItemType Directory -Path $taskNativeOutput -Force | Out-Null
if ($NativeDir) { foreach ($taskFile in @('csystem.dll','hs.dll','interception.dll','inject-util.exe')) {
    Copy-Item -LiteralPath (Join-Path $NativeDir $taskFile) -Destination (Join-Path $taskNativeOutput $taskFile) -Force
} }
if ($ConfigPath) {
    $taskConfig = Get-Content -LiteralPath $ConfigPath -Raw -Encoding UTF8 | ConvertFrom-Json
    $taskConfig | Add-Member -MemberType NoteProperty -Name message_native_dir -Value 'native' -Force
    $taskConfigJson = $taskConfig | ConvertTo-Json -Depth 8
    [IO.File]::WriteAllText((Join-Path $taskOutput 'ui_config.json'),$taskConfigJson,[Text.UTF8Encoding]::new($false))
}
Write-Output "Local desktop build: $(Join-Path $taskOutput 'EmberArk.exe')"
Write-Output 'This local build includes private configuration and external native dependencies when supplied; do not publish it as the source release.'
