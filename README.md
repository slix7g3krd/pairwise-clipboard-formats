# pairwise-clipboard-formats

## 领域

应用开发

## 主题

剪贴板多格式复制粘贴

## 说明

格式按多类型、内容按最新、粘贴按源格式。

## 目录

- `desktop/__init__.py`
- `desktop/clipfmt.py`：15 个函数已实现（六条修复 + 九个流水线入口）
- `tests/test_clipfmt.py`：15 个参数化用例
- `conftest.py`：把仓库根目录加入 `sys.path`

## 运行

```bash
python -m pytest -q
```

当前状态：15 个用例全部通过。
