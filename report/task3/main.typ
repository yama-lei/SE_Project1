#import "@preview/arkheion:0.1.3": arkheion, arkheion-appendices

#show: arkheion.with(
  title: "实验3: 软件实现",
  authors: (
    (name: "雷业成", email: "yechenglei@smail.nju.edu.cn", affiliation: "Company"),
  ),
  // Insert your abstract after the colon, wrapped in brackets.
  // Example: `abstract: [This is my abstract...]`
  abstract: "在本实验中，我基于实验1和实验2对软件的设计和建模进行了实现。 具体而言，我使用Coding Agent生成了前端代码（移动端和Web端），并且按照模块化的设计原则，针对实验2的各个关键组件，实现好了python后端代码，并且向外提供FastAPI接口。通过该接口，我的软件“南雍记账”完成大部分的基础功能。",
  date: "May 16, 2023",
)



= 软件介绍
我们的软件"南雍记账"是一个支持多人共享的记账系统，在其中的


= 前端实现
前端实现者一部分基本全部是使用Agent工具完成，因为我不想要在这上面浪费我的时间。 但是者一部分的代码我还是进行了review（实验要求），即时我认为现在的Agent以及达到了实现这个玩具UI的能力。 

大致的提示词是： 
"请你使用penpot mcp工具，将UI转成前端代码，结合此前的UI截图作为视觉验证，使用ReactNative作为技术栈，先搭建好脚手架，再逐步完成代码和视觉检查。"

因为我之前有APP的开发经验，所以我就考虑用Expo来开发，因为我对其开发流程比较熟悉：

开发完成之后，我使用对应的工具来启前端，并且对其做调试：

== Web端测试

#image("/assets/image-3.png",width: 50%)

#image("/assets/image-7.png", width:50%)
在调试的时候，可以使用浏览器的调试功能，并且设置客户端为手机，就可以模拟出手机的页面了。
不得不说，GPT大人的视觉复刻能力还是很强的，直接就把我的UI全部解决了。不过还是有不少的bugs的：
#image("/assets/image-8.png",width: 50%)


== Android端测试


在后端实现之后，我再次让Agent完成了前端对后端代码的适配，并且再次通过上述的步骤，完成调试和检查。
通过Expo进行启动，在手机里面直接打印。
```sh
npm run androids
```


= 后端实现

因为我只会C++和Python，在我打算学习Typstscrpt的时候Agent以及太牛逼了，我以及没有了学习ts的必要（js和ts代码只能看个大概）。 所以实验用的是Python + FastAPI写的。

FastAPI也就是看了半小时不到，一遍写一遍学的。



== 根据UML图来实现代码
先回顾一下实验二，我把组件拆为了3部分。
#image("/assets/image-5.png")

在UML图里面，我定义了各个类的属性和他们之间的关系：
#image("/assets/image-6.png")
对应在代码里面，我规定好了这些类的Model和Schema，并且也适当地做了一些拓展和补充。

然后就是设计数据库表，根据对应实验二 class.puml来实现ORM模型：详细内容见/mnt/data/linux/repos/SE_Project1/server/app/models.py。 

下面主要是详细讲解每一部分的代码是怎么实现的。
=== 模块一： 账号和账本成员
对应的代码实现为：server/app/routers/books.py，按照前面需要分析得到的结果，我需要实现的包括：
- 邀请码过期判断（7天）与“已是成员重复使用不产生第二条关系”。
- 所有者转让：必须在同一事务内保证“恰好一名 owner”，并发两次转让仍只有一名。
- 退出后旧页面请求一律 403；退出成员记录标注“已退出”由查询层处理。
等等，因此核心代码是：
```py 
@router.post("/join")
def join_book(
    code: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
  pass 


@router.post("/{book_id}/members/{target_id}:role")
def change_role(
    book_id: int,
    target_id: int,
    role: str,
    x_request_id: str = Header(default=""),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
  ):
  pass
```
等等，向外提供账本的管理功能和人员管理功能。



