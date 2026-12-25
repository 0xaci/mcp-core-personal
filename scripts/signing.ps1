# MCP-CORE Personal Authenticode helpers.
#
# Release signing deliberately uses a certificate already installed in the
# CurrentUser\My store.  This avoids putting a PFX password in source, build
# logs, or a process command line.

function Find-McpSignTool {
    $cmd = Get-Command signtool.exe -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source) { return $cmd.Source }

    $kitsRoot = "${env:ProgramFiles(x86)}\Windows Kits\10\bin"
    if (Test-Path $kitsRoot) {
        $candidate = Get-ChildItem -Path $kitsRoot -Directory -ErrorAction SilentlyContinue |
            Sort-Object Name -Descending |
            ForEach-Object { Join-Path $_.FullName "x64\signtool.exe" } |
            Where-Object { Test-Path $_ } |
            Select-Object -First 1
        if ($candidate) { return $candidate }
    }
    return $null
}

function Get-McpSigningCertificate {
    param([Parameter(Mandatory = $true)][string]$Thumbprint)

    $normalized = ($Thumbprint -replace '\s', '').ToUpperInvariant()
    if ($normalized -notmatch '^[0-9A-F]{40}$') {
        throw "Signing thumbprint 40 hexadecimal characters olmalidir."
    }
    $cert = Get-Item "Cert:\CurrentUser\My\$normalized" -ErrorAction SilentlyContinue
    if (-not $cert) {
        throw "Code-signing sertifikasi CurrentUser\My deposunda bulunamadi: $normalized"
    }
    if (-not $cert.HasPrivateKey) {
        throw "Code-signing sertifikasinin private key'i yok: $normalized"
    }
    if ($cert.NotAfter -le (Get-Date)) {
        throw "Code-signing sertifikasinin suresi dolmus: $($cert.NotAfter)"
    }
    $codeSigningOid = "1.3.6.1.5.5.7.3.3"
    $hasCodeSigningEku = @($cert.EnhancedKeyUsageList | Where-Object {
        $_.ObjectId.Value -eq $codeSigningOid
    }).Count -gt 0
    if (-not $hasCodeSigningEku) {
        throw "Sertifika Code Signing EKU icermiyor: $normalized"
    }
    return $cert
}

function Assert-McpSigningReady {
    param(
        [string]$Thumbprint,
        [switch]$Required
    )

    if ([string]::IsNullOrWhiteSpace($Thumbprint)) {
        if ($Required) {
            throw ("Release imzasi zorunlu. MCPCORE_SIGNING_THUMBPRINT ortam " +
                   "degiskenini veya -SigningThumbprint parametresini ayarlayin. " +
                   "Yalniz yerel test icin build_installer.ps1 -AllowUnsigned kullanin.")
        }
        return $false
    }
    if (-not (Find-McpSignTool)) {
        throw "signtool.exe bulunamadi. Windows 10/11 SDK Signing Tools bilesenini kurun."
    }
    $null = Get-McpSigningCertificate -Thumbprint $Thumbprint
    return $true
}

function Assert-McpAuthenticodeSignature {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][string]$ExpectedThumbprint
    )

    $signature = Get-AuthenticodeSignature -LiteralPath $Path
    if ($signature.Status -ne [System.Management.Automation.SignatureStatus]::Valid) {
        throw "Authenticode dogrulamasi basarisiz: $Path ($($signature.Status): $($signature.StatusMessage))"
    }
    $actual = (($signature.SignerCertificate.Thumbprint -replace '\s', '').ToUpperInvariant())
    $expected = (($ExpectedThumbprint -replace '\s', '').ToUpperInvariant())
    if ($actual -ne $expected) {
        throw "Authenticode signer uyusmuyor: $Path (beklenen $expected, gercek $actual)"
    }
}

function Invoke-McpCodeSign {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [string]$Thumbprint,
        [string]$TimestampUrl = "http://timestamp.digicert.com",
        [switch]$Required
    )

    $ready = Assert-McpSigningReady -Thumbprint $Thumbprint -Required:$Required
    if (-not $ready) {
        Write-Warning "Imzasiz yerel build: $Path"
        return $false
    }
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw "Imzalanacak dosya bulunamadi: $Path"
    }

    $cert = Get-McpSigningCertificate -Thumbprint $Thumbprint
    $signTool = Find-McpSignTool
    $signArgs = @("sign", "/sha1", $cert.Thumbprint, "/s", "My", "/fd", "SHA256")
    if (-not [string]::IsNullOrWhiteSpace($TimestampUrl)) {
        $signArgs += @("/tr", $TimestampUrl, "/td", "SHA256")
    }
    $signArgs += (Resolve-Path -LiteralPath $Path).Path

    & $signTool @signArgs
    if ($LASTEXITCODE -ne 0) {
        throw "signtool.exe imzalama hatasi verdi (kod $LASTEXITCODE): $Path"
    }
    Assert-McpAuthenticodeSignature -Path $Path `
        -ExpectedThumbprint $cert.Thumbprint
    Write-Host "  Authenticode: $Path" -ForegroundColor Green
    return $true
}
