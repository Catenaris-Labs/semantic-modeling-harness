# semantic-modeling-harness

[English](README.md) | 中文

检查“语义模型”和“真实代码”是否一致的工具。被测代码用什么语言写都可以。

这里的“语义模型”指照着代码写出的形式化描述，不是机器学习里的模型。

仓库名和命令名 `smh` 都是暂定的，可以改。

## 它解决什么问题

对一段代码做形式化证明，通常先做语义建模：把它的逻辑写成一个语义模型，再证明语义模型满足某些性质。这样证明的是语义模型，不是代码。如果语义模型和代码不一致，证明就落空了。

这个工具做的是中间那一步：拿同一批输入，分别交给语义模型和真实代码，比较两边的结果。不一致的输入会被列出来，每一条都是一个具体的反例。

文档是规格（specification），Lean 模型就是代码。证明能对代码说明什么，取决于两个不同的问题：

| | 比较的两方 | 靠什么保证 |
|---|---|---|
| 模型**准确**吗？ | 模型 和 代码 | `smh check`，它的检查强度由 `smh mutate` 衡量 |
| 代码满足**规格**吗？ | 模型 和 文档 | 把文档里的每条声明连同出处写成关于模型的 Lean 定理；证不出来的声明有反例，再到代码上复现 |

`smh` 回答第一个问题；第二个问题由证明回答，但只在第一个问题成立的范围内才算数。工作流程（agent skill）让两层分开：模型照着代码写，连 bug 一起写进去；规格照着文档写，绝不从代码里读。检查出的不一致在模型里修，并注明依据的代码；声明不能为了好证而削弱。

smh 负责的流程：从代码出发，得到一个被证实准确的语义模型。

```mermaid
flowchart LR
  code[/"被测代码"/]
  tool{"有现成的<br/>翻译工具？"}
  model["代码的<br/>Lean 模型"]
  check{{"smh check<br/>模型和代码对比"}}
  mutate{{"smh mutate<br/>往代码里埋 bug"}}
  acc(["模型准确"])

  code --> tool
  tool -- "有：用初稿" --> model
  tool -- "没有：手写" --> model
  model --> check
  code -- "通过 probe" --> check
  check -. "不一致：<br/>修模型" .-> model
  check -- "全部一致" --> mutate
  mutate -. "有 bug 漏掉：<br/>扩大输入" .-> check
  mutate -- "全被发现" --> acc

  classDef input fill:#f1f5f9,stroke:#64748b,color:#0f172a
  classDef decide fill:#fef3c7,stroke:#d97706,color:#78350f
  classDef model fill:#dcfce7,stroke:#16a34a,color:#14532d
  classDef cmd fill:#ffffff,stroke:#16a34a,stroke-width:2px,color:#14532d
  classDef good fill:#16a34a,stroke:#15803d,color:#ffffff
  class code input
  class tool decide
  class model model
  class check,mutate cmd
  class acc good
```

- **写模型。** 读代码，用 Lean 写出它做了什么，连 bug 一起写进去。如果有现成的、合用的代码到 Lean 翻译工具，就从它的初稿开始。
- **`smh check`** 把同样的输入分别交给模型和真实代码（代码通过一个调用它的小 probe 接入），列出所有结果不一致的输入。不一致说明模型读错了代码：修模型，再检查。
- **`smh mutate`** 往代码里埋 bug，再跑一遍检查。有 bug 漏掉，说明检查还没覆盖到某些输入或输出：扩大它们，再检查。
- 埋的 bug 全部被发现，模型就是准确的。之后拿模型做什么（比如在 Lean 里证明文档中的声明）不归 smh 管。

## 为什么不绑定语言

工具和被测代码之间只通过一种格式交流：每行一个 JSON。

```
工具 → 被测对象   {"id": 7, "input": {...}}
被测对象 → 工具   {"id": 7, "output": {...}}
```

只要能读一行 JSON、写一行 JSON，就能接入。语义模型和各种语言的实现用的是同一套接法，工具不需要知道对方是什么语言。详见 [docs/protocol.zh-CN.md](docs/protocol.zh-CN.md)。

`examples/gate` 里同一个权限关卡写了五遍，分别用 Python、JavaScript、TypeScript、C 和 Rust，都对着同一个语义模型检查。

## 快速开始

支持 macOS 和 Linux（不支持 Windows）。需要 Python 3.9 以上，没有第三方依赖。例子另外用到 `node`（22.18 以上，可以直接运行 TypeScript）和 `cc`，Rust 的例子要用 `cargo`，Lean 的例子需要 Lean 4。

```bash
python3 -m smh check examples/gate/smh.json
```

输出：

```
ok        python: agrees with the semantic model on all 126 cases
ok        javascript: agrees with the semantic model on all 126 cases
ok        c: agrees with the semantic model on all 126 cases
ok        typescript: agrees with the semantic model on all 126 cases
```

