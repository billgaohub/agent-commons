# TV-02 STATE 确定性投影一致性

任务：在干净检出上运行 `python3 scripts/render_state.py --check`，
确认 `state/STATE.md` 与 `transitions/` 的确定性投影一致，并核对
STATE.md 每一行都能追到对应 `transition_id`。

提交内容：commit SHA、命令输出、逐行追溯结果（state key → transition_id）。
验收标准：审核人重跑一致，且追溯无缺行。
