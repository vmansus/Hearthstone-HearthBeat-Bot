param([string]$Output='ui', [string]$GameManagedDir='', [switch]$UseInstalledGameReferences)
$ErrorActionPreference='Stop'
$taskRoot=Split-Path $PSScriptRoot -Parent
Push-Location $taskRoot
try {
    & dotnet build src/native_ui/EmberArk.UiRead.csproj -c Release -o $Output --nologo
    if ($LASTEXITCODE -ne 0) {throw 'Read-only UI query library build failed'}
    & dotnet build src/native_ui/EmberArk.SessionTools.csproj -c Release -o $Output --nologo
    if ($LASTEXITCODE -ne 0) {throw 'Session setup library build failed'}
    if ($UseInstalledGameReferences) {
        if (-not $GameManagedDir -or -not (Test-Path -LiteralPath (Join-Path $GameManagedDir 'Assembly-CSharp.dll'))) {throw 'Provide -GameManagedDir to validate against installed references.'}
        & dotnet build src/native_ui/EmberArk.InputBridge.csproj -c Release -o $Output --nologo '-p:UseBuildContracts=false' "-p:GameManagedDir=$GameManagedDir"
        if ($LASTEXITCODE -ne 0) {throw 'Isolated input library build failed'}
    } else {
        & dotnet build src/native_ui/EmberArk.InputBridge.csproj -c Release -o $Output --nologo '-p:UseBuildContracts=true'
        if ($LASTEXITCODE -ne 0) {throw 'Isolated input reference-contract build failed'}
    }
} finally {Pop-Location}
