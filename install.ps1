# Installs agd for PowerShell and CMD on Windows, or updates it. Experimental, like all of agd's Windows support.
#
#   irm https://raw.githubusercontent.com/Zejnilovic/agd/main/install.ps1 | iex
#
# It downloads the latest release's Windows zip, checks it against the release's SHA256SUMS, unpacks it into
# %LOCALAPPDATA%\Programs\agd, and adds that folder to your Path. It needs no administrator rights. agd itself needs
# Git for Windows.
& {
  $ErrorActionPreference = 'Stop'
  $ProgressPreference = 'SilentlyContinue' # the progress bar makes downloads slow
  $release = 'https://github.com/Zejnilovic/agd/releases/latest/download'
  $dir = "$env:LOCALAPPDATA\Programs\agd"
  $arch = if ($env:PROCESSOR_ARCHITECTURE -eq 'ARM64') { 'arm64' } else { 'x64' }

  $tmp = Join-Path ([IO.Path]::GetTempPath()) "agd-$([guid]::NewGuid())"
  New-Item -ItemType Directory $tmp | Out-Null
  try {
    Invoke-WebRequest -UseBasicParsing "$release/SHA256SUMS" -OutFile "$tmp\SHA256SUMS"
    $line = Get-Content "$tmp\SHA256SUMS" | Where-Object { $_ -like "*-windows-$arch.zip" }
    if (-not $line) { throw "agd's latest release has no Windows $arch zip" }
    $sum, $name = -split $line
    Invoke-WebRequest -UseBasicParsing "$release/$name" -OutFile "$tmp\$name"
    if ((Get-FileHash "$tmp\$name" -Algorithm SHA256).Hash -ne $sum) { throw "$name doesn't match its checksum in SHA256SUMS: nothing installed" }
    Expand-Archive "$tmp\$name" $dir -Force
  } finally {
    Remove-Item $tmp -Recurse -Force
  }

  # Read and write the user's Path as it is stored, so that entries such as %USERPROFILE%\bin stay as they are.
  $path = (Get-Item 'HKCU:\Environment').GetValue('Path', '', 'DoNotExpandEnvironmentNames')
  if (($path -split ';') -notcontains $dir) {
    $path = (@($path -split ';' | Where-Object { $_ }) + $dir) -join ';'
    Set-ItemProperty 'HKCU:\Environment' Path $path -Type ExpandString
    # Removing a variable that isn't there tells Windows that the environment changed, so new terminals see it.
    [Environment]::SetEnvironmentVariable('AGD_INSTALL', $null, 'User')
  }
  if (($env:Path -split ';') -notcontains $dir) { $env:Path += ";$dir" }

  & "$dir\agd.exe" --version
  Write-Host "Installed in $dir. Windows support is experimental: https://zejnilovic.github.io/agd/install/#windows"
}
