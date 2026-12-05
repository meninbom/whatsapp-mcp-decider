Set s = CreateObject("WScript.Shell")
d = s.ExpandEnvironmentStrings("%USERPROFILE%") & "\OpenBot\Shared\whatsapp-mcp\whatsapp-decider"
s.CurrentDirectory = d
Do
  s.Run """" & d & "\.venv\Scripts\pythonw.exe"" """ & d & "\decider.py""", 0, True
  WScript.Sleep 15000
Loop