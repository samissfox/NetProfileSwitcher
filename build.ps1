<#
打包成單一 exe 並附加 Windows Authenticode 數位簽章（降低防毒誤判）。
需求：Windows 10/11、Python 3.10+

基本執行：
  powershell -ExecutionPolicy Bypass -File .\build.ps1

進階參數：
  -CertThumbprint <指紋>      指定本機憑證存放區（Cert:\CurrentUser\My）的簽署憑證
  -CertPath <pfx路徑>         使用外部商業 / 企業 .pfx 憑證簽署
  -CertPassword <密碼>        搭配 -CertPath 使用
  -TimestampUrl <URL>         RFC3161 時間戳伺服器（預設 DigiCert）
  -SkipSign                   略過數位簽章步驟
#>
param(
    [string]$PythonExe = "",
    [string]$CertThumbprint = "",
    [string]$CertPath = "",
    [string]$CertPassword = "",
    [string]$TimestampUrl = "http://timestamp.digicert.com",
    [switch]$SkipSign
)

$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

function Resolve-BuildPython {
    param([string]$Requested)
    if ($Requested) { return $Requested }
    $candidates = @(
        "C:\Users\$env:USERNAME\AppData\Local\Programs\Python\Python310\python.exe",
        (Get-Command python -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source)
    ) | Where-Object { $_ -and (Test-Path $_) }
    foreach ($py in $candidates) {
        & $py -c "import PySide6, PyInstaller" 2>$null
        if ($LASTEXITCODE -eq 0) { return $py }
    }
    if ($candidates.Count -gt 0) { return $candidates[0] }
    throw "找不到可用的 Python 執行檔，請透過 -PythonExe 指定路徑。"
}

$py = Resolve-BuildPython -Requested $PythonExe
Write-Host "使用 Python：$py"

& $py -m pip install -r requirements.txt pyinstaller
if ($LASTEXITCODE -ne 0) { throw "pip install 失敗" }

# --noupx：停用 UPX 加殼以顯著降低防毒軟體啟發式誤判
# --version-file：嵌入標準 Windows PE 版本與廠商資訊
& $py -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --windowed `
    --uac-admin `
    --noupx `
    --version-file version_info.txt `
    --name NetProfileSwitcher `
    --exclude-module PySide6.QtWebEngineCore `
    --exclude-module PySide6.QtWebEngineWidgets `
    --exclude-module PySide6.QtQml `
    --exclude-module PySide6.QtQuick `
    --exclude-module PySide6.Qt3DCore `
    --exclude-module PySide6.QtMultimedia `
    --exclude-module PySide6.QtPdf `
    --exclude-module PySide6.QtSql `
    --exclude-module PySide6.QtNetwork `
    --exclude-module PyQt6 `
    --hidden-import nettool `
    --hidden-import nettool.oui `
    --hidden-import nettool._oui_data `
    --hidden-import nettool.ui_qt `
    --hidden-import nettool.ui_qt.real_backend `
    --hidden-import nettool.network `
    main.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller 打包失敗" }

$exePath = Join-Path $PSScriptRoot "dist\NetProfileSwitcher.exe"
if (-not (Test-Path $exePath)) { throw "找不到產出檔案：$exePath" }

if (-not $SkipSign) {
    $cert = $null
    if ($CertPath) {
        if (-not (Test-Path $CertPath)) { throw "找不到憑證檔：$CertPath" }
        $cert = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2(
            (Resolve-Path $CertPath).Path,
            $CertPassword
        )
    } elseif ($CertThumbprint) {
        $cert = Get-ChildItem Cert:\CurrentUser\My -CodeSigningCert |
            Where-Object { $_.Thumbprint -eq $CertThumbprint } |
            Select-Object -First 1
        if (-not $cert) { throw "在 Cert:\CurrentUser\My 找不到指紋 $CertThumbprint 的簽署憑證。" }
    } else {
        $now = Get-Date
        $validCerts = @(Get-ChildItem Cert:\CurrentUser\My -CodeSigningCert -ErrorAction SilentlyContinue |
            Where-Object { $_.HasPrivateKey -and $_.NotAfter -gt $now })
        $cert = $validCerts |
            Where-Object { $_.Subject -like "*NetProfileSwitcher*" } |
            Sort-Object NotAfter -Descending |
            Select-Object -First 1
        if (-not $cert) {
            $cert = $validCerts |
                Sort-Object NotAfter -Descending |
                Select-Object -First 1
        }
        if (-not $cert) {
            Write-Host "未偵測到現有 Code Signing 憑證，自動建立本機自簽憑證..."
            $cert = New-SelfSignedCertificate `
                -Type CodeSigningCert `
                -Subject "CN=Wei Li-Tzu (魏栗子), O=NetProfileSwitcher, OU=Network Engineering" `
                -FriendlyName "NetProfileSwitcher Code Signing" `
                -KeyAlgorithm RSA `
                -KeyLength 2048 `
                -HashAlgorithm SHA256 `
                -CertStoreLocation "Cert:\CurrentUser\My" `
                -NotAfter (Get-Date).AddYears(5)
        }
    }

    Write-Host "正在進行 Authenticode SHA256 數位簽章：$($cert.Subject) ($($cert.Thumbprint))"
    $sig = $null
    if ($TimestampUrl) {
        try {
            $sig = Set-AuthenticodeSignature -FilePath $exePath -Certificate $cert -HashAlgorithm SHA256 -TimestampServer $TimestampUrl
        } catch {
            Write-Warning "時間戳伺服器連線失敗，改以離線方式簽署：$($_.Exception.Message)"
        }
    }
    if (-not $sig -or -not $sig.SignerCertificate) {
        $sig = Set-AuthenticodeSignature -FilePath $exePath -Certificate $cert -HashAlgorithm SHA256
    }

    # 匯出僅含公鑰的 .cer，方便部署電腦匯入「受信任的根憑證授權單位 / 受信任的發行者」
    $cerPath = Join-Path $PSScriptRoot "dist\NetProfileSwitcher_CodeSign.cer"
    Export-Certificate -Cert $cert -FilePath $cerPath -Force | Out-Null

    $verify = Get-AuthenticodeSignature -FilePath $exePath
    Write-Host "簽章狀態：$($verify.Status) ($($verify.StatusMessage))"
    if ($verify.SignerCertificate) {
        Write-Host "簽署者：$($verify.SignerCertificate.Subject)"
    }
    if ($verify.TimeStamperCertificate) {
        Write-Host "時間戳：$($verify.TimeStamperCertificate.Subject)"
    }
    Write-Host "已匯出公鑰憑證：$cerPath"
}

Write-Host ""
Write-Host "完成：dist\NetProfileSwitcher.exe"