Rust 版本要先编译，所以单独放在一个配置里：先运行 `cargo build --release --manifest-path examples/gate/impl_rust/Cargo.toml`，再运行 `python3 -m smh check examples/gate/smh.rust.json`。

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

退出码：`0` 全部一致，`1` 有不一致，`2` 检查没能完成：被测对象启动不了、崩溃、超时，或者漏答、重复回答、回答了不存在的用例。退出码 2 永远不算通过。崩溃时，报错会指出导致崩溃的用例；超时时，会指出第一个没回答的用例。

## 命令

| 命令 | 作用 |
|---|---|
| `smh count <domain>` | 输入空间一共有多少种情况，无限时输出 `infinite`。 |
| `smh enumerate <domain>` | 把所有情况打印出来，每行一个。 |
| `smh check <config> [--coverage <file>[:lines]]` | 用语义模型和/或判定器检查各个实现，报告不一致的地方；加 `--coverage` 时还报告检查跑到了代码的哪些行。 |
| `smh mutate <config> --source <file>[:lines]` | 衡量检查有多强：代码上的小改动能被抓住多少。 |
| `smh trace pin\|check <file> --root <dir>` | 记录或检查语义模型对应的源码片段有没有变。 |
| `smh trace view <file> --root <dir>` | 生成一个 HTML 页面，把每段被追踪的源码和照着它写的 Lean 定义左右对照显示。 |
| `smh model init [dir]` | 创建共享模型：一个所有单元的模型都 import 的 Lean 库，让各单元共用一套词汇。 |
| `smh model status [project] [--check]` | 列出没有 import 或没有精化共享模型的单元、它们重复定义的类型，以及在多个单元里反复出现的类型和字段；`--check` 报告依赖 `sorry` 的精化。 |

用例按每批 50,000 个交给被测对象（`--batch N` 可以修改），所以不管输入空间多大，内存都很小：200 万个用例的检查，内存峰值大约 150 MB。每一批都会重新启动一次被测对象，所以启动慢的被测对象（比如每次启动都要编译代码）适合用更大的批次。穷举超过一百万个用例时，工具会提示可以改用 `--sample`。一次运行达到 500 个用例时，会拆给同时运行的多个被测对象副本（`--jobs N`，默认是 CPU 数，最多 8 个），所以被测对象在不同运行之间不能共用文件或其他状态。

`check` 和 `enumerate` 都支持 `--sample N --seed S`：输入空间太大时只抽查 N 种情况，同一个种子抽到的情况相同。`check` 还可以用 `--semantics`、`--judge`、`--domain` 临时替换配置里的对应项，比如检查模型的某个变体。

## 接入自己的项目

需要三样东西：

1. **输入空间**（`domain.json`）：每个输入字段可能取哪些值，以及比较哪些输出字段。支持的类型有 `bool`、`enum`、`int`、`float`、`optional`、`list`、`string`、`map`、`record`、`union`，以及具名的递归类型（`ref`），详见 [docs/protocol.zh-CN.md](docs/protocol.zh-CN.md)。代码本来就不打算接受的组合，用前置条件排除（见下文）。
2. **语义模型**：一条命令，按上面的格式读输入、写输出。可以是用 `Smh` 库构建的 Lean 语义模型（见下文），也可以先用别的语言写一个参照版本。如果正确答案不止一个，就换成或者再加上一个**判定器**，见下文“判定模式”一节。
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

命令在配置文件所在的目录下执行。每次运行一个被测对象最多 600 秒，可以在配置里写 `"timeout"`，或者用 `--timeout` 修改。

## 无界输入和收缩

字段没有上界时，输入空间就是无限的，比如 `{"int": [0, null]}`、`{"string": {}}`，或者不写 `maxLen` 的 `list`。这时 `smh count` 输出 `infinite`，`check` 不再穷举，而是按种子随机生成（默认 1000 个，可以用 `--sample N --seed S` 指定）。随机值里会混入各种语言处理不一致的边界值：整数界限（2^31、2^53、2^64 及其相邻值），以及 emoji、组合重音、NUL、引号、零宽空格这类字符。

随机用例出现不一致时，`check` 会**收缩**反例：在同一个输入空间里不断尝试更小的输入（更短的列表和字符串、更接近 0 的整数、更靠前的枚举值），只要仍以同样的方式出错就保留，最后显示找到的最小反例。`--no-shrink` 可以关掉。

`examples/preview` 里有一个 JavaScript 写的截断预览函数，按 UTF-16 单元而不是按字符计数。在 1000 个随机字符串里，`check` 找到 28 个不一致，并收缩成这一个：

```bash
python3 -m smh check examples/preview/smh.buggy.json
```

```
MISMATCH  javascript-utf16: 28 of 1000 cases differ from the semantic model
  input          {"text": "😀", "limit": 1}
                 (shrunk from case 38; --report keeps the original)
  semantics      {"preview": "😀"}
  implementation {"preview": "\ud83d\u2026"}
```

## 有状态的代码

