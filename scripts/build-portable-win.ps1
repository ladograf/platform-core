<#
.SYNOPSIS
    Builds the isolated portable Python runtime for platform-core on Windows.

.DESCRIPTION
    Downloads the official Windows embeddable Python distribution and installs
    pip plus the base document-processing libraries into runtime\python.
    No system Python installation is required. Internet access is needed only
    for this build step; the built runtime runs locally and does not require a GPU.

.PARAMETER PythonVersion
    Official Python version to embed. Default: 3.14.11.

.PARAMETER Architecture
    Embeddable package architecture: amd64 (default), win32 or arm64.

.PARAMETER Force
    Rebuild runtime\python even if a working runtime already exists.

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\build-portable-win.ps1

.NOTES
    runtime\python is generated locally and ignored by Git.
#>
[CmdletBinding()]
param(
    [ValidatePattern('^3\.\d+\.\d+$')]
    [string]$PythonVersion = '3.14.11',

    [ValidateSet('amd64', 'win32', 'arm64')]
    [string]$Architecture = 'amd64',

    [switch]$Force
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$BaseLibs = @(
    'python-docx',
    'openpyxl',
    'pypdf',
    'python-pptx',
    'requests',
    'pydantic'
)
$ImportCheck = 'import docx, openpyxl, pypdf, pptx, requests, pydantic'

$ProjectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$RuntimeRoot = Join-Path $ProjectRoot 'runtime'
$RuntimeDir = Join-Path $RuntimeRoot 'python'
$PythonExe = Join-Path $RuntimeDir 'python.exe'
$StageDir = Join-Path $RuntimeRoot ('python.staging-' + [Guid]::NewGuid().ToString('N').Substring(0, 8))
$TempDir = Join-Path ([System.IO.Path]::GetTempPath()) ('platform-core-build-' + [Guid]::NewGuid().ToString('N'))
$ZipPath = Join-Path $TempDir "python-$PythonVersion-embed-$Architecture.zip"
$GetPipPath = Join-Path $TempDir 'get-pip.py'
$PythonUrl = "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-embed-$Architecture.zip"
$GetPipUrl = 'https://bootstrap.pypa.io/get-pip.py'

function Write-Step {
    param([Parameter(Mandatory = $true)][string]$Message)
    Write-Host "[platform-core] $Message"
}

function Invoke-Download {
    param(
        [Parameter(Mandatory = $true)][string]$Uri,
        [Parameter(Mandatory = $true)][string]$Destination
    )

    $lastMessage = ''
    for ($attempt = 1; $attempt -le 3; $attempt++) {
        try {
            Write-Step "Downloading $Uri (attempt $attempt of 3)"
            if (Test-Path -LiteralPath $Destination) {
                Remove-Item -LiteralPath $Destination -Force
            }
            Invoke-WebRequest -Uri $Uri -OutFile $Destination -UseBasicParsing -TimeoutSec 300
            $size = (Get-Item -LiteralPath $Destination).Length
            if ($size -le 0) {
                throw 'Downloaded file is empty.'
            }
            return
        }
        catch {
            $lastMessage = $_.Exception.Message
            if ($attempt -lt 3) {
                Start-Sleep -Seconds (2 * $attempt)
            }
        }
    }
    throw "Failed to download $Uri after 3 attempts: $lastMessage"
}

function Invoke-Native {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [Parameter(Mandatory = $true)][string[]]$Arguments
    )

    $oldErrorAction = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $FilePath @Arguments
        $code = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $oldErrorAction
    }

    if ($code -ne 0) {
        throw "Command failed with exit code ${code}: $FilePath"
    }
}

function Test-PortableRuntime {
    param([Parameter(Mandatory = $true)][string]$Python)

    if (-not (Test-Path -LiteralPath $Python)) {
        return $false
    }

    $oldErrorAction = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $Python -c $ImportCheck *> $null
        $code = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $oldErrorAction
    }
    return ($code -eq 0)
}

# Windows PowerShell 5.1 defaults to older TLS versions on some systems.
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
}
catch {
    # Newer PowerShell versions manage TLS automatically.
}

if ((Test-Path -LiteralPath $RuntimeDir) -and (-not $Force) -and (Test-PortableRuntime -Python $PythonExe)) {
    Write-Step "Portable Python runtime is already ready: $RuntimeDir"
    Write-Step 'Pass -Force to rebuild it.'
    exit 0
}

