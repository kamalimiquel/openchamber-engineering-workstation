# Stage 1 — Host and container runtime

Goal: a Linux container engine on Windows 11 that **starts by itself and stays up with nobody
logged in**. Everything after this assumes it.

## 1.1 Decide Desktop or Engine first

The proposal assumed Docker Desktop. Check whether somebody is actually logged on:

```powershell
quser
```

- Output lists a session → Docker Desktop is fine, and is the easier path (`winget install --id
  Docker.DockerDesktop`, WSL2 backend, no reboot-free shortcut: it needs WSL2 plus a reboot).
- **No output** → use this document. Docker Desktop is a per-user GUI app: it runs the engine only
  while that user has a desktop session, so on a headless box the daemon never comes up. Docker
  Engine inside WSL2 gives the same CLI and the same `compose.yaml`.

Reference machine: nobody logged on, so Engine it is.

## 1.2 Enable WSL2

`wsl --install` refuses to run while the optional feature is disabled (`exit=1`), so do it in this
order — as an administrator (an SSH session into a local admin is already elevated: `whoami /groups`
shows `S-1-16-12288`).

```powershell
Enable-WindowsOptionalFeature -Online -FeatureName Microsoft-Windows-Subsystem-Linux -All -NoRestart
```

Before rebooting a machine you cannot see, confirm you will get back in:

```powershell
Get-Service sshd | Select-Object Status, StartType     # must be Automatic
Get-BitLockerVolume | Select-Object VolumeStatus, ProtectionStatus
```

`ProtectionStatus: Off` means no pre-boot PIN will stop the boot. Then reboot, and wait for SSH to
answer again before doing anything else.

## 1.3 Install the WSL runtime without the Store

The Store and `wsl --install` are the fragile path remotely. Use the GitHub MSI (v3.x, ~370 MB),
installed silently:

```powershell
$rel   = Invoke-RestMethod 'https://api.github.com/repos/microsoft/WSL/releases/latest' -Headers @{'User-Agent'='workstation-setup'}
$asset = $rel.assets | Where-Object { $_.name -like '*x64.msi' } | Select-Object -First 1
Invoke-WebRequest $asset.browser_download_url -OutFile "$env:TEMP\$($asset.name)" -UseBasicParsing
Start-Process msiexec.exe -ArgumentList "/i `"$env:TEMP\$($asset.name)`" /qn /norestart" -Wait
```

## 1.4 Ubuntu, without a first-run prompt

```powershell
$env:WSL_UTF8 = 1                        # otherwise wsl.exe prints UTF-16 and every log is noise
wsl.exe --install -d Ubuntu --no-launch
wsl.exe --list --verbose                 # must say VERSION 2
```

`--no-launch` skips the OOBE username prompt. Drive the distro directly with
`wsl.exe -d Ubuntu -u root -- <command>` and it never appears.

## 1.5 systemd, a user, and the engine

Write this as a file with LF line endings and run it inside the distro with
`wsl.exe -d Ubuntu -u root -- bash /mnt/c/.../bootstrap.sh`; redirect its output to a log and read
that, because apt output will overflow an SSH pipe.

```bash
cat > /etc/wsl.conf <<'CONF'
[boot]
systemd=true
[user]
default=miquel
[interop]
enabled=true
appendWindowsPath=true
CONF

useradd -m -s /bin/bash -G sudo miquel
echo 'miquel ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/90-miquel
chmod 0440 /etc/sudoers.d/90-miquel

apt-get update
apt-get install -y --no-install-recommends \
  docker.io docker-compose-v2 curl ca-certificates git make jq
usermod -aG docker miquel
```

`systemd=true` only takes effect at the distro's next boot, so `systemctl` fails in this first run.
Restart the distro, then start the daemon:

```powershell
wsl.exe --terminate Ubuntu
wsl.exe -d Ubuntu -u root -- systemctl enable --now docker
wsl.exe -d Ubuntu -u root -- systemctl is-active docker     # active
```

Reference machine: Docker 29.1.3, Compose 2.40.3, `overlayfs`, cgroup driver `systemd`.

## 1.6 Keep it running — the part that fails silently

WSL2 tears the distro down when nothing holds it, and every container dies with it. A scheduled task
is the fix — **but not as SYSTEM**. Distros are registered per user in the registry, so a
SYSTEM-run task cannot see them: it returns `LastTaskResult 0xFFFFFFFF` while the task happily
reports `Ready`.

```powershell
$action = New-ScheduledTaskAction -Execute 'C:\Windows\System32\wsl.exe' `
  -Argument '-d Ubuntu -u root -- bash -c "systemctl start docker; exec sleep infinity"'
$trigger   = New-ScheduledTaskTrigger -AtStartup
$principal = New-ScheduledTaskPrincipal -UserId "$env:COMPUTERNAME\$env:USERNAME" -LogonType S4U -RunLevel Highest
$settings  = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
  -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName 'WSL-Docker' -Action $action -Trigger $trigger `
  -Principal $principal -Settings $settings
```

- `-LogonType S4U` needs no stored password and still loads the user's registry.
- `sleep infinity` is the keep-alive; `systemctl start docker` covers a daemon that was stopped.
- `LastTaskResult 0x41301` (267009) while it runs is success.

## 1.7 A `docker` command that works from cmd

No Desktop means no `docker.exe` on the Windows PATH. Two shims in `C:\tools`, with that directory
on the machine PATH:

```
@echo off
wsl.exe -d Ubuntu -u miquel -- docker %*
```

A new shell picks the PATH up; the current one does not.

## Exit check

1. `docker run --rm hello-world` from PowerShell, through the shim.
2. `wsl.exe --terminate Ubuntu`, then `Start-ScheduledTask -TaskName 'WSL-Docker'`: the distro is
   `Running` again and `docker ps` answers.
3. **Reboot the box**, wait for SSH, and repeat: task `Running`, distro `Running`, a container with
   `--restart always` back up, and `curl http://localhost:<port>` returning `200`.

Only that third test proves "deployed". Stages 2+ assume it passed.
