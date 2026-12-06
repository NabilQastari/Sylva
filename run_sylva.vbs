Set fso = CreateObject("Scripting.FileSystemObject")
RootDir = fso.GetParentFolderName(WScript.ScriptFullName)
Set WshShell = CreateObject("WScript.Shell")
WshShell.CurrentDirectory = RootDir
WshShell.Run """" & RootDir & "\.venv\Scripts\pythonw.exe"" -m sylva", 0, False
