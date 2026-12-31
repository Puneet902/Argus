# Sets up Argus for Claude Code in the project folder you are in.
# It installs uv if you don't have it, installs Argus, then runs: argus setup claude-code
$uv = (Get-Command uv -ErrorAction SilentlyContinue).Source
if (-not $uv) {
  powershell -NoProfile -ExecutionPolicy ByPass -Command "irm https://astral.sh/uv/install.ps1 | iex"
  $uv = Join-Path $HOME ".local\bin\uv.exe"
}
& $uv tool install --upgrade git+https://github.com/Puneet902/Argus
if ($LASTEXITCODE -eq 0) {
  & (Join-Path (& $uv tool dir --bin) "argus.exe") setup claude-code
} else {
  Write-Host "Argus could not be installed. The reason is above."
}
