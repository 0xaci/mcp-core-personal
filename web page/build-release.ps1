[CmdletBinding()]
param(
    [string]$InstallerPath = "",
    [string]$OutputDirectory = "",
    [switch]$AllowUnsignedInstaller,
    [switch]$SkipRemoteCheck
)

$ErrorActionPreference = "Stop"
$siteRoot = [IO.Path]::GetFullPath($PSScriptRoot).TrimEnd('\')
if ([string]::IsNullOrWhiteSpace($OutputDirectory)) {
    $OutputDirectory = Join-Path $siteRoot "release"
}
$configPath = Join-Path $siteRoot "includes\config.php"
$metadataPath = Join-Path $siteRoot "downloads\mcp-core-personal\latest.json"

function Get-PhpConstant {
    param(
        [Parameter(Mandatory = $true)][string]$Source,
        [Parameter(Mandatory = $true)][string]$Name
    )

    $pattern = "(?m)^const\s+" + [regex]::Escape($Name) +
        "\s*=\s*'([^']+)'\s*;"
    $match = [regex]::Match($Source, $pattern)
    if (-not $match.Success) {
        throw "PHP constant not found: $Name"
    }
    return $match.Groups[1].Value
}

function Assert-Equal {
    param(
        [Parameter(Mandatory = $true)]$Actual,
        [Parameter(Mandatory = $true)]$Expected,
        [Parameter(Mandatory = $true)][string]$Label
    )

    if ([string]$Actual -cne [string]$Expected) {
        throw "$Label mismatch. Expected '$Expected', got '$Actual'."
    }
}

function Get-SizeText {
    param([Parameter(Mandatory = $true)][long]$Length)
    return ([Math]::Round($Length / 1MB, 1).ToString(
        "0.0", [Globalization.CultureInfo]::InvariantCulture) + " MB")
}

function Assert-InstallerBytes {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][string]$ExpectedName,
        [Parameter(Mandatory = $true)][string]$ExpectedSha,
        [Parameter(Mandatory = $true)][string]$ExpectedSize,
        [switch]$RequireSignature
    )

    $item = Get-Item -LiteralPath $Path -ErrorAction Stop
    Assert-Equal $item.Name $ExpectedName "Installer filename"
    $actualSha = (Get-FileHash -LiteralPath $item.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
    Assert-Equal $actualSha $ExpectedSha.ToLowerInvariant() "Installer SHA-256"
    Assert-Equal (Get-SizeText $item.Length) $ExpectedSize "Installer size"

    if ($RequireSignature) {
        $signature = Get-AuthenticodeSignature -LiteralPath $item.FullName
        if ($signature.Status -ne [Management.Automation.SignatureStatus]::Valid) {
            throw "Installer Authenticode validation failed: $($signature.Status)"
        }
    }
}

$config = Get-Content -LiteralPath $configPath -Raw -Encoding UTF8
$metadata = Get-Content -LiteralPath $metadataPath -Raw -Encoding UTF8 |
    ConvertFrom-Json

$appVersion = Get-PhpConstant $config "APP_VERSION"
$stableVersion = Get-PhpConstant $config "STABLE_VERSION"
$stableDate = Get-PhpConstant $config "STABLE_RELEASE_DATE"
$installerFile = Get-PhpConstant $config "INSTALLER_FILE"
$sizeText = Get-PhpConstant $config "FILE_SIZE_TEXT"
$shaText = Get-PhpConstant $config "SHA256_TEXT"
$siteUrl = Get-PhpConstant $config "SITE_URL"
$expectedUrl = "$siteUrl/downloads/mcp-core-personal/$installerFile"
$expectedNotes = "$siteUrl/changelog.php#v$($stableVersion.Replace('.', '-'))"

Assert-Equal $metadata.product "mcp-core-personal" "Product id"
Assert-Equal $metadata.latest_version $stableVersion "Stable version"
Assert-Equal $metadata.release_date $stableDate "Stable release date"
Assert-Equal $metadata.channel "stable" "Release channel"
Assert-Equal $metadata.download_url $expectedUrl "Download URL"
Assert-Equal $metadata.release_notes_url $expectedNotes "Release notes URL"
Assert-Equal $metadata.sha256 $shaText "Metadata SHA-256"
Assert-Equal $metadata.file_size $sizeText "Metadata file size"

if ($shaText -notmatch '^[0-9a-fA-F]{64}$') {
    throw "SHA-256 must contain exactly 64 hexadecimal characters."
}

$downloadDir = Join-Path $siteRoot "downloads\mcp-core-personal"
$sidecarPath = Join-Path $downloadDir "$installerFile.sha256"
$sidecars = @(Get-ChildItem -LiteralPath $downloadDir -Filter "*.sha256" -File)
if ($sidecars.Count -ne 1 -or -not (Test-Path -LiteralPath $sidecarPath)) {
    throw "Exactly one checksum sidecar must exist and match $installerFile."
}
$sidecar = (Get-Content -LiteralPath $sidecarPath -Raw -Encoding ASCII).Trim()
$expectedSidecar = "$($shaText.ToUpperInvariant())  $installerFile"
Assert-Equal $sidecar $expectedSidecar "Checksum sidecar"

