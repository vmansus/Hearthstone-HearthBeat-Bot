param([string]$Output='ui', [string]$GameManagedDir='C:/Program Files (x86)/Hearthstone/Hearthstone_Data/Managed')
$ErrorActionPreference='Stop'
$taskRoot=Split-Path $PSScriptRoot -Parent
Push-Location $taskRoot
try {
    & dotnet build src/native_ui/EmberArk.UiRead.csproj -c Release -o $Output --nologo
    if ($LASTEXITCODE -ne 0) {throw 'Read-only UI query library build failed'}
    & dotnet build src/native_ui/EmberArk.SessionTools.csproj -c Release -o $Output --nologo
    if ($LASTEXITCODE -ne 0) {throw 'Session setup library build failed'}
    if (Test-Path -LiteralPath (Join-Path $GameManagedDir 'Assembly-CSharp.dll')) {
        & dotnet build src/native_ui/EmberArk.InputBridge.csproj -c Release -o $Output --nologo "-p:GameManagedDir=$GameManagedDir"
        if ($LASTEXITCODE -ne 0) {throw 'Isolated input library build failed'}
    } else {throw 'Provide -GameManagedDir pointing to the installed client Managed directory; InputBridge cannot be built without it.'}
} finally {Pop-Location}
