# PaperScope：中国大陆高校经济与金融期刊发表统计

这是一个可复现的 Python + 静态网页项目：

- 从 **OpenAlex** 抓取 2018—2026 年指定期刊的论文元数据，并允许使用人工核验表修正机构错误；
- 只保留 **中国大陆**、机构类型为 `education` 的高校；
- 同一篇文章中，同一所高校出现多次也只计 **1 篇**；
- 网页支持任意组合期刊，实时汇总高校发表数量；
- 支持高校搜索、排序、详情查看和 CSV 导出。

当前已生成的数据：

- 期刊：61 本/板块
- 论文：4,070 篇
- 大陆高校：237 所
- 待核验署名记录：1,063 篇
- 统计区间：2018—2026

## 立即运行

### 1. 安装依赖

```powershell
python -m pip install -r requirements.txt
```

### 2. 打开网页

最简单的方式是直接双击 `index.html`。如果浏览器限制本地脚本，也可以运行：

```powershell
powershell -ExecutionPolicy Bypass -File .\serve.ps1
```

浏览器会打开 `http://127.0.0.1:8765/`。

## 重新抓取数据

抓取 2018 年至当前年份：

```powershell
powershell -ExecutionPolicy Bypass -File .\update_data.ps1
```

强制忽略缓存并重新抓取：

```powershell
powershell -ExecutionPolicy Bypass -File .\update_data.ps1 -Refresh
```

或者直接使用 Python：

```powershell
python fetch_data.py --from-year 2018 --to-year 2026
```

已有缓存位于 `data/cache/`，正常情况下不会重复下载同一期刊、同一时间范围的数据。

如果 OpenAlex 免费额度紧张，可以申请 API key：

```powershell
$env:OPENALEX_API_KEY = "你的 key"
python fetch_data.py --from-year 2018 --to-year 2026 --refresh
```

也可以设置联系邮箱进入 OpenAlex polite pool：

```powershell
$env:OPENALEX_MAILTO = "你的邮箱"
```

## 网页操作

1. 在“期刊选择”中勾选一本或多本期刊；
2. 例如只勾选 `JOE`，结果就是 2018—2026 年 JOE 论文中的大陆高校及篇数；
3. 在“高校发表榜”中搜索机构；
4. 点击高校行，查看该校在每本已选期刊上的分布、论文题目和该校作者姓名；
5. 在高校详情中点击某本期刊（例如 JOE），只显示该校在该刊的论文和对应作者；
6. 标有“待核验”的论文可展开查看 OpenAlex 原始署名依据；
7. 使用“下载待核验表”或“完整署名表”逐条核对 DOI 官方页面；
8. 点击“导出 CSV”，导出当前筛选结果。

网页默认选中所有有数据的期刊。

## 统计口径

### 论文范围

- 时间：`2018-01-01` 至 `2026-12-31`
- OpenAlex 文献类型：`article`、`review`
- 排除：`is_paratext = true` 的条目
- 排除非研究性条目：Comment、Reply、Rejoinder、Corrigendum、Correction、Erratum、Editorial、Introduction
- 期刊通过 OpenAlex source ID 和 ISSN 固定，不只依赖期刊名称搜索

### 大陆高校

同时满足：

```text
country_code = CN
type = education
```

因此：

- 香港、澳门、台湾机构不计入；
- 中科院等 `government` / `facility` 类型机构不计入；
- 个别 OpenAlex 错标为教育机构的研究院已加入 `config/institution_exclusions.txt` 手工排除。

### 去重规则

一篇文章内，每所高校最多计 1 篇：

```text
同一篇文章
+ 同一所厦门大学
+ 3 位厦门大学作者
= 厦门大学计 1 篇
```

一篇文章有多所大陆高校时，每所高校各计 1 篇。当前口径是 **全计数法**，不按作者人数或合作学校数量分摊。

### Management Science

`MS` 属于金融学 A2，只统计 OpenAlex `primary_topic.subfield` 为 `Finance` 的 Management Science 论文。

## 期刊配置

期刊清单位于：

```text
config/journals.json
```

当前结构：

| 类别 | 数量 |
|---|---:|
| 经济学 A1 | 22 |
| 经济学 A2 | 14 |
| 经济学 A3 | 14 |
| 金融学 A1 | 3 |
| 金融学 A2 | 5 |
| 金融学 A3 | 3 |

其中金融学 A2 包括 MS Finance、JFQA、RF、RAPS、RCFS；金融学 A3 包括 Mathematical Finance、Journal of Financial Intermediation、Journal of Financial Markets。

