"""统一候选补丁输出；由用户审查并决定应用，不自动覆盖原工程。"""

import difflib


# 输入：原始/候选字节快照和输出路径；输出：可审查的标准 a/b 路径 unified diff。
def write_patch(baseline, candidate, output):
    chunks = []
    for name in sorted(baseline.keys() | candidate.keys()):
        before, after = baseline.get(name, b""), candidate.get(name, b"")
        if before == after:
            continue
        try:
            if b"\x00" in before or b"\x00" in after:
                raise UnicodeError("binary content")
            old_lines, new_lines = before.decode('utf-8').splitlines(keepends=True), after.decode('utf-8').splitlines(keepends=True)
        except UnicodeError:
            # 不把二进制内容替换成乱码补丁；精确字节仍保留在候选目录中。
            chunks.append(f"Binary files a/{name} and b/{name} differ\n")
            continue
        lines = difflib.unified_diff(old_lines, new_lines,
                                     fromfile=f"a/{name}" if name in baseline else "/dev/null",
                                     tofile=f"b/{name}" if name in candidate else "/dev/null")
        for line in lines:
            chunks.append(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n")
    output.write_text("".join(chunks))
