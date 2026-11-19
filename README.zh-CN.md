# semantic-modeling-harness

[English](README.md) | 中文

检查“语义模型”和“真实代码”是否一致的工具。被测代码用什么语言写都可以。

这里的“语义模型”指照着代码写出的形式化描述，不是机器学习里的模型。

仓库名和命令名 `smh` 都是暂定的，可以改。

## 它解决什么问题

对一段代码做形式化证明，通常先做语义建模：把它的逻辑写成一个语义模型，再证明语义模型满足某些性质。这样证明的是语义模型，不是代码。如果语义模型和代码不一致，证明就落空了。

这个工具做的是中间那一步：拿同一批输入，分别交给语义模型和真实代码，比较两边的结果。不一致的输入会被列出来，每一条都是一个具体的反例。

## 为什么不绑定语言

工具和被测代码之间只通过一种格式交流：每行一个 JSON。

```
工具 → 被测对象   {"id": 7, "input": {...}}
被测对象 → 工具   {"id": 7, "output": {...}}
```

只要能读一行 JSON、写一行 JSON，就能接入。语义模型和各种语言的实现用的是同一套接法，工具不需要知道对方是什么语言。详见 [docs/protocol.md](docs/protocol.md)。

`examples/gate` 里同一个权限关卡写了三遍，分别用 Python、JavaScript 和 C，都对着同一个语义模型检查。

## 快速开始

需要 Python 3.9 以上，没有第三方依赖。例子另外用到 `node` 和 `cc`。

```bash
python3 -m smh check examples/gate/smh.json
```

输出：

```
ok        python: agrees with the semantic model on all 126 cases
ok        javascript: agrees with the semantic model on all 126 cases
ok        c: agrees with the semantic model on all 126 cases
```

再看一个故意写错的实现（审批通过后跳过了守卫）：

```bash
python3 -m smh check examples/gate/smh.buggy.json
```

```
MISMATCH  javascript-buggy: 4 of 126 cases differ from the semantic model
  input          {"decision": "ask", "approval": "granted", "hasAgent": true, "guards": [true]}
  semantics      {"runs": false}
  implementation {"runs": true}
  ...
```

退出码：`0` 全部一致，`1` 有不一致，`2` 工具自身出错（比如被测对象启动不了）。

## 四个命令

| 命令 | 作用 |
|---|---|
| `smh count <domain>` | 输入空间一共有多少种情况。 |
| `smh enumerate <domain>` | 把所有情况打印出来，每行一个。 |
| `smh check <config>` | 用语义模型和/或判定器检查各个实现，报告不一致的地方。 |
| `smh trace pin\|check <file> --root <dir>` | 记录或检查语义模型对应的源码片段有没有变。 |

`check` 和 `enumerate` 都支持 `--sample N --seed S`：输入空间太大时只抽查 N 种情况，同一个种子抽到的情况相同。

## 接入自己的项目

需要三样东西：

1. **输入空间**（`domain.json`）：每个输入字段可能取哪些值，以及比较哪些输出字段。支持的类型有 `bool`、`enum`、`int`（闭区间）、`optional`、`list`（限定最大长度）、`record`。
2. **语义模型**：一条命令，按上面的格式读输入、写输出。可以是 Lean 语义模型导出的可执行文件，也可以先用别的语言写一个参照版本。如果正确答案不止一个，就换成或者再加上一个**判定器**，见下一节。
3. **实现**：一条或多条命令，同样的格式，内部调用真实代码。

把它们写进一个配置文件：

```json
{
  "domain": "domain.json",
  "semantics": "python3 semantics.py",
  "implementations": {
    "javascript": "node impl_js/probe.js",
    "c": "python3 impl_c/probe.py"
  }
}
```

命令在配置文件所在的目录下执行。

## 判定模式

上面的做法叫计算模式：语义模型自己算出答案，工具比较两边是否相等。它要求每个输入只有一个正确答案。

有些规约允许多个正确答案，比如“从空闲的 agent 里任选一个”，或者只说明答案必须满足什么条件，不说明怎么算。这时用判定模式：工具先跑实现，再把输入和实现给出的答案一起交给**判定器**，由判定器回答接受还是拒绝。

```
工具 → 判定器   {"id": 7, "input": {...}, "output": {...}}
判定器 → 工具   {"id": 7, "verdict": "reject", "reason": "agent 0 is not free (free agents: [1])"}
```

配置里写 `judge`。`semantics` 和 `judge` 至少要有一个，也可以同时有：答案唯一的字段列进 `observe` 交给语义模型比较，其余的交给判定器检查。

```json
{
  "domain": "domain.json",
  "semantics": "python3 semantics.py",
  "judge": "python3 judge.py",
  "implementations": {"lowest-first": "python3 probe.py lowest"}
}
```

`examples/dispatch` 里有两个实现，一个选编号最小的空闲 agent，一个选编号最大的。两个答案不同，但都合规，所以都通过检查；如果只用计算模式，其中一个会被误报。另一个写错的实现忘了排除预留的 agent，结果被判定器拒绝：

```bash
python3 -m smh check examples/dispatch/smh.buggy.json
```

```
MISMATCH  ignores-reserved: 6 of 60 cases differ from the semantic model
  ...
REJECTED  ignores-reserved: the judge rejects 11 of 60 answers
  input          {"busy": [false, false], "reserved": 0}
  implementation {"agent": 0, "queued": false}
  reason         agent 0 is not free (free agents: [1])
  ...
```

在 Lean 里，判定器通常就是对规约做 `decide`：`def judge (i : Input) (o : Output) : Bool := decide (Spec i o)`。`decide` 保证返回 true 当且仅当 `Spec i o` 成立，所以不需要另外证明执行版本和规约等价。

判定模式只能发现违反规约的答案。规约写得松，有 bug 的答案也会被接受。

## 追踪源码变化

语义模型是照着某个版本的源码写的。源码一改，语义模型可能就过时了。`trace.json` 记录每个语义模型定义对应哪个文件的哪几行：

```json
[{"semantics": "runs", "source": {"path": "impl_c/gate.c", "lines": [8, 20]}}]
```

```bash
python3 -m smh trace pin   examples/gate/trace.json --root examples/gate   # 记下这几行的指纹
python3 -m smh trace check examples/gate/trace.json --root examples/gate   # 之后检查有没有变
```

只用到文件路径、行号和文本指纹，所以对任何语言都适用。

## 现在有什么，没有什么

**已经有的**
- 输入空间的枚举和抽样。
- 语义模型与实现的对照检查（计算模式），带反例报告。
- 判定器对实现答案的检查（判定模式），带拒绝原因。
- 源码片段的追踪和变化检测。
- 两个示例：`gate` 用三种语言实现同一个关卡，`dispatch` 演示判定模式。以及端到端测试。

**还没有的**
- **从源码自动提取结构。** 现在语义模型要人来写。
- **从 Lean 语义模型直接导出可执行的参照版本。** 示例里的语义模型是用 Python 写的参照版本。
- **有状态的场景。** 现在每个输入是独立的一次调用，还不能检查“先做 A 再做 B”这样的序列。
- **无限的输入空间。** 现在只支持有限、可枚举的输入。

## 运行测试

```bash
python3 -m unittest discover -s tests
```