要检查“先做 A 再做 B”这样的序列，就把一个输入字段写成操作列表，操作用带标签的 `union` 描述：

```json
"steps": {"list": {"of": {"union": {"tag": "op", "cases": {
  "grant":  {"tool": {"enum": ["read", "write"]}},
  "revoke": {"tool": {"enum": ["read", "write"]}},
  "call":   {"tool": {"enum": ["read", "write"]}}}}}}}
```

每个用例是一整段序列。语义模型和探针都从全新的状态开始重放，每一步给出一个输出。不一致时，报告会指出第一个出错的步骤。

`examples/approvals` 里的审批记录按次数记授权，所以授权两次再撤销一次，权限还在。在任意长度的随机序列里，反例被收缩成四步：

```bash
python3 -m smh check examples/approvals/smh.buggy.json
```

```
MISMATCH  counting: 181 of 1000 cases differ from the semantic model
  input          {"steps": [{"op": "grant", "tool": "read"}, {"op": "grant", "tool": "read"}, {"op": "revoke", "tool": "read"}, {"op": "call", "tool": "read"}]}
                 (shrunk from case 110; --report keeps the original)
  semantics      {"steps": [{}, {}, {}, {"runs": false}]}
  implementation {"steps": [{}, {}, {}, {"runs": true}]}
  differs at     steps[3].runs
```

## 输入约束和前置条件

输入空间里每个字段的取值是相互独立的，但被测代码很少打算接受所有组合：下标必须在列表范围内，`pop` 需要队列非空，`write` 需要文件已经打开。检查这样的输入，只能说明实现拒绝了本来就不该接受的输入；随机生成的操作序列，走不了几步就大多变成无效的了。

**前置条件**规定哪些输入是有效的。它属于规约的一部分，所以和语义模型一样是一个被测对象，通常就是同一个程序加一个参数：

```json
{
  "domain": "domain.json",
  "semantics": "python3 semantics.py",
  "precondition": "python3 semantics.py precondition",
  "implementations": {"ring": "python3 probe.py ring"}
}
```

它对每个输入回答 `{"valid": true}` 或 `{"valid": false, "reason": "..."}`。无效的输入不参与检查；随机输入空间里，工具会继续生成，直到有效用例够数。对于操作序列（在输入空间文件里用 `"steps"` 指明哪个字段是序列），回答里可以指出第一个不允许的步骤，`{"valid": false, "step": 3}`：工具删掉这一步再问，直到序列有效。有效的序列原样保留，无效的序列都会被修复成有效的，所以穷举时覆盖的恰好是全部有效序列。收缩时也只会尝试有效的输入。

`examples/ringbuffer` 是一个基于环形缓冲区、容量为 3 的队列：push 需要有空位，pop 需要有元素。有 bug 的版本在 push 时忘了加上头指针，这只有在缓冲区绕回之后才会出错：

```bash
python3 -m smh check examples/ringbuffer/smh.buggy.json
```

```
precondition: kept 1000 of 1119 inputs; 865 repaired by dropping steps, 97 repaired into one already kept, 0 invalid
MISMATCH  buggy: 707 of 1000 cases differ from the semantic model
  input          {"steps": [{"push": {"x": 0}}, "pop", {"push": {"x": 0}}, "pop"]}
                 (shrunk from case 74; --report keeps the original)
  semantics      {"steps": [{}, {"value": 0}, {}, {"value": 0}]}
  implementation {"steps": [{}, {"value": 0}, {}, {"value": null}]}
  differs at     steps[3].value
```

在 Lean 里，`Smh.servePrecondition` 用来提供前置条件，`Smh.firstForbidden` 用来找出状态机里第一个被禁止的步骤（见 `examples/ringbuffer/lean`，由 `smh.lean.json` 检查）。有效输入不到 10% 时，工具会建议改写输入空间。

## Map 和树

键不固定的对象用 `map`：`{"map": {"keys": {"enum": ["a", "b", "c"]}, "values": {"bool": true}, "maxLen": 2}}`。递归数据写成 `"types"` 里的具名类型，用 `ref` 引用：

```json
"types": {"Tree": {"union": {"encoding": "external", "cases": {
  "leaf": {}, "node": {"value": {"int": [0, 2]}, "left": {"ref": "Tree"}, "right": {"ref": "Tree"}}}}}},
"fields": {"tree": {"ref": "Tree", "maxDepth": 4}}
```

每经过一次引用用掉一层 `maxDepth`，所以这个输入空间包含深度不超过 4 的所有树，共 7,204 棵，可以穷举。不写 `maxDepth` 时随机生成，树随用例变大而变深。收缩时还会用某个子树替换整个节点，大树能很快缩小。`external` 编码正好是 Lean 对 `inductive Tree | leaf | node (value : Nat) (left right : Tree)` 做 `deriving FromJson` 时读取的格式。

