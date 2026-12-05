Set s = CreateObject("WScript.Shell")
d = s.ExpandEnvironmentStrings("%USERPROFILE%") & "\OpenBot\Shared\whatsapp-mcp\whatsapp-bridge"
s.CurrentDirectory = d
Do
  s.Run "cmd /c """"" & d & "\whatsapp-bridge.exe"" >> """ & d & "\bridge.log"" 2>> """ & d & "\bridge.err""""", 0, True
  WScript.Sleep 15000
Loop