$exitCode = 0
try {
    if (-not (Test-Path -LiteralPath $RuntimeRoot)) {
        New-Item -ItemType Directory -Path $RuntimeRoot -Force | Out-Null
    }
    if (Test-Path -LiteralPath $StageDir) {
        Remove-Item -LiteralPath $StageDir -Recurse -Force
    }
    New-Item -ItemType Directory -Path $TempDir -Force | Out-Null
    New-Item -ItemType Directory -Path $StageDir -Force | Out-Null

    Invoke-Download -Uri $PythonUrl -Destination $ZipPath
    $archiveHash = (Get-FileHash -LiteralPath $ZipPath -Algorithm SHA256).Hash
    Write-Step "Archive SHA256: $archiveHash"

    Write-Step "Extracting embeddable Python $PythonVersion ($Architecture)..."
    Expand-Archive -LiteralPath $ZipPath -DestinationPath $StageDir -Force
    $stagePython = Join-Path $StageDir 'python.exe'
    if (-not (Test-Path -LiteralPath $stagePython)) {
        throw 'python.exe was not found in the downloaded embeddable archive.'
    }

    # Enable site-packages and site initialization inside the isolated runtime.
    $pthFiles = @(Get-ChildItem -LiteralPath $StageDir -Filter 'python*._pth' -File)
    if ($pthFiles.Count -ne 1) {
        throw 'Expected exactly one python*._pth file in the embeddable distribution.'
    }
    $pthFile = $pthFiles[0]
    $pthLines = New-Object System.Collections.Generic.List[string]
    foreach ($line in @(Get-Content -LiteralPath $pthFile.FullName)) {
        if ($line -match '^\s*import\s+site\s*$') { continue }
        if ($line -match '^\s*Lib[\\/]site-packages\s*$') { continue }
        if ($line -match '^\s*\.\.[\\/]\.\.\s*$') { continue }
        [void]$pthLines.Add($line)
    }
    # Корень проекта нужен для запуска "python -m core.app" из встроенного runtime.
    [void]$pthLines.Add('..\..')
    [void]$pthLines.Add('Lib\site-packages')
    [void]$pthLines.Add('import site')
    Set-Content -LiteralPath $pthFile.FullName -Value $pthLines.ToArray() -Encoding Ascii

    $sitePackages = Join-Path $StageDir 'Lib\site-packages'
    if (-not (Test-Path -LiteralPath $sitePackages)) {
        New-Item -ItemType Directory -Path $sitePackages -Force | Out-Null
    }

    Invoke-Download -Uri $GetPipUrl -Destination $GetPipPath
    Write-Step 'Installing pip into the portable runtime...'
    Invoke-Native -FilePath $stagePython -Arguments @($GetPipPath, '--no-warn-script-location')

    Write-Step ('Installing base libraries: ' + ($BaseLibs -join ', '))
    $pipArgs = @(
        '-m', 'pip', 'install',
        '--no-cache-dir',
        '--disable-pip-version-check',
        '--no-input',
        '--no-warn-script-location',
        '--only-binary=:all:',
        '--timeout', '60',
        '--retries', '5',
        '--upgrade'
    ) + $BaseLibs
    Invoke-Native -FilePath $stagePython -Arguments $pipArgs

    if (-not (Test-PortableRuntime -Python $stagePython)) {
        throw 'The assembled runtime failed the import check.'
    }

    if (Test-Path -LiteralPath $RuntimeDir) {
        Write-Step 'Replacing the existing runtime...'
        Remove-Item -LiteralPath $RuntimeDir -Recurse -Force
    }
    Move-Item -LiteralPath $StageDir -Destination $RuntimeDir

    Write-Step "Done. Portable Python $PythonVersion is ready: $RuntimeDir"
    Write-Step 'Run launcher\start.bat to verify the runtime.'
}
catch {
    $exitCode = 1
    Write-Host "[platform-core] ERROR: $($_.Exception.Message)" -ForegroundColor Red
}
finally {
    foreach ($tempPath in @($StageDir, $TempDir)) {
        if (Test-Path -LiteralPath $tempPath) {
            Remove-Item -LiteralPath $tempPath -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
}

exit $exitCode
