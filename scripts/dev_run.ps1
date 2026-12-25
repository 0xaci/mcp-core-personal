$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

py run.py @args