`examples/tree` 计算二叉树的摘要（节点数、高度、中序遍历的值）。用迭代方式写的 JavaScript 版本，在全部 7,204 棵小树和随机的大树上都和模型一致。另一个版本在第一次访问节点时就记录值（变成了前序遍历），被抓住了；在随机的树里，最小的反例被收缩成两个节点，值分别为 0 和 1：

```
MISMATCH  javascript-preorder: 657 of 1000 cases differ from the semantic model
  input          {"tree": {"node": {"value": 0, "left": {"node": {"value": 1, "left": "leaf", "right": "leaf"}}, "right": "leaf"}}}
  semantics      {"size": 2, "height": 2, "inorder": [1, 0]}
  implementation {"size": 2, "height": 2, "inorder": [0, 1]}
```

如果节点值是无界整数，同一个检查还会发现 JavaScript 读取超过 2^53 的整数时不精确（`JSON.parse` 用的是双精度数），所以随机输入空间把值限制在 ±(2^53 - 1) 以内。

## 浮点数

浮点数有专门的类型 `{"float": {"min": a, "max": b, "special": true}}`：随机生成，并混入各种语言和算法容易出分歧的边界值（±0、次正规数、最大的双精度数、2^53、0.1）。`"special": true` 时还会出现 NaN 和 ±∞；JSON 没有这些值，所以它们以字符串 `"NaN"`、`"Infinity"`、`"-Infinity"` 传递，Python 的 `float()`、JavaScript 的 `Number()` 和 Lean 都能直接读。浮点结果很少能精确到最后一位，所以被比较的字段可以设置容差：`"tolerance": {"variance": {"rel": 1e-9}}`。`-0.0` 和 `0` 默认相等，字段列在 `"signedZero"` 里时才区分。

`examples/variance` 检查总体方差。语义模型用分数精确计算，最后只舍入一次。两遍算法的 JavaScript 实现在容差内一致（去掉容差的话，1000 个用例里有 792 个在最后几位上不同）。一遍算法 `E[x²] - E[x]²` 在均匀随机的数据上都能通过，因为数据太分散，不会发生相消；换成一组聚集在 10^9 附近的数据就会被抓住：

```
MISMATCH  javascript-one-pass: 324 of 341 cases differ from the semantic model
  input          {"xs": [1000000000.0, 1000000000.5]}
  semantics      {"variance": 0.0625}
  implementation {"variance": 0}
```

同样的检查用在 Python 3.9.6 的 `statistics.pvariance` 上（`smh.stdlib.json --sample 3000 --seed 3`），发现它在次正规数输入上会抛出 `AssertionError: negative sum of square deviations`，最小反例收缩为 `{"xs": [5e-324, 0.0]}`。

在 Lean 里，`Smh.F64` 能精确读写双精度数（Lean 自带的 `ToJson Float` 会把 0.30000000000000004 写成 0.3），只有零的符号除外，因为 Lean 的 JSON 数字表示不了 -0；方差模型在这些双精度数所代表的精确有理数上计算（`Smh.floatToRat`），最后只舍入一次，得到最近的双精度数（`Smh.ratToFloat`；已在 20,000 个用例上和 Python 的 `float(Fraction)` 对比过，包括恰好居中、次正规数和溢出的情况）。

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

## 已知差异

所有反例都归类之后，有些差异就是已知的了：文档里写明的分歧、已经报告但还没修的 bug。把那份报告保存下来，在之后的运行里用 `--baseline` 传入：输入相同、答案也相同的失败算作已知，不会让这次运行失败；其他的都算新的，包括输入已知、但答案变了的情况。

```bash
python3 -m smh check examples/gate/smh.buggy.json --report known.json     # 退出码 1：4 个不一致，已归类
python3 -m smh check examples/gate/smh.buggy.json --baseline known.json   # 退出码 0
```

```
ok        javascript-buggy: no new differences from the semantic model on all 126 cases (4 known differences from the baseline)
```

有了它，项目在已知 bug 还没修好时也能把 `smh check` 放进 CI；`smh mutate` 也能在有已知 bug 的实现上衡量检查强度：带上 `--baseline` 后，未修改的代码可以通过检查，只有新出现的失败才算杀死变异体。基线里记录、但这次没有出现的差异，工具会提示出来。

## Lean 语义模型

`lean/` 是一个小的 Lean 库 `Smh`，把 Lean 定义按本工具的协议跑起来。你证明定理用的定义，就是实际执行的定义：

```lean
def runs (i : Input) : Bool := resolve i = .allow && !i.guards.any id

theorem guard_blocks (i : Input) (h : true ∈ i.guards) : runs i = false := by ...

def main : IO Unit := Smh.serve semantics          -- 计算模式
```

判定模式下，写一个可判定的规约，用 `Smh.serveSpec Spec` 跑起来：判定器当且仅当 `Spec input output` 成立时接受。如果规约要求某些输入必须报错，用 `Smh.serveJudgeExcept`，判定器也能拿到实现报的错误。

