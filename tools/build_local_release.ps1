param(
[string]$GameManagedDir = '',
    [string]$ComponentsDir = '',
    [string]$ModelsDir = '',
    [string]$LocalAiPython = '',
    [string]$RuntimeBundle = '',
    [string]$Name = 'HearthBeat-Bot',
    [switch]$UseExistingEnvironment
)
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -eq 'true' -and ($LocalAiPython -or $RuntimeBundle -or $ComponentsDir -or $ModelsDir -or $GameManagedDir -or $UseExistingEnvironment)) {
    throw 'Official CI builds must provision fresh dependencies/models and compile project components from source contracts.'
}
$taskRoot = Split-Path $PSScriptRoot -Parent
Set-Location $taskRoot
$taskPython = Join-Path $taskRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $taskPython)) {
    & py -3.12 -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Install Python 3.12, then retry.' }
}
if (-not $UseExistingEnvironment) {
    & $taskPython -m pip install -r requirements-dev.txt
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
}
& $taskPython -m pip check
if ($LASTEXITCODE -ne 0) { throw 'Dependency validation failed.' }
if (-not (Test-Path -LiteralPath 'cards.json')) {
    & $taskPython tools/fetch_cards.py
    if ($LASTEXITCODE -ne 0) { throw 'Card metadata setup failed.' }
}
& $taskPython -X utf8 -m unittest discover -s tests
if ($LASTEXITCODE -ne 0) { throw 'Tests failed; release was not built.' }
& $taskPython tools/audit_publication.py
if ($LASTEXITCODE -ne 0) { throw 'Source privacy audit failed.' }
$taskVersion = (& $taskPython -c 'from src.app_identity import PRODUCT_VERSION;print(PRODUCT_VERSION)').Trim()
$taskBuild = Join-Path $taskRoot 'build-local-release'
$taskOutput = Join-Path $taskRoot ('local-releases\' + $taskVersion)
New-Item -ItemType Directory -Path $taskBuild,$taskOutput -Force | Out-Null
if (-not $ComponentsDir) {
    $ComponentsDir = Join-Path $taskBuild 'components'
    & ./tools/build_ui_reader.ps1 -Output $ComponentsDir -GameManagedDir $GameManagedDir -UseInstalledGameReferences:([bool]$GameManagedDir)
    if ($LASTEXITCODE -ne 0) { throw 'Native component compilation failed.' }
} else {
    & $taskPython tools/verify_components.py $ComponentsDir
    if ($LASTEXITCODE -ne 0) { throw 'Provided native components do not match the current source.' }
}
& $taskPython tools/verify_components.py $ComponentsDir --write-manifest
if ($LASTEXITCODE -ne 0) { throw 'Native component manifest failed.' }
& $taskPython tools/verify_reference_contracts.py (Join-Path $ComponentsDir 'EmberArk.InputBridge.v5.dll')
if ($LASTEXITCODE -ne 0) { throw 'Native ABI compatibility gate failed.' }
if (-not $ModelsDir) { $ModelsDir = Join-Path $taskBuild 'ocr-models' }
if (-not (Test-Path -LiteralPath (Join-Path $ModelsDir 'rec_ch_ppocrv4\inference.pdmodel'))) {
    & $taskPython tools/prepare_ocr_models.py $ModelsDir
    if ($LASTEXITCODE -ne 0) { throw 'OCR model setup failed.' }
}
$taskDesktop = Join-Path $taskBuild 'desktop'
if ($RuntimeBundle) {
    & $taskPython tools/build_runtime_from_bundle.py --base $RuntimeBundle --output (Join-Path $taskDesktop 'EmberArk')
} else {
    & $taskPython -m PyInstaller --noconfirm --distpath $taskDesktop --workpath (Join-Path $taskBuild 'pyinstaller-desktop') EmberArk.spec
}
if ($LASTEXITCODE -ne 0) { throw 'Desktop runtime build failed.' }
$aiTarget = Join-Path $taskDesktop 'EmberArk/_internal/local_ai'
if ($env:GITHUB_ACTIONS -eq 'true') {
    & $taskPython tools/provision_ai.py $aiTarget
    if ($LASTEXITCODE -ne 0) { throw 'Pinned local AI build failed.' }
} elseif ($LocalAiPython) {
    & $LocalAiPython tools/prepare_local_ai.py $aiTarget
    if ($LASTEXITCODE -ne 0) { throw 'Local AI bundle failed verification.' }
}
$taskEntryOutput = Join-Path $taskDesktop 'EmberArk/entry'
$taskSavedEpoch = $env:SOURCE_DATE_EPOCH
try {
    $env:SOURCE_DATE_EPOCH = '1711929600'
    & $taskPython -m PyInstaller --noconfirm --distpath $taskEntryOutput --workpath (Join-Path $taskBuild 'pyinstaller-entry') HearthBeat.Entry.spec
    if ($LASTEXITCODE -ne 0) { throw 'Fixed launcher build failed.' }
} finally { $env:SOURCE_DATE_EPOCH = $taskSavedEpoch }
$taskPayload = Join-Path $taskBuild 'payload'
& $taskPython tools/package_payload.py --app (Join-Path $taskDesktop 'EmberArk') --components $ComponentsDir --models $ModelsDir --output $taskPayload --version $taskVersion
if ($LASTEXITCODE -ne 0) { throw 'Clean payload creation failed.' }
& $taskPython tools/build_update_index.py (Join-Path $taskPayload 'payload.zip') (Join-Path $taskPayload 'payload-info.json') $taskOutput
if ($LASTEXITCODE -ne 0) { throw 'Incremental update index creation failed.' }
$env:EMBERARK_PAYLOAD_DIR = $taskPayload
$env:EMBERARK_RELEASE_NAME = $Name + '-' + $taskVersion
& $taskPython -m PyInstaller --noconfirm --distpath $taskOutput --workpath (Join-Path $taskBuild 'pyinstaller-onefile') EmberArk.OneFile.spec
if ($LASTEXITCODE -ne 0) { throw 'Single EXE build failed.' }
& $taskPython tools/audit_publication.py --payload (Join-Path $taskPayload 'payload.zip') --exe (Join-Path $taskOutput ($Name + '-' + $taskVersion + '.exe')) --output (Join-Path $taskBuild 'publication-audit.json')
if ($LASTEXITCODE -ne 0) { throw 'Release privacy audit failed; no public publication is permitted.' }
$taskVerifier = Join-Path $taskRoot 'tools\verify_single_exe.py'
$taskCandidate = Join-Path $taskOutput ($Name + '-' + $taskVersion + '.exe')
$taskVerifyOutput = Join-Path $taskBuild 'verification'
if ([Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    & $taskPython $taskVerifier --exe $taskCandidate --output $taskVerifyOutput --version $taskVersion
    if ($LASTEXITCODE -ne 0) { throw 'Single EXE verification failed; see build-local-release/verification/verification.json.' }
} else {
    $taskVerifyArgs = @('"'+$taskVerifier+'"','--exe','"'+$taskCandidate+'"','--output','"'+$taskVerifyOutput+'"','--version',$taskVersion)
    $taskVerification = Start-Process -FilePath $taskPython -ArgumentList $taskVerifyArgs -Verb RunAs -WindowStyle Hidden -Wait -PassThru
    if ($taskVerification.ExitCode -ne 0) { throw 'Single EXE verification failed or was cancelled.' }
}
& $taskPython tools/export_source.py (Join-Path $taskOutput ($Name + '-' + $taskVersion + '-source.zip'))
if ($LASTEXITCODE -ne 0) { throw 'Source export failed.' }
& $taskPython tools/finish_local_release.py $taskOutput --name $Name --version $taskVersion --verification (Join-Path $taskVerifyOutput 'verification.json')
if ($LASTEXITCODE -ne 0) { throw 'Release finalization failed.' }
Write-Output ('LOCAL RELEASE: ' + (Join-Path $taskOutput ($Name + '-' + $taskVersion + '.exe')))
Write-Output 'No files were uploaded to GitHub. End users need only the EXE.'
