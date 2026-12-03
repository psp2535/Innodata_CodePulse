# Run the official Innodata validation matrix on every packaged task (Windows / PowerShell).
# Requires Docker Desktop (Linux containers) + harbor 0.25.x.
#   powershell -File scripts\harbor_matrix.ps1 [tasks-root]
param([string]$Root = "tasks\click-8.5.1", [string]$Out = "jobs")
$env:PYTHONUTF8 = "1"; $env:PYTHONIOENCODING = "utf-8"
$failed = $false
"{0,-45} {1,-6} {2,-6}" -f "TASK", "NOP", "ORACLE"
foreach ($task in Get-ChildItem -Directory $Root) {
    $rewards = @{}
    foreach ($agent in @("nop", "oracle")) {
        $dir = Join-Path $Out (Join-Path $task.Name $agent)
        if (Test-Path $dir) { Remove-Item -Recurse -Force $dir }
        harbor run -p $task.FullName -a $agent -k 1 -o $dir --no-delete -y *> "$Out-$($task.Name)-$agent.log"
        $file = Get-ChildItem -Recurse -Path $dir -Filter reward.txt -ErrorAction SilentlyContinue |
            Where-Object { $_.Directory.Name -eq "verifier" } | Select-Object -Last 1
        $rewards[$agent] = if ($file) { (Get-Content $file.FullName -Raw).Trim() } else { "null" }
    }
    "{0,-45} {1,-6} {2,-6}" -f $task.Name, $rewards["nop"], $rewards["oracle"]
    if ($rewards["nop"] -ne "0.0" -or $rewards["oracle"] -ne "1.0") { $failed = $true }
}
if ($failed) { exit 1 } else { exit 0 }
