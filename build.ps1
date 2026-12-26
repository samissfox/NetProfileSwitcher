<#
一條龍建置 Rust 核心（nettool_core）並打包 Windows 執行檔（單檔 exe ＋ LGPL-3.0 友善可攜式 --onedir ZIP），
最後附加 Windows Authenticode SHA256 數位簽章與 RFC3161 時間戳（降低防毒誤判）。

需求：Windows 10/11、Python 3.10+、Rust 工具鏈（cargo / rustc）與 MSVC Build Tools

基本執行：
  powershell -ExecutionPolicy Bypass -File .\build.ps1

進階參數：
  -PythonExe <路徑>           指定建置用的 Python 執行檔
  -CertThumbprint <指紋>      指定本機憑證存放區（Cert:\CurrentUser\My）的簽署憑證
  -CertPath <pfx路徑>         使用外部商業 / 企業 .pfx 憑證簽署
  -CertPassword <密碼>        搭配 -CertPath 使用
  -TimestampUrl <URL>         RFC3161 時間戳伺服器（預設 DigiCert）
  -SkipRustBuild              略過 Rust nettool_core 編譯（假設已安裝至目標 Python）
  -SkipPortableZip            僅打包單檔 exe，不另產出 --onedir 可攜式 ZIP
  -SkipSign                   略過數位簽章步驟
