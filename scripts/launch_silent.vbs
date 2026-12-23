Set WshShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
projectRoot = fso.GetParentFolderName(scriptDir)
pythonwExe = projectRoot & "\.venv\Scripts\pythonw.exe"
pythonExe = projectRoot & "\.venv\Scripts\python.exe"

If fso.FileExists(pythonwExe) Then
    WshShell.CurrentDirectory = projectRoot
    WshShell.Run """" & pythonwExe & """ -m src.pipeline --watch", 0, False
ElseIf fso.FileExists(pythonExe) Then
    WshShell.CurrentDirectory = projectRoot
    WshShell.Run """" & pythonExe & """ -m src.pipeline --watch", 0, False
End If
