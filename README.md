# build_ai_literature_library

把 [MinerU](https://github.com/opendatalab/MinerU) 生成的论文文件夹整理成干净的 Markdown 文献库，并统一处理图片、图片链接、出版水印和全局索引。

脚本只使用 Python 标准库，不需要安装额外依赖。

## 功能

- 从 `35284691.pdf-<uuid>` 形式的文件夹名中提取论文 ID。
- 将 `full.md` 整理为 `<论文ID>.md`。
- 将所有图片复制到统一的 `Images/`，并重命名为 `<论文ID>_<原文件名>`，避免不同论文的图片重名。
- 重写 Markdown/HTML 中的图片链接为 `Images/...`。
- 删除常见出版商版权声明、下载水印、页码和重复页眉/页脚。
- 连续空行压缩为一个空行。
- 生成 `00_Index.md`：论文 ID + 标题。
- 自动校验图片链接，报告断链和残留旧路径。

## 环境要求

- Python 3.10+
- macOS / Linux / Windows 均可运行

## 快速开始

在终端运行：

```bash
python3 build_ai_literature_library.py
```

脚本会依次提示：

1. **源文件夹路径**：可以拖入 Finder 文件夹，支持带空格路径、引号、`~`。
2. **输出目录**：直接回车，会自动在桌面创建：

   ```text
   ~/Desktop/AI_Literature_Library_YYYYMMDD_HHMMSS
   ```

3. 显示识别到的文献数量，确认后开始处理。

示例：

```text
========================================================================
AI 文献库生成器
========================================================================
请选择 MinerU 输出目录：可以选择包含多个论文文件夹的父目录，
也可以直接选择单独一篇论文的文件夹。

源文件夹路径（可直接拖入文件夹）：/Users/me/Documents/MD_REF
  ✓ 找到 98 个含 full.md 的文献文件夹。

输出目录可以留空：
  留空 = 在桌面新建 AI_Literature_Library_20261202_113000
输出目录（直接回车使用默认值）：

源目录：/Users/me/Documents/MD_REF
输出目录：/Users/me/Desktop/AI_Literature_Library_20261202_113000
发现 98 个子文件夹，其中 98 个含 full.md。
本次处理 98 篇。

确认开始处理？[Y/n]
```

## 源目录结构

支持两种输入方式。

### 1. 多篇论文的父目录

```text
MD_REF/
├── 35284691.pdf-d8988be4-.../
│   ├── full.md
│   ├── images/
│   └── ...
├── 41185419.pdf-5c20c6ce-.../
│   ├── full.md
│   └── images/
└── ...
```

### 2. 单篇论文文件夹

```text
35284691.pdf-d8988be4-.../
├── full.md
└── images/
```

## 非交互用法

适合脚本调用或重复运行：

```bash
python3 build_ai_literature_library.py \
  --source /path/to/MD_REF \
  --output /path/to/AI_Literature_Library
```

先测试两篇：

```bash
python3 build_ai_literature_library.py \
  --source /path/to/MD_REF \
  --output /path/to/AI_Literature_TEST \
  --limit 2 \
  --show-samples 2
```

按论文 ID 测试：

```bash
python3 build_ai_literature_library.py \
  --source /path/to/MD_REF \
  --output /path/to/AI_Literature_TEST \
  --only 25778676,30632766 \
  --show-samples 2
```

### 参数

| 参数 | 说明 |
| --- | --- |
| `--source` | MinerU 输出目录；省略则交互询问 |
| `--output` | 输出目录；省略则交互询问，直接回车使用桌面默认目录 |
| `--only` | 只处理这些论文 ID，逗号分隔 |
| `--limit` | 最多处理 N 篇，适合测试 |
| `--show-samples` | 打印 N 篇文档的图片引用样例 |
| `--overwrite` | 允许写入非空输出目录 |

## 输出结构

```text
AI_Literature_Library/
├── 00_Index.md
├── 35284691.md
├── 41185419.md
├── ...
└── Images/
    ├── 35284691_<hash>.jpg
    ├── 41185419_<hash>.jpg
    └── ...
```

`00_Index.md` 示例：

```markdown
| 论文ID | 论文标题 |
| --- | --- |
| [35284691](35284691.md) | Resuscitation of hemorrhagic shock using normal saline ... |
```

## 清洗规则

脚本会保守地清理以下几类内容：

- `Downloaded from ...` 整行或行内水印
- `This article is protected by copyright...`
- `Copyright © ...`、`© ...`、`All rights reserved...`
- 常见开放获取许可声明
- 独立页码，如 `12`、`Page 3 of 10`
- 文首的 `Review Article`、`Accepted Manuscript` 等文章类型标签
- 同一文档中重复出现的长行（保留第一次出现）

保留原则：只删除明确的出版/排版噪声，不删除正文、参考文献或图表内容。

## 注意事项

- 输出目录必须为空或不存在；交互模式会自动要求重新选择。
- `--overwrite` 只覆盖同名文件，不会自动清理旧文件。源数据变化较大时，建议使用新输出目录。
- 未被 Markdown 引用的图片仍会复制到 `Images/`，避免丢失 MinerU 可能漏挂的图。
- 源目录中的 PDF、JSON 和原始图片不会被修改。
- 建议先使用 `--limit 2 --show-samples 2` 检查清洗效果，再批量运行。

## 验证

脚本结束时会输出类似：

```text
完成：98 篇 Markdown，复制图片 1460 张，替换图片链接 1254 处。
清洗：删除 127 行，去重 17 行；残留版权/水印起始行 0 行。
索引：00_Index.md，共 98 条。
校验：1254 个图片链接，1254/1460 张图片被引用，断链 0，旧路径 0。
```

重点检查：

- `断链 0`
- `旧路径 0`
