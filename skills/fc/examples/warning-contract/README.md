# 警告行为核验

在已审查的本地代码上运行。使用 Python 3.10，依赖标准库，建议 CPython 3.10.16。进入解压后的 fc 技能根目录，或将 E 和 CLI 指向相应绝对路径。FC 的 CLI 命令使用解压包的 scripts/ao.py。源码树使用已安装的 bioopt fc 或 python3 -m bioopt fc。

```sh
E="$PWD/examples/warning-contract"
CLI="$PWD/scripts/ao.py"
python3 -I -B -S "$E/failclosed.py"
python3 -I -B -S "$E/replay.py"
python3 -B "$CLI" fc scan "$E/behavior" --package . --out NEW-SCAN
python3 -B "$CLI" fc run --scan NEW-SCAN --adapter "$E/adapter.py" --seed 13 --seed 227 --pairs 2 --no-monitor --out NEW-RUN
python3 -B "$CLI" fc report --scan NEW-SCAN NEW-RUN --out NEW-COVERAGE.json
python3 -I -B -S "$E/extract.py" .
```

每次使用空白工作目录与新结果路径。extract.py 的参数为包含 NEW-RUN 的目录。默认 FC 扫描完成时可返回退出码 0，即使部分用例发现差异。此处 9 例只有 demo_same 应等价，其余 8 例属于预期失败。加 --strict 时应退出非零。独立 replay 每种子先检查原版可重复，再比较所有策略。FC 遇首次差异可停止该例后续抽样，父进程 profiled 命中 checked_run，不能据此认定子进程函数覆盖或优化分支命中。全部计时仅为核验成本。

demo_moved 和 demo_line 改变警告来源。demo_message、demo_category、demo_reverse 改变消息、类别、顺序。demo_partial、demo_changed_args、demo_exc_type 改变升错后的部分写入、参数或异常类型。先查 first，再看 by_policy。default 策略的原生三步计数应为 [2, 0, 0]，真实函数可能不同。记录仅涵盖显式投影的值、异常、调用前后状态、下游和原生模块的警告登记表。唯一已加载模块及文件 SHA 用于来源归属，未模拟自定义 showwarning、跨线程、动态执行、日志或 C 标准错误。入口不接受无来源、歧义、损坏、缺项、超时及崩溃的结果。

适配器在当前用户权限下启动独立 Python 进程，不能替代系统隔离。只用受信代码和核准的合成消息，不能直接采集或共享用户数据与私有异常文本。