=== 其他的模块
其他的模块包括有结算和统计策划查询、预算等等内容具体的步骤和前面都是一样的，都是根据已经有的UML图和模型来实现类和对应的代码。

具体来说，我都是先规划好大致的架构和设计，之后让Agent来完成对应的代码，以实现相关功能。

然后最后我来做Code Review和Git管理。

= 开发Workflow
我在开发的时候，大致的开发流程是：
"Intent->Spec->Implementation (from JYY SE)
先和Agent对齐好需求，然后生成一个我可以审阅和检查的SPec文档，最后要求Agent对其实现。

具体来说，SKills使用到了 `grill-me`等，以及其他的一些全局Skills，类似Matt
== 开发流程和规范

#image("/assets/image-9.png")
我本地开发使用pytest来做测试，使用pylint来做语法检查；使用just来封装一些开发的commands。

使用Codex或者Pi作为CodingAgent，并且通过提示词来做约束：
```md   
# Dev rules
- Commit only after the user gives permission.
- Use `{chore,feat,bugs,docs}/slug: content` for commit messages. Add the `ai-` prefix when the commit should be marked as AI-generated. Otherwise, omit it.
- If you find conflicting content or opportunities for improvement, notify the user and obtain permission before making changes. Examples include improving grammar and clarity in `AGENTS.md` and fixing bugs in code.

```

== 部署和运维

后端我部署在云服务器上，然后APP端目前只支持APk打包。 通过脚本来完成软件的打包和后端的部署。

= AI使用声明


本人报告撰写没有使用任何AI工具，古法报告，天地良心，日月可鉴。

代码部分，前端部分完全由AI利用UI工具（实验二里面的设计过的UI） 外加视觉验证完编写，后端部分自学皮毛FastAPI外加AI辅助完成。 

调试部分以及代码测试也依靠了AI来完成。

最后的报告和代码使用了AI来检查，以确保我完成了实验的全部要求。

本实验中使用的AI为Codex，Model为GPT-6.1-Sol和GPT-6.2-SOL.


== 我是怎么使用大模型辅助代码实现的

我使用的AI为Codex，Model为GPT-6.1-Sol和GPT-6.2-SOL，不过实验要求应该是比较老的了，因为2026年11月的今天，推荐的AI工具居然还有文心一言之类的工具（即便ClaudeCode和Codex依旧出现了1年了）
#image("/assets/image-4.png")

言归正传，我使用Agent比较多的地方主要是：
- 测试用例的生成
- 前端代码生成

== 如果LLM生成的东西不符合我的预期我应该怎么办？

我觉得这个不符合预期主要是两方面：
- 生成的UI不符合要求
- 生成的代码有bugs
- 软件的实现不够优雅

对于第一个问题，我想这就是为什么我们要在实验二实现UI图和使用专业的工具来做UI的原因。 有了实验二的基础，再结合现在LLM恐怖的能力，我觉得UI不符合要求或者不符合预期是很难的。
如果有的话，我想的是，可以针对性地要求模型必须啊哟使用对应mcp来导出代码，或者是必须要要求LLM通过视觉能力来验证生成的UI和预期的UI是一致的。

有bugs最关键的就是要多测试，端到端测试，我用了一个SKills来让Agent端到端地来检查代码是否问题，只有debug才能解决bugs，就像只有吃饭才能缓解饥饿。

如果是软件的实现不够优雅，那就先设计好架构，然后再让Agent根据架构来实现就行。  关键是要人工review代码，确保代码没有什么大的问题，因为GPT不能替我背黑锅，这是AGI永远无法实现的原因。

= Git代码管理展示
这个是我的公开github repo，直接看这里就行：https://github.com/yama-lei/SE_Project1

虽然名字叫做SE_Project1但是实际上我已经把后面所有的作业都放在了这个repo里面，为了保持兼容性，我选择不改名字。

#image("/assets/image-14.png")

如图展示的是我的Github Repo，我的每一次作业都放在了这个repo里面，通过git管理作业