- `examples/gate/lean`：关卡的 Lean 语义模型，带三个已证明的定理。`smh.lean.json` 拿它检查 Python、JavaScript、C 三个实现，也拿它检查 Python 写的参照模型。
- `examples/dispatch/lean`：调度器的规约，作为 Lean 判定器，带两个已证明的定理。它拒绝的 11 个答案和 Python 判定器完全相同。

需要 Lean 4（版本见 `lean/lean-toolchain`）。在示例的 `lean/` 目录里运行 `lake build` 构建。

## 检查有多强？

检查通过，可能是代码真的对，也可能是检查根本发现不了错误：输入空间没覆盖到关键输入，`observe` 漏了会变的字段，或者判定器接受得太宽。`smh mutate` 的做法是改动实现，看检查能不能发现。未改动的实现必须先通过检查。

**自动生成的变异体。** `--source FILE[:START-END]` 逐个做小改动：`<` 改成 `<=`、`and` 改成 `or`、`true` 改成 `false`、常数加 1、去掉取反、删掉一个调用、赋值、`raise` 或 `throw`。注释、字符串和 C 的预处理行不会被改。用了 `--baseline` 时，如果一个变异体没有引入新的失败，却让已知差异消失了，会报为 `fixes-known`：它往往就是那个已知 bug 的修法。变异体会同时跑好几个，每个在自己的一份项目副本里（`--jobs N`）：一个链表库的 156 个变异体、8,239 个用例，耗时从 43 秒降到 11 秒。使用副本之前，smh 会先确认写进副本的改动真的会被运行（工作区链接或加载器可能仍然指回原文件）；如果不会，就改为逐个运行变异体。

**手写的 bug。** `--patch FILE.diff` 把一个 unified diff 当作一个变异体来应用，diff 前面的文字就是它的说明。语法层面的变异很少像真实的错误，所以 skill 会让 agent 针对这段代码写出它可能犯的错误（溢出、Unicode、顺序、写死的上限、状态保留过久），再看检查能不能抓住。

```bash
python3 -m smh mutate examples/gate/smh.json --impl c \
  --patch examples/gate/bugs/approved-skips-guards.diff \
  --patch examples/gate/bugs/ask-ignores-agent.diff \
  --patch examples/gate/bugs/only-two-guards.diff
```

```
SURVIVED  1 reached: cases run these lines, but none shows the change: the domain may lack the input that would (other values, longer lists), ...
  examples/gate/impl_c/gate.c:16:1  only-two-guards.diff: Only the first two guards are consulted (a hard-coded limit).
    e.g. {"decision": "allow", "approval": null, "hasAgent": false, "guards": []}
    - for (size_t i = 0; i < guard_count; i++) {
    + for (size_t i = 0; i < guard_count && i < 2; i++) {
mutants   c: the check kills 2 of 3 valid mutants (67%) on all 126 cases
          killed 2, crashed 0, timed out 0, survived 1 (reached 1, not reached 0, reach unknown 0); invalid 0, equivalent 0
```

关卡的输入空间最多只有两个守卫，所以“忽略第三个守卫”的 bug 不可能暴露。把 `maxLen` 改成 3，同一个 patch 就会被杀死。

**每个变异体的结果。**

| 结果 | 含义 | 是否计入得分 |
|---|---|---|
| killed | 检查报告了不一致或拒绝 | 算发现 |
| crashed、timeout | 被测对象在它上面崩溃或卡住 | 算发现 |
| survived | 检查照样通过 | 算漏掉 |
| invalid | 无法解析或构建（Python 直接编译，JavaScript 用 `node --check`，TypeScript 用 Node 的去类型功能或项目自己的 `typescript` 包，C 用 `cc -fsyntax-only`；Rust 和其他语言用 `--build CMD`） | 不计入 |
| equivalent | 编译结果和原来完全相同（Python 或 V8 字节码，C 或 Rust 的 `-O2` 汇编），不可能改变行为。字节码只会抹掉编译器本来就丢弃的东西，比如 `return` 之后的代码，或者只改了 TypeScript 类型；多余的边界判断仍要由人或 agent 说明理由 | 不计入 |

**为什么存活。** 对每个存活的变异体，`smh mutate` 会在它所在的行插入一句崩溃语句，再跑一次检查。检查仍然通过，说明没有任何用例执行到这一行，问题在输入空间。检查失败，说明有用例执行到了这一行，但没有一个用例让变化显现出来：可能输入空间仍缺少合适的取值，`observe` 漏了字段，判定器太宽，或者它是编译器看不出来的等价变异体。C 版关卡里 `i <= guard_count` 存活，诊断是“执行到了”：它多读了数组后面的一个元素，碰巧是 `false`，而比较输出看不到内存错误。

