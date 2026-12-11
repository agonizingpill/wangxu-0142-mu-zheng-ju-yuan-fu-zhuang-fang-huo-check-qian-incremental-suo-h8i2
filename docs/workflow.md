# 业务操作路径

河岸黑匣剧院装台前需回查衣物防火检查、装台区适用条件及作废记录。服装员扫描旧实物标签，装台审核席发布证据索引，检索端只返回当日可用检查票。

| 接续来源 | 操作 | 可核验结果 |
|---|---|---|
| 上游登记 | `stage-area` | `{"proof_class": "front", "cabinet": "河岸黑匣/8m"}` |
| stages | `garment-tag` | `{"entry_key": "blue-4", "handling": "isolate-solvent"}` |
| garments | `fire-check` | `{"grade": "passed", "validity_days": 31}` |
| checks、stages | `shelf-rule` | `{"subject": "东柜", "accepted": 1}` |
| shelf_rules | `wardrobe-index-mark` | `{"proof_state": "ready", "release_scope": "东柜"}` |

先执行 `python3 -m app demo`。示例会在临时数据库内重放当前结果、传入脏输入、撤回源记录、重新读取下游结果。`fixtures/desk.json` 可作为真实输入格式示例。


`publish-wardrobe-index` 需要 `mark` 与上次写入游标 `previous`。`rollback-wardrobe-index` 需要线上 `expected` 与 `generation` 目标代。`withdraw-fire-check` 写入作废记录，之后任何代际都无权回显对应检查票。

## 洗护交班

散场后领班按场区查当天要洗的戏服，再开洗护交班单。柜位取自已发布检查票对应的存放条件（`shelf-rule.subject`），洗法取自实物标签（`garment-tag.handling`），班次取自两班名册。

| 操作 | 作用 | 可核验结果 |
|---|---|---|
| `wash-roster` | 查票接口：场区当日全部可洗戏服 | `item_count`、`isolate_count`、`cabinet_count` |
| `wash-handover` | 当班分工草稿或已签交班单 | `items`、`assignments`、`isolate_bags` |
| `sign-wash-handover` | 签字开单（同班同日只签一份） | `sheet`、`digest` |
| `crew-wash-handover` | 凭班号查该班每件归属、柜位与隔离袋 | `items`、`cabinets`、`isolate_bags` |

`sign-wash-handover` 接收 `stage`、`on`、可选 `shift`（默认 `当班`）与可选 `crews`（默认 `甲班`/`乙班`）。两班各接一半；同一柜不拆给两班，因此共开一柜不会发生在已签分工内。同班内普通衣排在隔离衣之前，换洗法只发生一次集中清场。`isolate_bags` 按当前仍可洗的隔离衣件数报。

签字后收到某件戏服的晚到撤票记录，`inspect-wash-handover` 与 `crew-wash-handover` 仍保留原班号、原柜位，并把该件标为 `stopped`；`stopped_items` 计数，`isolate_bags` 相应减少。重复提交同一分工返回同一份交班单；改动名册后再签会被 `already_signed` 拒绝。

用 `python3 -m app --database ./data/wash.sqlite3 seed-wash` 安装四十件示例（东西两柜各十件普通衣、十件隔离衣，普通衣先编票号）。
