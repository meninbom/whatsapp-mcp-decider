Set s = CreateObject("WScript.Shell")
' Repositorio em %USERPROFILE%\OpenBot\Shared\whatsapp-mcp-decider (ajuste se for outro).
' Usa python.exe (nao pythonw) via cmd oculto para gravar stdout/stderr em decider.log / decider.err;
' assim um erro de partida (ex.: chave da Gemini ausente) fica registrado.
d = s.ExpandEnvironmentStrings("%USERPROFILE%") & "\OpenBot\Shared\whatsapp-mcp-decider\whatsapp-decider"
s.CurrentDirectory = d
Do
  s.Run "cmd /c """"" & d & "\.venv\Scripts\python.exe"" """ & d & "\decider.py"" >> """ & d & "\decider.log"" 2>> """ & d & "\decider.err""""", 0, True
  WScript.Sleep 15000
Loop