$resolvedOutput = [IO.Path]::GetFullPath($OutputDirectory)
New-Item -ItemType Directory -Path $resolvedOutput -Force | Out-Null
$stage = Join-Path $resolvedOutput (".stage-" + [guid]::NewGuid().ToString("N"))
$zipPath = Join-Path $resolvedOutput "mcpcorestudio-site-$appVersion.zip"

try {
    New-Item -ItemType Directory -Path $stage -Force | Out-Null

    if (-not [string]::IsNullOrWhiteSpace($InstallerPath)) {
        $resolvedInstaller = (Resolve-Path -LiteralPath $InstallerPath).Path
        Assert-InstallerBytes -Path $resolvedInstaller -ExpectedName $installerFile `
            -ExpectedSha $shaText -ExpectedSize $sizeText `
            -RequireSignature:(-not $AllowUnsignedInstaller)
    }
    elseif (-not $SkipRemoteCheck) {
        $remoteInstaller = Join-Path $stage $installerFile
        Invoke-WebRequest -Uri $expectedUrl -OutFile $remoteInstaller `
            -UseBasicParsing -TimeoutSec 180
        Assert-InstallerBytes -Path $remoteInstaller -ExpectedName $installerFile `
            -ExpectedSha $shaText -ExpectedSize $sizeText
        Remove-Item -LiteralPath $remoteInstaller -Force
    }

    foreach ($file in Get-ChildItem -LiteralPath $siteRoot -Recurse -File -Force) {
        $relative = $file.FullName.Substring($siteRoot.Length).TrimStart('\')
        if ($relative -like 'release\*' -or
            $relative -ieq 'build-release.ps1' -or
            $file.Name -ieq 'README.md' -or
            $relative -ieq 'data\stats.json' -or
            $file.Extension -ieq '.exe' -or
            $file.Extension -ieq '.zip') {
            continue
        }
        $target = Join-Path $stage $relative
        New-Item -ItemType Directory -Path (Split-Path -Parent $target) -Force |
            Out-Null
        Copy-Item -LiteralPath $file.FullName -Destination $target
    }

    if (-not [string]::IsNullOrWhiteSpace($InstallerPath)) {
        $installerTarget = Join-Path $stage "downloads\mcp-core-personal\$installerFile"
        Copy-Item -LiteralPath $resolvedInstaller -Destination $installerTarget
    }

    Add-Type -AssemblyName System.IO.Compression.FileSystem
    if (Test-Path -LiteralPath $zipPath) {
        Remove-Item -LiteralPath $zipPath -Force
    }
    [IO.Compression.ZipFile]::CreateFromDirectory(
        $stage, $zipPath, [IO.Compression.CompressionLevel]::Optimal, $false)

    $archive = [IO.Compression.ZipFile]::OpenRead($zipPath)
    try {
        $entries = @($archive.Entries | ForEach-Object { $_.FullName.Replace('\', '/') })
        foreach ($required in @(
            'index.php', 'includes/config.php',
            'downloads/mcp-core-personal/latest.json',
            "downloads/mcp-core-personal/$installerFile.sha256"
        )) {
            if ($entries -notcontains $required) {
                throw "Release archive is missing: $required"
            }
        }
        if ($entries -contains 'data/stats.json') {
            throw "Release archive must not contain live counter data."
        }
        $zipEntries = @($entries | Where-Object { $_ -match '(?i)\.zip$' })
        if ($zipEntries.Count -ne 0) {
            throw "Release archive must not contain nested archives."
        }
        $exeEntries = @($entries | Where-Object { $_ -match '(?i)\.exe$' })
        if ([string]::IsNullOrWhiteSpace($InstallerPath) -and $exeEntries.Count -ne 0) {
            throw "Site-only release archive unexpectedly contains an executable."
        }
        if (-not [string]::IsNullOrWhiteSpace($InstallerPath) -and
                $exeEntries.Count -ne 1) {
            throw "Signed release archive must contain exactly one installer."
        }
    }
    finally {
        $archive.Dispose()
    }

    $zipHash = (Get-FileHash -LiteralPath $zipPath -Algorithm SHA256).Hash
    Write-Host "Release archive: $zipPath"
    Write-Host "Application:     $appVersion"
    Write-Host "Stable download: $stableVersion"
    Write-Host "Authenticode:    $(if ($AllowUnsignedInstaller) { 'not required' } else { 'required' })"
    Write-Host "Archive SHA-256: $zipHash"
}
finally {
    if (Test-Path -LiteralPath $stage) {
        $resolvedStage = [IO.Path]::GetFullPath($stage)
        if (-not $resolvedStage.StartsWith($resolvedOutput + '\',
                [StringComparison]::OrdinalIgnoreCase)) {
            throw "Refusing to remove an unexpected staging path: $resolvedStage"
        }
        Remove-Item -LiteralPath $resolvedStage -Recurse -Force
    }
}
