"""Puts a 'Sain' icon on the Desktop and in the Start menu (Windows)."""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
pythonw = os.path.join(HERE, ".venv", "Scripts", "pythonw.exe")


def q(s):  # quote for PowerShell single-quoted strings
    return "'" + s.replace("'", "''") + "'"


script = f"""
$s = New-Object -ComObject WScript.Shell
foreach ($p in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {{
  $l = $s.CreateShortcut((Join-Path $p 'Sain.lnk'))
  $l.TargetPath = {q(pythonw)}
  $l.Arguments = {q('"' + os.path.join(HERE, 'launcher.py') + '"')}
  $l.WorkingDirectory = {q(HERE)}
  $l.IconLocation = {q(os.path.join(HERE, 'sain.ico'))}
  $l.Description = 'Sain, your voice assistant'
  $l.Save()
}}
"""
r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                    "-Command", script])
sys.exit(r.returncode)