- 源码就地修改，结束后一定还原。修改期间每个文件旁边有一份备份；如果运行被强行中断，下次运行会拒绝开始，直到备份被处理。
- 只对实现会执行的代码做变异；`--source FILE:START-END` 可以限定行范围。
- `--min-score PERCENT` 让得分低于阈值时退出码为 1；`--report` 记录每个变异体、它的结果、杀死它的输入以及可达性诊断。
- 每个被抓住的手写 bug 都会附上一个能显示它的输入；在随机用例里，这个输入会被收缩，通常就是可以直接写进报告的最小例子（`--no-shrink` 关闭，`--shrink-all` 让自动生成的变异体也收缩）。

**行覆盖率。** mutation score 说明检查能不能发现代码被改动；覆盖率说明被检查的 case 到底跑到了哪些代码。`smh check --coverage FILE[:START-END]` 按实现报告这些范围里有代码的行跑到了多少，并列出没跑到的行：

```
coverage  python: 7 of 9 lines with code ran (77.8%) in lib.py
          not run in lib.py: lines 8, 13
```

Python 直接测量，JavaScript 和 TypeScript 用 Node 自带的覆盖率；C、C++ 和 Rust 需要用 LLVM 的 source-based coverage 编译，并用 `--coverage-object` 指出编出来的文件。没跑到的行就检查不到：扩大 domain 直到它被跑到，或者说明为什么没有输入能到达它。报告里两个数都要给：被追踪代码的覆盖率，和 mutation score。

## 追踪源码变化

语义模型是照着某个版本的源码写的。源码一改，语义模型可能就过时了。`trace.json` 记录每个语义模型定义对应哪个文件的哪几行：

```json
[{"semantics": "runs", "source": {"path": "impl_c/gate.c", "lines": [8, 20]}}]
```

```bash
python3 -m smh trace pin   examples/gate/trace.json --root examples/gate   # 记下这几行的指纹
python3 -m smh trace check examples/gate/trace.json --root examples/gate   # 之后检查有没有变
```

只用到文件路径、行号和文本指纹，所以对任何语言都适用。如果只是在片段上方插入了几行，`check` 会报"移动"而不是"改动"，`pin` 会记下新的行号。文本有改动的片段，不加 `--force` 就不会重新记录，所以重新 pin 不会悄悄宣称语义模型已经重读过。

要对照着读模型和代码，可以用 `trace view` 生成一个 HTML 页面（不用启动服务，也不联网）：左边是每个条目对应的源码片段，带上下几行，并标出它是否还和记录的指纹一致；右边是照着它写的 Lean 定义，以及提到这些定义的定理。

```bash
python3 -m smh trace view examples/gate/trace.json --root examples/gate   # 生成 examples/gate/trace.html
```

条目按名字找对应的定义：先看 `"model": ["runs"]` 里列出的名字，没有的话，就用 `semantics` 文字里出现、模型里又确实声明了的名字。都找不到时，用文字里的规则编号（`R4`、`R1-R3`）找提到这些编号的定义，并标出提到它们的那几行。Lean 文件默认取 trace 文件旁边的 `lean/` 目录，也可以用 `--model PATH` 指定。如果有编号的规则文件（默认是 trace 文件旁边的 `RULES.md`，也可以用 `--rules FILE` 指定），每个条目还会显示它提到的规则的原文，以及对应 Lean 定义在注释里引用的规则（如 `-- R4a`），这样文档里的规则、代码和模型可以放在一起读。

## 多个单元，一个模型

每个单元（一个函数、一个模块、一个状态机）各有自己的 Lean 包。如果只做到这一步，单元一多，项目里就有同样多的模型：每个单元各自定义调用、会话、轮次的类型，单元之间的模型互不相连，跨单元的性质也无从陈述。共享模型是一个所有单元的模型都 import 的 Lean 库。身份、实体、实体的状态以及推动状态变化的事件都在这里定义一次；单元只补充自己特有的部分。

```bash
python3 -m smh model init                 # 创建 model/（lakefile.toml、lean-toolchain、Model.lean）
python3 -m smh model status               # 读取当前目录下的所有 Lean 包
```

`init` 如果在附近找到 `Smh` 库的副本，新库就依赖这份副本，否则依赖 git 仓库。`status` 不构建，只读取各个 Lean 包，报告：

- 模型没有 import 共享模型的单元，并给出每个单元的 lakefile 里要加的依赖（加完在该单元里运行 `lake update model`）；
- 单元里定义了、但共享模型里已经有的类型；
- 在多个单元里定义的同名类型，最相像的排在前面，并列出它们共有的成员：同一个概念被定义了好几次；
- 在三个或更多单元里同名同类型的字段（如 `callId : String`）：用普通字符串表示的 ID，可以考虑在共享模型里给它单独一个类型。

共用类型只是一半，另一半是行为。共享模型里放着系统各部分的状态机（`Smh.Machine State Event`：一个初始状态加一个转移函数），每个单元用 `Smh.Refinement` 证明自己的模型是其中某一个的视图：把共享状态投影成单元状态，把每个共享事件投影成单元事件（单元看不到的事件投影成 none），再证明两者每一步都一致。

