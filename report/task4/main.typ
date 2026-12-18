#import "../nju-lab.typ": *

// 学术论文风格的三线表：无底色、无竖线，仅保留顶线、表头线和底线
#let phcell(c) = text(weight: "bold", font: nju-fonts.song)[#c]

#let paper-table(..args) = {
  let named = args.named()
  let cells = args.pos()
  table(
    inset: (x: 6pt, y: 5pt),
    stroke: none,
    align: (x, y) => if y == 0 { center + horizon } else { left + horizon },
    ..named,
    table.hline(stroke: 1pt),
    cells.first(),
    table.hline(stroke: 0.5pt),
    ..cells.slice(1),
    table.hline(stroke: 1pt),
  )
}

#let mytable = paper-table
#let yes = text(fill: rgb("#1a7f37"))[✔]
#let no = text(fill: rgb("#b42318"))[✘]

#show: nju-lab.with(
  title: "实验四：软件分析、测试与修复",
  subtitle: "南雍记账后端的静态分析、测试与缺陷修复",
  author: "雷业成",
  info: (
    "项目名称": "南雍记账",
    "学号": "241220106",
    "报告日期": "2026 年 12 月 18 日",
    "学生": "雷业成",
  ),
)

因为前端（React Native）基本是 Agent 生成的(前面有讲过），而且感觉前端测试不是很好测试，所以我在本实验里面主要是分析了后端的测试。

在上JYY的课的时候，发现他在用justfile这个工具，因此我也早早地把工作流迁移到了just，本实验添加的一些just测评command为：

#image("/assets/image-16.png")

下面是实验的正文：
= 软件分析
实验推荐使用Pylint、Bandit和大模型来完成代码的分析和检查：
1. Pylint 作为Python的静态检查器
2. 大模型：用于招到静态、固定规则难以招到的潜在bug和问题。
3. Bandit（形式化工具）：我查了一下，ESBMC 主要面向 C/C++，它的 Python 前端还是实验性质的，在我们实验里面不是很方面用，所以我用我换成了 Bandit。Bandit 是专门查 Python 安全问题的（硬编码密码、SQL 拼接、不安全的临时文件等），正好和 Pylint 偏代码质量的定位互补。

== 工具配置与运行

我之前在项目里面就支持了pylint的检查，只需要：

```bash  
just server-lint
```
就会触发：
```sh
cd server && uv run pylint app --disable=C0116
```

#image("/assets/image-17.png")


*Bandit*。不装进项目依赖，直接用 uvx 临时跑：

```sh
cd server && uvx bandit -r app
```
原始输出在 `analyze/raw/bandit_original.txt`。
在修复问题之后，再次允许
#image("/assets/image-19.png")

*Claude*。我写的提示词在 `analyze/Claude/prompt.md`
部分提示词是：“
你是一名资深 Python 后端工程师兼安全审计员。下面是一个多人共享记账软件的后端.... 最后所有东西以Json格式输出”

不过我发现其实根本不需要这么复杂的提示词，简单点的提示词效果其实完全差不多。
#image("/assets/image-18.png")Claude的输出在 `analyze/Claude/raw_output.json`。
== 植入缺陷

我让Agent植入了一些缺陷，他给我写了一个Patch，故意地给加上了一些缺陷，方便实验的进行：
`analyze/planted.patch`（git apply 就能复现）：

#mytable(
  columns: (auto, auto, 1fr, auto),
  table.header([#phcell[编号]], [#phcell[CWE]], [#phcell[植入内容]], [#phcell[位置]]),
  [P1], [CWE-476 空指针解引用], [`get_book_role` 里查不到成员时直接 `return m.role`，`m` 为 `None`], [deps.py:44],
  [P2], [CWE-89 SQL 注入], [分类筛选改成 `text(f"records.category = '{category}'")` 字符串拼接], [query.py:76],
  [P3], [CWE-772 资源泄漏], [导入截图时 `open(f"/tmp/import_{name}", "wb")` 写了不关], [imports.py:94],
  [P4], [CWE-798 硬编码凭据], [加了个调试后门 `DEBUG_TOKEN`，带这个 token 直接以 1 号用户登录], [deps.py:9],
  [P5], [CWE-390 吞掉异常], [幂等提交里 `except Exception: pass` 包住 `commit()`], [services.py:249],
  [P6], [CWE-682 计算错误], [月末边界写成 `datetime(year, mon + 1, 1)`，12 月会变成 13 月], [services.py:79],
)


== 检测结果
因为项目之前在开发的时候就有一些本地的测试（也是让Agent实现的，以提升代码的鲁棒性），但是在这些让LLM生成的新bug漏洞，覆盖的效果却很低（当然也是合理的，因为LLM写测试的时候当然也是根据旧代码来写的，但是Patch了之后就得到了新的代码）

#mytable(
  columns: (auto, 1fr, auto, auto, auto, auto),
  table.header([#phcell[编号]], [#phcell[缺陷]], [#phcell[Pylint]], [#phcell[Bandit]], [#phcell[Claude]], [#phcell[原有测试]]),
  [P1], [None 解引用], no, no, yes, yes,
  [P2], [SQL 注入], no, no, yes, no,
  [P3], [文件没关], [#yes R1732], [#yes B108], yes, no,
  [P4], [硬编码 token], no, [#yes B105], yes, no,
  [P5], [吞掉异常], [#yes W0718], [#yes B110], yes, no,
  [P6], [13 月], no, no, yes, no,
  table.cell(colspan: 2)[*合计*], [2/6], [3/6], [6/6], [1/6],
)

几点观察： 结果只有Claude自己招到了所有的bugs和潜在漏洞，说明LLM牛逼。 但是传统的测试不需要烧Token，而且没有幻觉，不需要质疑和检查正确性。



== 评估真/假阳性

对于每个工具我人工核对+Agent复核了它说的内容，我细看了一下

#mytable(
  columns: (auto, auto, auto, auto, 1fr),
  table.header([#phcell[工具]], [#phcell[真阳性]], [#phcell[假阳性]], [#phcell[误报率]], [#phcell[说明]]),
  [Pylint], [3], [2], [40%], [只统计 E/W 级别和资源类 R 级别；C 级风格提示不算],
  [Bandit], [3], [1], [25%], [原始代码只报 1 条，就是那条假阳性],
  [Claude], [12], [5], [29%], [18 条里有 2 条说的是同一处，合并成 1 条],
)

Pylint 额外找到的真问题是 `books.py:328` 的 `raise ... ` 没带 `from exc`（W0707），丢了原始异常链，不算严重但确实该改。Claude 额外找到了 6 个原始代码里的真问题，后面"缺陷修复"那节修的基本都是它们：

+ 新增记录的金额用 `float` 接收再 `round`，`1.005` 会被悄悄存成 1.00 元（schemas.py:36）；
+ 新增记录的发生时间没换算成北京时间，`23:30+00:00` 原样存成 23:30（records.py:98）；
+ 状态转换"先比较版本号再改"，两个请求同时到会都成功，乐观锁形同虚设（records.py:251）；
+ 转让所有者后检查"恰好一个 owner"，但 Session 没开 autoflush，查到的是改之前的数据，这个检查永远通过（books.py:374）；
+ 设置储钱目标和注册用户都是"先查有没有再插入"，并发时会撞唯一约束直接 500（goals.py:86、auth.py:16）。

其中前 4 条我在实验三写完时自查过，记在了 `server/README.md` 的"已知问题"里，当时没来得及修；第 5 条并发插入是真没想到。Claude 在不知道 README 的情况下把这 4 条全找出来了，这一点还是挺让我意外的。

== 误报原因分析

几个工具的假阳性原因各不相同，挺有代表性：

+ Pylint：不理解"有副作用的 import"。 `db.py` 里在 `init_db` 函数中 `from app import models`，目的是让模型类注册到 `Base.metadata` 上，变量本身确实没用。Pylint 报了 unused-import（W0611），又因为 `models` 也 import 了 `db`，再报一个循环导入（R0401）。但这个 import 写在函数里，是故意延迟导入来避免循环的。这类误报的根源是 Pylint 只看语法层面"名字有没有被用到"，不知道 SQLAlchemy 靠导入时的副作用工作。

+ Bandit：只认模式，不看上下文。它报 `records.py:49` 的 `assert role is not None`，理由是"`python -O` 运行时 assert 会被去掉"。规则本身没错，但上一行的 `can_do("read", role)` 已经保证 `role` 不是 `None` 了，这个 assert 只是给类型检查器看的。不过说实话这条误报也提醒了我：用 assert 表达业务约束确实不好，修复时我把它改成了显式判断。

+ Claude：不知道需求文档里的约定。 它的 5 条误报，基本都是"按一般常识这是问题，但我们的需求就是这么定的"：

因为我在提示词里写了一部分业务约定，但没法把整份需求都塞进去，模型就会按照厂里来推断。但是Claude自己的Confidence还挺有参考价值：标"高"的 10 条、标"中"的 2 条全是真问题，他说confidence为low的里面才有假阳性。

== 工具对比与推荐

#mytable(
  columns: (auto, 1fr, 1fr, 1fr),
  table.header([#phcell[]], [#phcell[Pylint]], [#phcell[Bandit]], [#phcell[Claude]]),
  [擅长], [代码规范、异常处理、资源管理], [安全相关的固定模式], [跨函数的逻辑、并发、业务约定],
  [不擅长], [需要知道取值的问题], [模式之外的变体（如 P2）], [极端边界输入；结果不稳定],
  [速度], [几秒], [一秒以内], [几分钟],
  [可重复], [完全可重复], [完全可重复], [每次输出不一样],
  [适合放在], [CI 每次提交], [CI 每次提交], [合并前人工审查时],
)

我的推荐组合是：Pylint + Bandit 放进 CI 当守门员，两者都快、结果稳定、误报可以用行内注释精确屏蔽；*大模型用来做定期或合并前的代码审查*，它能看懂业务，找到的问题质量最高，但结果需要人逐条核对，不能直接当门禁；最后再配上模糊测试，专门兜底意外输入。

= 软件测试

== 单元测试

*测试对象*：`services.py` 里"时间与金额口径"这一组函数（第 37–95 行）：`amount_to_cents`（金额字符串转分）、`cents_text`（分转字符串）、`month_bounds`（"YYYY-MM" 转月份起止时间）、`to_beijing`（时区换算）、`now_beijing`、`clean_rid`（清洗幂等键）。选它们是因为全项目所有涉及金额和时间的接口都依赖这几个函数，它们错了影响面最大。

*测试方法*：等价类划分 + 边界值。比如金额：

- 合法等价类：整数、一位小数、两位小数、带前导 0、上限 `1000000.00`；
- 非法等价类：负数、0（默认不允许）、三位小数、科学计数法、带空格、全角数字、`None`、超过上限 `1000000.01`、超长数字串；
- `allow_zero=True` 时 0 合法。

月份测了 1 月、12 月（跨年）、2 月闰年/平年、`2026-13`、`2026-1` 格式错误等；时区测了 UTC 23:30 跨天到北京时间次日 07:30、无时区原样返回等。

*结果*：一共 51 个用例，脚本是 `test/scripts/test_unit_money_time.py`，运行命令：

```sh
cd server && uv run pytest tests/test_unit_money_time.py --cov=app.services --cov-branch --cov-report=term-missing
```

修复前，`"9" * 5000` 这个用例失败了——预期返回 422，实际抛出 `ValueError: Exceeds the limit (4300 digits)`。Python 3.11 之后 `int()` 默认拒绝转换超过 4300 位的字符串，而原来的正则 `[0-9]+` 不限长度。这个问题会在后面修复。

修复后 51 个全部通过。覆盖率报告里 `services.py` 的未覆盖行全部在第 100 行之后（那是权限、通知等其他函数，不在本次单元测试范围内），被测的第 37–95 行*语句覆盖和分支覆盖都是 100%*。日志在 `test/unit_before_fix.txt` 和 `test/unit_after_fix.txt`。

== 集成测试

*测试对象*：从注册到月底结算的完整流程，串起了 8 个模块：账号（auth）→ 账本与成员（books）→ 收支记录（records）→ 预算（budgets）→ 查询统计（query）→ 结算（settlements）→ 操作记录（audits）→ 通知（notifications）。

*集成策略*：自底向上。auth 和 books 是最底层的，其他模块都要用它们的输出（token、book_id），所以先集成它们，再往上一层层加。每一步只通过 HTTP 接口驱动，不直接碰数据库，上一步的输出就是下一步的输入，任何两个模块之间的接口对不上，后面都会挂。

*场景*：alice 建账本，bob 和 carol 用邀请码加入，alice 把 bob 设为管理员；三人各记几笔支出和一笔收入；设 120 元预算，再记一笔 0.99 元把使用率推过 80%；做组合查询并检查分类合计等于总额；bob 发起结算，三人平摊 101.00 元；结算后再撤回已结算记录要返回 409；检查操作记录里有创建、提交、改角色、结算等动作；最后检查 carol 收到了预算提醒和结算通知，能标记已读，而 bob 不能去标记 carol 的通知。

#mytable(
  columns: (auto, 1fr, 1fr, auto),
  table.header([#phcell[步骤]], [#phcell[预期]], [#phcell[实际]], [#phcell[结果]]),
  [1 账号], [注册、登录成功，错误密码 401], [一致], yes,
  [2 账本], [加入后三人都是成员，bob 为 admin], [一致], yes,
  [3 记录], [提交后状态为 posted], [一致], yes,
  [4 预算], [使用率超过 80% 产生提醒], [一致], yes,
  [5 查询], [分类合计 = 总额], [一致], yes,
  [6 结算], [结算金额 10100 分，结算后撤回 409], [一致], yes,
  [7 审计], [包含 create/submit/change_role/settle], [一致], yes,
  [8 通知], [carol 有 "80%" 和 "结算" 两条，他人标记 403/404], [一致], yes,
)

脚本在 `test/scripts/test_integration_flow.py`，修复前后都通过。

== 模糊测试

实验里面我用的是 Hypothesis，自动生成大量随机输入去打被测代码，出错后还会自动把输入缩减到最小，而且直接跑在 pytest 里，接 CI 很方便。

我在Agent的辅助之下，写了4个模糊测试目标（`test/fuzz/test_fuzz_api.py`），每个默认跑 2000 个随机样例，测试的属性是服务器端不能return 500：

#mytable(
  columns: (auto, 1fr, 1fr),
  table.header([#phcell[目标]], [#phcell[输入]], [#phcell[断言]]),
  [`amount_parser`], [任意字符串、超长数字串], [要么返回分，要么 422],
  [`query`], [查询接口的金额、时间范围、分类参数], [不出现 500],
  [`budget`], [`YYYY-MM` 形式的任意月份], [不出现 500],
  [`create_record`], [任意金额 + 任意带时区的时间], [不出现 500，且存的是北京时间],
)

出错时 `fuzz/harness.py` 会把触发崩溃的请求保存成 JSON 放进 `fuzz/crashes/`，再用 `fuzz/repro.py` 逐个重放复现。

说一下实话：一开始只用 Hypothesis 默认的随机字符串和时间，跑了很多轮都没崩。后来我手动试了几个极端值，发现有苗头，才专门加了靠近特殊年份的时间加时区等生成策略，之后就很快找到了。所以模糊测试也不是撒手不管就行的，生成器写得好不好很关键。
最后招到一些崩溃例子，比如说，在金额特别长的时候，int会超过尾数上限。 

> 实际上，这个对于实际生活没有用，因为金额基本是不可能超过python int的上限的。纯纯扯淡，但是为了作为一个例子，我还是在报告里面加上了这个（）
 
== CI

CI 用 GitHub Actions，每次推送到 main 或者向 main 提 PR 时自动跑。为了不浪费时间，只改了前端或报告时不触发。完整配置如下：

运行成功的截图：

#image("/assets/image-15.png")

= 缺陷修复

一共发现并且检查了9处问题，对于主要的问题，我都设置了回归检查。下面是一些景点的例子：
（完整的内容还是看代码吧）
== 金额存储bug
Claude 发现新增记录的接口里金额是float，1.005会被round成1.00元导致金额被吞掉。

```python
# 修复前 schemas.py
def yuan_to_cents(value: float) -> int:
    return int(round(value * 100))

class RecordIn(BaseModel):
    amount: float = Field(gt=0, le=1000000.00)
```

```python
# 修复后
class RecordIn(BaseModel):
    amount: str
# records.py
cents = amount_to_cents(body.amount)
```

== 金额和时间上的一些Corner Cases
通过模糊测试发现：
```python
_AMOUNT_RE = re.compile(r"[0-9]+(\.[0-9]{1,2})?")
def to_beijing(value):
    ...
    return value.astimezone(BEIJING).replace(tzinfo=None)

def month_bounds(month):
    ...
    start = datetime.datetime(year, mon, 1)
    end = datetime.datetime(year + (mon == 12), mon % 12 + 1, 1)
```

```python
# 修复后
_AMOUNT_RE = re.compile(r"[0-9]{1,12}(\.[0-9]{1,2})?")
def to_beijing(value):
    ...
    try:
        return value.astimezone(BEIJING).replace(tzinfo=None)
    except OverflowError:
        raise HTTPException(status_code=422, detail="时间超出可表示范围") from None

def month_bounds(month):
    ...
    try:
        start = datetime.datetime(year, mon, 1)
        end = datetime.datetime(year + (mon == 12), mon % 12 + 1, 1)
    except ValueError:
        raise HTTPException(status_code=422, detail="月份超出可表示范围") from None
```

金额上限是 1000000.00，整数部分 7 位就够了，限制成 12 位是给前导 0 留点余地。

== 新增记录没有换算时区

Claude发现：`occurred_at=body.occurred_at` 直接存，带时区的时间没转北京时间。这不只是显示错，还会让记录落到错误的月份，影响预算和结算。修复就是一行：`occurred_at=to_beijing(body.occurred_at)`。回归测试用的是 `2026-10-31T23:30:00+00:00`，应该存成 11 月 1 日 07:30——正好跨月，修复前会算进 10 月。

= 大模型使用过程与体会

这次实验我用的是 Claude Code，主要在这些地方使用：
1. 作为Coding Agent来帮我写一些内容（比如给我设计一个南大风格 的报告、给我写一些用于打包的脚本、写一些基本的测试脚本等等），在Agent Native的时代，我觉得没有必要为了使用Agent而羞耻，我大方地承认我很多地方用了Agent，但是我也要Claim我在做实验的时候（包括写报告）也是花费了很多的心血和努力。
2. 作为实验的一部分（实验报告里面说的Agent检查代码等），他检查到了一些真的错误，并且帮我生成了一些Patch来测试漏洞。

