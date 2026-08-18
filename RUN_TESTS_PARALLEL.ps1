[CmdletBinding()]
param(
    [switch]$IncludeDeferred,
    [switch]$IncludeIntegration,
    [switch]$ListOnly
)

$ErrorActionPreference = "Stop"
$repoRoot = $PSScriptRoot
$pythonPath = Join-Path $repoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $pythonPath -PathType Leaf)) {
    throw "Repository Python was not found: $pythonPath"
}

$common = @("-m", "pytest", "-q", "--disable-warnings")
if ($IncludeDeferred -or $IncludeIntegration) {
    # Default addopts ignore parked files and exclude integration. Clear them
    # so restored shards can collect those modules.
    $common += @("-o", "addopts=", "--strict-markers")
}
$parallelShards = @(
    [pscustomobject]@{
        Name = "cleanroom"
        Arguments = @("-m", "cleanroom and not manual and not machine")
    }
)
if ($IncludeDeferred) {
    $parallelShards = @(
        [pscustomobject]@{
            Name = "core"
            Arguments = @("-m", "core and not manual and not machine")
        },
        [pscustomobject]@{
            Name = "alignment"
            Arguments = @("-m", "alignment and not integration and not manual and not machine")
        },
        [pscustomobject]@{
            Name = "cleanroom"
            Arguments = @("-m", "cleanroom and not manual and not machine")
        }
    )
}
if ($IncludeIntegration) {
    $parallelShards += [pscustomobject]@{
        Name = "integration"
        Arguments = @("-m", "integration and not manual and not machine")
    }
}

# Tk is process-global and can become unstable when several independent Tcl/Tk
# interpreters initialize at the same time. Alignment is the only Tk-using
# process in the parallel phase; run the other UI tests afterward in one hidden
# process so independent Tcl/Tk interpreters never overlap.
$hiddenUiShard = $null
if ($IncludeDeferred) {
    $hiddenUiShard = [pscustomobject]@{
        Name = "hidden-ui"
        Arguments = @(
            "tests/test_vision_recognition_lab.py",
            "tests/test_vision_scoring.py",
            "tests/test_autofocus_lab.py",
            "tests/test_autofocus_prototype.py",
            "-m",
            "not manual and not machine"
        )
    }
}

function Get-ShardArguments {
    param($Shard)
    # Independent top-level roots avoid pytest/OneDrive cleanup races between
    # concurrent processes that share a nested basetemp parent.
    $baseTemp = ".pytest-tmp-$($Shard.Name)"
    return @($common + $Shard.Arguments + @(
        "--basetemp", $baseTemp,
        "-p", "no:cacheprovider"
    ))
}

if ($ListOnly) {
    foreach ($shard in $parallelShards) {
        $arguments = Get-ShardArguments -Shard $shard
        Write-Output ("{0}: {1} {2}" -f $shard.Name, $pythonPath, ($arguments -join " "))
    }
    if ($hiddenUiShard) {
        $arguments = Get-ShardArguments -Shard $hiddenUiShard
        Write-Output ("{0} (after parallel phase): {1} {2}" -f $hiddenUiShard.Name, $pythonPath, ($arguments -join " "))
    }
    exit 0
}

$jobs = foreach ($shard in $parallelShards) {
    $arguments = Get-ShardArguments -Shard $shard
    Start-Job -Name $shard.Name -ScriptBlock {
        param($python, $workingDirectory, $testArguments, $name)
        Set-Location -LiteralPath $workingDirectory
        $output = @(& $python @testArguments 2>&1)
        [pscustomobject]@{
            Name = $name
            ExitCode = $LASTEXITCODE
            Output = @($output | ForEach-Object { $_.ToString() })
        }
    } -ArgumentList $pythonPath, $repoRoot, $arguments, $shard.Name
}

$jobs | Wait-Job | Out-Null
$results = @($jobs | Receive-Job)
$jobs | Remove-Job

foreach ($result in $results | Sort-Object Name) {
    Write-Output ""
    Write-Output "===== $($result.Name) (exit $($result.ExitCode)) ====="
    $result.Output | Write-Output
}

$failed = @($results | Where-Object { $_.ExitCode -ne 0 })
if ($failed) {
    Write-Error ("Parallel pytest shards failed: " + (($failed | ForEach-Object Name) -join ", "))
    exit 1
}

if ($hiddenUiShard) {
    Write-Output ""
    Write-Output "===== hidden-ui (single hidden Tk process) ====="
    $hiddenUiArguments = Get-ShardArguments -Shard $hiddenUiShard
    & $pythonPath @hiddenUiArguments
    if ($LASTEXITCODE -ne 0) {
        Write-Error "Hidden UI pytest shard failed."
        exit 1
    }
}

Write-Output ""
if ($IncludeDeferred) {
    Write-Output "All parallel and hidden UI pytest shards passed."
} else {
    Write-Output "Cleanroom pytest shard passed."
}