```lean
def refinement : Smh.Refinement Model.counters machine where
  state s := s.a                                  -- 这个单元只看计数器 A
  event | .incA => some () | .incB => none
  init := rfl
  step s ev := by cases ev <;> rfl
```

有了这一条证明，库会给出其余结论：重放任意共享事件序列后再投影，等于单元重放投影后的事件（`Refinement.run`）；所以单元对自己所有可达状态证明的性质，对每个可达的共享状态的投影都成立（`Refinement.invariant`）；精化还可以组合，从单元到部分再到整个系统（`Refinement.trans`）。函数形式的单元用 `Smh.FnRefinement`：单元的函数等于某个共享函数，经过输入映射和输出映射来读。

`status` 会列出每个单元的精化，以及 import 了共享类型却没有精化任何东西的单元。加上 `--check` 时，它会构建每个单元，让 Lean 列出每条精化依赖的公理，报告 `sorry` 以及三条标准公理之外的公理。所有单元都 import 共享模型、没有重复定义其中的类型、并且精化了它（加 `--check` 时还要求证明里没有 `sorry`）时退出码为 0，否则为 1，没有单元时为 2。
### 用真实系统检查共享模型

精化把各单元接到共享模型上，各单元的检查又把单元模型接到代码上。剩下要检查的是共享模型本身：整个系统的行为是不是和它的状态机说的一样？一次系统运行（一次浏览器会话、一个 Host 进程）没法从输入空间生成，也没法在探针里重放，但可以录下来。配置文件可以不写 domain，改为指定一个记录了真实运行的 JSON Lines 文件：

```json
{"cases": "runs.jsonl", "observe": ["steps"], "semantics": "model/.lake/build/bin/model", "recorded": "host"}
```

```
{"name": "stop during approval", "input": {"steps": ["submit", "ask", "stop"]}, "output": {"steps": [...]}}
```

smh 把每条记录的输入发给语义模型，把模型的回答和系统当时的表现做比较，就像录下来的结果是又一个实现（名字由 `"recorded"` 指定，默认是 `recorded`）：不一致时会指出是哪一次运行、第一个不同的步骤；判定器读的是录下来的回答；已归类差异的报告可以作为基线。因为没有 domain 文件，`observe`、`tolerance`、`signedZero` 和 `compareErrors` 直接写在配置文件顶层。和录制结果并列的实时实现会在同样的记录输入上运行，这样真实运行就成了组件探针的输入。记录的输入不做收缩，录制结果也不能做变异测试。

Lean 这边，`Smh.serveMachine m observe` 负责提供共享状态机：对每个输入的 `steps`，从初始状态开始重放，回答 `observe` 在每个事件到达时的状态里看到了什么。生成记录（从日志、测试驱动或抓包）是项目自己的事，格式就是上面那一行。因为每个单元都精化了共享状态机，一条和共享状态机一致的记录，经过投影后也和每个单元的模型一致（`Refinement.run`）。

## 让 agent 写语义模型

`skills/semantic-modeling/` 是一个 agent skill（`SKILL.md` 和 `reference.md`），教 agent 用这个工具写语义模型：怎么划定被测单元、描述输入空间、写探针、用 Lean 写模型、追踪到源码，把文档里的声明写成关于模型的定理，以及归类每个反例：检查出的不一致，要么是模型读错了代码，要么是设置有问题；证不出来的定理，才是代码的 bug（或者要问作者的问题）。它要求模型照着代码写、规格照着文档写，也不允许为了好证而削弱声明。

这个仓库本身也是一个 Claude Code 插件，同时也是它自己的插件市场。安装后会带上这个 skill，并把 `smh`（`bin/smh`，只需要 `python3`）放到 Claude 所用 shell 的 PATH 里：

```
/plugin marketplace add Catenaris-Labs/semantic-modeling-harness
/plugin install semantic-modeling@semantic-modeling-harness
```

装好后 skill 的命令是 `/semantic-modeling:semantic-modeling`；用户要求给代码建模或写规约时，Claude 也会自动用它。仓库还是私有的期间，添加市场需要有这个仓库的 git 访问权限（SSH 密钥，或者 `gh auth login` 加 `gh auth setup-git`）。想不安装直接试用某个 checkout，可以用 `claude --plugin-dir <checkout>` 启动 Claude Code；也可以只链接 skill：`ln -s "$PWD/skills/semantic-modeling" ~/.claude/skills/semantic-modeling`（这时用 `python3 -m smh` 或 `<checkout>/bin/smh` 运行 smh）。

## 范围

smh 用来做什么，以及刻意不做什么：

