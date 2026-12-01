$ErrorActionPreference = 'Stop'
$version = '0.77.0'
$digest = 'a9edb7f1fa8cc1617368dc9012a949448f37e0649f3995028bf15d0915115ceb'
$fileName = "trivy_${version}_windows-64bit.zip"
$dir = Join-Path $env:LOCALAPPDATA "BilleteraSecurity/trivy-$version"
New-Item -ItemType Directory -Force $dir | Out-Null
$archive = Join-Path $dir $fileName
curl.exe --fail --silent --show-error --location --retry 2 "https://github.com/aquasecurity/trivy/releases/download/v$version/$fileName" -o $archive
if ($LASTEXITCODE -ne 0 -or (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $digest) {
    throw 'La descarga de Trivy no coincide con el SHA-256 esperado.'
}
Expand-Archive -LiteralPath $archive -DestinationPath $dir -Force
& (Join-Path $dir 'trivy.exe') --version