修改期刊后，运行：

```powershell
python fetch_data.py --from-year 2018 --to-year 2026
```

## 文件说明

```text
fetch_data.py                抓取、清洗、聚合并生成网页数据
institution_rules.py         高校中文名覆盖与手工排除规则
config/journals.json         44 本期刊/板块配置
config/institution_name_overrides.json
                             高校中文名称覆盖
config/institution_exclusions.txt
                             非大学机构排除列表
config/affiliation_overrides.json
                             已人工核验的作者机构修正表
config/article_filters.json  非研究性论文标题排除规则
config/accepted_papers.json  已接收/待刊论文人工核验清单
index.html                   网页入口
static/app.js                前端筛选、汇总、详情和导出
static/styles.css            页面样式
data/ranking-data.json       完整结构化数据
data/ranking-data.js         网页直接读取的数据
data/affiliation-audit.csv   高风险/待核验署名记录
data/affiliation-audit-full.csv
                             全部大陆机构作者署名审计数据
data/cache/                  按期刊和时间范围缓存的原始 OpenAlex 数据
tests/test_pipeline.py       去重、筛选、聚合和数据质量测试
update_data.ps1              更新数据脚本
serve.ps1                    本地网页服务器
```

## 测试

```powershell
python -m unittest discover -s tests -v
```

## 署名核验

系统会为作者单位自动标记以下风险：

- 同一作者被关联到多所大陆高校；
- 同一作者出现多个原始署名字符串；
- 原始署名中出现 conference、workshop、summer institute、thank 等疑似致谢内容。

网页中的“待核验”论文可以展开查看每个作者的 OpenAlex 原始署名。下载 `affiliation-audit.csv` 后，可按 DOI 打开官方页面确认；确认后的修正写入 `config/affiliation_overrides.json`，以后重算不会被覆盖。

当前已经人工修正：

- 余淼杰在 JIE 2021 论文中仅保留北京大学，移除错误关联的中山大学；
- AER 2024 *Misallocation under Trade Liberalization* 的 Rochester、LSE、CUHK 作者被 OpenAlex 误挂了北大、复旦、清华，现已移除这些大陆机构；
- JIE 2021 *Do multinationals transfer culture?* 的 Yifan Zhang 官方单位为香港中文大学，OpenAlex 因同名作者身份合并错误加入了中山大学，现已移除中山大学归属。

## 已接收 / 待刊论文

OpenAlex 和 Crossref 通常只能覆盖已经有 DOI 或已经 Online First 的论文，无法完整覆盖“已接收但尚未上线”的论文。因此项目增加了人工核验清单 `config/accepted_papers.json`：

```json
{
  "papers": [
    {
      "id": "accepted-2026-example",
      "journal_key": "ms",
      "year": 2026,
      "title": "论文题目",
      "doi": "",
      "source_url": "出版社或作者主页的接收证明链接",
      "authors": [
        {
          "name": "作者姓名",
          "openalex_institution_ids": ["I47720641"]
        }
      ]
    }
  ]
}
```

添加后重新运行 `fetch_data.py`，该论文会：

- 计入对应期刊和高校；
- 在网页中标记为“已接收/待刊”；
- 自动和已上线论文按 DOI 去重；
- 在署名核验表和导出结果中保留。

## 署名单位口径

当前统计采用“论文发表时的署名单位”，不按作者现在的任职单位回填历史论文。例如同一学者早年在其他大学发表的论文，不会因为后来跳槽而转给新单位。

## 数据限制

- OpenAlex 对最新期刊的收录可能晚于出版社官网，2026 年数据尤其可能仍在更新；
- 机构归属取决于 OpenAlex 对作者 affiliation 的解析质量；OpenAlex 有时会把致谢、会议名单或合作者单位错误写入作者单位；
- 作者只写“某大学某学院”而未正确链接到 OpenAlex 机构时，可能漏计；
- 作者姓名使用 OpenAlex 署名解析结果，英文名拼写可能与个人主页不同；同名作者不自动合并；
- 当前只统计 OpenAlex 能识别到 `CN + education` 机构的论文；
- 若需要和学校官网、人事名录或期刊官网逐篇核对，可继续增加人工审核表。

## 后续可扩展

- 加入年份筛选器和逐年趋势图；
- 按 A1/A2 加权而不是简单篇数合计；
- 按院系/商学院而不是整所高校统计；
- 增加期刊官网或 Crossref 交叉核验；
- 导出 Excel 多工作表版本。
