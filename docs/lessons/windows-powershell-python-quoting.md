# Windows PowerShell 里内联 Python 的引号坑

**结论速览**
- 最终方案：需要执行多行或含引号的 Python 时，用单引号 here-string `@' ... '@ | Set-Content -Encoding utf8 <临时>.py` 写临时脚本，再 `python -B <临时>.py`；不要用 `python -c "..."` 传带引号/反引号/`$(` 的代码。
- 适用条件：Windows 11 + PowerShell 7 终端（含本工具环境的 PowerShell 工具），Python 在 `E:/program/anaconda3/python.exe`。

## ✅ 用 here-string 写临时脚本代替 `python -c`（2026-12-17）

- **为何值得记**：本次会话里 `python -c "..."` 连续失败 3 次（引号被 PowerShell 吞掉、反引号被当转义、`$()` 触发 PowerShell 解析错误），每次都要重写命令；改用临时脚本后一次成功。
- **最终方案**：

```powershell
$py = @'
import sqlite3
from datetime import datetime, timedelta, timezone

db = sqlite3.connect("C:/Users/OMEN/AppData/Local/Temp/pushhub-v2/pushhub.db")
print("due reset:", db.execute("update push_tasks set next_attempt_at = 0 where status = 'pending'").rowcount)
db.commit()
'@
Set-Content -Encoding utf8 "C:/Users/OMEN/AppData/Local/Temp/pushhub-v2/_fixture_due.py" $py
E:/program/anaconda3/python.exe -B "C:/Users/OMEN/AppData/Local/Temp/pushhub-v2/_fixture_due.py"
```

- **为什么这样做**：单引号 here-string `@' ... '@` 内 PowerShell 不做变量替换、不解释反引号和 `$`，Python 代码可以原样保留单双引号与反引号；`Set-Content -Encoding utf8` 避免中文乱码。临时脚本放 `%TEMP%` 子目录并在用完后删除，不污染项目。
- **适用条件**：Windows 11、PowerShell 7。bash 工具下不需要这样做。
- **验证证据**：改用 `_fixture_due.py` 后输出 `due reset: 7`，随后事件状态按预期变化；用同样方式写 `_readme_check.py`、`_readme_diff.py`、`fake_bark_v2.py`、`seed_v2.py` 均正常执行。
- **交叉验证**：单 agent 单次；无书面审查轨迹。
- **关键步骤**：
  1. `$py = @'` 另起一行写 Python 源码，结尾必须是行首的 `'@`。
  2. `Set-Content -Encoding utf8 "<临时路径>.py" $py`。
  3. `E:/program/anaconda3/python.exe -B "<临时路径>.py"` 运行；用完 `Remove-Item` 删掉。
- **易错点**：
  - here-string 的结束标记 `'@` 必须在行首（前面有空格会报错）。
  - 给 `Add-Content` 追加 Markdown/代码时同理用单引号 here-string，里面的三反引号和 `$` 都不会被改。
  - 在单引号字符串里写 PowerShell 自身的正则时，不要混进 `"$(...)"` 双引号插值。

## ⛔ 用 `python -c "..."` 传引号或反引号（2026-12-17）

- **报错原文**（片段）：

```text
  File "<string>", line 1
    import sqlite3; c=sqlite3.connect('C:/Users/OMEN/AppData/Local/Temp/pushhub-acceptance/pushhub.db'); c.execute(\
                                                                                                                  ^
SyntaxError: '(' was never closed
```

```text
  File "<string>", line 12
    if s.startswith('\\\'):
                    ^
SyntaxError: unterminated string literal (detected at line 12)
```

```text
Invoke-Expression : 在 行:106 字符:349
+ … ]::Matches($t,'\(')).Count)  ): $(([regex]::Matches($t,'\)')).Count)"
+                                                                 ~
子表达式中缺少右括号“)”。
```

- **报错稳定片段**：`SyntaxError: '(' was never closed`、`SyntaxError: unterminated string literal`、`子表达式中缺少右括号`（配合 `Invoke-Expression`）。
- **错误原因**：在 PowerShell 双引号字符串里，反斜杠不是转义符（`\"` 原样传给 Python）、反引号是转义符、`$(` 触发子表达式解析；本工具把命令交给 `Invoke-Expression` 再包一层，引号配对更容易被改写。
- **为何不可再采用**：只要 Python 代码里出现双引号、反引号、`$`、多行结构或中文，内联写法就会以不可预期的方式被 PowerShell 改写；不是偶发。
- **替代方案**：见本文件 ✅ 条目。
- **判定时效**：2026-12-17，Windows 11 + PowerShell 7；如果改用 bash 工具或从文件执行则不受影响。