- **用户。** 以 agent 为主：由 skill 主导工作流程，命令输出和报告都按 agent 便于阅读和归类来设计。人可以读 README，所有命令也都能手动运行。
- **被测代码。** 任何语言都可以接入协议。Python、JavaScript、TypeScript、C 和 Rust 有完整支持：有探针模板和示例，变异测试有语法检查和等价检测。其他语言用 `--build` 和手写的 bug 补丁。
- **语义模型。** 用 Lean 写：`Smh` 库只有 Lean 版本，基于 Lean 4.36 和核心库（不用 Mathlib）。用其他语言写的模型也能接入 smh，但没有库支持，也没有证明。
- **行为。** 函数、从全新状态重放的状态机，以及通过共享模型重放的整个系统的运行记录。时间、随机数、外部服务等依赖，由探针用输入里给定的值替换。不在范围内：并发和交错执行、性能、真实的 I/O 和网络、内存安全（C 代码越界读到碰巧正确的值，看起来就是对的）。
- **数据。** 输入和输出都是 JSON 值。二进制数据用 base64 或字节值列表表示；同一个对象在两处出现（别名）以及循环引用都无法表达。
- **规模。** 一次检查一个函数、一个类或一个模块的接口，不面向整个服务或系统。各单元的模型共用一个 Lean 库（`smh model`），所以一个项目只有一套词汇，而不是每个单元一套。
- **变异测试。** Python、JavaScript、TypeScript、C 和 Rust 有内置的自动变异（Rust 需要配合 `--build "cargo build --release"`）；其他语言用手写的 bug 补丁和 `--build`。
- **Agent。** Claude Code，以插件或 skill 的形式。其他 agent 可以把 `skills/semantic-modeling/` 当普通 Markdown 读，但没有测试过。
- **平台。** macOS 和 Linux，Python 3.9 以上。

## 现在有什么，没有什么

**已经有的**
- 有限输入空间的穷举和抽样；无限输入空间的随机生成，带边界值。
- 语义模型与实现的对照检查（计算模式），以及判定器检查（判定模式）。
- 随机用例中反例的收缩。
- 检查期间被测代码的行覆盖率（`--coverage`）：Python、JavaScript 和 TypeScript 直接测量，C、C++ 和 Rust 通过 LLVM 覆盖率构建。
- 变异测试（`smh mutate`）：自动生成的变异体和手写的 bug patch；无效和等价的变异体不计入得分，每个存活的变异体都有可达性诊断。
- 对操作序列的有状态检查，报告第一个出错的步骤。
- 把 Lean 定义作为语义模型和判定器运行（`lean/`），带已证明的示例。
- 写语义模型的 agent skill（`skills/semantic-modeling/`），可以连同 smh 作为 Claude Code 插件安装。
- 源码片段的追踪和变化检测。
- 各单元的 Lean 模型共同 import 并精化（`Smh.Refinement`）的共享模型，以及列出还没接上它的单元、并检查证明里有没有 `sorry` 的报告（`smh model`）。
- 把真实系统的运行记录当作用例（`"cases"`），用共享的 Lean 状态机（`Smh.serveMachine`）检查。
- 前置条件：排除无效输入，逐步修复无效序列，收缩时只尝试有效输入。
- 已知差异的基线（`--baseline`），用于 CI，以及在有已知 bug 的代码上做变异测试。
- 带边界值和按字段容差的浮点数；Lean 里精确的双精度数（`Smh.F64`）。
- map，以及按深度限制或随机生成的递归类型（树），收缩时会尝试子树。
- 七个示例：`gate`、`dispatch`、`approvals`、`preview`、`ringbuffer`、`variance`、`tree`，以及端到端测试。

**局限**
- **不做源码静态提取。** 由 agent（或人）读代码、按 skill 写模型，工具负责检查。工具本身不解析被测代码。
- **收缩是贪心的。** 每次只改一处，所以可能停在一个小但不是最小的输入上，比如两个字段必须同时变小的时候。
- **序列从全新状态逐个重放。** 不探索并发和交错执行。
- **只支持 macOS 和 Linux。** 命令按 POSIX shell 的规则拆分，变异测试会创建目录链接、用 fork 启动工作进程，例子里调用的是 `python3`；这些都没有为 Windows 做过适配。

## 许可证

MIT，见 [LICENSE](LICENSE)。

## 运行测试

```bash
python3 -m unittest discover -s tests
```

需要 `node`、C 编译器、`patch`、`cargo` 或 Lean 的测试，在对应工具缺失时会自动跳过（`cargo` 也会在 `~/.cargo/bin` 里找）。设置 `SMH_CI=1` 后，缺少工具会直接报错，而不是跳过（`SMH_CI_SKIP=lake,cargo` 可以豁免 Lean 和 Rust）。

CI（`.github/workflows/ci.yml`）在每次推送到 `main` 和每个 pull request 时运行：

- 在 Linux 上用 Python 3.12、3.14，在 macOS 上用 3.12，并在 `python:3.9` 容器里用最低支持的 3.9 跑测试，要求必须有 Node、C 编译器和 Rust（容器里除外）；然后按包安装一次，并跑一个示例检查；
- 一个 Lean 任务：按 `lean/lean-toolchain` 安装工具链，构建库和所有示例的模型，只要有证明留着 `sorry` 就失败，最后跑 Lean 相关测试。
