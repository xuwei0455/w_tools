# w_tools

w_tools 收录用于自动化 Codex 日常操作的 hooks。目前只有一个，后续会按需增加。

## 现有 hook

[turn_tokens](hooks/turn_tokens.py) 在每轮结束时由 `Stop` 事件触发。它读取本地会话日志，显示本轮 token 总量，并列出主代理及用量最高的三个子代理各自的消耗。其余子代理合并为 `Other`。

## 安装和更新

在 macOS 或 Linux 上使用 Python 3.8 及以上版本。进入本仓库根目录，运行以下命令安装或更新 `turn_tokens`。

```sh
python3 install.py
```

安装器默认使用 `~/.codex`，设置了 `CODEX_HOME` 时使用该目录。安装器将脚本复制到 `w_tools/turn_tokens.py`，并在该目录下的 `hooks.json` 中注册。安装一次即可在各项目中使用。安装或更新后，在 Codex 中用 `/hooks` 检查并信任该 hook。

如果已有项目级安装，先执行 `python3 install.py /path/to/project --uninstall`，避免重复统计。

卸载命令如下。

```sh
python3 install.py --uninstall
```

仅在单个项目中使用时，运行 `python3 install.py /path/to/project`。安装器会在该项目的 `.codex` 目录注册脚本。Git 项目请传入仓库根目录。

## 手动查询用量

在仓库根目录运行以下命令，查看指定会话的最近一轮。追加 `--turn TURN_ID` 可查询指定轮次。

```sh
python3 turn_tokens.py --session SESSION_ID
```

日志目录默认为 `~/.codex/sessions`。设置了 `CODEX_HOME` 时，脚本读取 `$CODEX_HOME/sessions`。

## 添加 hook

将独立脚本放在 `hooks/` 下，在 [install.py](install.py) 中补充对应的事件注册、安装和卸载逻辑。根目录的 `turn_tokens.py` 是指向现有脚本的符号链接，供命令行调用和 Python 导入。

[MIT 许可证](LICENSE)