#>
param(
    [string]$PythonExe = "",
    [string]$CertThumbprint = "",
    [string]$CertPath = "",
    [string]$CertPassword = "",
    [string]$TimestampUrl = "http://timestamp.digicert.com",
    [switch]$SkipRustBuild,
    [switch]$SkipPortableZip,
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

function Resolve-SigningCert {
    param([string]$Path, [string]$Password, [string]$Thumbprint)
    if ($Path) {
        if (-not (Test-Path $Path)) { throw "找不到憑證檔：$Path" }
        return New-Object System.Security.Cryptography.X509Certificates.X509Certificate2(
            (Resolve-Path $Path).Path,
            $Password
        )
    }
    if ($Thumbprint) {
        $found = Get-ChildItem Cert:\CurrentUser\My -CodeSigningCert |
            Where-Object { $_.Thumbprint -eq $Thumbprint } |
            Select-Object -First 1
        if (-not $found) { throw "在 Cert:\CurrentUser\My 找不到指紋 $Thumbprint 的簽署憑證。" }
        return $found
    }
    $now = Get-Date
    $validCerts = @(Get-ChildItem Cert:\CurrentUser\My -CodeSigningCert -ErrorAction SilentlyContinue |
        Where-Object { $_.HasPrivateKey -and $_.NotAfter -gt $now })
    $cert = $validCerts |
        Where-Object { $_.Subject -like "*NetProfileSwitcher*" } |
        Sort-Object NotAfter -Descending |
        Select-Object -First 1
    if (-not $cert) {
        $cert = $validCerts | Sort-Object NotAfter -Descending | Select-Object -First 1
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
    return $cert
}

function Invoke-SignExe {
    param([string]$ExePath, $Cert, [string]$TsUrl)
    $sig = $null
    if ($TsUrl) {
        try {
            $sig = Set-AuthenticodeSignature -FilePath $ExePath -Certificate $Cert -HashAlgorithm SHA256 -TimestampServer $TsUrl
        } catch {
            Write-Warning "時間戳伺服器連線失敗，改以離線方式簽署：$($_.Exception.Message)"
        }
    }
    if (-not $sig -or -not $sig.SignerCertificate) {
        $sig = Set-AuthenticodeSignature -FilePath $ExePath -Certificate $Cert -HashAlgorithm SHA256
    }
    return (Get-AuthenticodeSignature -FilePath $ExePath)
}

$py = Resolve-BuildPython -Requested $PythonExe
Write-Host "使用 Python：$py"

$appVersion = (& $py -c "import nettool; print(nettool.__version__)").Trim()
if (-not $appVersion) { $appVersion = "4.00" }
Write-Host "目標版本：v$appVersion"

# 1. 安裝 Python 執行期與建置期相依套件
& $py -m pip install -r requirements.txt pyinstaller "maturin>=1.7"
if ($LASTEXITCODE -ne 0) { throw "pip install 失敗" }

# 2. 編譯並安裝 Rust 原生擴充模組 nettool_core (abi3-py310)
if (-not $SkipRustBuild) {
    $rustDir = Join-Path $PSScriptRoot "rust\nettool_core"
    $wheelDir = Join-Path $rustDir "target\wheels"
    Write-Host "正在建置 Rust 原生核心 (nettool_core)..."
    $env:PYO3_PYTHON = $py
    Push-Location $rustDir
    try {
        & $py -m maturin build --release -i $py -o $wheelDir
        if ($LASTEXITCODE -ne 0) { throw "maturin build 失敗" }
    } finally {
        Pop-Location
    }
    $whl = Get-ChildItem -Path $wheelDir -Filter "nettool_core-*.whl" |
        Sort-Object LastWriteTime -Descending |
        Select-Object -First 1
    if (-not $whl) { throw "找不到建置完成的 nettool_core wheel。" }
    & $py -m pip install --force-reinstall --no-deps $whl.FullName
    if ($LASTEXITCODE -ne 0) { throw "安裝 nettool_core wheel 失敗" }
}

# 驗證核心模組可正常匯入
& $py -c "import nettool_core, PySide6; print('已驗證模組：nettool_core', nettool_core.core_version(), '/ PySide6', PySide6.__version__)"
if ($LASTEXITCODE -ne 0) { throw "nettool_core 或 PySide6 匯入驗證失敗" }

# 共用 PyInstaller 旗標：停用 UPX、嵌入 PE 版本資訊、排除未使用的 Qt 模組與 PyQt6
$commonArgs = @(
    "--noconfirm",
    "--clean",
    "--windowed",
    "--uac-admin",
    "--noupx",
    "--name", "NetProfileSwitcher",
    "--exclude-module", "PyQt6",
    "--exclude-module", "PySide6.QtWebEngineCore",
    "--exclude-module", "PySide6.QtWebEngineWidgets",
    "--exclude-module", "PySide6.QtWebChannel",
    "--exclude-module", "PySide6.QtQml",
    "--exclude-module", "PySide6.QtQuick",
    "--exclude-module", "PySide6.QtQuickWidgets",
    "--exclude-module", "PySide6.Qt3DCore",
    "--exclude-module", "PySide6.Qt3DRender",
    "--exclude-module", "PySide6.QtMultimedia",
    "--exclude-module", "PySide6.QtMultimediaWidgets",
    "--exclude-module", "PySide6.QtPdf",
    "--exclude-module", "PySide6.QtPdfWidgets",
    "--exclude-module", "PySide6.QtSql",
    "--exclude-module", "PySide6.QtNetwork",
    "--exclude-module", "PySide6.QtOpenGL",
    "--exclude-module", "PySide6.QtOpenGLWidgets",
    "--exclude-module", "PySide6.QtSvg",
    "--exclude-module", "PySide6.QtSvgWidgets",
    "--exclude-module", "PySide6.QtTest",
    "--exclude-module", "PySide6.QtDBus",
    "--exclude-module", "PySide6.QtCharts",
    "--exclude-module", "PySide6.QtBluetooth",
    "--exclude-module", "PySide6.QtPositioning",
    "--exclude-module", "PySide6.QtSensors",
    "--exclude-module", "PySide6.QtSerialPort",
    "--exclude-module", "PySide6.QtPrintSupport",
    "--hidden-import", "nettool",
    "--hidden-import", "nettool_core",
    "--hidden-import", "nettool.oui",
    "--hidden-import", "nettool.ui_qt",
    "--hidden-import", "nettool.ui_qt.real_backend",
    "--hidden-import", "nettool.network"
)

# 3. 打包單檔執行檔 (--onefile，保持 NetProfileSwitcher.spec 內使用相對路徑 version_info.txt)
Write-Host "正在打包單檔執行檔 (--onefile)..."
& $py -m PyInstaller --onefile --version-file version_info.txt @commonArgs main.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller --onefile 打包失敗" }

$exePath = Join-Path $PSScriptRoot "dist\NetProfileSwitcher.exe"
if (-not (Test-Path $exePath)) { throw "找不到產出檔案：$exePath" }

# 4. 打包可攜資料夾版 (--onedir ZIP，Qt DLL 獨立外露以嚴謹符合 LGPL-3.0 替換條款)
$portableDir = Join-Path $PSScriptRoot "dist\NetProfileSwitcher-portable"
$portableExe = Join-Path $portableDir "NetProfileSwitcher\NetProfileSwitcher.exe"
$portableZip = Join-Path $PSScriptRoot "dist\NetProfileSwitcher-v${appVersion}-win64-portable.zip"
if (-not $SkipPortableZip) {
    Write-Host "正在打包可攜式資料夾版 (--onedir)..."
    if (Test-Path $portableDir) { Remove-Item -Recurse -Force $portableDir }
    if (Test-Path $portableZip) { Remove-Item -Force $portableZip }
    & $py -m PyInstaller --onedir --distpath $portableDir --specpath (Join-Path $PSScriptRoot "build") --version-file (Join-Path $PSScriptRoot "version_info.txt") @commonArgs main.py
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller --onedir 打包失敗" }
    Copy-Item -Force (Join-Path $PSScriptRoot "LICENSE") (Join-Path $portableDir "NetProfileSwitcher\LICENSE")
    Copy-Item -Force (Join-Path $PSScriptRoot "THIRD_PARTY_NOTICES.md") (Join-Path $portableDir "NetProfileSwitcher\THIRD_PARTY_NOTICES.md")
}

# 5. Authenticode SHA256 數位簽章
if (-not $SkipSign) {
    $cert = Resolve-SigningCert -Path $CertPath -Password $CertPassword -Thumbprint $CertThumbprint
    Write-Host "正在進行 Authenticode SHA256 數位簽章：$($cert.Subject) ($($cert.Thumbprint))"

    $verify = Invoke-SignExe -ExePath $exePath -Cert $cert -TsUrl $TimestampUrl
    Write-Host "[單檔 exe] 簽章狀態：$($verify.Status) | 簽署者：$($verify.SignerCertificate.Subject)"
    if ($verify.TimeStamperCertificate) {
        Write-Host "[單檔 exe] 時間戳：$($verify.TimeStamperCertificate.Subject)"
    }

    if ((-not $SkipPortableZip) -and (Test-Path $portableExe)) {
        $verify2 = Invoke-SignExe -ExePath $portableExe -Cert $cert -TsUrl $TimestampUrl
        Write-Host "[可攜 exe] 簽章狀態：$($verify2.Status) | 簽署者：$($verify2.SignerCertificate.Subject)"
    }

    $cerPath = Join-Path $PSScriptRoot "dist\NetProfileSwitcher_CodeSign.cer"
    Export-Certificate -Cert $cert -FilePath $cerPath -Force | Out-Null
    Write-Host "已匯出公鑰憑證：$cerPath"
}

if ((-not $SkipPortableZip) -and (Test-Path (Join-Path $portableDir "NetProfileSwitcher"))) {
    Compress-Archive -Path (Join-Path $portableDir "NetProfileSwitcher\*") -DestinationPath $portableZip -Force
}

Write-Host ""
$h1 = (Get-FileHash -Algorithm SHA256 $exePath).Hash
Write-Host "完成單檔：dist\NetProfileSwitcher.exe ($([math]::Round((Get-Item $exePath).Length / 1MB, 2)) MB) | SHA256: $h1"
if ((-not $SkipPortableZip) -and (Test-Path $portableZip)) {
    $h2 = (Get-FileHash -Algorithm SHA256 $portableZip).Hash
    Write-Host "完成可攜：dist\NetProfileSwitcher-v${appVersion}-win64-portable.zip ($([math]::Round((Get-Item $portableZip).Length / 1MB, 2)) MB) | SHA256: $h2"
}
