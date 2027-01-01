# 复审简报（给 Claude Code / Codex 两方独立复审）

仓库：`/opt/ftseek/FTSeek-US`（DB: `data/ftseek_us.db`；生产 DA prompt 在 `/root/.hermes/skills/deep-stock-analysis/scripts/llm_synth.py`）
主文档：`docs/debates/DEB-20261226-ambition-review-chain.md`（先完整读它）

## 你的角色

独立第三方复审（不是复述主文档）。任务是**对抗性检验**：找出主文档里被夸大、被算错、或前提不成立的地方，以及它遗漏的最大盲区。

## 必做（每条都要真跑命令，不许凭记忆）

1. 独立复算主文档"数据与实证"段的三组数字（13.9/11.8/4.9；A10 已平笔数；`data/da_crosssection_replay.jsonl` 的三行合计）。
2. 独立验证主文档"已有基础设施"段的每一条 grep 声明（行号/是否存在/是否真是消费路径）。特别核：`app/llm/prompts/deep_target_analysis.py` 是否死代码、生产 DA prompt 是否在 skill 仓、`tripwire_checker` 是否仅影子（grep 配置实值）。
3. 验证主文档对 DEB-20261106 §43/§44、DEB-20261114 `selection-discrimination`、DEB-20261225 §11（K4 更正）的引用是否忠实原文。
4. 对方案 A/B/C 各判：**成立/需修正/应否决**，并给出你自己的排序与理由。
5. 指出主文档的**最大遗漏**（不超过 3 条，按重要性排序）。
6. 明确写出你**不同意**的每一条（含理由+证据命令），以及"若只有一次裁决机会，你只保留哪一条"。

## 输出

- 写到 `docs/debates/patches/REVIEW-20261226-<你的名字>.md`（claude-code 用 `REVIEW-20261226-claude-code.md`，codex 用 `REVIEW-20261226-codex.md`）
- 中文，≤600 字，结构固定为五节：
  1. 我独立复算的数字（含命令）
  2. 被推翻/需修正的前提（逐条）
  3. 方案 A/B/C 判定 + 我的排序
  4. 最大遗漏（≤3条）
  5. 只保留一条时我保留哪条 + 理由

## 纪律

- 每条事实声明必须附实际命令输出摘要，不可虚构代码库/DB 内容。
- 不改主文档任何内容，只写你自己那个文件。
- 不改任何生产代码/DB/配置；只读。
